package net.qhero.nidus;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;

import org.json.JSONObject;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/** Cada 15 minutos (lo mínimo que deja Android), si hay wifi, pregunta al PC si hay algo nuevo. Nunca enseña el contenido. */
public final class Avisos extends JobService {
    static final int AVISO = 2;
    private static final String CANAL = "avisos";
    private volatile Thread hilo;

    static void programar(Context c) {
        JobScheduler s = c.getSystemService(JobScheduler.class);
        if (s.getPendingJob(AVISO) == null)
            s.schedule(new JobInfo.Builder(AVISO, new ComponentName(c, Avisos.class)).setPeriodic(JobInfo.getMinPeriodMillis())
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED).setPersisted(true).build());
    }

    static void parar(Context c) {
        c.getSystemService(JobScheduler.class).cancel(AVISO);
        c.getSystemService(NotificationManager.class).cancel(AVISO);
    }

    @Override public boolean onStartJob(JobParameters p) {
        hilo = new Thread(() -> {
            try {
                mirar();
            } finally {
                jobFinished(p, false);
            }
        });
        hilo.start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters p) {
        return false;       // ya lo mirará la próxima vez
    }

    private void mirar() {
        Datos d = new Datos(this);
        JSONObject j;
        try {
            j = Red.pedir(d, "/api/avisos", null);
        } catch (Red.Fallo e) {
            if (e.codigo == 401) {
                avisar("Nidus ya no está vinculado con tu PC", "Abre la app para vincularlo otra vez.");
                getSystemService(JobScheduler.class).cancel(AVISO);
            }
            return;
        } catch (IOException e) {
            try {
                if (!Red.reencontrar(d)) return;        // el PC está apagado o el móvil, fuera de casa
                j = Red.pedir(d, "/api/avisos", null);
            } catch (IOException f) {
                return;
            }
        }
        List<String> hay = new ArrayList<>();
        JSONObject u = j.optJSONObject("ultimo");
        if (u == null) u = new JSONObject();
        nuevo(d, hay, "mensajes", j.optInt("mensajes"), u.optLong("mensajes"), "Tienes 1 mensaje sin leer", "Tienes %d mensajes sin leer");
        nuevo(d, hay, "archivos", j.optInt("archivos"), u.optLong("archivos"), "Tu PC te ha enviado algo", "Tu PC te ha enviado %d cosas");
        nuevo(d, hay, "solicitudes", j.optInt("solicitudes"), 1, "Alguien quiere enviarte archivos", "%d equipos quieren enviarte archivos");
        String copia = j.optString("copia");
        nuevo(d, hay, "copia", copia.equals("error") || copia.equals("reconectar") ? 1 : 0, 1, "La copia de tu PC necesita que la mires", "");
        if (!hay.isEmpty()) avisar(hay.get(0), String.join(". ", hay));
    }

    /** Avisa si lo último es posterior a lo último avisado; cuando ya no hay nada, la próxima vez es nueva. */
    private static void nuevo(Datos d, List<String> hay, String que, int cuantos, long ultimo, String uno, String varios) {
        long hasta = cuantos > 0 ? ultimo : 0, antes = d.visto(que);
        if (hasta > antes) hay.add(cuantos == 1 ? uno : String.format(varios, cuantos));
        if (hasta != antes) d.visto(que, hasta);
    }

    private void avisar(String titulo, String texto) {
        NotificationManager n = getSystemService(NotificationManager.class);
        n.createNotificationChannel(new NotificationChannel(CANAL, "Mensajes y novedades de tu PC", NotificationManager.IMPORTANCE_DEFAULT));
        n.notify(AVISO, new Notification.Builder(this, CANAL).setSmallIcon(R.drawable.aviso).setColor(getColor(R.color.nidus)).setContentTitle(titulo)
            .setContentText(texto).setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(this, AVISO, new Intent(this, Principal.class), PendingIntent.FLAG_IMMUTABLE)).build());
    }
}
