package io.linkfusion;
import android.content.Context;
import android.security.keystore.*;
import javax.crypto.*;
import javax.crypto.spec.*;
import java.security.*;
import java.security.spec.MGF1ParameterSpec;
import java.io.*;
import java.nio.file.Files;
import java.util.Arrays;
import org.json.JSONObject;
import static java.nio.charset.StandardCharsets.UTF_8;

final class Vault {
    static final String ALIAS="linkfusion.device.v1";
    static synchronized KeyStore prepare(Context ctx) throws Exception {
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if(!ks.containsAlias(ALIAS)) {
            KeyPairGenerator gen=KeyPairGenerator.getInstance("RSA","AndroidKeyStore");
            gen.initialize(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(2048).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_RSA_OAEP)
                .setDigests(KeyProperties.DIGEST_SHA256,KeyProperties.DIGEST_SHA1).build());
            gen.generateKeyPair();
        }
        Files.write(new File(ctx.getFilesDir(),"device.der").toPath(),ks.getCertificate(ALIAS).getPublicKey().getEncoded());
        return ks;
    }
    static boolean valid(String name){
        return name!=null && name.matches("[a-z][a-z0-9_-]{0,31}");
    }
    static byte[] read(Context ctx,android.net.Uri uri,int limit)throws IOException{
        try(InputStream in=ctx.getContentResolver().openInputStream(uri)){
            if(in==null)throw new IOException();
            ByteArrayOutputStream data=new ByteArrayOutputStream();
            byte[] part=new byte[4096];
            int n;
            while((n=in.read(part))!=-1){
                if(data.size()+n>limit)throw new IOException();
                data.write(part,0,n);
            }
            return data.toByteArray();
        }
    }
    static JSONObject decode(JSONObject wrapper,byte[] secret)throws Exception{
        String format=wrapper.getString("format");
        if(wrapper.length()!=2)throw new IOException();
        JSONObject p;
        if(Portable.PLAIN.equals(format)){
            p=wrapper.getJSONObject("profile");
        }else{
            byte[] plain=Portable.open(format,wrapper.getString("payload"),secret);
            try {p=new JSONObject(new String(plain,UTF_8));}finally{Arrays.fill(plain,(byte)0);}
        }
        if(p.has("_envelope") || p.has("protected"))throw new IOException();
        p.put("name",p.getString("name").toLowerCase(java.util.Locale.ROOT));
        if(!p.has("user"))p.put("user","linkfusion");
        if(!p.has("launcher"))p.put("launcher","restricted");
        if(!p.has("ssh_port"))p.put("ssh_port",22);
        if(!p.has("udp_port"))p.put("udp_port",42002);
        if(!valid(p.getString("name")) || !"restricted".equals(p.getString("launcher")) ||
           !p.getString("user").matches("[A-Za-z_][A-Za-z0-9_.-]{0,63}") ||
           !android.util.Patterns.IP_ADDRESS.matcher(p.getString("server")).matches() ||
           p.getString("server").contains(":"))throw new IOException();
        for(String k:new String[]{"ssh_port","udp_port"})
            if(!(p.get(k) instanceof Integer) || p.getInt(k)<1 || p.getInt(k)>65535)throw new IOException();
        if(!p.has("gaming"))p.put("gaming",false);
        if(!(p.get("gaming") instanceof Boolean))throw new IOException();
        JSONObject keys=p.getJSONObject("keys");
        com.jcraft.jsch.JSch.setConfig("ssh-ed25519","com.jcraft.jsch.bc.SignatureEd25519");
        com.jcraft.jsch.JSch.setConfig("keypairgen.eddsa","com.jcraft.jsch.bc.KeyPairGenEdDSA");
        com.jcraft.jsch.JSch js=new com.jcraft.jsch.JSch();
        js.setKnownHosts(new ByteArrayInputStream(keys.getString("known_hosts").getBytes(UTF_8)));
        String host=p.getString("server");
        if(p.getInt("ssh_port")!=22)host="["+host+"]:"+p.getInt("ssh_port");
        if(js.getHostKeyRepository().getHostKey(host,null).length==0)throw new IOException();
        js.addIdentity("import",keys.getString("udp_key").getBytes(UTF_8),null,null);
        js.removeAllIdentity();
        if(!Portable.PLAIN.equals(format))p.put("_envelope",wrapper);
        if(p.toString().getBytes(UTF_8).length>524000)throw new IOException();
        return p;
    }
    static void save(Context ctx,JSONObject p)throws Exception{
        String name=p.getString("name");
        if(!valid(name))throw new IOException();
        byte[] key=new byte[32], nonce=new byte[12];
        SecureRandom rng=new SecureRandom();rng.nextBytes(key);rng.nextBytes(nonce);
        Cipher rsa=Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
        rsa.init(Cipher.ENCRYPT_MODE,prepare(ctx).getCertificate(ALIAS).getPublicKey(),
            new OAEPParameterSpec("SHA-256","MGF1",MGF1ParameterSpec.SHA1,PSource.PSpecified.DEFAULT));
        byte[] wrapped=rsa.doFinal(key);
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,nonce));
        Arrays.fill(key,(byte)0);
        aes.updateAAD(ALIAS.getBytes(UTF_8));
        byte[] sealed=aes.doFinal(p.toString().getBytes(UTF_8));
        File tmp=File.createTempFile("import",".tmp",ctx.getFilesDir());
        try{
            try(FileOutputStream out=new FileOutputStream(tmp)){
                out.write(wrapped);out.write(nonce);out.write(sealed);out.getFD().sync();
            }
            Files.move(tmp.toPath(),new File(ctx.getFilesDir(),name+".enc").toPath(),
                java.nio.file.StandardCopyOption.ATOMIC_MOVE);
        }finally{tmp.delete();}
    }
    static JSONObject load(Context ctx,String name) throws Exception {
        if(!valid(name))throw new IOException("Unknown profile");
        File file=new File(ctx.getFilesDir(),name+".enc");
        if(file.length()<284 || file.length()>524288) throw new IOException("Missing profile");
        byte[] data=Files.readAllBytes(file.toPath());
        Cipher unwrap=Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
        unwrap.init(Cipher.DECRYPT_MODE,prepare(ctx).getKey(ALIAS,null),
            new OAEPParameterSpec("SHA-256","MGF1",MGF1ParameterSpec.SHA1,PSource.PSpecified.DEFAULT));
        byte[] key=unwrap.doFinal(data,0,256);
        Cipher aes=Cipher.getInstance("AES/GCM/NoPadding");
        aes.init(Cipher.DECRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,data,256,12));
        Arrays.fill(key,(byte)0);
        aes.updateAAD(ALIAS.getBytes(UTF_8));
        byte[] plain=aes.doFinal(data,268,data.length-268);
        try {
            JSONObject profile=new JSONObject(new String(plain,UTF_8));
            if(!name.equals(profile.getString("name")) ||
               !"restricted".equals(profile.getString("launcher"))) throw new IOException("Invalid profile");
            if(profile.has("_envelope") && !profile.getJSONObject("_envelope").has("format"))throw new IOException();
            if(!profile.has("gaming"))profile.put("gaming",name.equals("joker")||name.equals("joker-blue"));
            return profile;
        } finally { Arrays.fill(plain,(byte)0); }
    }
}
