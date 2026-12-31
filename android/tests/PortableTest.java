package io.linkfusion;

import java.io.*;
import static java.nio.charset.StandardCharsets.UTF_8;
import javax.crypto.AEADBadTagException;

public class PortableTest {
    public static void main(String[] args)throws Exception{
        BufferedReader in=new BufferedReader(new InputStreamReader(System.in,UTF_8));
        String link=in.readLine();
        String json=Portable.json(link.getBytes(UTF_8));
        if(!json.equals(in.readLine()) || !Portable.json(json.getBytes(UTF_8)).equals(json))
            throw new AssertionError("Windows JSON mismatch");
        for(String format:new String[]{Portable.LOCKED,Portable.SPLIT}){
            String payload=in.readLine();
            byte[] secret=in.readLine().getBytes(UTF_8);
            String expected=in.readLine();
            if(!new String(Portable.open(format,payload,secret),UTF_8).equals(expected))
                throw new AssertionError("Envelope mismatch");
            secret[0]=secret[0]=='A'?(byte)'B':(byte)'A';
            try{Portable.open(format,payload,secret);throw new AssertionError("Wrong secret accepted");}
            catch(AEADBadTagException expectedFailure){}
        }
        try{Portable.json("linkfusion://!bad".getBytes(UTF_8));throw new AssertionError();}
        catch(IllegalArgumentException expectedFailure){}
        System.out.println(Portable.link(json));
    }
}
