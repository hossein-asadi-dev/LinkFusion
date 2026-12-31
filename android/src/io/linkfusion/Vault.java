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
    static JSONObject load(Context ctx,String name) throws Exception {
        if(!"joker".equals(name) && !"joker-blue".equals(name))throw new IOException("Unknown profile");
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
            return profile;
        } finally { Arrays.fill(plain,(byte)0); }
    }
}
