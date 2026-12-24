package net.qhero.nidus;

import java.util.Arrays;
import java.util.List;

/** Cuándo toca un anuncio y cuándo no. Los mismos números y los mismos casos de prueba (tests/apps.json) que en iPhone (Ritmo.swift). */
final class Ritmo {
    private static final List<String> CON_BANNER = Arrays.asList("inicio", "recuperar", "actividad", "ajustes");
    private static final long MINUTO = 60000;

    private Ritmo() { }

    /** El banner va arriba, lejos del menú, y nunca donde se escribe, se envía o se maneja un PC. En una pantalla muy baja estorbaría. */
    static boolean banner(String seccion, boolean teclado, int alto) {
        return CON_BANNER.contains(seccion) && !teclado && alto >= 480;
    }

    /** Pantalla completa: solo al volver a «Inicio», con la app usada de verdad y muy de vez en cuando. */
    static boolean completo(String de, String a, long uso, int cambios, long desdeUltimo, int hoy) {
        return "inicio".equals(a) && !de.isEmpty() && !"inicio".equals(de) && !"escritorio".equals(de)
            && uso >= 3 * MINUTO && cambios >= 6 && desdeUltimo >= 10 * MINUTO && hoy < 3;
    }
}
