package net.qhero.nidus;

import android.content.Context;
import android.text.BidiFormatter;

import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Los textos de la app en el idioma del teléfono. En el código van en español; los traduce herramientas/apps/ y los trae res/values-XX/textos.xml. */
final class Textos {
    private static final Pattern DATO = Pattern.compile("\\{(\\d)\\}");
    private static volatile Map<String, String> suyos = Collections.emptyMap();

    private Textos() { }

    /** Al empezar cada pantalla y cada trabajo: el idioma puede haber cambiado. */
    static void poner(Context c) {
        String[] claves = c.getResources().getStringArray(R.array.claves), textos = c.getResources().getStringArray(R.array.textos);
        Map<String, String> m = new HashMap<>();
        for (int i = 0; i < claves.length && i < textos.length; i++) m.put(claves[i], textos[i]);
        suyos = m;
    }

    /** t("Enviando {0}", nombre). Cada dato va aislado: en árabe, un nombre en letras latinas no se mezcla con la frase. */
    static String t(String es, Object... datos) {
        Matcher m = DATO.matcher(suyos.getOrDefault(es, es));
        StringBuffer s = new StringBuffer();
        while (m.find()) {
            int i = m.group(1).charAt(0) - '0';
            m.appendReplacement(s, Matcher.quoteReplacement(i < datos.length ? BidiFormatter.getInstance().unicodeWrap(String.valueOf(datos[i])) : m.group()));
        }
        return m.appendTail(s).toString();
    }
}
