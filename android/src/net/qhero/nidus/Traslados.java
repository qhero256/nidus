package net.qhero.nidus;

import static net.qhero.nidus.Textos.t;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.DownloadManager;
import android.app.Service;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.content.res.AssetFileDescriptor;
import android.database.Cursor;
import android.net.Uri;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.webkit.MimeTypeMap;
import android.widget.Toast;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

import javax.net.ssl.HttpsURLConnection;

/** Archivos entre el móvil y el PC, uno tras otro, aunque se cierre la pantalla. */
public final class Traslados extends Service {
    static final String CANAL = "traslados";
    private static final int MARCHA = 1;
    private static final long TOPE = 6 * 3600000L;        // ms: lo mismo que deja Android al día para esto
    private static final AtomicInteger numero = new AtomicInteger(100);
    private final ExecutorService cola = Executors.newSingleThreadExecutor();
    private final AtomicInteger quedan = new AtomicInteger();
    private PowerManager.WakeLock despierto;
    private volatile boolean cortado;
    private long pintado;

    static void bajar(Context c, String ruta) {
        c.startForegroundService(new Intent(c, Traslados.class).putExtra("ruta", ruta));
    }

    static void subir(Context c, List<Uri> archivos, String texto) {
        Intent i = new Intent(c, Traslados.class).putExtra("texto", texto);
        if (!archivos.isEmpty()) {
            ClipData d = ClipData.newRawUri("", archivos.get(0));
            for (Uri u : archivos.subList(1, archivos.size())) d.addItem(new ClipData.Item(u));
            i.setClipData(d);
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);      // el permiso dura lo que dure el servicio
        }
        c.startForegroundService(i);
    }

    @Override public IBinder onBind(Intent i) { return null; }

    @Override public void onCreate() {
        super.onCreate();
        despierto = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "nidus:traslados");
        despierto.setReferenceCounted(false);
    }

    @Override public int onStartCommand(Intent i, int flags, int id) {
        Textos.poner(this);
        NotificationManager n = getSystemService(NotificationManager.class);
        n.createNotificationChannel(new NotificationChannel(CANAL, t("Archivos que se envían o se reciben"), NotificationManager.IMPORTANCE_LOW));
        startForeground(MARCHA, enMarcha(t("Preparando…"), 0, 0), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        despierto.acquire(TOPE);         // con la pantalla apagada, el teléfono se dormiría a mitad de un archivo grande
        quedan.incrementAndGet();
        cola.execute(() -> {
            try {
                if (i != null && !cortado) hacer(i);
            } finally {
                if (quedan.decrementAndGet() == 0) stopSelfResult(id);
            }
        });
        return START_NOT_STICKY;
    }

    /** Android 15 y posteriores ponen un tope de horas al día. */
    @Override public void onTimeout(int id, int tipo) {
        cortado = true;
        stopSelf();
    }

    @Override public void onDestroy() {
        cortado = true;
        cola.shutdownNow();
        if (despierto.isHeld()) despierto.release();
    }

    private void hacer(Intent i) {
        Datos d = new Datos(this);
        String ruta = i.getStringExtra("ruta"), texto = i.getStringExtra("texto");
        if (ruta != null) {
            try {
                traer(d, ruta);
            } catch (IOException | RuntimeException e) {
                contar(t("No se ha podido descargar"), motivo(e), null);
            }
            return;
        }
        int bien = 0;
        String fallo = null, ultimo = "";
        ClipData c = i.getClipData();
        for (int k = 0; c != null && k < c.getItemCount() && !cortado; k++) {
            Uri u = c.getItemAt(k).getUri();
            ultimo = nombre(u);
            try {
                llevar(d, u, ultimo);
                bien++;
            } catch (IOException | RuntimeException e) {
                fallo = t("«{0}»: {1}", ultimo, motivo(e));
            }
        }
        if (texto != null && !texto.isEmpty()) {
            ultimo = t("El texto");
            try {
                Red.pedir(d, "/api/enviar/texto", new JSONObject().put("destino", "pc").put("texto", texto));
                bien++;
            } catch (IOException | JSONException e) {
                fallo = motivo(e);
            }
        }
        if (fallo != null) contar(t("No se ha podido enviar todo a tu PC"), fallo, null);
        else if (bien > 0) contar(bien == 1 ? t("Enviado a tu PC") : t("{0} archivos enviados a tu PC", bien), bien == 1 ? ultimo : d.pc(), null);
    }

    private static String motivo(Exception e) {
        return e instanceof Red.Fallo ? e.getMessage() : e instanceof SecurityException ? t("Android no deja leer ese archivo.")
            : t("Se cortó la conexión con tu PC. Mira que esté encendido y en la misma wifi.");
    }

    // ---------- del PC al móvil
    private void traer(Datos d, String ruta) throws IOException {
        HttpsURLConnection c = Red.abrir(d, ruta);
        ContentResolver r = getContentResolver();
        Uri destino = null;
        boolean bien = false;
        try {
            if (c.getResponseCode() != 200) throw new Red.Fallo(c.getResponseCode(), t("Ese archivo ya no está esperando. Pídelo otra vez."));
            String nombre = deCabecera(c.getHeaderField("Content-Disposition")), tipo = tipo(nombre);
            long tam = c.getContentLengthLong(), van = 0;
            ContentValues v = new ContentValues();
            v.put(MediaStore.MediaColumns.DISPLAY_NAME, nombre);
            v.put(MediaStore.MediaColumns.MIME_TYPE, tipo);
            v.put(MediaStore.MediaColumns.RELATIVE_PATH, "Download/Nidus");
            v.put(MediaStore.MediaColumns.IS_PENDING, 1);
            destino = r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (destino == null) throw new Red.Fallo(0, t("Android no deja guardar en Descargas."));
            try (InputStream e = c.getInputStream(); OutputStream s = r.openOutputStream(destino)) {
                byte[] b = new byte[65536];
                for (int n; (n = e.read(b)) > 0; ) {
                    if (cortado) throw new Red.Fallo(0, t("Android ha parado la descarga."));
                    s.write(b, 0, n);
                    avance(t("Descargando {0}", nombre), van += n, tam);
                }
            }
            if (tam >= 0 && van != tam) throw new IOException("incompleto");
            v.clear();
            v.put(MediaStore.MediaColumns.IS_PENDING, 0);
            r.update(destino, v, null, null);
            bien = true;
            Intent ver = new Intent(Intent.ACTION_VIEW).setDataAndType(destino, tipo).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            if (nombre.toLowerCase(Locale.ROOT).endsWith(".apk") || ver.resolveActivity(getPackageManager()) == null)
                ver = new Intent(DownloadManager.ACTION_VIEW_DOWNLOADS);        // ninguna app lo abre: al menos, que se vea dónde está
            contar(nombre, t("Guardado en Descargas/Nidus"), ver);
        } finally {
            c.disconnect();
            if (destino != null && !bien) r.delete(destino, null, null);     // nada a medias
        }
    }

    static String deCabecera(String s) {
        String n = "";
        int k = s == null ? -1 : s.indexOf("filename*=UTF-8''");
        if (k >= 0) n = Uri.decode(s.substring(k + 17).replaceFirst(";.*$", ""));
        n = Red.limpio(n.replaceAll("[\\\\/:*?\"<>|]", "_").replaceFirst("^\\.+", ""), 180);
        return n.isEmpty() ? "archivo" : n;
    }

    private static String tipo(String nombre) {
        int k = nombre.lastIndexOf('.');
        String t = k < 0 ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(nombre.substring(k + 1).toLowerCase(Locale.ROOT));
        return t == null ? "application/octet-stream" : t;
    }

    // ---------- del móvil al PC
    private String nombre(Uri u) {
        try (Cursor c = getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst() && c.getString(0) != null) return Red.limpio(c.getString(0), 200);
        } catch (RuntimeException e) {
            // la otra app no lo dice
        }
        String t = MimeTypeMap.getSingleton().getExtensionFromMimeType(getContentResolver().getType(u));
        return "archivo" + (t == null ? "" : "." + t);
    }

    private void llevar(Datos d, Uri u, String nombre) throws IOException {
        File copia = null;
        try (AssetFileDescriptor a = getContentResolver().openAssetFileDescriptor(u, "r")) {
            if (a == null) throw new Red.Fallo(0, t("La otra app no lo deja leer."));
            if (a.getLength() >= 0) {
                mandar(d, a.createInputStream(), a.getLength(), nombre);
                return;
            }
            copia = File.createTempFile("envio", null, getCacheDir());      // sin tamaño conocido: hay que medirlo antes
            try (InputStream e = a.createInputStream(); OutputStream s = new FileOutputStream(copia)) {
                byte[] b = new byte[65536];
                for (int n; (n = e.read(b)) > 0 && !cortado; ) s.write(b, 0, n);
            }
            mandar(d, new FileInputStream(copia), copia.length(), nombre);
        } finally {
            if (copia != null) copia.delete();
        }
    }

    private void mandar(Datos d, InputStream de, long tam, String nombre) throws IOException {
        HttpsURLConnection c = Red.abrir(d, "/api/subir?nombre=" + Uri.encode(nombre));
        try (InputStream e = de) {
            c.setReadTimeout(120000);
            c.setRequestProperty("Content-Type", "application/octet-stream");
            c.setFixedLengthStreamingMode(tam);
            c.setDoOutput(true);
            try (OutputStream s = c.getOutputStream()) {
                byte[] b = new byte[65536];
                long van = 0;
                for (int n; van < tam && (n = e.read(b, 0, (int) Math.min(b.length, tam - van))) > 0; ) {
                    if (cortado) throw new Red.Fallo(0, t("Android ha parado el envío."));
                    s.write(b, 0, n);
                    avance(t("Enviando {0}", nombre), van += n, tam);
                }
            } catch (Red.Fallo f) {
                throw f;
            } catch (IOException f) {
                Red.leer(c);        // si el PC lo rechazó a medias (disco lleno), que se lea el porqué
                throw f;
            }
            Red.leer(c);
        } finally {
            c.disconnect();
        }
    }

    // ---------- avisos
    private void avance(String texto, long van, long tam) {
        long ahora = SystemClock.elapsedRealtime();
        if (ahora - pintado < 700) return;
        pintado = ahora;
        getSystemService(NotificationManager.class).notify(MARCHA, enMarcha(texto, van, tam));
    }

    private Notification enMarcha(String texto, long van, long tam) {
        return new Notification.Builder(this, CANAL).setSmallIcon(R.drawable.aviso).setColor(getColor(R.color.nidus)).setContentTitle(texto)
            .setProgress(100, tam > 0 ? (int) (van * 100 / tam) : 0, tam <= 0).setOngoing(true).setOnlyAlertOnce(true).build();
    }

    private void contar(String titulo, String texto, Intent alTocar) {
        getMainExecutor().execute(() -> Toast.makeText(getApplicationContext(), titulo + "\n" + texto, Toast.LENGTH_LONG).show());     // se ve aunque no haya permiso de avisos
        int n = numero.getAndIncrement();
        Notification.Builder b = new Notification.Builder(this, CANAL).setSmallIcon(R.drawable.aviso).setColor(getColor(R.color.nidus)).setContentTitle(titulo)
            .setContentText(texto).setStyle(new Notification.BigTextStyle().bigText(texto)).setAutoCancel(true);
        b.setContentIntent(PendingIntent.getActivity(this, n, alTocar != null ? alTocar : new Intent(this, Principal.class), PendingIntent.FLAG_IMMUTABLE));
        getSystemService(NotificationManager.class).notify(n, b.build());
    }
}
