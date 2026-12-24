package net.qhero.nidus;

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
        Datos d = new Datos(this);
        if (!d.vinculado()) {
            Toast.makeText(this, "Primero vincula este móvil con tu PC.", Toast.LENGTH_LONG).show();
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
            Toast.makeText(this, "Nidus no puede enviar eso.", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        String mando = texto == null ? null : recorte(texto, TEXTO);
        String que = texto == null ? (archivos.size() == 1 ? "1 archivo" : archivos.size() + " archivos") + (total > ARCHIVOS ? ". Son los primeros de " + total + ": comparte el resto después." : "")
            : "«" + recorte(texto, 200) + (texto.length() > 200 ? "…" : "") + "»" + (texto.length() > TEXTO ? "\n\nEs muy largo: solo se envía el principio (" + TEXTO + " caracteres de " + texto.length() + "). Para mandarlo entero, compártelo como archivo." : "");
        new AlertDialog.Builder(this).setTitle("¿Enviar a «" + d.pc() + "»?").setMessage(que)
            .setPositiveButton("Enviar", (x, y) -> {
                String nota = "Enviando a tu PC…";
                try {
                    Traslados.subir(this, archivos, mando);
                } catch (RuntimeException e) {
                    nota = "La otra app no ha dejado leer eso. Guárdalo en el teléfono y compártelo desde ahí.";
                }
                Toast.makeText(this, nota, Toast.LENGTH_LONG).show();
            })
            .setNegativeButton("Cancelar", null).setOnDismissListener(x -> finish()).show();
    }
}
