package io.linkfusion;
import android.app.*;
import android.content.*;
import android.net.*;
import android.os.*;
import com.jcraft.jsch.*;
import hev.htproxy.TProxyService;
import java.io.*;
import java.net.*;
import java.nio.file.Files;
import java.security.SecureRandom;
import java.util.*;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;
import static java.nio.charset.StandardCharsets.US_ASCII;

public final class FusionService extends VpnService {
    static volatile String status="Disconnected", wifiStats="—", mobileStats="—";
    static volatile boolean running;
    static volatile Bond current;
    private volatile boolean stopping;
    private boolean gaming;
    private String profileName;
    private volatile Thread worker;
    private volatile Socket control;
    private ConnectivityManager manager;
    private final Network[] networks=new Network[2];
    private final ConnectivityManager.NetworkCallback[] callbacks=new ConnectivityManager.NetworkCallback[2];

    @Override public int onStartCommand(Intent intent,int flags,int id) {
        if(intent==null || "stop".equals(intent.getAction())) { stopTunnel();return START_NOT_STICKY; }
        if(worker!=null) return START_NOT_STICKY;
        NotificationManager nm=getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel("vpn","LinkFusion VPN",NotificationManager.IMPORTANCE_LOW));
        PendingIntent open=PendingIntent.getActivity(this,0,new Intent(this,Main.class),PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,FusionService.class).setAction("stop"),PendingIntent.FLAG_IMMUTABLE);
        profileName=intent.getStringExtra("profile");
        if(!Vault.valid(profileName)){stopSelf();return START_NOT_STICKY;}
        startForeground(1,new Notification.Builder(this,"vpn").setSmallIcon(R.drawable.mark)
            .setContentTitle("LinkFusion · "+profileName).setContentText("Wi-Fi + Mobile data")
            .setContentIntent(open).setOngoing(true).addAction(0,"Disconnect",stop).build());
        stopping=false; running=true;
        gaming=intent.getBooleanExtra("game",false);
        manager=getSystemService(ConnectivityManager.class);
        worker=new Thread(this::connect,"LF-control");worker.start();
        return START_NOT_STICKY;
    }
    void stopTunnel() {
        stopping=true;
        Thread t=worker;
        if(t!=null) t.interrupt(); else stopSelf();
        Socket socket=control;
        if(socket!=null) Socks.drop(socket);
    }
    @Override public void onRevoke() { stopTunnel(); }
    @Override public void onDestroy() { if(worker!=null) stopTunnel(); super.onDestroy(); }

    void request(int i,int type) {
        callbacks[i]=new ConnectivityManager.NetworkCallback(){
            @Override public void onAvailable(Network n) {
                synchronized(networks){ networks[i]=n; networks.notifyAll(); }
            }
            @Override public void onLost(Network n) {
                synchronized(networks){ if(n.equals(networks[i])) networks[i]=null; }
            }
        };
        manager.requestNetwork(new NetworkRequest.Builder().addTransportType(type)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN).build(),callbacks[i]);
    }
    private Session login(JSONObject profile,Network network,byte[] secret) throws Exception {
        JSch jsch=new JSch();
        JSch.setConfig("ssh-ed25519","com.jcraft.jsch.bc.SignatureEd25519");
        JSch.setConfig("keypairgen.eddsa","com.jcraft.jsch.bc.KeyPairGenEdDSA");
        JSONObject keys=profile.getJSONObject("keys");
        jsch.setKnownHosts(new ByteArrayInputStream(keys.getString("known_hosts").getBytes(US_ASCII)));
        byte[] key=keys.getString("udp_key").getBytes(US_ASCII);
        try { jsch.addIdentity(profileName,key,null,null); } finally { Arrays.fill(key,(byte)0); }
        Session ssh=jsch.getSession(profile.getString("user"),profile.getString("server"),profile.getInt("ssh_port"));
        ssh.setConfig("StrictHostKeyChecking","yes");
        ssh.setConfig("PreferredAuthentications","publickey");
        ssh.setConfig("cipher.c2s","aes128-ctr,aes256-ctr");
        ssh.setConfig("cipher.s2c","aes128-ctr,aes256-ctr");
        ssh.setConfig("kex","ecdh-sha2-nistp256,diffie-hellman-group14-sha256");
        ssh.setSocketFactory(new com.jcraft.jsch.SocketFactory(){
            public Socket createSocket(String host,int port) throws IOException {
                Socket s=control=new Socket();
                network.bindSocket(s);
                s.bind(new InetSocketAddress(0));
                if(!protect(s)) throw new IOException("SSH protection failed");
                s.connect(new InetSocketAddress(host,port),10000);
                return s;
            }
            public InputStream getInputStream(Socket s) throws IOException { return s.getInputStream(); }
            public OutputStream getOutputStream(Socket s) throws IOException { return s.getOutputStream(); }
        });
        ssh.setServerAliveInterval(15000);
        ssh.connect(15000);
        try {
            ChannelExec exec=(ChannelExec)ssh.openChannel("exec");
            exec.setCommand("2");
            InputStream in=exec.getInputStream();OutputStream out=exec.getOutputStream();
            exec.connect(10000);
            StringBuilder hex=new StringBuilder();
            for(byte b:secret) hex.append(String.format(Locale.ROOT,"%02x",b&255));
            out.write(hex.append('\n').toString().getBytes(US_ASCII));out.flush();
            long until=Bond.now()+15000;
            while(in.available()<3 && !exec.isClosed() && Bond.now()<until) Thread.sleep(50);
            if(in.available()<3 || in.read()!='O'||in.read()!='K'||in.read()!=10)
                throw new IOException("Relay did not accept two links");
            return ssh;
        } catch(Exception e) { ssh.disconnect();throw e; }
    }
    private String metrics(Bond.Lane l) {
        return String.format(Locale.US,"%s    ↑ %.2f   ↓ %.2f MB",
            l.live()?l.ping+" ms":"Offline",l.sent/1e6,l.received/1e6);
    }
    private void connect() {
        DatagramSocket[] links=new DatagramSocket[2];
        Bond bond=null;Session ssh=null;Socks socks=null;ParcelFileDescriptor vpn=null;
        File conf=new File(getCacheDir(),"tunnel.yml");
        boolean started=false;
        String phase="Profile";
        try {
            JSONObject cfg=Vault.load(this,profileName);
            if(gaming && !cfg.optBoolean("gaming",false))throw new IOException("Gaming unavailable");
            phase="Networks";status="Waiting for both networks";
            request(0,NetworkCapabilities.TRANSPORT_WIFI);
            request(1,NetworkCapabilities.TRANSPORT_CELLULAR);
            Network[] selected;
            synchronized(networks) {
                long until=Bond.now()+35000;
                while(networks[0]==null || networks[1]==null) {
                    status=networks[0]==null?"Waiting for Wi-Fi":"Waiting for mobile data";
                    if(Bond.now()>=until) throw new IOException(status);
                    networks.wait(500);
                }
                selected=networks.clone();
            }
            status=phase="Binding sockets";
            InetSocketAddress dest=new InetSocketAddress(cfg.getString("server"),cfg.getInt("udp_port"));
            for(int i=0;i<2;i++) {
                DatagramSocket socket=links[i]=new DatagramSocket();
                if(!protect(socket)) throw new IOException("Socket protection failed");
                selected[i].bindSocket(socket);
                socket.connect(dest);
            }
            byte[] secret=new byte[64];new SecureRandom().nextBytes(secret);
            status=phase="SSH authentication";
            ssh=login(cfg,selected[0],secret);
            status=phase="Negotiating two paths";
            Bond session=bond=new Bond(secret,links[0],links[1]);
            bond.gaming=gaming;
            Arrays.fill(secret,(byte)0);
            new Thread(() -> {
                try { session.run(); } catch(Exception e) { session.close(); }
            },"LF-mux").start();
            if(!bond.ready.await(15,TimeUnit.SECONDS)) throw new IOException("Path handshake failed");
            status=phase="Starting VPN";
            socks=new Socks(bond);socks.start();
            String yaml="tunnel:\n  mtu: 1350\nsocks5:\n  address: 127.0.0.1\n  port: "+socks.port()+
                "\n  username: 'lf'\n  password: '"+socks.token+"'\n  udp: 'tcp'\nmisc:\n  log-level: error\n";
            Files.write(conf.toPath(),yaml.getBytes(US_ASCII));
            if(stopping) return;
            vpn=new Builder().setSession(profileName).setMtu(1350)
                .addAddress("172.27.243.1",30).addAddress("fd7a:115c:a1e0:77::1",126)
                .addRoute("0.0.0.0",0).addRoute("::",0).addDnsServer("1.1.1.1")
                .setUnderlyingNetworks(selected).setMetered(true).establish();
            if(vpn==null) throw new IOException("VPN permission required");
            started=TProxyService.TProxyStartService(conf.getAbsolutePath(),vpn.getFd());
            if(!started) throw new IOException("Native proxy failed");
            phase="Tunnel";
            current=bond;
            while(!stopping && !bond.stopped && TProxyService.TProxyIsRunning()) {
                wifiStats=metrics(bond.lanes[0]); mobileStats=metrics(bond.lanes[1]);
                status=bond.lanes[0].live() && bond.lanes[1].live()?"Connected · 2 links":
                    bond.lanes[0].live() || bond.lanes[1].live()?"Degraded · 1 link":"Waiting for relay";
                if(gaming)status="Gaming · "+status;
                Thread.sleep(500);
            }
            if(!stopping) status="Tunnel stopped";
        } catch(Exception | LinkageError e) {
            for(Throwable t=e;t!=null;t=t.getCause()){
                android.util.Log.i("LFStatus",phase+" "+t.getClass().getName());
                StackTraceElement[] frames=t.getStackTrace();
                for(int i=0;i<Math.min(5,frames.length);i++)
                    android.util.Log.i("LFStatus",frames[i].toString());
            }
            status=phase+" · "+e.getClass().getSimpleName();
            if(e instanceof JSchException && e.getMessage()!=null) {
                String m=e.getMessage();
                if(m.contains("Auth fail")) status="SSH authentication rejected";
                else if(m.contains("HostKey") || m.contains("host key")) status="Host key mismatch";
                else if(m.contains("Algorithm")) status="SSH algorithms unavailable";
                else if(m.contains("privatekey")) status="Unsupported SSH key";
            }
        } finally {
            current=null;
            if(started) TProxyService.TProxyStopService();
            if(vpn!=null) try{vpn.close();}catch(IOException ignored){}
            if(socks!=null) socks.close();
            if(bond!=null) bond.close();
            for(DatagramSocket socket:links) if(socket!=null) socket.close();
            if(ssh!=null) ssh.disconnect();
            if(control!=null) Socks.drop(control);
            for(ConnectivityManager.NetworkCallback cb:callbacks) if(cb!=null)
                try{manager.unregisterNetworkCallback(cb);}catch(RuntimeException ignored){}
            conf.delete();running=false;
            if(stopping) status="Disconnected";
            stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();
        }
    }
}
