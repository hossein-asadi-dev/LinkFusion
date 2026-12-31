package io.linkfusion;
import java.net.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import static java.nio.charset.StandardCharsets.US_ASCII;

/** Local authenticated HEV proxy. Translate command 5 to the relay's UoT v2. */
final class Socks implements Closeable {
    private final ServerSocket server = new ServerSocket(0,64,InetAddress.getByName("127.0.0.1"));
    private final AtomicInteger ids = new AtomicInteger(1);
    private final Set<Socket> clients=ConcurrentHashMap.newKeySet();
    private final ExecutorService pool=Executors.newCachedThreadPool();
    final String token=UUID.randomUUID().toString().replace("-","");
    final Bond bond;
    Socks(Bond bond) throws IOException { this.bond=bond; }
    int port() { return server.getLocalPort(); }
    void start() {
        pool.execute(() -> {
            try {
                while(!server.isClosed()) {
                    Socket s=server.accept();
                    if(clients.size()>=96) { s.close(); continue; }
                    clients.add(s);
                    pool.execute(() -> serve(s));
                }
            } catch(IOException ignored) { close(); }
        });
    }
    static byte[] read(DataInputStream in,int length) throws IOException {
        byte[] b=new byte[length]; in.readFully(b); return b;
    }
    static int length(int type) throws IOException {
        if(type==1) return 4;
        if(type==4) return 16;
        throw new IOException("Numeric address required");
    }
    static byte[] datagram(DataInputStream in) throws IOException {
        int n=in.readUnsignedShort(), header=in.readUnsignedByte(), type=in.readUnsignedByte();
        int len=length(type);
        if(n>16384 || header!=len+6) throw new IOException("Invalid UDP frame");
        ByteArrayOutputStream buf=new ByteArrayOutputStream();
        DataOutputStream out=new DataOutputStream(buf);
        out.writeByte(type==1?0:1);
        out.write(read(in,len+2));
        out.writeShort(n);
        out.write(read(in,n));
        return buf.toByteArray();
    }
    static void reply(DataInputStream in,DataOutputStream out) throws IOException {
        int family=in.readUnsignedByte(), type=family==0?1:family==1?4:0;
        byte[] addr=read(in,length(type)+2);
        int n=in.readUnsignedShort();
        out.writeShort(n); out.writeByte(addr.length+4); out.writeByte(type);
        out.write(addr); out.write(read(in,n)); out.flush();
    }
    private void serve(Socket s) {
        int id=ids.getAndIncrement();
        BlockingQueue<byte[]> queue=new ArrayBlockingQueue<>(64);
        boolean opened=false;
        try {
            s.setTcpNoDelay(true);s.setSoTimeout(12000);
            DataInputStream in=new DataInputStream(new BufferedInputStream(s.getInputStream()));
            DataOutputStream out=new DataOutputStream(s.getOutputStream());
            if(in.readUnsignedByte()!=5) return;
            boolean found=false;
            for(byte method:read(in,in.readUnsignedByte())) if(method==2) found=true;
            if(!found) return;
            out.write(new byte[]{5,2});
            if(in.readUnsignedByte()!=1 || !"lf".equals(new String(read(in,in.readUnsignedByte()),US_ASCII))
                || !token.equals(new String(read(in,in.readUnsignedByte()),US_ASCII))) return;
            out.write(new byte[]{1,0});
            if(in.readUnsignedByte()!=5) return;
            int cmd=in.readUnsignedByte();
            if((cmd!=1 && cmd!=5) || in.readUnsignedByte()!=0) return;
            byte[] addr=read(in,length(in.readUnsignedByte()));
            int port=in.readUnsignedShort();
            String target=cmd==5?"sp.v2.udp-over-tcp.arpa:0":InetAddress.getByAddress(addr).getHostAddress()+":"+port;
            bond.register(id, data -> {
                if(!queue.offer(data)) drop(s);
            });
            bond.send(id|Integer.MIN_VALUE,target.getBytes(US_ASCII));
            opened=true;
            if(!Arrays.equals(queue.poll(18,TimeUnit.SECONDS),new byte[]{79,75})) return;
            if(cmd==5) bond.send(id,new byte[]{0,1,0,0,0,0,0,0});
            out.write(new byte[]{5,0,0,1,0,0,0,0,0,0});
            s.setSoTimeout(0);
            pool.execute(() -> {
                try {
                    DataInputStream stream=new DataInputStream(new InputStream(){
                        ByteArrayInputStream current=new ByteArrayInputStream(new byte[0]);
                        public int read(byte[] b,int off,int n) throws IOException {
                            if(n==0) return 0;
                            if(current.available()==0) {
                                try {
                                    byte[] part=queue.take();
                                    if(part.length==0) return -1;
                                    current=new ByteArrayInputStream(part);
                                } catch(InterruptedException e) { throw new InterruptedIOException(); }
                            }
                            return current.read(b,off,n);
                        }
                        public int read() throws IOException {
                            byte[] one=new byte[1];
                            return read(one,0,1)<0?-1:one[0]&255;
                        }
                    });
                    if(cmd==5) while(!s.isClosed()) reply(stream,out);
                    else {
                        byte[] b=new byte[32768];
                        int n;
                        while((n=stream.read(b))!=-1) out.write(b,0,n);
                    }
                } catch(IOException ignored) {} finally { drop(s); }
            });
            if(cmd==5) while(!s.isClosed()) {
                byte[] packet=datagram(in);
                if(bond.gaming && Game.eligible(packet)) bond.game.send(id,packet);
                else bond.send(id,packet);
            }
            else {
                byte[] b=new byte[16384];
                int n;
                while((n=in.read(b))!=-1) bond.send(id,Arrays.copyOf(b,n));
            }
        } catch(Exception ignored) {
        } finally {
            bond.remove(id); queue.clear();queue.offer(new byte[0]);
            clients.remove(s);drop(s);
            if(opened) try { bond.send(id,new byte[0]); } catch(Exception ignored) {}
        }
    }
    static void drop(Socket s) { try{s.close();}catch(IOException ignored){} }
    public void close() {
        try{ server.close(); }catch(IOException ignored){}
        clients.forEach(Socks::drop);
        pool.shutdownNow();
    }
}
