package net.qhero.nidus;

import static net.qhero.nidus.Textos.t;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

import javax.crypto.Mac;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/** Hablar con el PC. Solo se confía en la clave que se comprobó al vincular (ver movil.py), nunca en una autoridad ni en un nombre. */
final class Red {
    static final int PUERTO = 8767;

    /** El PC respondió que no. */
    static final class Fallo extends IOException {
        final int codigo;
        Fallo(int codigo, String m) { super(m); this.codigo = codigo; }
    }

    static final class Pc {
        String direccion, nombre, huella;
    }

    private Red() { }

    // ---------- lo básico
    static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format(Locale.ROOT, "%02x", x));
        return s.toString();
    }

    static String azar(int n) {
        byte[] b = new byte[n];
        new SecureRandom().nextBytes(b);
        return hex(b);
    }

    static String huella(X509Certificate c) {
        try {
            return hex(MessageDigest.getInstance("SHA-256").digest(c.getPublicKey().getEncoded()));
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    /** De tu red o de tu VPN, y nada más: para estos nombres ninguna autoridad puede dar un certificado (red.xml de android/tienda) y un
     *  enlace con trampa no puede llevar la app a un equipo de internet. Tu PC tampoco contesta por otro nombre (movil.py, _permitido). */
    private static final String N = "(25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)", LOCAL = "((10|127)\\." + N + "|192\\.168|169\\.254|172\\.(1[6-9]|2\\d|3[01])|100\\.(6[4-9]|[7-9]\\d|1[01]\\d|12[0-7]))\\."
        + N + "\\." + N + "|[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.local";

    /** «https://192.168.1.5:8767/#v=…», «192.168.1.5» o «mipc.local» → «equipo:puerto», o "" si no lo es. */
    static String direccion(String s) {
        s = s.trim().toLowerCase(Locale.ROOT).replaceFirst("^https?://", "").replaceFirst("[/#?].*$", "");
        if (!s.contains(":")) s += ":" + PUERTO;
        return s.matches("(" + LOCAL + "):[0-9]{1,5}") ? s : "";
    }

    static String limpio(String s, int tope) {
        s = s.replaceAll("\\p{C}", "").trim();
        return s.length() > tope ? s.substring(0, tope) : s;
    }

    /** Sin huella (al vincular) admite la primera clave que ve y la deja en vista[0]; con ella, solo esa. */
    static HttpsURLConnection abrir(String direccion, String ruta, String huella, String[] vista) throws IOException {
        X509TrustManager m = new X509TrustManager() {
            @Override public void checkClientTrusted(X509Certificate[] c, String t) throws CertificateException { throw new CertificateException(); }
            @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
            @Override public void checkServerTrusted(X509Certificate[] c, String t) throws CertificateException {
                String h = huella(c[0]), buena = huella != null ? huella : vista[0];
                if (buena == null) vista[0] = h;
                else if (!h.equals(buena)) throw new CertificateException(t("La clave de ese equipo no es la de tu PC."));
            }
        };
        HttpsURLConnection c = (HttpsURLConnection) new URL("https://" + direccion + ruta).openConnection();
        try {
            SSLContext s = SSLContext.getInstance("TLSv1.3");
            s.init(null, new TrustManager[]{m}, null);
            c.setSSLSocketFactory(s.getSocketFactory());
        } catch (GeneralSecurityException e) {
            throw new IOException(e);
        }
        c.setHostnameVerifier((nombre, sesion) -> true);      // la dirección cambia; lo que identifica al PC es su clave
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setConnectTimeout(6000);
        c.setReadTimeout(20000);
        c.setRequestProperty("X-Nidus", "1");
        return c;
    }

    static HttpsURLConnection abrir(Datos d, String ruta) throws IOException {
        String token = d.token();
        if (token.isEmpty() || d.huella().isEmpty()) throw new Fallo(401, t("Este móvil no está vinculado."));
        HttpsURLConnection c = abrir(d.direccion(), ruta, d.huella(), null);
        c.setRequestProperty("Cookie", "__Host-nidus=" + token);
        return c;
    }

    /** La respuesta en JSON, o Fallo con lo que dijo el PC. */
    static JSONObject leer(HttpsURLConnection c) throws IOException {
        int codigo = c.getResponseCode();
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        try (InputStream e = codigo < 400 ? c.getInputStream() : c.getErrorStream()) {
            byte[] t = new byte[8192];
            for (int n; e != null && b.size() < 262144 && (n = e.read(t)) > 0; ) b.write(t, 0, n);
        }
        JSONObject j;
        try {
            j = new JSONObject(new String(b.toByteArray(), StandardCharsets.UTF_8));
        } catch (JSONException e) {
            j = new JSONObject();
        }
        if (codigo != 200) throw new Fallo(codigo, limpio(j.optString("error", t("Tu PC no ha aceptado la petición ({0}).", codigo)), 300));
        return j;
    }

    static JSONObject pedir(Datos d, String ruta, JSONObject cuerpo) throws IOException {
        HttpsURLConnection c = abrir(d, ruta);
        try {
            if (cuerpo != null) mandar(c, cuerpo);
            return leer(c);
        } finally {
            c.disconnect();
        }
    }

    private static void mandar(HttpsURLConnection c, JSONObject cuerpo) throws IOException {
        byte[] b = cuerpo.toString().getBytes(StandardCharsets.UTF_8);
        c.setRequestProperty("Content-Type", "application/json");
        c.setDoOutput(true);
        c.setFixedLengthStreamingMode(b.length);
        c.getOutputStream().write(b);
        c.getOutputStream().close();
    }

    // ---------- vincular
    private static byte[] derivada(String codigo) throws GeneralSecurityException {
        return SecretKeyFactory.getInstance("PBKDF2withHmacSHA256")
            .generateSecret(new PBEKeySpec(codigo.toCharArray(), "nidus-movil".getBytes(StandardCharsets.US_ASCII), 200000, 256)).getEncoded();
    }

    private static String sello(byte[] k, String papel, String huella, String reto) throws GeneralSecurityException {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(k, "HmacSHA256"));
        return hex(m.doFinal((papel + "|" + huella + "|" + reto).getBytes(StandardCharsets.US_ASCII)));
    }

    /**
     * No manda el código: manda la prueba de que lo sabe, atada a la clave que ve en la conexión, y exige la misma prueba al PC.
     * Quien se ponga en medio tiene otra clave: ni le vale la prueba de aquí ni puede hacer la suya.
     */
    static void vincular(Datos d, String direccion, String codigo, String nombre) throws IOException {
        codigo = codigo.toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]", "");
        if (codigo.length() != 12) throw new Fallo(0, t("El código tiene 12 letras y números. Lo ves en el PC, en «Tu móvil»."));
        String[] vista = new String[1];
        HttpsURLConnection c = abrir(direccion, "/vincular", null, vista);
        try {
            byte[] k = derivada(codigo);
            c.setRequestProperty("Content-Type", "application/json");
            c.setDoOutput(true);
            c.setRequestMethod("POST");
            c.setChunkedStreamingMode(0);
            c.connect();                                    // el saludo TLS: aquí se ve la clave del otro lado
            String huella = vista[0], reto = azar(32);
            if (huella == null) throw new IOException("Sin clave");
            c.getOutputStream().write(new JSONObject().put("prueba", sello(k, "movil", huella, reto)).put("reto", reto).put("nombre", nombre)
                .toString().getBytes(StandardCharsets.UTF_8));
            c.getOutputStream().close();
            JSONObject r = leer(c);
            byte[] espero = sello(k, "pc", huella, reto).getBytes(StandardCharsets.US_ASCII);
            if (!MessageDigest.isEqual(espero, r.optString("prueba").getBytes(StandardCharsets.UTF_8)))
                throw new Fallo(0, t("Ese equipo no ha demostrado ser tu PC. No sigas en esta red."));
            String token = "";
            List<String> galletas = c.getHeaderFields().get("Set-Cookie");
            for (String g : galletas == null ? Collections.<String>emptyList() : galletas)
                if (g.startsWith("__Host-nidus=")) token = g.substring(13).replaceFirst(";.*$", "");
            if (!token.matches("[A-Za-z0-9_-]{20,200}")) throw new Fallo(0, t("Tu PC ha respondido algo que no entiendo. Actualiza Nidus en el PC."));
            String pc = limpio(r.optString("pc"), 40);
            d.vincular(direccion, huella, pc.isEmpty() ? "tu PC" : pc, nombre, token);
        } catch (GeneralSecurityException | JSONException | RuntimeException e) {       // RuntimeException: el almacén de claves no contesta
            throw new IOException(t("Este teléfono no puede guardar la llave de forma segura."), e);
        } finally {
            c.disconnect();
        }
    }

    // ---------- encontrar el PC
    /** Pregunta en la red qué equipos tienen Nidus. Lo que responden no se cree: la clave se comprueba al conectar. */
    static List<Pc> buscar(String ultima, String huella, int ms) {
        List<Pc> hallados = new ArrayList<>();
        try (DatagramSocket u = new DatagramSocket()) {
            u.setBroadcast(true);
            byte[] reto = new byte[16], pregunta = new byte[22];
            new SecureRandom().nextBytes(reto);
            System.arraycopy("nidus?".getBytes(StandardCharsets.US_ASCII), 0, pregunta, 0, 6);
            System.arraycopy(reto, 0, pregunta, 6, 16);
            for (InetAddress a : adonde(ultima)) {
                try {
                    u.send(new DatagramPacket(pregunta, 22, new InetSocketAddress(a, PUERTO)));
                } catch (IOException e) {
                    // esa red no admite el envío a todos: quedan las demás
                }
            }
            long fin = System.nanoTime() + ms * 1000000L;
            byte[] b = new byte[2048];
            for (int queda; (queda = (int) ((fin - System.nanoTime()) / 1000000)) > 0 && hallados.size() < 20; ) {
                DatagramPacket r = new DatagramPacket(b, b.length);
                u.setSoTimeout(queda);
                try {
                    u.receive(r);
                    JSONObject j = new JSONObject(new String(b, 0, r.getLength(), StandardCharsets.UTF_8));
                    Pc x = new Pc();
                    x.direccion = direccion(r.getAddress().getHostAddress() + ":" + j.getInt("puerto"));
                    x.nombre = limpio(j.optString("nombre"), 40);
                    x.huella = j.getString("huella");
                    if (!hex(reto).equals(j.getString("nidus")) || x.direccion.isEmpty() || (huella != null && !huella.equals(x.huella))) continue;
                    boolean nuevo = true;
                    for (Pc y : hallados) nuevo &= !y.direccion.equals(x.direccion);
                    if (nuevo) hallados.add(x);
                    if (huella != null) break;
                } catch (SocketTimeoutException e) {
                    break;
                } catch (IOException | JSONException e) {
                    // respuesta rara: no es Nidus
                }
            }
        } catch (SocketException e) {
            // sin red
        }
        return hallados;
    }

    private static List<InetAddress> adonde(String ultima) throws SocketException {
        List<InetAddress> l = new ArrayList<>();
        try {
            if (!ultima.isEmpty()) l.add(InetAddress.getByName(ultima.replaceFirst(":\\d+$", "")));
        } catch (IOException e) {
            // el nombre ya no existe en esta red
        }
        try {
            l.add(InetAddress.getByName("255.255.255.255"));
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
        for (NetworkInterface i : Collections.list(NetworkInterface.getNetworkInterfaces()))
            if (i.isUp() && !i.isLoopback())
                for (InterfaceAddress a : i.getInterfaceAddresses())
                    if (a.getAddress() instanceof Inet4Address && a.getBroadcast() != null) l.add(a.getBroadcast());
        return l;
    }

    /** Si el router le ha dado otra dirección al PC, la encuentra, comprueba que es él y la guarda. */
    static boolean reencontrar(Datos d) {
        for (Pc x : buscar(d.direccion(), d.huella(), 3000)) {
            try {
                HttpsURLConnection c = abrir(x.direccion, "/estilo.css", d.huella(), null);
                try {
                    if (c.getResponseCode() != 200) continue;       // es tu PC, pero por ahí no deja entrar
                } finally {
                    c.disconnect();
                }
                d.direccion(x.direccion);
                return true;
            } catch (IOException e) {
                // respondió, pero no tiene la clave de tu PC
            }
        }
        return false;
    }
}
