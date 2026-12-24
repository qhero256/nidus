import SwiftUI
import WebKit

typealias Decision = @MainActor @Sendable (WKNavigationActionPolicy) -> Void
typealias DecisionRespuesta = @MainActor @Sendable (WKNavigationResponsePolicy) -> Void
typealias DecisionClave = @MainActor @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void

/// La franja de los anuncios arriba y, debajo, la ventana del PC o una pantalla de la app.
@MainActor final class Principal: UIViewController, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private static let galleta = 3600.0                     // segundos que vive la llave en el navegador interno; se renueva a la mitad
    private let franja = UIView(), raiz = UIView()
    private var anuncios: Anuncios!
    private var web: WKWebView?, mirando: NSKeyValueObservation?, renovar: Timer?
    private var fallo = false, comprobando = false, delante = true
    private var cargada = "", caida = -100.0, dudosa = -100.0       // la dirección que se enseña; última vez que se cerró el navegador interno y que el PC pidió vincular
    private var bajados = [ObjectIdentifier: URL](), repetida: URL?     // dónde se deja cada descarga; la que ya se pidió por segunda vez, o rechazó el PC
    private var pendiente: URL?                             // enlace que llegó antes de estar lista

    // MARK: vida
    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(named: "Fondo")
        franja.isHidden = true
        for v in [franja, raiz] {
            v.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(v)
            NSLayoutConstraint.activate([v.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor), v.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor)])
        }
        NSLayoutConstraint.activate([franja.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor), raiz.topAnchor.constraint(equalTo: franja.bottomAnchor),
                                     raiz.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor)])
        anuncios = Anuncios(self, franja) { [weak self] in await self?.libre() }
        anuncios.delante(true)
        let c = NotificationCenter.default
        c.addObserver(self, selector: #selector(vuelve), name: UIApplication.willEnterForegroundNotification, object: nil)
        c.addObserver(self, selector: #selector(seVa), name: UIApplication.didEnterBackgroundNotification, object: nil)
        c.addObserver(self, selector: #selector(conTeclado), name: UIResponder.keyboardWillShowNotification, object: nil)
        c.addObserver(self, selector: #selector(sinTeclado), name: UIResponder.keyboardDidHideNotification, object: nil)
        if let u = pendiente { pendiente = nil; enlace(u) } else { empezar() }
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        anuncios.pintar()
    }

    @objc private func conTeclado() { anuncios.teclado(true) }
    @objc private func sinTeclado() { anuncios.teclado(false) }

    @objc private func seVa() {
        delante = false
        anuncios.delante(false)
        renovar?.invalidate()
    }

    @objc private func vuelve() {
        guard !delante else { return }
        delante = true
        anuncios.delante(true)
        if fallo || web != nil && cargada != Datos.direccion { abrir() } else if web != nil { Task { await ponerGalleta() } }
    }

    private func empezar() {
        if Datos.vinculado { abrir() } else { pantallaVincular() }
    }

    /// nidus://vincular?d=equipo:puerto&c=código. Solo rellena la pantalla: vincular lo decide quien tiene el móvil en la mano.
    func enlace(_ u: URL) {
        guard isViewLoaded else { return pendiente = u }
        let q = URLComponents(url: u, resolvingAgainstBaseURL: false)?.queryItems ?? []
        guard u.scheme == "nidus", let d = q.first(where: { $0.name == "d" })?.value else { return web == nil && children.isEmpty ? empezar() : () }
        let donde = Red.direccion(d), c = Red.limpio(q.first { $0.name == "c" }?.value ?? "", 20), aviso = "Comprueba que el código es el que se ve ahora en tu PC y pulsa «Vincular»."
        guard Datos.vinculado else { return pantallaVincular(donde, c, aviso) }
        if web == nil, children.isEmpty { empezar() }
        let a = UIAlertController(title: "¿Vincular con otro PC?", message: "Este móvil ya está vinculado con «\(Datos.pc)». Solo puede estarlo con uno.", preferredStyle: .alert)
        a.addAction(UIAlertAction(title: "Dejarlo como está", style: .cancel))
        a.addAction(UIAlertAction(title: "Cambiar", style: .default) { _ in self.pantallaVincular(donde, c, aviso) })
        presentar(a)
    }

    private func presentar(_ v: UIViewController) {
        guard view.window != nil else { return DispatchQueue.main.async { if self.view.window != nil { self.presentar(v) } } }      // recién abierta por un enlace
        guard presentedViewController == nil else { return }
        v.popoverPresentationController?.sourceView = view
        v.popoverPresentationController?.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.maxY - 80, width: 1, height: 1)
        present(v, animated: true)
    }

    private func decir(_ s: String) {
        let a = UIAlertController(title: nil, message: s, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: "Vale", style: .default))
        presentar(a)
    }

    // MARK: la ventana del PC
    private func abrir() {
        fallo = false
        quitarPantalla()
        let v = web ?? nueva()
        if v.superview == nil { poner(v) }
        cargada = Datos.direccion
        let donde = cargada
        Task {
            guard await ponerGalleta(), v === web, let u = URL(string: "https://\(donde)/") else { return }
            v.load(URLRequest(url: u, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12))
        }
    }

    private func nueva() -> WKWebView {
        let c = WKWebViewConfiguration()
        c.applicationNameForUserAgent = "NidusApp/\(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "1") tienda"
        c.allowsInlineMediaPlayback = true
        c.dataDetectorTypes = []
        let v = WKWebView(frame: .zero, configuration: c)
        v.navigationDelegate = self
        v.uiDelegate = self
        v.isOpaque = false
        v.backgroundColor = .clear
        v.scrollView.backgroundColor = .clear
        v.scrollView.bounces = false
        v.allowsLinkPreview = false
        #if DEBUG
        v.isInspectable = true
        #endif
        // la sección que se mira va detrás de «#»: basta para los anuncios, sin abrirle a la página ninguna puerta a la app
        mirando = v.observe(\.url) { [weak self] v, _ in
            MainActor.assumeIsolated {
                guard let self, v === self.web, let u = v.url else { return }
                self.anuncios.seccion(!self.delPc(u) ? "" : (u.fragment ?? "").isEmpty ? "inicio" : u.fragment!)
            }
        }
        web = v
        return v
    }

    /// Pone la llave para el navegador interno. Sin ella, la app decide qué pantalla toca y devuelve false.
    @discardableResult
    private func ponerGalleta() async -> Bool {
        let llave: String
        do { llave = try Datos.llave() } catch {
            if case Datos.SinLlave.noHay = error { olvidar() } else { sinLlave() }
            return false
        }
        renovar?.invalidate()
        renovar = .scheduledTimer(withTimeInterval: Self.galleta / 2, repeats: false) { [weak self] _ in MainActor.assumeIsolated { _ = Task { await self?.ponerGalleta() } } }
        guard let v = web, let u = URL(string: "https://\(Datos.direccion)/") else { return false }
        let g = HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": "__Host-nidus=\(llave); Path=/; Max-Age=\(Int(Self.galleta)); Secure; HttpOnly; SameSite=Strict"], for: u)
        for x in g { await v.configuration.websiteDataStore.httpCookieStore.setCookie(x) }
        return !g.isEmpty
    }

    private func libre() async -> Bool? {
        guard let web else { return nil }
        return await withCheckedContinuation { c in web.evaluateJavaScript("typeof libre === 'function' ? libre() : null") { r, _ in c.resume(returning: r as? Bool) } }
    }

    private func quitarWeb() {
        renovar?.invalidate()
        guard let v = web else { return }
        anuncios.seccion("")
        mirando = nil
        web = nil
        v.navigationDelegate = nil
        v.stopLoading()
        v.removeFromSuperview()
    }

    private func delPc(_ u: URL?) -> Bool {
        guard let u, u.scheme == "https", let h = u.host else { return false }
        return "\(h):\(u.port ?? 443)".lowercased() == Datos.direccion
    }

    private func fuera(_ u: URL) {
        if ["https", "http", "mailto"].contains(u.scheme ?? "") { UIApplication.shared.open(u) }
    }

    func webView(_ v: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping Decision) {
        guard let u = a.request.url else { return decisionHandler(.cancel) }
        if delPc(u) { return decisionHandler(a.shouldPerformDownload ? .download : .allow) }
        if u.scheme == "about" || u.scheme == "blob" { return decisionHandler(.allow) }
        decisionHandler(.cancel)
        if u.scheme == "nidus" {
            if u.host == "privacidad" { Task { if let s = await anuncios.privacidad() { decir(s) } } } else { desvinculado() }      // si no, el PC enseña la página de vincular
        } else if a.navigationType == .linkActivated { fuera(u) }
    }

    /// Un enlace para otra ventana que sí es del PC: aquí solo hay una.
    func webView(_ v: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if delPc(a.request.url) { v.load(a.request) }
        return nil
    }

    func webView(_ v: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler: @escaping DecisionRespuesta) {
        let h = r.response as? HTTPURLResponse
        if r.isForMainFrame, let h, h.statusCode >= 400 {       // el PC (u otro equipo en su dirección) contesta, pero no con la ventana
            decisionHandler(.cancel)
            return sinPc()
        }
        decisionHandler(!r.canShowMIMEType || h?.value(forHTTPHeaderField: "Content-Disposition")?.hasPrefix("attachment") == true ? .download : .allow)
    }

    /// Ninguna autoridad vale: solo la clave de tu PC.
    private func clave(_ r: URLAuthenticationChallenge, _ listo: DecisionClave) {
        let e = r.protectionSpace
        if e.authenticationMethod == NSURLAuthenticationMethodServerTrust, "\(e.host):\(e.port)".lowercased() == Datos.direccion, let t = e.serverTrust, Red.huella(t) == Datos.huella {
            listo(.useCredential, URLCredential(trust: t))
        } else { listo(.cancelAuthenticationChallenge, nil) }
    }

    func webView(_ v: WKWebView, didReceive r: URLAuthenticationChallenge, completionHandler: @escaping DecisionClave) { clave(r, completionHandler) }

    func webView(_ v: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { noCarga(e) }
    func webView(_ v: WKWebView, didFail n: WKNavigation!, withError e: Error) { noCarga(e) }

    private func noCarga(_ e: Error) {
        let e = e as NSError
        if e.domain == NSURLErrorDomain && e.code == NSURLErrorCancelled || e.domain == "WebKitErrorDomain" && e.code == 102 { return }      // la paró la app: una descarga o un enlace de fuera
        sinPc()
    }

    func webView(_ v: WKWebView, didFinish n: WKNavigation!) {
        if delPc(v.url) { anuncios.cargada() }
    }

    func webViewWebContentProcessDidTerminate(_ v: WKWebView) {
        let ahora = ProcessInfo.processInfo.systemUptime, antes = caida
        caida = ahora
        quitarWeb()
        if ahora - antes > 10 { return delante ? abrir() : { fallo = true }() }
        fallo = true
        poner(Pantalla(titulo: "La ventana se cierra sola", explicacion: "Al teléfono le falta memoria. Cierra otras apps y prueba otra vez.") { Boton("Probar otra vez", primario: true) { self.abrir() } })
    }

    // MARK: descargas
    func webView(_ v: WKWebView, navigationAction: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self }
    func webView(_ v: WKWebView, navigationResponse: WKNavigationResponse, didBecome d: WKDownload) { d.delegate = self }
    func download(_ d: WKDownload, didReceive r: URLAuthenticationChallenge, completionHandler: @escaping DecisionClave) { clave(r, completionHandler) }

    /// En «Archivos → En mi iPhone → Nidus», sin pisar nada.
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename s: String, completionHandler: @escaping @MainActor @Sendable (URL?) -> Void) {
        guard (r as? HTTPURLResponse)?.statusCode == 200, let c = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else {
            repetida = d.originalRequest?.url
            completionHandler(nil)
            return decir("Tu PC ya no tiene ese archivo preparado. Pídelo otra vez.")
        }
        var n = Red.limpio(s.replacingOccurrences(of: "[/:\\\\]", with: "_", options: .regularExpression), 150)
        while n.hasPrefix(".") { n.removeFirst() }
        let base = (n as NSString).deletingPathExtension, ext = (n as NSString).pathExtension
        var u = c.appendingPathComponent(n.isEmpty ? "archivo" : n), i = 1
        while FileManager.default.fileExists(atPath: u.path) {
            i += 1
            u = c.appendingPathComponent("\(base.isEmpty ? "archivo" : base) (\(i))" + (ext.isEmpty ? "" : ".\(ext)"))
        }
        bajados[ObjectIdentifier(d)] = u
        repetida = nil
        completionHandler(u)
    }

    func downloadDidFinish(_ d: WKDownload) {
        if let u = bajados.removeValue(forKey: ObjectIdentifier(d)) { presentar(UIActivityViewController(activityItems: [u], applicationActivities: nil)) }
    }

    func download(_ d: WKDownload, didFailWithError e: Error, resumeData: Data?) {
        guard let u = bajados.removeValue(forKey: ObjectIdentifier(d)) else {
            // no llegó a empezar (p. ej. la conexión que iba a usar acababa de cerrarse): se pide otra vez, una sola
            guard let p = d.originalRequest, repetida != p.url else {
                repetida = nil
                return decir("No se pudo empezar la descarga. Prueba otra vez.")       // si ya se ha dicho por qué, no sale otro aviso
            }
            repetida = p.url
            return DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
                self?.web?.startDownload(using: p) { $0.delegate = self }
            }
        }
        try? FileManager.default.removeItem(at: u)
        decir("Se cortó la descarga de «\(u.lastPathComponent)». Deja la app abierta hasta que termine y prueba otra vez.")
    }

    // MARK: cuando el PC no está
    /// El PC ha enseñado su página de vincular. Puede ser solo que la llave del navegador interno caducó con el móvil dormido:
    /// se le pregunta con la llave guardada, y únicamente si la rechaza se olvida.
    private func desvinculado() {
        guard !comprobando, web != nil else { return }
        comprobando = true
        Task {
            var codigo = 200
            do { try await Red.pedir(Datos.direccion, "/api/avisos", huella: Datos.huella, llave: Datos.llave()) } catch let e as Fallo { codigo = e.codigo } catch is Datos.SinLlave { codigo = -1 } catch { codigo = 0 }
            comprobando = false
            guard web != nil else { return }
            let ahora = ProcessInfo.processInfo.systemUptime, antes = dudosa
            dudosa = ahora
            if codigo == 401 { olvidar() } else if codigo == -1 { sinLlave() } else if codigo != 200 || ahora - antes < 10 { sinPc() } else if delante { abrir() } else { quitarWeb(); fallo = true }
        }
    }

    private func olvidar() {
        let pc = Datos.pc
        Datos.olvidar()
        quitarWeb()
        WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) { }
        pantallaVincular(Datos.direccion, "", "Este móvil ya no está vinculado con «\(pc)».")
    }

    private func sinPc() {
        guard web != nil, !fallo else { return }
        fallo = true
        quitarWeb()
        poner(SinPc(abrir: { self.abrir() }, otro: { self.pantallaVincular() }))
    }

    private func sinLlave() {
        fallo = true
        quitarWeb()
        poner(Pantalla(titulo: "El iPhone no abre la llave", explicacion: "La llave con la que este móvil entra en «\(Datos.pc)» está guardada, pero el iPhone no la abre ahora. Desbloquéalo y prueba otra vez.") {
            Boton("Probar otra vez", primario: true) { self.abrir() }
            Boton("Vincular de nuevo") { self.pantallaVincular(Datos.direccion) }
        })
    }

    private func pantallaVincular(_ direccion: String = "", _ codigo: String = "", _ aviso: String? = nil) {
        quitarWeb()
        fallo = false
        poner(Vincular(direccion: direccion, codigo: codigo, aviso: aviso) {
            WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast) { self.abrir() }
        }.id(UUID()))
    }

    // MARK: piezas
    private func quitarPantalla() {
        for h in children {
            h.willMove(toParent: nil)
            h.view.removeFromSuperview()
            h.removeFromParent()
        }
    }

    private func poner(_ v: some View) {
        quitarPantalla()
        anuncios.seccion("")
        let h = UIHostingController(rootView: v)
        addChild(h)
        h.view.backgroundColor = .clear
        poner(h.view)
        h.didMove(toParent: self)
    }

    private func poner(_ v: UIView) {
        v.translatesAutoresizingMaskIntoConstraints = false
        raiz.addSubview(v)
        NSLayoutConstraint.activate([v.leadingAnchor.constraint(equalTo: raiz.leadingAnchor), v.trailingAnchor.constraint(equalTo: raiz.trailingAnchor),
                                     v.topAnchor.constraint(equalTo: raiz.topAnchor), v.bottomAnchor.constraint(equalTo: raiz.bottomAnchor)])
    }
}
