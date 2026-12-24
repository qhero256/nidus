package net.qhero.nidus;

import android.app.Activity;
import android.widget.FrameLayout;

import java.util.function.Consumer;

/** La app que da tu PC no lleva anuncios. La de Google Play cambia esta clase por la de android/tienda, con los mismos métodos. */
final class Anuncios {
    static final String AGENTE = "";

    Anuncios(Activity a, FrameLayout franja, Consumer<Consumer<String>> libre) { }
    void cargada() { }
    void seccion(String s) { }
    void teclado(boolean abierto) { }
    void delante(boolean si) { }
    void privacidad() { }
    void destruir() { }
}
