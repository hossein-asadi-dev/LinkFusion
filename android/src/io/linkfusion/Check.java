package io.linkfusion;
import android.net.*;
import java.net.*;
import java.io.*;

final class Check {
    static String run(ConnectivityManager cm){
        Bond b=FusionService.current;
        if(b==null)return "Connect first";
        Bond.Lane w=b.lanes[0],m=b.lanes[1];
        long a=w.payloadUp,c=m.payloadUp,d=w.payloadDown,e=m.payloadDown;
        String phase="DNS", report="";
        try{
            Network n=cm.getActiveNetwork();
            NetworkCapabilities caps=cm.getNetworkCapabilities(n);
            if(caps==null || !caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN))return "No active VPN";
            n.getAllByName("speed.cloudflare.com");
            for(boolean upload:new boolean[]{false,true}){
                if(b!=FusionService.current) return "VPN changed";
                phase=upload?"Upload":"Download";
                HttpURLConnection h=(HttpURLConnection)n.openConnection(new URL("https://speed.cloudflare.com/"+(upload?"__up":"__down?bytes=256000")));
                try{
                    h.setUseCaches(false);h.setInstanceFollowRedirects(false);
                    h.setConnectTimeout(12000);h.setReadTimeout(15000);
                    h.setRequestProperty("Accept-Encoding","identity");
                    if(upload){
                        h.setDoOutput(true);h.setFixedLengthStreamingMode(256000);
                        try(OutputStream out=h.getOutputStream()){out.write(new byte[256000]);}
                    }
                    int code=h.getResponseCode();
                    if(code/100!=2)throw new IOException("HTTP");
                    int size=0;
                    try(InputStream in=h.getInputStream()){
                        byte[] buf=new byte[8192];
                        int len;
                        while(size<=256000 && (len=in.read(buf))!=-1)size+=len;
                    }
                    if(!upload && size!=256000)throw new EOFException();
                    report+=phase+" OK  ";
                } finally{h.disconnect();}
            }
        }catch(Exception ex){report+=phase+" "+ex.getClass().getSimpleName();}
        return report+"\nTunnel payload during check (all apps, bytes)"+
            "\nWi-Fi ↑"+(w.payloadUp-a)+" ↓"+(w.payloadDown-d)+
            "\nMobile ↑"+(m.payloadUp-c)+" ↓"+(m.payloadDown-e);
    }
}
