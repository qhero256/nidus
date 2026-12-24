import Foundation

/// La lógica de la app de iPhone, sin iPhone: swiftc ios/Nidus/{Ritmo,Red,Datos,Textos}.swift tests/iphone.swift -o prueba && ./prueba tests/apps.json
@main enum Prueba {
    static func main() throws {
        let j = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))) as! [String: Any]
        var bien = 0, mal = 0
        func mira(_ caso: [Any], _ sale: AnyHashable) {
            if sale == caso.last as! AnyHashable { bien += 1 } else { mal += 1; print("✗ \(caso): sale \(sale)") }
        }
        for c in j["banner"] as! [[Any]] { mira(c, Ritmo.banner(c[0] as! String, teclado: c[1] as! Bool, alto: c[2] as! Int)) }
        for c in j["completo"] as! [[Any]] {
            mira(c, Ritmo.completo(de: c[0] as! String, a: c[1] as! String, uso: c[2] as! Int, cambios: c[3] as! Int, desdeUltimo: c[4] as! Int, hoy: c[5] as! Int))
        }
        for c in j["direccion"] as! [[Any]] { mira(c, Red.direccion(c[0] as! String)) }
        for c in j["sello"] as! [[Any]] { mira(c, Red.sello(Red.derivada(c[0] as! String), c[1] as! String, c[2] as! String, c[3] as! String)) }
        print("\(bien) casos bien, \(mal) mal")
        exit(mal == 0 && bien > 40 ? 0 : 1)
    }
}
