package net.qhero.nidus;

import static net.qhero.nidus.Textos.t;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.Toast;

import com.google.android.libraries.ads.mobile.sdk.MobileAds;
import com.google.android.libraries.ads.mobile.sdk.banner.AdSize;
import com.google.android.libraries.ads.mobile.sdk.banner.AdView;
import com.google.android.libraries.ads.mobile.sdk.banner.BannerAd;
import com.google.android.libraries.ads.mobile.sdk.banner.BannerAdRequest;
import com.google.android.libraries.ads.mobile.sdk.common.AdLoadCallback;
import com.google.android.libraries.ads.mobile.sdk.common.AdRequest;
import com.google.android.libraries.ads.mobile.sdk.common.LoadAdError;
import com.google.android.libraries.ads.mobile.sdk.common.PreloadConfiguration;
import com.google.android.libraries.ads.mobile.sdk.common.RequestConfiguration;
import com.google.android.libraries.ads.mobile.sdk.initialization.InitializationConfig;
import com.google.android.libraries.ads.mobile.sdk.interstitial.InterstitialAd;
import com.google.android.libraries.ads.mobile.sdk.interstitial.InterstitialAdPreloader;
import com.google.android.ump.ConsentInformation;
import com.google.android.ump.ConsentRequestParameters;
import com.google.android.ump.UserMessagingPlatform;

import java.time.LocalDate;
import java.util.function.Consumer;

/** Los anuncios de AdMob de la app de Google Play. No reciben nada de Nidus: ni archivos, ni nombres, ni direcciones.
 *  Primero el móvil vinculado, después el consentimiento y solo entonces se enciende el programa de Google. */
final class Anuncios {
    static final String AGENTE = " tienda";         // la ventana del PC sabe así que esta app se actualiza en la tienda y lleva anuncios
    private static final long REPETIR = 60000;      // ms: lo que se espera tras un banner que no llegó

    private final Activity app;
    private final FrameLayout franja;
    private final Consumer<Consumer<String>> libre;
    private final SharedPreferences p;
    private final Handler reloj = new Handler(Looper.getMainLooper());
    private String seccion = "";                    // "" = no se ve la ventana del PC
    private boolean preguntado, encendido, abierto, teclado, delante;
    private AdView banner;
    private int ancho, cambios;
    private long uso, desde, fallido;

    /** libre: le pregunta a la ventana del PC si se puede interrumpir («true», «false» o «null» si ese Nidus es anterior a los anuncios). */
    Anuncios(Activity app, FrameLayout franja, Consumer<Consumer<String>> libre) {
        this.app = app;
        this.franja = franja;
        this.libre = libre;
        p = app.getSharedPreferences("anuncios", Context.MODE_PRIVATE);
        ((View) franja.getParent()).addOnLayoutChangeListener((v, l, t, r, b, l0, t0, r0, b0) -> {
            if (r - l != r0 - l0 || b - t != b0 - t0) reloj.post(this::pintar);         // al girar, otro banner a la medida
        });
    }

    /** La ventana del PC está lista. Con un Nidus anterior no hay anuncios: no tendría dónde cambiar la elección de privacidad. */
    void cargada() {
        if (preguntado || BuildConfig.ADMOB_BANNER.isEmpty()) return;
        libre.accept(r -> {
            if (preguntado || !delante || seccion.isEmpty() || "null".equals(r)) return;
            preguntado = true;
            UserMessagingPlatform.getConsentInformation(app).requestConsentInfoUpdate(app, new ConsentRequestParameters.Builder().build(),
                () -> UserMessagingPlatform.loadAndShowConsentFormIfRequired(app, e -> encender()), e -> encender());
        });
    }

    private void encender() {
        if (encendido || app.isDestroyed() || !UserMessagingPlatform.getConsentInformation(app).canRequestAds()) return;
        encendido = true;
        RequestConfiguration r = new RequestConfiguration.Builder().setCoarseLocationCollectionEnabled(false)
            .setMaxAdContentRating(RequestConfiguration.MaxAdContentRating.MAX_AD_CONTENT_RATING_PG).build();
        Context c = app.getApplicationContext();
        new Thread(() -> MobileAds.initialize(c, new InitializationConfig.Builder(BuildConfig.ADMOB_APP).setRequestConfiguration(r).disableSdkCrashReporting().build(), s -> reloj.post(() -> {
            if (app.isDestroyed()) return;
            MobileAds.setUserMutedApp(true);
            InterstitialAdPreloader.start(BuildConfig.ADMOB_COMPLETO, new PreloadConfiguration(new AdRequest.Builder(BuildConfig.ADMOB_COMPLETO).build()));
            abierto = true;
            pintar();
        }))).start();
    }

    void seccion(String nueva) {
        if (nueva.equals(seccion)) return;
        String antes = seccion;
        seccion = nueva;
        if (!antes.isEmpty() && !nueva.isEmpty()) cambios++;
        pintar();
        if (abierto && toca(antes)) libre.accept(r -> {
            if ("true".equals(r) && delante && !teclado && toca(antes)) completo();       // la página tarda en contestar: que siga tocando
        });
    }

    private boolean toca(String antes) {
        long hoy = LocalDate.now().toEpochDay();
        return Ritmo.completo(antes, seccion, uso + (delante ? SystemClock.elapsedRealtime() - desde : 0), cambios,
            Math.abs(System.currentTimeMillis() - p.getLong("ultimo", 0)), p.getLong("dia", 0) == hoy ? p.getInt("hoy", 0) : 0);
    }

    /** Ya está cargado: sale al momento o no sale. */
    private void completo() {
        InterstitialAd ad = InterstitialAdPreloader.pollAd(BuildConfig.ADMOB_COMPLETO);
        if (ad == null) return;
        long hoy = LocalDate.now().toEpochDay();
        p.edit().putLong("ultimo", System.currentTimeMillis()).putInt("hoy", p.getLong("dia", 0) == hoy ? p.getInt("hoy", 0) + 1 : 1).putLong("dia", hoy).apply();
        cambios = 0;
        ad.show(app);
    }

    // ---------- el banner
    void teclado(boolean si) {
        if (si == teclado) return;
        teclado = si;
        pintar();
    }

    void delante(boolean si) {
        if (si == delante) return;
        long t = SystemClock.elapsedRealtime();
        if (!si) uso += t - desde;
        desde = t;
        delante = si;
    }

    private void pintar() {
        if (!abierto || app.isDestroyed()) return;
        boolean ver = Ritmo.banner(seccion, teclado, app.getResources().getConfiguration().screenHeightDp);
        View todo = (View) franja.getParent();
        int cabe = Math.round((todo.getWidth() - todo.getPaddingLeft() - todo.getPaddingRight()) / app.getResources().getDisplayMetrics().density);
        if (ver && cabe > 0 && (banner == null || cabe != ancho) && (cabe != ancho || SystemClock.elapsedRealtime() - fallido > REPETIR)) pedir(cabe);
        franja.setVisibility(ver && banner != null ? View.VISIBLE : View.GONE);
    }

    /** Su sitio se reserva desde que se pide: así nada se mueve bajo el dedo cuando llega. */
    private void pedir(int cabe) {
        quitar();
        ancho = cabe;
        AdSize t = AdSize.getLargeAnchoredAdaptiveBannerAdSize(app, cabe);
        AdView v = banner = new AdView(app);
        franja.setMinimumHeight(t.getHeightInPixels(app));
        franja.addView(v, new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER));
        v.loadAd(new BannerAdRequest.Builder(BuildConfig.ADMOB_BANNER, t).build(), new AdLoadCallback<BannerAd>() {
            @Override public void onAdFailedToLoad(LoadAdError e) {
                reloj.post(() -> {
                    if (banner != v) return;
                    fallido = SystemClock.elapsedRealtime();
                    quitar();
                    franja.setVisibility(View.GONE);
                });
            }
        });
    }

    private void quitar() {
        franja.removeAllViews();
        if (banner != null) banner.destroy();
        banner = null;
    }

    /** «Privacidad de los anuncios», en Ajustes: cambiar lo que se eligió. */
    void privacidad() {
        if (BuildConfig.ADMOB_BANNER.isEmpty()) return;
        if (UserMessagingPlatform.getConsentInformation(app).getPrivacyOptionsRequirementStatus() == ConsentInformation.PrivacyOptionsRequirementStatus.REQUIRED)
            UserMessagingPlatform.showPrivacyOptionsForm(app, e -> {
                if (e != null) Toast.makeText(app, t("No se pudo abrir. Prueba otra vez con internet."), Toast.LENGTH_LONG).show();
                else encender();
            });
        else Toast.makeText(app, t("En tu país no hace falta elegir. En los ajustes de Android, «Google → Anuncios», puedes borrar tu identificador de publicidad."), Toast.LENGTH_LONG).show();
    }

    void destruir() {
        quitar();
        if (abierto) InterstitialAdPreloader.destroy(BuildConfig.ADMOB_COMPLETO);
    }
}
