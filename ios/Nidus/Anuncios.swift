import GoogleMobileAds
import UIKit
import UserMessagingPlatform

/// Los anuncios de AdMob. No reciben nada de Nidus: ni archivos, ni nombres, ni direcciones.
/// Primero el iPhone vinculado, después el consentimiento y solo entonces se enciende el programa de Google. Sin permiso de seguimiento: no se pide.
@MainActor final class Anuncios: NSObject, BannerViewDelegate {
    private static func codigo(_ k: String) -> String { Bundle.main.object(forInfoDictionaryKey: k) as? String ?? "" }
    private let codigoBanner = codigo("AdMobBanner"), codigoCompleto = codigo("AdMobCompleto")
    private static let repetir = 60.0, caduca = 3000.0      // segundos: tras un banner que no llegó, y lo que vale uno a pantalla completa (Google: una hora)

    private unowned let app: UIViewController
    private let franja: UIView, alto: NSLayoutConstraint
    /// Le pregunta a la ventana del PC si se puede interrumpir (nil si ese Nidus es anterior a los anuncios).
    private let libre: () async -> Bool?
    private let p = UserDefaults.standard
    private var seccion = ""                                // "" = no se ve la ventana del PC
    private var preguntado = false, encendido = false, abierto = false, cargando = false, conTeclado = false, delante = false
    private var banner: BannerView?
    private var ancho = 0.0, cambios = 0, uso = 0.0, desde = ProcessInfo.processInfo.systemUptime, fallido = -repetir
    private var listo: (ad: InterstitialAd, hora: Double)?

    init(_ app: UIViewController, _ franja: UIView, libre: @escaping () async -> Bool?) {
        self.app = app
        self.franja = franja
        self.libre = libre
        alto = franja.heightAnchor.constraint(equalToConstant: 0)
        alto.isActive = true
    }

    private var ahora: Double { ProcessInfo.processInfo.systemUptime }

    /// La ventana del PC está lista. Con un Nidus anterior no hay anuncios: no tendría dónde cambiar la elección de privacidad.
    func cargada() {
        guard !preguntado, !codigoBanner.isEmpty else { return }
        Task {
            guard await libre() != nil, !preguntado, delante, !seccion.isEmpty else { return }
            preguntado = true
            let e = await withCheckedContinuation { c in ConsentInformation.shared.requestConsentInfoUpdate(with: RequestParameters()) { c.resume(returning: $0) } }
            if e == nil { try? await ConsentForm.loadAndPresentIfRequired(from: app) }
            encender()
        }
    }

    private func encender() {
        guard !encendido, ConsentInformation.shared.canRequestAds else { return }
        encendido = true
        MobileAds.shared.requestConfiguration.maxAdContentRating = .parentalGuidance
        MobileAds.shared.requestConfiguration.publisherPrivacyPersonalizationState = .disabled     // sin personalizar: en la App Store se declara que no hay seguimiento
        MobileAds.shared.isApplicationMuted = true
        MobileAds.shared.disableSDKCrashReporting()
        MobileAds.shared.start { _ in
            Task { @MainActor in
                self.abierto = true
                self.precargar()
                self.pintar()
            }
        }
    }

    func seccion(_ nueva: String) {
        guard nueva != seccion else { return }
        let antes = seccion
        seccion = nueva
        if !antes.isEmpty, !nueva.isEmpty { cambios += 1 }
        pintar()
        guard abierto, toca(antes) else { return }
        precargar()
        Task {
            if await libre() == true, delante, !conTeclado, app.presentedViewController == nil, toca(antes) { completo() }      // la página tarda en contestar: que siga tocando
        }
    }

    private var hoy: Int { Calendar.current.ordinality(of: .day, in: .era, for: Date()) ?? 0 }

    private func toca(_ antes: String) -> Bool {
        Ritmo.completo(de: antes, a: seccion, uso: Int(uso + (delante ? ahora - desde : 0)), cambios: cambios,
                       desdeUltimo: Int(abs(Date().timeIntervalSince1970 - p.double(forKey: "anuncioUltimo"))), hoy: p.integer(forKey: "anuncioDia") == hoy ? p.integer(forKey: "anunciosHoy") : 0)
    }

    private func precargar() {
        if let l = listo, ahora - l.hora > Self.caduca { listo = nil }
        guard listo == nil, !cargando else { return }
        cargando = true
        Task {
            if let ad = try? await InterstitialAd.load(with: codigoCompleto, request: Request()) { listo = (ad, ahora) }
            cargando = false
        }
    }

    /// Ya está cargado: sale al momento o no sale.
    private func completo() {
        guard let ad = listo?.ad else { return }
        listo = nil
        p.set(p.integer(forKey: "anuncioDia") == hoy ? p.integer(forKey: "anunciosHoy") + 1 : 1, forKey: "anunciosHoy")
        p.set(hoy, forKey: "anuncioDia")
        p.set(Date().timeIntervalSince1970, forKey: "anuncioUltimo")
        cambios = 0
        ad.present(from: app)
    }

    // MARK: el banner
    func teclado(_ si: Bool) {
        guard si != conTeclado else { return }
        conTeclado = si
        pintar()
    }

    func delante(_ si: Bool) {
        guard si != delante else { return }
        if !si { uso += ahora - desde }
        desde = ahora
        delante = si
    }

    /// También al girar: otro banner a la medida.
    func pintar() {
        guard abierto, let v = app.view else { return }
        let ver = Ritmo.banner(seccion, teclado: conTeclado, alto: Int(v.bounds.height)), cabe = v.safeAreaLayoutGuide.layoutFrame.width.rounded(.down)
        if ver, cabe > 0, banner == nil || cabe != ancho, cabe != ancho || ahora - fallido > Self.repetir { pedir(cabe) }
        let nuevo = ver ? banner?.adSize.size.height ?? 0 : 0
        franja.isHidden = nuevo == 0
        if alto.constant != nuevo { alto.constant = nuevo }
    }

    /// Su sitio se reserva desde que se pide: así nada se mueve bajo el dedo cuando llega.
    private func pedir(_ cabe: Double) {
        banner?.removeFromSuperview()
        ancho = cabe
        let b = BannerView(adSize: largeAnchoredAdaptiveBanner(width: cabe))
        b.adUnitID = codigoBanner
        b.rootViewController = app
        b.delegate = self
        b.translatesAutoresizingMaskIntoConstraints = false
        franja.addSubview(b)
        NSLayoutConstraint.activate([b.centerXAnchor.constraint(equalTo: franja.centerXAnchor), b.topAnchor.constraint(equalTo: franja.topAnchor)])
        banner = b
        b.load(Request())
    }

    func bannerView(_ b: BannerView, didFailToReceiveAdWithError e: Error) {
        guard b === banner else { return }
        fallido = ahora
        b.removeFromSuperview()
        banner = nil
        alto.constant = 0
        franja.isHidden = true
    }

    /// «Privacidad de los anuncios», en Ajustes: cambiar lo que se eligió. Devuelve lo que hay que decir, si hay algo.
    func privacidad() async -> String? {
        guard !codigoBanner.isEmpty else { return nil }
        guard ConsentInformation.shared.privacyOptionsRequirementStatus == .required
        else { return t("En tu país no hace falta elegir. Esta app no pide permiso para seguirte: Apple no le da a Google tu identificador de publicidad.") }
        do { try await ConsentForm.presentPrivacyOptionsForm(from: app) } catch { return t("No se pudo abrir. Prueba otra vez con internet.") }
        encender()
        return nil
    }
}
