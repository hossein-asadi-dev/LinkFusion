package io.linkfusion;
import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.util.*;
import java.util.concurrent.*;
import javax.crypto.*;
import javax.crypto.spec.*;
import java.security.GeneralSecurityException;
import static java.nio.charset.StandardCharsets.US_ASCII;

/** One owner thread serializes both KCP conversations, sequence numbers and ACKs. */
final class Bond implements Closeable {
    private static final byte[] FAIL = "LF-path-v1".getBytes(US_ASCII);
    private final SecretKeySpec tx, rx;
    final Lane[] lanes = new Lane[2];
    final Game game=new Game();
    volatile boolean gaming;
    final CountDownLatch ready = new CountDownLatch(2);
    volatile boolean stopped;
    private final BlockingQueue<Packet> incoming = new ArrayBlockingQueue<>(2048);
    private final BlockingQueue<Frame> outgoing = new ArrayBlockingQueue<>(256);
    private final Map<Integer, Frame> pending = new HashMap<>();
    private final Map<Integer, Flow> flows = new ConcurrentHashMap<>();
    private int next=1, seq, cursor;

    interface Flow { void receive(byte[] b); }
    static long now() { return System.nanoTime()/1000000; }
    static class Packet {
        final int index;
        final byte[] bytes;
        Packet(int i, byte[] b) { index=i; bytes=b; }
    }
    static class Frame extends Packet {
        Frame(int id,byte[] b) { super(id,b); }
    }
    Bond(byte[] key, DatagramSocket wifi, DatagramSocket mobile) throws Exception {
        tx=new SecretKeySpec(key,0,32,"AES");
        rx=new SecretKeySpec(key,32,32,"AES");
        lanes[0]=new Lane(0,wifi);
        lanes[1]=new Lane(1,mobile);
    }
    void register(int id,Flow flow) { flows.put(id,flow); }
    void remove(int id) { flows.remove(id); }
    void send(int id,byte[] b) throws IOException,InterruptedException {
        if (stopped || !outgoing.offer(new Frame(id,b),10,TimeUnit.SECONDS))
            throw new IOException("Tunnel queue full");
    }
    final class Lane {
        final int index;
        final DatagramSocket socket;
        final Kcp kcp;
        final PathLoad load=new PathLoad();
        final Cipher enc=Cipher.getInstance("AES/GCM/NoPadding");
        final Cipher dec=Cipher.getInstance("AES/GCM/NoPadding");
        final Set<Long> seen=new HashSet<>();
        long number, highest;
        volatile long sent, received, last, ping=-1;
        volatile long payloadUp, payloadDown;
        boolean capable, connected;

        Lane(int i, DatagramSocket s) throws Exception {
            index=i;socket=s;
            kcp=new Kcp(i+1, packet -> {
                Lane other=lanes[1-index];
                if (capable && !live() && other.capable && other.live())
                    other.transmit(ByteBuffer.allocate(packet.length+2).put((byte)'R').put((byte)i).put(packet).array());
                else transmit(packet);
            });
        }
        boolean live() { return connected && now()-last<1200; }
        void listen() {
            byte[] buf=new byte[2048];
            DatagramPacket packet=new DatagramPacket(buf,buf.length);
            while (!stopped) {
                try {
                    packet.setLength(buf.length);
                    socket.receive(packet);
                    received+=packet.getLength()+28;
                    incoming.offer(new Packet(index,Arrays.copyOf(buf,packet.getLength())));
                } catch(IOException e) { return; }
            }
        }
        void transmit(byte[] b) {
            byte[] nonce=ByteBuffer.allocate(12).putInt(index).putLong(++number).array();
            try {
                enc.init(Cipher.ENCRYPT_MODE,tx,new GCMParameterSpec(128,nonce));
                byte[] packet=Arrays.copyOf(nonce,28+b.length);
                enc.doFinal(b,0,b.length,packet,12);
                socket.send(new DatagramPacket(packet,packet.length));
                sent+=packet.length+28;
            } catch(IOException ignored) {
                // Let the other link carry retransmissions when this network goes away.
            } catch(GeneralSecurityException ex) { throw new IllegalStateException(ex); }
        }
        void accept(byte[] wire) throws Exception {
            if(wire.length<29) return;
            ByteBuffer header=ByteBuffer.wrap(wire);
            if(header.getInt()!=index) return;
            long n=header.getLong();
            if(n<=0 || n<=highest-8192 || seen.contains(n)) return;
            dec.init(Cipher.DECRYPT_MODE,rx,new GCMParameterSpec(128,wire,0,12));
            byte[] b;
            try { b=dec.doFinal(wire,12,wire.length-12); }
            catch(BadPaddingException bad) { return; }
            highest=Math.max(highest,n);
            seen.add(n);
            if(seen.size()>8192) seen.removeIf(v -> v<=highest-4096);
            if(gaming && b.length>=30 && b[0]=='G'){
                game.receive(b,flows,index);
                return;
            }
            if(b.length==9 && b[0]=='?') { b[0]='!';transmit(b);return; }
            if(b.length==9 && b[0]=='!') {
                long delay=now()-ByteBuffer.wrap(b,1,8).getLong();
                if(delay>=0 && delay<1200) { last=now();ping=delay;load.probe(delay); }
                return;
            }
            if(b.length>=26 && b[0]=='R' && b[1]==1-index)
                lanes[1-index].input(Arrays.copyOfRange(b,2,b.length));
            else if(b.length>=24 && b[0]==index+1) input(b);
        }
        void input(byte[] packet) throws Exception {
            kcp.input(packet);
            byte[] msg;
            while((msg=kcp.read())!=null) {
                if(Arrays.equals(msg,FAIL)) { capable=true;last=now(); }
                else if(msg.length==1 && msg[0]=='A' && !connected) {
                    connected=true;last=now();ready.countDown();
                } else if(msg.length>=13 && msg[0]=='D') {
                    ByteBuffer h=ByteBuffer.wrap(msg,1,12);
                    int order=h.getInt(), id=h.getInt(), size=h.getInt();
                    if(size!=msg.length-13) throw new IOException("Invalid mux length");
                    if(id==-1) { load.ack(order,now());continue; }
                    payloadDown+=size;
                    kcp.send(ByteBuffer.allocate(13).put((byte)'D').putInt(order).putInt(-1).putInt(0).array());
                    pending.put(order,new Frame(id,Arrays.copyOfRange(msg,13,msg.length)));
                    if(pending.size()>2048) throw new IOException("Sequence gap");
                    Frame f;
                    while((f=pending.remove(next))!=null) {
                        next++;
                        Flow flow=flows.get(f.index);
                        if(flow!=null) flow.receive(f.bytes);
                    }
                }
            }
        }
    }

    private Lane choose(int bytes,long stamp) {
        Lane first=lanes[cursor++ & 1], other=lanes[1-first.index];
        double a=first.load.cost(first.live(),first.kcp.backlog(),bytes,stamp);
        double b=other.load.cost(other.live(),other.kcp.backlog(),bytes,stamp);
        if(Double.isInfinite(Math.min(a,b)))return null;
        return a<=b?first:other;
    }
    void run() throws Exception {
        try {
            for(Lane l:lanes) {
                new Thread(l::listen,"LF-recv-"+l.index).start();
                l.kcp.send(new byte[]{'P'});
                l.kcp.send(FAIL);
            }
            long probe=0, alive=now();
            while(!stopped) {
                Packet p=incoming.poll(5,TimeUnit.MILLISECONDS);
                for(int i=0;p!=null;i++) {
                    lanes[p.index].accept(p.bytes);
                    if(i==63) break;
                    p=incoming.poll();
                }
                long stamp=now();
                for(Lane l:lanes) {
                    if(l.capable && stamp>=probe)
                        l.transmit(ByteBuffer.allocate(9).put((byte)'?').putLong(stamp).array());
                    if(l.live()) alive=stamp;
                    l.kcp.tick(stamp);
                }
                if(stamp>=probe) probe=stamp+150;
                if(stamp-alive>20000) throw new IOException("Relay timeout");
                if(gaming)game.flush(lanes);
                for(int i=0;i<32 && !outgoing.isEmpty();i++) {
                    Lane lane=choose(outgoing.element().bytes.length,stamp);
                    if(lane==null) break;
                    Frame f=outgoing.remove();
                    lane.payloadUp+=f.bytes.length;
                    lane.load.sent(seq+1,f.bytes.length,stamp);
                    lane.kcp.send(ByteBuffer.allocate(13+f.bytes.length).put((byte)'D')
                        .putInt(++seq).putInt(f.index).putInt(f.bytes.length).put(f.bytes).array());
                }
            }
        } finally {
            for(Lane l:lanes) {
                if(l.capable) l.transmit("bye".getBytes(US_ASCII));
                l.kcp.close();
                l.socket.close();
            }
            stopped=true;
        }
    }
    public void close() { stopped=true; }
}
