package net.qhero.nidus;

import static net.qhero.nidus.Textos.t;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentResolver;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;

/** «Compartir → Nidus» desde cualquier app. Pregunta siempre: otra app podría abrir esto sin que nadie lo pida. */
public final class Compartir extends Activity {
    private static final int TEXTO = 20000, ARCHIVOS = 200;

    private static String recorte(String s, int n) {
        return s.length() <= n ? s : s.substring(0, Character.isHighSurrogate(s.charAt(n - 1)) ? n - 1 : n);     // sin partir un emoji
    }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        Textos.poner(this);
        Datos d = new Datos(this);
        if (!d.vinculado()) {
            Toast.makeText(this, t("Primero vincula este móvil con tu PC."), Toast.LENGTH_LONG).show();
            startActivity(new Intent(this, Principal.class));
            finish();
            return;
        }
        Intent i = getIntent();
        List<Uri> archivos = new ArrayList<>();
        String texto = null;
        int total = 0;
        try {
            List<Uri> varios = Intent.ACTION_SEND_MULTIPLE.equals(i.getAction()) ? i.<Uri>getParcelableArrayListExtra(Intent.EXTRA_STREAM) : null;
            if (varios == null) {
                varios = new ArrayList<>();
                varios.add(i.getParcelableExtra(Intent.EXTRA_STREAM));
            }
            for (Object u : varios)         // solo lo que presta otra app: «file://» podría apuntar a los datos de esta
                if (u instanceof Uri && ContentResolver.SCHEME_CONTENT.equals(((Uri) u).getScheme()) && ++total <= ARCHIVOS) archivos.add((Uri) u);
            CharSequence t = i.getCharSequenceExtra(Intent.EXTRA_TEXT);
            if (archivos.isEmpty() && t != null) texto = t.toString().trim();
        } catch (RuntimeException e) {
            // lo que manda la otra app no se entiende: se dice abajo
        }
        if (archivos.isEmpty() && (texto == null || texto.isEmpty())) {
            Toast.makeText(this, t("Nidus no puede enviar eso."), Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        String mando = texto == null ? null : recorte(texto, TEXTO);
        String que = texto == null ? (archivos.size() == 1 ? t("1 archivo") : t("{0} archivos", archivos.size())) + (total > ARCHIVOS ? "\n\n" + t("Son los primeros de {0}: comparte el resto después.", total) : "")
            : t("«{0}»", recorte(texto, 200) + (texto.length() > 200 ? "…" : "")) + (texto.length() > TEXTO ? "\n\n" + t("Es muy largo: solo se envía el principio ({0} caracteres de {1}). Para mandarlo entero, compártelo como archivo.", TEXTO, texto.length()) : "");
        new AlertDialog.Builder(this).setTitle(t("¿Enviar a «{0}»?", d.pc())).setMessage(que)
            .setPositiveButton(t("Enviar"), (x, y) -> {
                String nota = t("Enviando a tu PC…");
                try {
                    Traslados.subir(this, archivos, mando);
                } catch (RuntimeException e) {
                    nota = t("La otra app no ha dejado leer eso. Guárdalo en el teléfono y compártelo desde ahí.");
                }
                Toast.makeText(this, nota, Toast.LENGTH_LONG).show();
            })
            .setNegativeButton(t("Cancelar"), null).setOnDismissListener(x -> finish()).show();
    }
}
