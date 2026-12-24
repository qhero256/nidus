import SwiftUI

/// Nidus en el iPhone y el iPad: la ventana del Nidus de tu PC, dentro de tu red y con la clave de ese PC fijada. © 2026 Qhero · GPL-3.0
@main struct NidusApp: App {
    private let principal = Principal()

    var body: some Scene {
        WindowGroup { Raiz(principal: principal).ignoresSafeArea().onOpenURL { principal.enlace($0) } }
    }
}

private struct Raiz: UIViewControllerRepresentable {
    let principal: Principal
    func makeUIViewController(context: Context) -> Principal { principal }
    func updateUIViewController(_ v: Principal, context: Context) { }
}
