import Foundation

/// t("Volver a «{0}»", pc): el texto en el idioma del iPhone. En el código van en español; los traduce herramientas/apps/ y los trae XX.lproj/Localizable.strings.
func t(_ es: String, _ datos: Any...) -> String {
    let s = Bundle.main.localizedString(forKey: es, value: es, table: nil)
    guard !datos.isEmpty else { return s }
    // cada dato va aislado: en árabe, un nombre en letras latinas no se mezcla con la frase
    let derecha = NSLocale.characterDirection(forLanguage: Bundle.main.preferredLocalizations.first ?? "es") == .rightToLeft
    var sale = "", queda = Substring(s)
    while let r = queda.range(of: "\\{[0-9]\\}", options: .regularExpression) {
        let i = Int(queda[r].dropFirst().dropLast()) ?? 0, d = i < datos.count ? "\(datos[i])" : String(queda[r])
        sale += queda[..<r.lowerBound] + (derecha ? "\u{2068}\(d)\u{2069}" : d)
        queda = queda[r.upperBound...]
    }
    return sale + queda
}
