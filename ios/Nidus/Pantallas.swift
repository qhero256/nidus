import SwiftUI

/// Las pantallas propias de la app: vincular y las de cuando el PC no está. Lo demás es la ventana del PC.
struct Pantalla<Dentro: View>: View {
    let titulo: String, explicacion: String
    @ViewBuilder let dentro: Dentro

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Image("Icono").resizable().frame(width: 72, height: 72).accessibilityHidden(true)
                Text(titulo).font(.title.bold()).accessibilityAddTraits(.isHeader)
                Text(explicacion).foregroundStyle(.secondary)
                dentro
            }
            .frame(maxWidth: 460, alignment: .leading).padding(24).frame(maxWidth: .infinity)
        }
        .background(Color("Fondo")).scrollDismissesKeyboard(.interactively).tint(Color("Verde"))
    }
}

struct Boton: View {
    let texto: String
    var primario = false
    let accion: () -> Void
    init(_ texto: String, primario: Bool = false, _ accion: @escaping () -> Void) { self.texto = texto; self.primario = primario; self.accion = accion }

    var body: some View {
        let b = Button(action: accion) { Text(texto).fontWeight(.semibold).frame(maxWidth: .infinity, minHeight: 34) }
        if primario { b.buttonStyle(.borderedProminent) } else { b.buttonStyle(.bordered) }
    }
}

struct Vincular: View {
    @State var direccion: String
    @State var codigo: String
    let aviso: String?
    let abrir: () -> Void
    @State private var nombre = Datos.nombre.isEmpty ? (UIDevice.current.userInterfaceIdiom == .pad ? t("Mi iPad") : t("Mi iPhone")) : Datos.nombre
    @State private var hallados = [Pc]()
    @State private var buscando = true
    @State private var ocupado = false
    @State private var error = ""

    init(direccion: String, codigo: String, aviso: String?, abrir: @escaping () -> Void) {
        _direccion = State(initialValue: direccion)
        _codigo = State(initialValue: codigo)
        self.aviso = aviso
        self.abrir = abrir
    }

    var body: some View {
        Pantalla(titulo: t("Vincula este móvil"), explicacion: aviso ?? t("En el PC, abre Nidus y entra en «Tu móvil». Pulsa «Vincular un móvil» y escribe aquí lo que sale. Los dos tenéis que estar en la misma wifi.")) {
            campo(t("Dirección del PC"), "192.168.1.20:8767", $direccion).keyboardType(.URL)
            if hallados.isEmpty {
                Text(buscando ? t("Buscando tu PC en esta wifi…") : t("No aparece ninguno: escribe la dirección que se ve en el PC. Si iPhone pregunta por la red local, di que sí (Ajustes → Privacidad → Red local)."))
                    .font(.footnote).foregroundStyle(.secondary)
            }
            ForEach(hallados, id: \.self) { x in Boton("\(x.nombre.isEmpty ? "PC" : x.nombre) · \(x.direccion)") { direccion = x.direccion } }
            campo(t("Código"), "abcd-efgh-jkmn", $codigo).fontDesign(.monospaced)
            campo(t("Nombre de este móvil"), t("Mi iPhone"), $nombre)
            Boton(ocupado ? t("Vinculando…") : t("Vincular"), primario: true) { Task { await vincular() } }.disabled(ocupado).padding(.top, 6)
            if !error.isEmpty { Text(error).foregroundStyle(.red).accessibilityIdentifier("error") }
            if Datos.vinculado { Boton(t("Volver a «{0}»", Datos.pc), abrir) }
            Boton(t("Reportar un error")) { UIApplication.shared.open(URL(string: "https://qhero.net/contactanos/")!) }
            Text(t("Hazlo en la wifi de tu casa o en una de confianza.") + " © 2026 Qhero · qhero.net").font(.footnote).foregroundStyle(.secondary)
        }
        .task {         // se para sola al salir de esta pantalla
            guard direccion.isEmpty else { return }
            while !Task.isCancelled {
                hallados = await Red.buscar(Datos.direccion, huella: nil, segundos: 2.5)
                buscando = false
                if hallados.count == 1, direccion.isEmpty { direccion = hallados[0].direccion }
                try? await Task.sleep(for: .seconds(hallados.isEmpty ? 3 : 20))
            }
        }
    }

    private func campo(_ titulo: String, _ pista: String, _ valor: Binding<String>) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(titulo).font(.footnote).accessibilityHidden(true)
            TextField(pista, text: valor).textFieldStyle(.roundedBorder).autocorrectionDisabled().textInputAutocapitalization(.never).accessibilityLabel(titulo)
        }
    }

    private func vincular() async {
        let donde = Red.direccion(direccion), suyo = Red.limpio(nombre, 40)
        guard !donde.isEmpty else { return error = t("Escribe la dirección que se ve en el PC, por ejemplo 192.168.1.20:8767.") }
        ocupado = true
        error = ""
        do {
            try await Red.vincular(donde, codigo: codigo, nombre: suyo.isEmpty ? t("Mi iPhone") : suyo)
            abrir()
        } catch let e as Fallo {
            error = e.mensaje
        } catch {
            self.error = t("No llego a ese PC. Mira la dirección, que Nidus esté abierto y que los dos estéis en la misma wifi. En Windows, además, que el cortafuegos deje pasar a Nidus.")
        }
        ocupado = false
    }
}

struct SinPc: View {
    let abrir: () -> Void, otro: () -> Void
    @State private var nota = t("Buscándolo en la red…")

    init(abrir: @escaping () -> Void, otro: @escaping () -> Void) { self.abrir = abrir; self.otro = otro }

    var body: some View {
        Pantalla(titulo: t("No llego a tu PC"), explicacion: t("Mira que «{0}» esté encendido, con Nidus abierto, y que los dos estéis en la misma wifi (o en tu VPN).", Datos.pc)) {
            Text(nota).foregroundStyle(.secondary)
            Boton(t("Probar otra vez"), primario: true, abrir)
            Boton(t("Vincular con otro PC"), otro)
        }
        .task {         // al volver la wifi o encenderse el PC, se abre sola
            while !Task.isCancelled {
                if await Red.reencontrar() { return Task.isCancelled ? () : abrir() }
                nota = t("No aparece en esta red. Sigo buscando…")
                try? await Task.sleep(for: .seconds(5))
            }
        }
    }
}
