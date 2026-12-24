import CommonCrypto
import CryptoKit
import Foundation
import Security

/// El PC respondió que no, con su código (0 si lo dice la app).
struct Fallo: Error {
    let codigo: Int, mensaje: String
    init(_ codigo: Int, _ mensaje: String) { self.codigo = codigo; self.mensaje = mensaje }
}

struct Pc: Hashable, Sendable { let direccion, nombre, huella: String }

/// Hablar con el PC. Solo se confía en la clave que se comprobó al vincular (ver movil.py), nunca en una autoridad ni en un nombre.
enum Red {
    static let puerto = 8767

    // MARK: lo básico
    static func hex(_ b: some Sequence<UInt8>) -> String { b.map { String(format: "%02x", $0) }.joined() }
    static func azar(_ n: Int) -> [UInt8] { (0..<n).map { _ in .random(in: 0...255) } }     // el generador del sistema, apto para claves

    /// SHA-256 de la clave pública (P-256), con la cabecera que lleva dentro del certificado.
    static func huella(_ t: SecTrust) -> String? {
        guard let c = (SecTrustCopyCertificateChain(t) as? [SecCertificate])?.first, let k = SecCertificateCopyKey(c),
              let b = SecKeyCopyExternalRepresentation(k, nil) as Data?, b.count == 65 else { return nil }
        let cabecera: [UInt8] = [0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01, 0x06, 0x08, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x03, 0x01, 0x07, 0x03, 0x42, 0x00]
        return hex(SHA256.hash(data: Data(cabecera) + b))
    }

    private static let n = #"(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"#
    /// De tu red o de tu VPN, y nada más: un enlace con trampa no puede llevar la app a un equipo de internet (los mismos casos que Red.java).
    private static let local = #"((10|127)\."# + n + #"|192\.168|169\.254|172\.(1[6-9]|2\d|3[01])|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\."# + n + #"\."# + n
        + #"|[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.local"#

    /// «https://192.168.1.5:8767/#v=…», «192.168.1.5» o «mipc.local» → «equipo:puerto», o "" si no lo es.
    static func direccion(_ s: String) -> String {
        var s = s.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            .replacingOccurrences(of: "^https?://", with: "", options: .regularExpression).replacingOccurrences(of: "[/#?].*$", with: "", options: .regularExpression)
        if !s.contains(":") { s += ":\(puerto)" }
        return s.range(of: "^(" + local + #"):[0-9]{1,5}\z"#, options: .regularExpression) == nil ? "" : s
    }

    static func limpio(_ s: String, _ tope: Int) -> String {
        String(s.replacingOccurrences(of: #"\p{C}"#, with: "", options: .regularExpression).trimmingCharacters(in: .whitespacesAndNewlines).prefix(tope))
    }

    /// Sin huella (al vincular) admite la primera clave que ve y la recuerda; con ella, solo esa.
    private final class Guardia: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
        private let cerrojo = NSLock()
        private var buena: String?
        init(_ h: String?) { buena = h }
        var vista: String? { cerrojo.withLock { buena } }

        func urlSession(_ s: URLSession, didReceive r: URLAuthenticationChallenge, completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
            guard let t = r.protectionSpace.serverTrust, let h = Red.huella(t), cerrojo.withLock({ if buena == nil { buena = h }; return buena == h })
            else { return completionHandler(.cancelAuthenticationChallenge, nil) }
            completionHandler(.useCredential, URLCredential(trust: t))
        }

        func urlSession(_ s: URLSession, task: URLSessionTask, willPerformHTTPRedirection r: HTTPURLResponse, newRequest q: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    /// Con TLS 1.3 y sin guardar nada. `espera`: segundos de silencio admitidos; `tope`: lo que puede durar en total.
    private static func sesion(_ g: Guardia, espera: Double, tope: Double) -> URLSession {
        let c = URLSessionConfiguration.ephemeral
        c.tlsMinimumSupportedProtocolVersion = .TLSv13
        c.httpCookieStorage = nil
        c.httpShouldSetCookies = false
        c.urlCache = nil
        c.timeoutIntervalForRequest = espera
        c.timeoutIntervalForResource = tope
        c.allowsCellularAccess = false
        return URLSession(configuration: c, delegate: g, delegateQueue: nil)
    }

    private static func negado(_ codigo: Int, _ d: Data) -> Fallo {
        let j = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any]
        return Fallo(codigo, limpio(j?["error"] as? String ?? t("Tu PC no ha aceptado la petición ({0}).", codigo), 300))
    }

    /// Una petición por conexión. Devuelve también la clave que se vio.
    @discardableResult
    static func pedir(_ direccion: String, _ ruta: String, huella: String?, llave: String? = nil, cuerpo: [String: String]? = nil) async throws -> (json: [String: Any], respuesta: HTTPURLResponse, huella: String) {
        guard let u = URL(string: "https://\(direccion)\(ruta)") else { throw Fallo(0, t("Esa dirección no es válida.")) }
        let g = Guardia(huella), s = sesion(g, espera: 8, tope: 20)
        defer { s.finishTasksAndInvalidate() }
        var q = URLRequest(url: u)
        q.setValue("1", forHTTPHeaderField: "X-Nidus")
        if let llave { q.setValue("__Host-nidus=\(llave)", forHTTPHeaderField: "Cookie") }
        if let cuerpo {
            q.httpMethod = "POST"
            q.setValue("application/json", forHTTPHeaderField: "Content-Type")
            q.httpBody = try JSONSerialization.data(withJSONObject: cuerpo)
        }
        let (d, r) = try await s.data(for: q)
        guard let r = r as? HTTPURLResponse, let vista = g.vista else { throw URLError(.badServerResponse) }
        guard r.statusCode == 200 else { throw negado(r.statusCode, d) }
        return ((try? JSONSerialization.jsonObject(with: d)) as? [String: Any] ?? [:], r, vista)
    }

    /// Baja un archivo del PC a un sitio temporal: quien lo pide lo mueve o lo borra. Si la conexión se corta, lo pide otra vez, una sola.
    static func bajar(_ u: URL, huella: String, llave: String) async throws -> (archivo: URL, nombre: String) {
        let s = sesion(Guardia(huella), espera: 60, tope: 86400)
        defer { s.finishTasksAndInvalidate() }
        var q = URLRequest(url: u), repetida = false
        q.setValue("__Host-nidus=\(llave)", forHTTPHeaderField: "Cookie")
        while true {
            do {
                let (f, r) = try await s.download(for: q)
                let codigo = (r as? HTTPURLResponse)?.statusCode ?? 0, tam = (try? f.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? -1
                if codigo == 200, r.expectedContentLength < 0 || r.expectedContentLength == Int64(tam) { return (f, r.suggestedFilename ?? "") }
                defer { try? FileManager.default.removeItem(at: f) }
                if codigo == 200 { throw URLError(.networkConnectionLost) }      // llegó a medias
                throw negado(codigo, tam < 65536 ? (try? Data(contentsOf: f)) ?? Data() : Data())
            } catch let e as URLError where !repetida && e.code != .cancelled {
                repetida = true
                try await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
    }

    // MARK: vincular
    static func derivada(_ codigo: String) -> SymmetricKey {
        let sal = Array("nidus-movil".utf8)
        var k = [UInt8](repeating: 0, count: 32)
        let e = CCKeyDerivationPBKDF(CCPBKDFAlgorithm(kCCPBKDF2), codigo, codigo.utf8.count, sal, sal.count, CCPseudoRandomAlgorithm(kCCPRFHmacAlgSHA256), 200_000, &k, k.count)
        precondition(e == kCCSuccess)
        return SymmetricKey(data: k)
    }

    static func sello(_ k: SymmetricKey, _ papel: String, _ huella: String, _ reto: String) -> String {
        hex(HMAC<SHA256>.authenticationCode(for: Data("\(papel)|\(huella)|\(reto)".utf8), using: k))
    }

    /// No manda el código: manda la prueba de que lo sabe, atada a la clave que ve en la conexión, y exige la misma prueba al PC.
    /// Quien se ponga en medio tiene otra clave: ni le vale la prueba de aquí ni puede hacer la suya.
    static func vincular(_ direccion: String, codigo: String, nombre: String) async throws {
        let codigo = codigo.lowercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }
        guard codigo.count == 12 else { throw Fallo(0, t("El código tiene 12 letras y números. Lo ves en el PC, en «Tu móvil».")) }
        let clave = Task.detached(priority: .userInitiated) { derivada(codigo) }
        let h = try await pedir(direccion, "/estilo.css", huella: nil).huella           // la clave del otro lado: lo que sigue solo admite esa
        let k = await clave.value, reto = hex(azar(32))
        let r = try await pedir(direccion, "/vincular", huella: h, cuerpo: ["prueba": sello(k, "movil", h, reto), "reto": reto, "nombre": nombre])
        // comparar resúmenes de los dos evita que el tiempo de la comparación diga algo
        guard SHA256.hash(data: Data(sello(k, "pc", h, reto).utf8)) == SHA256.hash(data: Data((r.json["prueba"] as? String ?? "").utf8))
        else { throw Fallo(0, t("Ese equipo no ha demostrado ser tu PC. No sigas en esta red.")) }
        let galleta = r.respuesta.value(forHTTPHeaderField: "Set-Cookie") ?? ""
        guard let i = galleta.range(of: #"^__Host-nidus=[A-Za-z0-9_-]{20,200}(?=;|\z)"#, options: .regularExpression)
        else { throw Fallo(0, t("Tu PC ha respondido algo que no entiendo. Actualiza Nidus en el PC.")) }
        let pc = limpio(r.json["pc"] as? String ?? "", 40)
        try Datos.vincular(direccion: direccion, huella: h, pc: pc.isEmpty ? "tu PC" : pc, nombre: nombre, llave: String(galleta[i].dropFirst("__Host-nidus=".count)))
    }

    // MARK: encontrar el PC
    /// Pregunta en la red qué equipos tienen Nidus. Lo que responden no se cree: la clave se comprueba al conectar.
    static func buscar(_ ultima: String, huella: String?, segundos: Double) async -> [Pc] {
        await Task.detached(priority: .userInitiated) { preguntar(ultima, huella, segundos) }.value
    }

    private static func preguntar(_ ultima: String, _ huella: String?, _ segundos: Double) -> [Pc] {
        let s = socket(AF_INET, SOCK_DGRAM, 0)
        guard s >= 0 else { return [] }
        defer { close(s) }
        _ = fcntl(s, F_SETFL, O_NONBLOCK)
        let reto = azar(16), pregunta = Array("nidus?".utf8) + reto, equipos = vecinos(ultima)
        let inicio = Date()
        var hallados = [Pc](), rondas = 0
        while hallados.count < 20, -inicio.timeIntervalSinceNow < segundos {
            if rondas < 2, -inicio.timeIntervalSinceNow >= Double(rondas) * segundos / 2 {       // dos veces: la primera puede perderse mientras se averigua quién hay
                rondas += 1
                for (i, e) in equipos.enumerated() {
                    var a = sockaddr_in(sin_len: UInt8(MemoryLayout<sockaddr_in>.size), sin_family: sa_family_t(AF_INET), sin_port: in_port_t(puerto).bigEndian, sin_addr: in_addr(s_addr: e.bigEndian), sin_zero: (0, 0, 0, 0, 0, 0, 0, 0))
                    _ = withUnsafePointer(to: &a) { p in p.withMemoryRebound(to: sockaddr.self, capacity: 1) { sendto(s, pregunta, pregunta.count, 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
                    if i % 32 == 31 { usleep(4000) }
                }
            }
            var p = pollfd(fd: s, events: Int16(POLLIN), revents: 0)
            guard poll(&p, 1, 100) > 0 else { continue }
            var b = [UInt8](repeating: 0, count: 2048), de = sockaddr_in(), largo = socklen_t(MemoryLayout<sockaddr_in>.size)
            let n = withUnsafeMutablePointer(to: &de) { q in q.withMemoryRebound(to: sockaddr.self, capacity: 1) { recvfrom(s, &b, b.count, 0, $0, &largo) } }
            guard n > 0, let j = (try? JSONSerialization.jsonObject(with: Data(b[0..<n]))) as? [String: Any], j["nidus"] as? String == hex(reto),
                  let suya = j["huella"] as? String, huella == nil || huella == suya, let suPuerto = j["puerto"] as? Int else { continue }
            let x = Pc(direccion: direccion("\(String(cString: inet_ntoa(de.sin_addr))):\(suPuerto)"), nombre: limpio(j["nombre"] as? String ?? "", 40), huella: suya)
            if !x.direccion.isEmpty, !hallados.contains(where: { $0.direccion == x.direccion }) { hallados.append(x) }
            if huella != nil, !hallados.isEmpty { break }
        }
        return hallados
    }

    /// iPhone no deja preguntar «a todos» sin un permiso especial de Apple: se pregunta equipo por equipo a los de la wifi (1.022 como mucho), con el último PC el primero.
    private static func vecinos(_ ultima: String) -> [UInt32] {
        var l = [UInt32](), pista = addrinfo(), hallado: UnsafeMutablePointer<addrinfo>?
        pista.ai_family = AF_INET
        if let nombre = ultima.split(separator: ":").first, getaddrinfo(String(nombre), nil, &pista, &hallado) == 0, let h = hallado {
            h.pointee.ai_addr.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { l.append(UInt32(bigEndian: $0.pointee.sin_addr.s_addr)) }
            freeaddrinfo(h)
        }
        var lista: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&lista) == 0 else { return l }
        defer { freeifaddrs(lista) }
        for i in sequence(first: lista, next: { $0?.pointee.ifa_next }) {
            guard let i = i?.pointee, i.ifa_flags & UInt32(IFF_UP) != 0, String(cString: i.ifa_name).hasPrefix("en"), let a = i.ifa_addr, let m = i.ifa_netmask, a.pointee.sa_family == UInt8(AF_INET) else { continue }
            func numero(_ p: UnsafeMutablePointer<sockaddr>) -> UInt32 { p.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) } }
            let yo = numero(a), mascara = max(numero(m), 0xffff_fc00)
            guard ~mascara > 1 else { continue }
            l += (1..<(~mascara)).map { (yo & mascara) + $0 }.filter { $0 != yo }
        }
        return l
    }

    /// Si el router le ha dado otra dirección al PC, la encuentra, comprueba que es él y la guarda.
    static func reencontrar() async -> Bool {
        for x in await buscar(Datos.direccion, huella: Datos.huella, segundos: 3) where (try? await pedir(x.direccion, "/estilo.css", huella: Datos.huella)) != nil {
            Datos.direccion = x.direccion
            return true
        }
        return false
    }
}
