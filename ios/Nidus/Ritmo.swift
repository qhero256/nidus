import Foundation

/// Cuándo toca un anuncio y cuándo no. Los mismos números y los mismos casos de prueba (tests/apps.json) que en Android (Ritmo.java).
enum Ritmo {
    private static let conBanner: Set = ["inicio", "recuperar", "actividad", "ajustes"]

    /// El banner va arriba, lejos del menú, y nunca donde se escribe, se envía o se maneja un PC. En una pantalla muy baja estorbaría.
    static func banner(_ seccion: String, teclado: Bool, alto: Int) -> Bool {
        conBanner.contains(seccion) && !teclado && alto >= 480
    }

    /// Pantalla completa: solo al volver a «Inicio», con la app usada de verdad y muy de vez en cuando. Los tiempos, en segundos.
    static func completo(de: String, a: String, uso: Int, cambios: Int, desdeUltimo: Int, hoy: Int) -> Bool {
        a == "inicio" && !de.isEmpty && de != "inicio" && de != "escritorio"
            && uso >= 180 && cambios >= 6 && desdeUltimo >= 600 && hoy < 3
    }
}
