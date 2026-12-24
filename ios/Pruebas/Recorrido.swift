import XCTest

/// La app entera contra un Nidus de verdad en el mismo Mac (tests/apps.py pc). La dirección y código llegan por el entorno: TEST_RUNNER_NIDUS_DIRECCION y TEST_RUNNER_NIDUS_CODIGO.
final class Recorrido: XCTestCase {
    private let app = XCUIApplication()
    private var entorno: [String: String] { ProcessInfo.processInfo.environment }
    private var pagina: XCUIElement { app.webViews.containing(.link, identifier: "Ajustes").firstMatch }

    override func setUp() {
        continueAfterFailure = false
        app.launchArguments = ["-AppleLanguages", "(es)", "-AppleLocale", "es_ES"]
    }

    private func foto(_ nombre: String) {
        let a = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        a.name = nombre
        a.lifetime = .keepAlways
        add(a)
    }

    private func esta(_ e: XCUIElement, _ que: String, _ dura: Double = 40) {
        if !e.waitForExistence(timeout: dura) {
            foto("fallo")
            print(app.debugDescription)
            XCTFail("No llega: \(que)")
        }
    }

    private func ve(_ seccion: String) {
        let e = pagina.links.matching(NSPredicate(format: "label BEGINSWITH %@", seccion)).firstMatch
        esta(e, "«\(seccion)» en el menú")
        e.tap()
        Thread.sleep(forTimeInterval: 1.2)
    }

    func testRecorrido() throws {
        let donde = try XCTUnwrap(entorno["NIDUS_DIRECCION"]), codigo = try XCTUnwrap(entorno["NIDUS_CODIGO"]), anuncios = entorno["NIDUS_ANUNCIOS"] == "1"
        app.launch()
        esta(app.buttons["Vincular"], "la pantalla de vincular")
        foto("01-abierta")

        // una dirección de internet no se admite, ni en un enlace ni escrita, aunque el código sea bueno
        app.open(try XCTUnwrap(URL(string: "nidus://vincular?d=8.8.8.8:8767&c=\(codigo)")))
        let casilla = app.textFields["Dirección del PC"]
        esta(casilla, "la pantalla de vincular")
        XCTAssertFalse((casilla.value as? String ?? "").contains("8.8.8.8"), "la dirección del enlace no se acepta")
        casilla.tap()
        casilla.typeText("8.8.8.8:8767\n")          // si la app ya encontró sola el PC, se añade a su dirección: tampoco vale
        app.buttons["Vincular"].tap()
        esta(app.staticTexts["error"], "el aviso de dirección no válida")
        foto("02-direccion-mala")

        app.open(try XCTUnwrap(URL(string: "nidus://vincular?d=\(donde)&c=\(codigo)")))
        Thread.sleep(forTimeInterval: 1)
        foto("03-vincular")
        app.buttons["Vincular"].tap()
        esta(pagina, "la ventana del PC", 60)
        foto("04-inicio")
        if anuncios { Thread.sleep(forTimeInterval: 15) }

        ve("Chat")
        let sin = pagina.frame.minY
        foto("05-chat")
        ve("Ajustes")
        let con = pagina.frame.minY
        foto("06-ajustes")
        XCTAssertEqual(con > sin + 30, anuncios, "banner arriba solo si hay códigos, y nunca en el chat (\(sin), \(con))")
        XCTAssertTrue(app.webViews.staticTexts["Privacidad de los anuncios"].firstMatch.exists)
        XCTAssertFalse(app.webViews.staticTexts["Hay una versión nueva de la app"].firstMatch.exists)

        ve("Inicio")
        XCTAssertTrue(pagina.isHittable, "sin anuncio a pantalla completa recién abierta")
        let apoyar = app.webViews.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'apoyar' OR label CONTAINS[c] 'donar'")).firstMatch
        esta(apoyar, "el botón de donar")
        apoyar.tap()
        Thread.sleep(forTimeInterval: 1)
        foto("07-apoyar")
        app.terminate()                 // y de paso: al abrirla otra vez entra sola, con la llave guardada
        app.launch()
        esta(pagina, "la ventana del PC al abrir la app otra vez", 60)
        foto("08-otra-vez")

        // el archivo que ofrece el PC (tests/apps.py archivo)
        ve("Enviar")
        let bajar = app.webViews.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'bajar'")).firstMatch
        esta(bajar, "el archivo que ofrece el PC", 60)
        foto("09-oferta")
        bajar.tap()
        let hoja = app.descendants(matching: .any).matching(NSPredicate(format: "identifier IN {'ActivityListView', 'UIActivityContentView'} OR label CONTAINS[c] 'Guardar en Archivos'")).firstMatch
        esta(hoja, "la hoja de compartir con el archivo ya bajado", 90)
        foto("10-bajado")
        app.terminate()
        app.launch()
        esta(pagina, "la ventana del PC", 60)

        if anuncios {
            for s in ["Chat", "Actividad", "Ajustes", "Chat", "Actividad"] {        // el límite de verdad: 3 minutos de uso y 6 cambios de sección
                ve(s)
                Thread.sleep(forTimeInterval: 38)
            }
            ve("Inicio")
            Thread.sleep(forTimeInterval: 4)
            foto("11-completo")
            print(app.debugDescription)
            let tapado = pagina.links["Ajustes"]
            XCTAssertFalse(tapado.exists && tapado.isHittable, "anuncio a pantalla completa al volver a Inicio tras usarla de verdad")
            app.terminate()
            app.launch()
            esta(pagina, "la ventana del PC", 60)
        }

        ve("Ajustes")
        let quitar = app.webViews.buttons["Desvincular"].firstMatch
        esta(quitar, "«Desvincular»")
        quitar.tap()
        Thread.sleep(forTimeInterval: 1)
        foto("12-desvincular")
        app.webViews.buttons.matching(identifier: "Desvincular").allElementsBoundByIndex.last?.tap()
        esta(app.buttons["Vincular"], "la pantalla de vincular, ya desvinculada")
        foto("13-desvinculada")
    }
}
