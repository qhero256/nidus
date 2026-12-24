package net.qhero.nidus;

import static net.qhero.nidus.Textos.t;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.IOException;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;

/** La ventana de Nidus de tu PC, en el teléfono. Sin vincular, enseña la pantalla para hacerlo. */
public final class Principal extends Activity {
    private static final int ELEGIR = 1, WEBVIEW_MINIMO = 88;
    private static final long GALLETA = 3600;       // s: la llave solo vive en el navegador interno mientras se usa
    private final Handler reloj = new Handler(Looper.getMainLooper());
    private Datos datos;
    private FrameLayout raiz;                       // la ventana del PC o una pantalla de la app; encima, la franja de los anuncios
    private Anuncios anuncios;
    private WebView web;
    private ValueCallback<Uri[]> eligiendo;
    private boolean ocupado, fallo, conClaro, delante, comprobando;
    private long caida, dudosa;                     // última vez que se cerró el navegador interno y que el PC pidió vincular
    private String cargada = "";                   // la dirección que enseña el navegador interno
    private EditText[] escrito;                     // dirección, código y nombre de la pantalla de vincular

    // ---------- vida
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        Textos.poner(this);
        datos = new Datos(this);
        raiz = new FrameLayout(this);
        FrameLayout franja = new FrameLayout(this);
        franja.setVisibility(View.GONE);
        LinearLayout todo = new LinearLayout(this);
        todo.setOrientation(LinearLayout.VERTICAL);
        todo.addView(franja, new LinearLayout.LayoutParams(-1, -2));
        todo.addView(raiz, new LinearLayout.LayoutParams(-1, 0, 1));
        anuncios = new Anuncios(this, franja, r -> {
            if (web == null) r.accept("null");
            else web.evaluateJavascript("typeof libre === 'function' ? libre() : null", r::accept);
        });
        todo.setOnApplyWindowInsetsListener((v, i) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                anuncios.teclado(i.isVisible(WindowInsets.Type.ime()));
                Insets m = i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(m.left, m.top, m.right, m.bottom);
                return WindowInsets.CONSUMED;
            }
            anuncios.teclado(i.getSystemWindowInsetBottom() > dp(120));
            v.setPadding(i.getSystemWindowInsetLeft(), i.getSystemWindowInsetTop(), i.getSystemWindowInsetRight(), i.getSystemWindowInsetBottom());
            return i.consumeSystemWindowInsets();
        });
        setContentView(todo);
        barras();
        if (b != null && datos.vinculado() || !atenderEnlace(getIntent())) empezar();       // al recrearse, el enlace ya se atendió
    }

    @Override protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        atenderEnlace(i);
    }

    @Override protected void onResume() {
        super.onResume();
        getSystemService(NotificationManager.class).cancel(Avisos.AVISO);
        delante = true;
        anuncios.delante(true);
        if (fallo) {
            abrir();
            return;
        }
        WebView v = web;
        if (v != null && !cargada.equals(datos.direccion())) {      // los avisos encontraron el PC en otra dirección
            v.onResume();
            abrir();
        } else if (v != null) galleta(() -> { if (v == web && delante) v.onResume(); });     // primero la llave: sin ella, el PC pediría vincular otra vez
    }

    @Override protected void onPause() {
        delante = false;
        anuncios.delante(false);
        if (web != null) web.onPause();
        reloj.removeCallbacks(renovar);
        super.onPause();
    }

    @Override protected void onDestroy() {
        quitarWeb();
        anuncios.destruir();
        super.onDestroy();
    }

    @Override public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        if (claro() == conClaro || ocupado) return;             // vinculando: se repinta al acabar
        barras();
        if (web != null) return;                                // la ventana del PC cambia de tema sola; estas pantallas, no
        if (escrito == null) recreate();
        else pantallaVincular(texto(0), texto(1), null);
    }

    private String texto(int campo) {
        return escrito[campo].getText().toString();
    }

    private boolean claro() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) != Configuration.UI_MODE_NIGHT_YES;
    }

    /** Letras de las barras del sistema, claras u oscuras según el tema. */
    private void barras() {
        boolean claro = conClaro = claro();
        int fondo = claro ? 0xfff3f5f7 : 0xff0e1317;
        ((View) raiz.getParent()).setBackgroundColor(fondo);
        getWindow().setStatusBarColor(fondo);
        getWindow().setNavigationBarColor(fondo);
        ((View) raiz.getParent()).setSystemUiVisibility(claro ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR : 0);
    }

    /** nidus://vincular?d=equipo:puerto&c=código. Solo rellena la pantalla: vincular lo decide quien tiene el móvil en la mano. */
    private boolean atenderEnlace(Intent i) {
        Uri u = i == null || (i.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0 ? null : i.getData();
        if (u == null || !u.isHierarchical() || !"nidus".equals(u.getScheme()) || u.getQueryParameter("d") == null) return false;
        String d = Red.direccion(u.getQueryParameter("d")), c = u.getQueryParameter("c") == null ? "" : Red.limpio(u.getQueryParameter("c"), 20);
        if (!datos.vinculado()) {
            if (!antiguo()) pantallaVincular(d, c, t("Comprueba que el código es el que se ve ahora en tu PC y pulsa «Vincular»."));
            return true;
        }
        new AlertDialog.Builder(this).setTitle(t("¿Vincular con otro PC?")).setMessage(t("Este móvil ya está vinculado con «{0}». Solo puede estarlo con uno.", datos.pc()))
            .setPositiveButton(t("Cambiar"), (x, y) -> pantallaVincular(d, c, t("Comprueba que el código es el que se ve ahora en tu PC y pulsa «Vincular».")))
            .setNegativeButton(t("Dejarlo como está"), null).show();
        return false;
    }

    private void empezar() {
        if (datos.vinculado()) abrir();
        else if (!antiguo()) pantallaVincular("", "", null);
    }

    /** Con un navegador interno viejo, la ventana del PC saldría en blanco: se dice qué actualizar. */
    private boolean antiguo() {
        PackageInfo p = WebView.getCurrentWebViewPackage();
        int v = 0;
        try {
            v = p == null ? 0 : Integer.parseInt(p.versionName.split("\\.")[0]);
        } catch (NumberFormatException e) {
            // versión rara: se deja pasar
            v = WEBVIEW_MINIMO;
        }
        if (v >= WEBVIEW_MINIMO) return false;
        String paquete = p == null ? "com.google.android.webview" : p.packageName;
        LinearLayout l = pantalla(t("Falta una actualización"), t("Este teléfono tiene un navegador interno demasiado antiguo para Nidus. Actualiza «Android System WebView» (o Chrome) en Play Store y vuelve."));
        l.addView(boton(t("Abrir Play Store"), true, () -> fuera(Uri.parse("https://play.google.com/store/apps/details?id=" + paquete))));
        l.addView(boton(t("Ya está"), false, this::recreate));
        return true;
    }

    // ---------- la ventana del PC
    @SuppressLint("SetJavaScriptEnabled")
    private void abrir() {
        fallo = false;
        escrito = null;
        if (antiguo()) return;
        if (web == null) {
            WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);
            web = new WebView(this);
            WebSettings a = web.getSettings();
            a.setJavaScriptEnabled(true);
            a.setDomStorageEnabled(true);
            a.setAllowFileAccess(false);
            a.setAllowContentAccess(false);
            a.setGeolocationEnabled(false);
            a.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
            a.setUserAgentString(a.getUserAgentString() + " NidusApp/" + version() + Anuncios.AGENTE);
            web.setWebViewClient(new Cliente());
            web.setWebChromeClient(new Selector());
            web.setDownloadListener((url, agente, cabecera, tipo, tam) -> {
                Uri u = Uri.parse(url);
                if (delPc(u)) Traslados.bajar(this, u.getEncodedPath());
            });
            web.setBackgroundColor(0);
        }
        raiz.removeAllViews();
        raiz.addView(web, new FrameLayout.LayoutParams(-1, -1));
        String donde = cargada = datos.direccion();
        galleta(() -> {
            if (web != null) web.loadUrl("https://" + donde + "/");
        });
        Avisos.programar(this);
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED && datos.visto("permiso") == 0) {
            datos.visto("permiso", 1);
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 0);
        }
    }

    private long version() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).getLongVersionCode();
        } catch (PackageManager.NameNotFoundException e) {
            return 0;
        }
    }

    private final Runnable renovar = () -> galleta(null);

    private void galleta(Runnable despues) {
        reloj.removeCallbacks(renovar);
        reloj.postDelayed(renovar, GALLETA * 500);
        String token;
        try {
            token = datos.token();
        } catch (IOException e) {
            if (despues != null) despues.run();     // sin llave, el PC enseña la página de vincular y desvinculado() lo aclara
            return;
        }
        CookieManager.getInstance().setCookie("https://" + datos.direccion() + "/", "__Host-nidus=" + token + "; Path=/; Max-Age=" + GALLETA + "; Secure; HttpOnly; SameSite=Strict",
            x -> { if (despues != null) despues.run(); });
    }

    private void quitarWeb() {
        reloj.removeCallbacks(renovar);
        if (web == null) return;
        anuncios.seccion("");
        raiz.removeView(web);
        web.destroy();
        web = null;
    }

    private boolean delPc(Uri u) {
        return "https".equals(u.getScheme()) && datos.direccion().equalsIgnoreCase(u.getEncodedAuthority());
    }

    private void fuera(Uri u) {
        if (!"https".equals(u.getScheme()) && !"http".equals(u.getScheme()) && !"mailto".equals(u.getScheme())) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException e) {
            // no hay con qué abrirlo
        }
    }

    private final class Cliente extends WebViewClient {
        @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl();
            if (delPc(u)) return false;
            if ("nidus".equals(u.getScheme())) reloj.post("privacidad".equals(u.getHost()) ? anuncios::privacidad : Principal.this::desvinculado);      // si no, el PC enseña la página de vincular
            else if (r.isForMainFrame() && r.hasGesture()) fuera(u);
            return true;
        }

        /** La app no se fía de ninguna autoridad (red.xml), así que todo certificado pasa por aquí: vale el de la clave de tu PC. */
        @Override public void onReceivedSslError(WebView v, SslErrorHandler h, SslError e) {
            X509Certificate c = e.getCertificate().getX509Certificate();
            if (c != null && delPc(Uri.parse(e.getUrl())) && Red.huella(c).equals(datos.huella())) {
                h.proceed();
            } else {
                h.cancel();
                reloj.post(Principal.this::sinPc);
            }
        }

        @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
            if (r.isForMainFrame()) reloj.post(Principal.this::sinPc);
        }

        /** El PC (u otro equipo en su dirección) contesta, pero no con la ventana. */
        @Override public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse e) {
            if (r.isForMainFrame()) reloj.post(Principal.this::sinPc);
        }

        @Override public void onPageStarted(WebView v, String url, Bitmap icono) {
            if (!delPc(Uri.parse(url)) && !url.startsWith("about:") && !url.startsWith("chrome-error:")) v.stopLoading();
        }

        /** La sección que se mira va detrás de «#»: basta para los anuncios, sin abrirle a la página ninguna puerta a la app. */
        @Override public void doUpdateVisitedHistory(WebView v, String url, boolean otraVez) {
            Uri u = Uri.parse(url);
            if (v == web && v.getParent() != null) anuncios.seccion(!delPc(u) ? "" : u.getFragment() == null || u.getFragment().isEmpty() ? "inicio" : u.getFragment());
        }

        @Override public void onPageFinished(WebView v, String url) {
            if (v == web && v.getParent() != null && delPc(Uri.parse(url))) anuncios.cargada();
        }

        @Override public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
            long antes = caida;
            caida = SystemClock.elapsedRealtime();
            quitarWeb();
            if (antes == 0 || caida - antes > 10000) {
                abrir();
                return true;
            }
            fallo = true;
            LinearLayout l = pantalla(t("La ventana se cierra sola"), t("Al teléfono le falta memoria o su navegador interno falla. Cierra otras apps, actualiza «Android System WebView» (o Chrome) en Play Store y prueba otra vez."));
            l.addView(boton(t("Probar otra vez"), true, Principal.this::abrir));
            return true;
        }
    }

    private final class Selector extends WebChromeClient {
        @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> r, FileChooserParams p) {
            if (eligiendo != null) eligiendo.onReceiveValue(null);
            eligiendo = r;
            Intent i = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try {
                startActivityForResult(i, ELEGIR);
            } catch (ActivityNotFoundException e) {
                eligiendo = null;
                return false;
            }
            return true;
        }
    }

    @Override protected void onActivityResult(int que, int como, Intent r) {
        if (que != ELEGIR || eligiendo == null) return;
        List<Uri> l = new ArrayList<>();
        if (como == RESULT_OK && r != null) {
            ClipData c = r.getClipData();
            for (int i = 0; c != null && i < c.getItemCount(); i++) l.add(c.getItemAt(i).getUri());
            if (c == null && r.getData() != null) l.add(r.getData());
        }
        l.removeIf(u -> u == null || !ContentResolver.SCHEME_CONTENT.equals(u.getScheme()));     // nunca un archivo de esta app
        eligiendo.onReceiveValue(l.isEmpty() ? null : l.toArray(new Uri[0]));
        eligiendo = null;
    }

    @Override public void onBackPressed() {
        if (web == null || web.getParent() == null || fallo) {
            super.onBackPressed();
            return;
        }
        web.evaluateJavascript("window.atras ? atras() : false", hecho -> {
            if (!"true".equals(hecho)) moveTaskToBack(true);
        });
    }

    // ---------- cuando el PC no está
    /** El PC ha enseñado su página de vincular. Puede ser solo que la llave del navegador interno caducó con el móvil dormido:
     *  se le pregunta con la llave guardada, y únicamente si la rechaza se olvida. */
    private void desvinculado() {
        if (comprobando || web == null) return;
        comprobando = true;
        fondo(() -> {
            try {
                Red.pedir(datos, "/api/avisos", null);
                return 200;
            } catch (Red.Fallo e) {
                return e.codigo;
            } catch (IOException e) {
                return 0;
            }
        }, codigo -> {
            comprobando = false;
            if (web == null) return;
            long antes = dudosa;
            dudosa = SystemClock.elapsedRealtime();
            if (codigo == 401) olvidar();
            else if (codigo == Datos.LLAVE_CERRADA) sinLlave();
            else if (codigo != 200 || antes != 0 && dudosa - antes < 10000) sinPc();
            else if (delante) abrir();
            else {
                quitarWeb();
                fallo = true;           // al volver a la app se abre de nuevo
            }
        });
    }

    private void olvidar() {
        datos.olvidar();
        Avisos.parar(this);
        CookieManager.getInstance().removeAllCookies(null);
        quitarWeb();
        pantallaVincular(datos.direccion(), "", t("Este móvil ya no está vinculado con «{0}».", datos.pc()));
    }

    private void sinPc() {
        if (web == null || fallo) return;
        fallo = true;
        quitarWeb();
        LinearLayout l = pantalla(t("No llego a tu PC"), t("Mira que «{0}» esté encendido, con Nidus abierto, y que los dos estéis en la misma wifi (o en tu VPN).", datos.pc()));
        TextView nota = texto(t("Buscándolo en la red…"), 15);
        Button b = boton(t("Probar otra vez"), true, this::abrir);
        b.setEnabled(false);
        l.addView(nota);
        l.addView(b);
        l.addView(boton(t("Vincular con otro PC"), false, () -> pantallaVincular("", "", null)));
        buscarTuPc(b, nota);
    }

    /** Sigue buscando mientras se mira la pantalla: al volver la wifi o encenderse el PC, se abre sola. */
    private void buscarTuPc(Button b, TextView nota) {
        if (!fallo || !delante || b.getParent() != raizActual()) return;
        fondo(() -> Red.reencontrar(datos), hallado -> {
            if (!fallo || b.getParent() != raizActual()) return;
            if (hallado) {
                abrir();
                return;
            }
            nota.setText(t("No aparece en esta red. Sigo buscando…"));
            b.setEnabled(true);
            reloj.postDelayed(() -> buscarTuPc(b, nota), 5000);
        });
    }

    /** El almacén de claves del teléfono falla a ratos: no es motivo para olvidar el vínculo. */
    private void sinLlave() {
        fallo = true;
        quitarWeb();
        LinearLayout l = pantalla(t("El teléfono no abre la llave"), t("La llave con la que este móvil entra en «{0}» está guardada, pero el teléfono no la abre ahora. Prueba otra vez o reinícialo. Si sigue igual, vincúlalo de nuevo.", datos.pc()));
        l.addView(boton(t("Probar otra vez"), true, this::abrir));
        l.addView(boton(t("Vincular de nuevo"), false, () -> pantallaVincular(datos.direccion(), "", null)));
    }

    // ---------- vincular
    private void pantallaVincular(String direccion, String codigo, String aviso) {
        String nombre = escrito == null ? Red.limpio(datos.nombre(), 40) : texto(2);
        quitarWeb();
        fallo = false;
        LinearLayout l = pantalla(t("Vincula este móvil"), aviso != null ? aviso
            : t("En el PC, abre Nidus y entra en «Tu móvil». Pulsa «Vincular un móvil» y escribe aquí lo que sale. Los dos tenéis que estar en la misma wifi."));
        EditText d = campo(l, t("Dirección del PC"), "192.168.1.20:8767", direccion, InputType.TYPE_TEXT_VARIATION_URI);
        LinearLayout hallados = new LinearLayout(this);
        hallados.setOrientation(LinearLayout.VERTICAL);
        l.addView(hallados);
        EditText c = campo(l, t("Código"), "abcd-efgh-jkmn", codigo, InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
        EditText n = campo(l, t("Nombre de este móvil"), t("Mi Android"), nombre, InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        escrito = new EditText[]{d, c, n};
        TextView error = texto("", 15);
        error.setTextColor(0xffd1435b);
        error.setVisibility(View.GONE);
        error.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        Button b = boton(t("Vincular"), true, null);
        b.setOnClickListener(v -> {
            String donde = Red.direccion(d.getText().toString()), clave = c.getText().toString(), suyo = Red.limpio(n.getText().toString(), 40);
            error.setVisibility(View.GONE);
            if (donde.isEmpty()) {
                decir(error, t("Escribe la dirección que se ve en el PC, por ejemplo 192.168.1.20:8767."));
                return;
            }
            if (ocupado) return;
            ocupado = true;
            b.setEnabled(false);
            b.setText(t("Vinculando…"));
            fondo(() -> {
                try {
                    Red.vincular(datos, donde, clave, suyo.isEmpty() ? t("Mi Android") : suyo);
                    return "";
                } catch (Red.Fallo e) {
                    return e.getMessage();
                } catch (IOException e) {
                    return t("No llego a ese PC. Mira la dirección, que Nidus esté abierto y que los dos estéis en la misma wifi. En Windows, además, que el cortafuegos deje pasar a Nidus.");
                }
            }, r -> {
                ocupado = false;
                b.setEnabled(true);
                b.setText(t("Vincular"));
                if (b.getParent() != raizActual()) return;
                if (r.isEmpty()) {
                    CookieManager.getInstance().removeAllCookies(x -> abrir());
                } else if (claro() != conClaro) {
                    barras();
                    pantallaVincular(texto(0), texto(1), r);
                } else decir(error, r);
            });
        });
        l.addView(b);
        l.addView(error);
        if (datos.vinculado()) l.addView(boton(t("Volver a «{0}»", datos.pc()), false, this::abrir));
        l.addView(boton(t("Reportar un error"), false, () -> fuera(Uri.parse("https://qhero.net/contactanos/"))));
        TextView pie = texto(t("Hazlo en la wifi de tu casa o en una de confianza.") + " © 2026 Qhero · qhero.net", 13);
        pie.setAlpha(.7f);
        l.addView(pie);
        if (direccion.isEmpty()) buscarPcs(l, d, hallados);
    }

    private void buscarPcs(LinearLayout l, EditText d, LinearLayout hallados) {
        hallados.removeAllViews();
        hallados.addView(texto(t("Buscando tu PC en esta wifi…"), 14));
        fondo(() -> Red.buscar(datos.direccion(), null, 2500), r -> {
            if (l != raizActual()) return;
            hallados.removeAllViews();
            for (Red.Pc x : r)
                hallados.addView(boton((x.nombre.isEmpty() ? "PC" : x.nombre) + " · " + x.direccion, false, () -> d.setText(x.direccion)));
            if (r.size() == 1 && d.length() == 0) d.setText(r.get(0).direccion);
            if (r.isEmpty()) hallados.addView(texto(t("No aparece ninguno: escribe la dirección que se ve en el PC."), 14));
            hallados.addView(boton(t("Buscar otra vez"), false, () -> buscarPcs(l, d, hallados)));
        });
    }

    // ---------- piezas
    private interface Tarea<T> { T hacer(); }
    private interface Fin<T> { void con(T r); }

    private <T> void fondo(Tarea<T> t, Fin<T> f) {
        new Thread(() -> {
            T r = t.hacer();
            reloj.post(() -> { if (!isDestroyed()) f.con(r); });
        }).start();
    }

    private View raizActual() {
        View s = raiz.getChildCount() > 0 ? raiz.getChildAt(0) : null;
        return s instanceof ScrollView ? ((ScrollView) s).getChildAt(0) : s;
    }

    private static void decir(TextView t, String s) {
        t.setText(s);
        t.setVisibility(View.VISIBLE);
    }

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private LinearLayout pantalla(String titulo, String explicacion) {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        int lado = Math.max(dp(24), (getResources().getDisplayMetrics().widthPixels - dp(460)) / 2);
        l.setPadding(lado, dp(28), lado, dp(28));
        ImageView i = new ImageView(this);
        i.setImageResource(R.mipmap.icono);
        i.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        l.addView(i, new LinearLayout.LayoutParams(dp(72), dp(72)));
        TextView t = texto(titulo, 26);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setTextColor(claro() ? 0xff15202b : 0xffe7edf2);
        t.setAccessibilityHeading(true);
        l.addView(t);
        l.addView(texto(explicacion, 16));
        escrito = null;
        anuncios.seccion("");
        ScrollView s = new ScrollView(this);
        s.setFillViewport(true);
        s.addView(l);
        raiz.removeAllViews();
        raiz.addView(s, new FrameLayout.LayoutParams(-1, -1));
        return l;
    }

    private TextView texto(String s, int tam) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(tam);
        t.setPadding(0, dp(8), 0, dp(8));
        t.setLineSpacing(0, 1.15f);
        return t;
    }

    private EditText campo(LinearLayout l, String titulo, String pista, String valor, int tipo) {
        TextView t = texto(titulo, 14);
        t.setPadding(0, dp(12), 0, 0);
        EditText e = new EditText(this);
        e.setId(View.generateViewId());
        t.setLabelFor(e.getId());
        e.setSingleLine(true);
        e.setInputType(InputType.TYPE_CLASS_TEXT | tipo);
        e.setHint(pista);
        e.setText(valor);
        e.setTextSize(17);
        e.setMinHeight(dp(48));
        l.addView(t);
        l.addView(e, new LinearLayout.LayoutParams(-1, -2));
        return e;
    }

    private Button boton(String s, boolean primario, Runnable r) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setText(s);
        b.setTextSize(16);
        b.setGravity(Gravity.CENTER);
        b.setMinHeight(dp(52));
        if (primario) {
            b.setBackgroundTintList(new ColorStateList(new int[][]{{android.R.attr.state_enabled}, {}}, new int[]{0xff0b7d58, 0xff8a9a94}));
            b.setTextColor(0xffffffff);
        }
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(8);
        b.setLayoutParams(p);
        if (r != null) b.setOnClickListener(v -> r.run());
        return b;
    }
}
