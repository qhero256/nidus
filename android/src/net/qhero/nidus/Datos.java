package net.qhero.nidus;

import static net.qhero.nidus.Textos.t;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyPermanentlyInvalidatedException;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.UnrecoverableKeyException;

import javax.crypto.AEADBadTagException;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Con qué PC está vinculado este móvil. La llave se guarda cifrada con una clave del chip de seguridad del teléfono. */
final class Datos {
    static final int LLAVE_CERRADA = -1;
    private static final String ALIAS = "nidus";
    private final SharedPreferences p;

    Datos(Context c) {
        p = c.getApplicationContext().getSharedPreferences("nidus", Context.MODE_PRIVATE);
    }

    String direccion() { return p.getString("direccion", ""); }
    String huella() { return p.getString("huella", ""); }
    String pc() { return p.getString("pc", t("tu PC")); }
    String nombre() { return p.getString("nombre", (Build.MANUFACTURER + " " + Build.MODEL).trim()); }
    boolean vinculado() { return !p.getString("llave", "").isEmpty(); }

    long visto(String que) { return p.getLong("visto_" + que, 0); }
    void visto(String que, long hasta) { p.edit().putLong("visto_" + que, hasta).apply(); }

    void direccion(String nueva) { p.edit().putString("direccion", nueva).apply(); }

    /** "" si no hay llave o la clave del teléfono ya no está: hay que vincular otra vez. Si el almacén de claves falla de momento,
     *  Fallo con LLAVE_CERRADA: el vínculo sigue valiendo. */
    String token() throws IOException {
        String g = p.getString("llave", "");
        if (g.isEmpty()) return "";
        byte[] b;
        try {
            b = Base64.decode(g, Base64.NO_WRAP);
        } catch (IllegalArgumentException e) {
            return "";
        }
        if (b.length < 28) return "";
        try {
            SecretKey k = guardada();
            if (k == null) return "";
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, k, new GCMParameterSpec(128, b, 0, 12));
            return new String(c.doFinal(b, 12, b.length - 12), StandardCharsets.US_ASCII);
        } catch (KeyPermanentlyInvalidatedException | AEADBadTagException e) {
            return "";
        } catch (GeneralSecurityException | RuntimeException | IOException e) {     // si el almacén no contesta, Android da hasta un NullPointerException
            throw new Red.Fallo(LLAVE_CERRADA, t("Este teléfono no ha podido abrir la llave guardada. Prueba otra vez o reinícialo."));
        }
    }

    void vincular(String direccion, String huella, String pc, String nombre, String token) throws GeneralSecurityException, IOException {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, clave());
        byte[] cifrado = c.doFinal(token.getBytes(StandardCharsets.US_ASCII)), todo = new byte[12 + cifrado.length];
        System.arraycopy(c.getIV(), 0, todo, 0, 12);
        System.arraycopy(cifrado, 0, todo, 12, cifrado.length);
        p.edit().clear().putString("direccion", direccion).putString("huella", huella).putString("pc", pc).putString("nombre", nombre)
            .putString("llave", Base64.encodeToString(todo, Base64.NO_WRAP)).commit();
    }

    void olvidar() {
        p.edit().remove("llave").remove("huella").commit();
    }

    private static KeyStore almacen() throws GeneralSecurityException, IOException {
        KeyStore k = KeyStore.getInstance("AndroidKeyStore");
        k.load(null);
        return k;
    }

    private static SecretKey guardada() throws GeneralSecurityException, IOException {
        return (SecretKey) almacen().getKey(ALIAS, null);
    }

    /** Para vincular: la que hay o, si no la hay o no se puede usar, una nueva. */
    private static SecretKey clave() throws GeneralSecurityException, IOException {
        try {
            SecretKey s = guardada();
            if (s != null) return s;
        } catch (UnrecoverableKeyException e) {
            almacen().deleteEntry(ALIAS);
        }
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
        return g.generateKey();
    }
}
