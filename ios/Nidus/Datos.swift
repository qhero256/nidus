import Foundation
import Security

/// Lo que la app guarda. La llave con la que entra en el PC, en el llavero: solo en este aparato y con él desbloqueado, nunca en una copia ni en iCloud.
enum Datos {
    enum SinLlave: Error { case noHay, cerrada }

    private static let ajustes = UserDefaults.standard
    private static let ficha: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: "net.qhero.nidus", kSecAttrAccount: "pc"]

    static var direccion: String { get { ajustes.string(forKey: "direccion") ?? "" } set { ajustes.set(newValue, forKey: "direccion") } }
    static var huella: String { ajustes.string(forKey: "huella") ?? "" }
    static var pc: String { ajustes.string(forKey: "pc") ?? t("tu PC") }
    static var nombre: String { ajustes.string(forKey: "nombre") ?? "" }
    static var vinculado: Bool { !huella.isEmpty }

    static func llave() throws -> String {
        var r: CFTypeRef?
        let e = SecItemCopyMatching(ficha.merging([kSecReturnData: true]) { a, _ in a } as CFDictionary, &r)
        guard e == errSecSuccess, let d = r as? Data, let s = String(data: d, encoding: .utf8) else { throw e == errSecItemNotFound ? SinLlave.noHay : SinLlave.cerrada }
        return s
    }

    static func vincular(direccion: String, huella: String, pc: String, nombre: String, llave: String) throws {
        SecItemDelete(ficha as CFDictionary)
        let e = SecItemAdd(ficha.merging([kSecValueData: Data(llave.utf8), kSecAttrAccessible: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]) { a, _ in a } as CFDictionary, nil)
        guard e == errSecSuccess else { throw Fallo(0, t("Este aparato no puede guardar la llave de forma segura.")) }
        for (k, v) in ["direccion": direccion, "huella": huella, "pc": pc, "nombre": nombre] { ajustes.set(v, forKey: k) }
    }

    static func olvidar() {
        SecItemDelete(ficha as CFDictionary)
        ajustes.removeObject(forKey: "huella")
    }
}
