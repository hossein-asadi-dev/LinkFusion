package io.linkfusion;

import java.io.IOException;
import java.util.Arrays;
import java.util.Base64;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import org.bouncycastle.crypto.generators.SCrypt;
import static java.nio.charset.StandardCharsets.UTF_8;

final class Portable {
    static final String PLAIN="LinkFusion/plain/1", LOCKED="LinkFusion/1",
        SPLIT="LinkFusion/activation/1", PREFIX="linkfusion://";
    static final int LIMIT=512*1024;

    static String json(byte[] input)throws IOException{
        if(input.length>LIMIT)throw new IOException();
        String text=new String(input,UTF_8).trim();
        if(text.startsWith("\ufeff"))text=text.substring(1).trim();
        if(!text.startsWith(PREFIX))return text;
        String body=text.substring(PREFIX.length()).replaceAll("\\s+","");
        return new String(Base64.getUrlDecoder().decode(body),UTF_8);
    }

    static String link(String json)throws IOException{
        String result=PREFIX+Base64.getUrlEncoder().withoutPadding().encodeToString(json.getBytes(UTF_8));
        if(result.length()>LIMIT)throw new IOException();
        return result;
    }

    static byte[] open(String format,String payload,byte[] secret)throws Exception{
        byte[] raw=Base64.getDecoder().decode(payload);
        int off=LOCKED.equals(format)?16:0;
        if(raw.length<off+28 || (off==0 && !SPLIT.equals(format)))throw new IOException();
        byte[] key=off==0?Base64.getDecoder().decode(new String(secret,UTF_8).trim()):
            SCrypt.generate(secret,Arrays.copyOf(raw,16),32768,8,1,32);
        try{
            if(key.length!=32)throw new IOException();
            Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
            aes.init(Cipher.DECRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,raw,off,12));
            aes.updateAAD(format.getBytes(UTF_8));
            return aes.doFinal(raw,off+12,raw.length-off-12);
        }finally{Arrays.fill(key,(byte)0);}
    }
}
