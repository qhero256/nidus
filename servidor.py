"""Nidus · servidor de la ventana (solo 127.0.0.1) y su API JSON.

Seguridad: escucha solo en este equipo, comprueba la cabecera Host (contra DNS rebinding)
y exige la llave de la ventana en la cabecera X-Nidus (una web ajena no puede añadirla sin permiso CORS, y otro usuario de
este PC no la tiene).
"""
import hmac
import json
import os
import secrets
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bluetooth
import canal
import chat
import directorio
import escritorio
import idiomas
import sistema
from localsend import leer_cuerpo, vaciar
from motor import RcError, clasificar

WEB = (sistema.APP_DIR / "web").resolve()
TIPOS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".js": "application/javascript; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg"}
# Ninguna web puede meter la ventana en un marco (clickjacking) ni cargar código ajeno en ella.
CABECERAS = {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
             "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
             "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


DIA = 86400


def toca_donacion(d, ahora, protegiendo):
    """¿Se enseña sola la ventana de donaciones? Nunca antes de tener una copia hecha; como mucho una vez al día y, si se
    marcó «No mostrar más», una vez al mes. El botón «Apoyar» está siempre."""
    return bool(protegiendo) and ahora - d.get("visto", 0) >= DIA * (30 if d.get("callada") else 1)


def listar_local(ruta, ocultos=False):
    if not ruta:
        return {"ruta": "", "padre": None, "items": [{"nombre": r["nombre"], "ruta": r["ruta"], "dir": True} for r in sistema.raices()]}
    p = os.path.abspath(ruta)
    items = []
    with os.scandir(p) as it:
        for e in it:
            if e.name.startswith(".") and not ocultos:
                continue
            try:
                d = e.is_dir()
                items.append({"nombre": e.name, "ruta": e.path, "dir": d, "tam": None if d else e.stat().st_size})
            except OSError:
                continue
    items.sort(key=lambda x: (not x["dir"], x["nombre"].lower()))
    padre = os.path.dirname(p)
    return {"ruta": p, "padre": "" if padre == p else padre, "items": items[:2000]}


class App:
    """Une el motor de respaldo, la red local (LocalSend) y Nidus Conecta (internet)."""

    def __init__(self, motor, ls, conecta):
        import movil                # aquí: movil.py se apoya en este módulo
        self.motor, self.ls, self.conecta = motor, ls, conecta
        self.version = sistema.version()
        if not motor.cfg.get("panel"):      # la llave de la ventana: sin ella, otro usuario de este PC no maneja Nidus
            motor.cfg["panel"] = secrets.token_urlsafe(32)
            motor.guardar()
        self.pases = {}
        self.terminar = self.quitar_icono = lambda: None      # los pone nidus.py
        self.puerta = ls.puerta = canal.Puerta(lambda: conecta.semilla)
        self.chat = chat.Chat(motor.cfg["chat"], motor.guardar, ls, conecta, self.puerta, motor.datos / "chat.db")
        self.escritorio = escritorio.Escritorio(motor.cfg["escritorio"], motor.guardar, self.chat, self.puerta, conecta)
        self.movil = movil.Movil(self, motor.cfg["movil"], motor.guardar)

    def pase(self):
        """La dirección de la ventana se ve en la lista de procesos: lleva un pase de un uso y un minuto, no la llave."""
        ahora = time.time()
        self.pases = {p: t for p, t in self.pases.items() if t > ahora}
        nuevo = secrets.token_urlsafe(18)
        self.pases[nuevo] = ahora + 60
        return {"pase": nuevo}

    def entrar(self, pase):
        if self.pases.pop(str(pase), 0) < time.time():
            raise ValueError("Abre Nidus desde su icono.")
        return {"llave": self.motor.cfg["panel"]}

    def salir(self):
        """Lo piden los lanzadores (--cerrar, --desinstalar). Con el número de proceso saben cuándo ha terminado."""
        self.terminar()
        return {"pid": os.getpid()}

    def destinos(self, lan):
        """Una sola lista: contactos (internet o, si están cerca, red local) + equipos de la red."""
        cerca = {d["huella"]: d for d in lan}
        out = []
        for c in self.conecta.cfg["contactos"]:
            d = cerca.pop(c.get("huella") or "-", None)
            d = d if d and d["protocolo"] == "https" else None      # sin su certificado no se puede saber si es él
            out.append({"id": "c:" + c["codigo"], "nombre": c["nombre"], "via": "red" if d else "internet",
                        "tipo": d["tipo"] if d else "desktop", "contacto": True, "codigo": c["codigo"],
                        "usuario": directorio.usuario("", c["numero"]) if c.get("numero") else "", "verificado": c.get("verificado", False)})
        out += [{"id": "r:" + d["huella"], "nombre": d["alias"], "via": "red", "tipo": d["tipo"], "modelo": d["modelo"],
                 "contacto": False, "cifrado": d["protocolo"] == "https"} for d in cerca.values()]
        return out

    def equipo(self, destino):
        return destino[2:] if destino.startswith("r:") else self.conecta.destino(destino[2:])

    def estado(self):
        e = self.motor.estado()
        env = self.ls.estado()
        e["donacion"] = {"toca": toca_donacion(self.motor.cfg["donacion"], time.time(),
                                               any(t.get("ultimo_ok") for t in e["trabajos"])),
                         "callada": bool(self.motor.cfg["donacion"].get("callada"))}
        e.update(tareas=self.motor.estado_tareas(), enviar=env, conecta=self.conecta.estado_ui(),
                 destinos=self.destinos(env["dispositivos"]), ftp=self.motor.estado_ftp(),
                 autoarranque=sistema.autoarranque_activo(), version=self.version, carpeta=str(sistema.APP_DIR), chat=self.chat.estado(),
                 escritorio=self.escritorio.estado(), movil=self.movil.estado())
        return e

    def donacion(self, b):
        self.motor.cfg["donacion"] = {"visto": time.time(), "callada": bool(b.get("callar"))}
        self.motor.guardar()

    def ajustes(self, b):
        c = self.motor.cfg
        if "equipo" in b:
            e = b["equipo"].strip(" /")
            if not e:
                raise ValueError("Escribe un nombre para la carpeta de este PC en la nube.")
            c["equipo"] = e
        if "excluir" in b:
            self.motor.fijar_excluir(b["excluir"])
        if "revision_horas" in b:
            c["revision_horas"] = max(1, min(168, int(b["revision_horas"])))
        if b.get("idioma") in ("auto", *idiomas.IDIOMAS):
            c["idioma"] = b["idioma"]
            idiomas.poner(c["idioma"])
        self.motor.guardar()


def _fuera(a, b, _):
    """Bloquear o quitar a alguien del chat también lo echa del escritorio remoto."""
    if b.get("si", True):
        a.escritorio.expulsar(b["clave"])


def _abrir(a, b):
    r = str(b.get("ruta", ""))
    if r and r == str(a.ls.cfg.get("carpeta")):
        os.makedirs(r, exist_ok=True)      # la de recibidos no existe hasta que llega algo
    if not (r.startswith(("http://", "https://")) or os.path.exists(r)):
        raise ValueError("Ruta no válida")
    sistema.abrir(r)


g = lambda q, k, d="": q.get(k, [d])[0]  # noqa: E731
RUTAS = {
    ("GET", "ping"): lambda a, q, b: {"app": "nidus"},
    ("POST", "salir"): lambda a, q, b: a.salir(),
    ("POST", "motor/reintentar"): lambda a, q, b: a.motor.reintentar_motor(),
    ("GET", "estado"): lambda a, q, b: a.estado(),
    ("GET", "local"): lambda a, q, b: listar_local(g(q, "ruta"), g(q, "ocultos") == "1"),
    ("GET", "nubes"): lambda a, q, b: {"nubes": a.motor.nubes()},
    ("GET", "tipos"): lambda a, q, b: {"tipos": a.motor.tipos()},
    ("GET", "nube/ls"): lambda a, q, b: {"items": a.motor.listar_nube(g(q, "nube"), g(q, "ruta"))},
    ("GET", "ajustes"): lambda a, q, b: {k: a.motor.cfg[k] for k in ("equipo", "excluir", "revision_horas", "velocidad", "idioma")} | {"idiomas": idiomas.IDIOMAS},
    ("POST", "seleccion/plan"): lambda a, q, b: {"grupos": a.motor.planificar_seleccion(b["items"], b.get("nube"), bool(b.get("aparte")))},
    ("POST", "analizar"): lambda a, q, b: {"id": a.motor.analizar(b["origen"], b.get("solo") or [], b["nube"], b["espejo"])},
    ("POST", "analizar/cancelar"): lambda a, q, b: a.motor.cancelar_analisis(b["id"]),
    ("POST", "trabajo/crear"): lambda a, q, b: a.motor.crear_trabajo(b["origen"], b["nube"], b.get("espejo", ""),
                                                                     b.get("historial", ""), b.get("solo") or []),
    ("POST", "trabajo/quitar"): lambda a, q, b: a.motor.quitar_trabajo(b["id"]),
    ("POST", "trabajo/revisar"): lambda a, q, b: a.motor.revisar_ya(b.get("id")),
    ("POST", "trabajo/seguir"): lambda a, q, b: a.motor.seguir_ya(b.get("id")),
    ("POST", "trabajo/montar"): lambda a, q, b: a.motor.montar(b["id"]),
    ("GET", "omitidos"): lambda a, q, b: {"lista": a.motor.omitidos()},
    ("POST", "problema/reintentar"): lambda a, q, b: a.motor.reintentar(b.get("ruta"), b.get("clase")),
    ("POST", "problema/rescatar"): lambda a, q, b: a.motor.rescatar(b["ruta"]),
    ("POST", "problema/admin"): lambda a, q, b: a.motor.copiar_admin(b["ruta"]),
    ("POST", "problema/descartar"): lambda a, q, b: a.motor.descartar_problema(b["ruta"]),
    ("POST", "vigilancia/ampliar"): lambda a, q, b: a.motor.ampliar_vigilancia(),
    ("POST", "pausa"): lambda a, q, b: a.motor.pausar(float(b.get("minutos", 0))),
    ("POST", "velocidad"): lambda a, q, b: a.motor.velocidad(b["nombre"]),
    ("POST", "nube/conectar"): lambda a, q, b: a.motor.conectar(b["nombre"], b["tipo"], b.get("params"), bool(b.get("oauth"))),
    ("POST", "nube/reconectar"): lambda a, q, b: a.motor.reconectar(b["nombre"]),
    ("POST", "nube/clave"): lambda a, q, b: a.motor.cambiar_clave(b["nombre"], b.get("id"), b.get("secreto")),
    ("POST", "nube/cancelar"): lambda a, q, b: a.motor.cancelar_autorizacion(),
    ("POST", "nube/quitar"): lambda a, q, b: a.motor.quitar_nube(b["nombre"], bool(b.get("sin_clave"))),
    ("POST", "pase"): lambda a, q, b: a.pase(),
    ("POST", "entrar"): lambda a, q, b: a.entrar(b.get("pase")),
    ("POST", "nube/cifrar"): lambda a, q, b: a.motor.cifrar(b["nombre"], b["base"], str(b.get("clave") or ""), str(b.get("sal") or "")),
    ("POST", "nube/ver-clave"): lambda a, q, b: {"clave": a.motor.clave_de(b["nombre"])},
    ("POST", "nube/combinar"): lambda a, q, b: a.motor.combinar(b["nombre"], b["partes"]),
    ("POST", "nube/ampliar"): lambda a, q, b: a.motor.ampliar(b["nombre"], b["otra"]),
    ("POST", "nube/espacio"): lambda a, q, b: a.motor.medir_espacio(b["nombre"]),
    ("POST", "restaurar"): lambda a, q, b: {"id": a.motor.restaurar(b["nube"], b.get("ruta", ""), b["destino"])},
    ("GET", "nube/copias"): lambda a, q, b: {"copias": a.motor.copias(g(q, "nube"))},
    ("POST", "traer"): lambda a, q, b: a.motor.traer(b["nube"], b["espejo"], b["historial"], b["destino"]),
    ("POST", "traer/dejar"): lambda a, q, b: a.motor.dejar_de_traer(),
    ("POST", "descargar"): lambda a, q, b: {"id": a.motor.descargar(b["nube"], b["ruta"], bool(b.get("dir")), b["destino"])},
    ("POST", "subir"): lambda a, q, b: {"id": a.motor.subir(b["local"], b["nube"], b.get("ruta", ""))},
    ("POST", "tarea/cancelar"): lambda a, q, b: a.motor.cancelar_tarea(b["id"]),
    ("POST", "ajustes"): lambda a, q, b: a.ajustes(b),
    ("POST", "donacion"): lambda a, q, b: a.donacion(b),
    ("POST", "autoarranque"): lambda a, q, b: {"activo": sistema.fijar_autoarranque(bool(b["activar"]))},
    ("POST", "abrir"): lambda a, q, b: _abrir(a, b),
    ("POST", "ftp"): lambda a, q, b: a.motor.ftp(bool(b["activar"]), b.get("carpeta"), b.get("puerto"), b.get("solo_lectura"), b.get("cifrado", True)),
    ("POST", "enviar/buscar"): lambda a, q, b: a.ls.anunciar(),
    ("POST", "enviar/responder"): lambda a, q, b: a.ls.responder(b["sesion"], bool(b["aceptar"])),
    ("POST", "enviar/preparar"): lambda a, q, b: a.ls.preparar_envio(a.equipo(b["destino"]), b["archivos"]),
    ("POST", "enviar/texto"): lambda a, q, b: a.ls.enviar_texto(a.equipo(b["destino"]), b["texto"]),
    ("POST", "recibir/ajustes"): lambda a, q, b: a.ls.ajustes(b.get("alias"), b.get("carpeta"), b.get("auto"), b.get("activo")),
    ("GET", "chat/estado"): lambda a, q, b: a.chat.estado(),
    ("GET", "chat/mensajes"): lambda a, q, b: a.chat.leer(g(q, "clave"), int(g(q, "antes", "0")), int(g(q, "desde", "0"))),
    ("GET", "chat/persona"): lambda a, q, b: a.chat.ficha(g(q, "clave")),
    ("GET", "chat/imagen"): lambda a, q, b: a.chat.imagen(g(q, "clave"), g(q, "id")),
    ("GET", "chat/bluetooth"): lambda a, q, b: {"equipos": bluetooth.emparejados()},
    ("POST", "chat/iniciar"): lambda a, q, b: {"clave": a.chat.iniciar_con(b["destino"])},
    ("POST", "chat/enviar"): lambda a, q, b: {"id": a.chat.enviar(b["clave"], b["texto"])},
    ("POST", "chat/archivo"): lambda a, q, b: {"id": a.chat.ofrecer(b["clave"], b["ruta"])},
    ("POST", "chat/descargar"): lambda a, q, b: a.chat.descargar(b["clave"], b["id"]),
    ("POST", "chat/parar"): lambda a, q, b: a.chat.parar(b["clave"], b["id"]),
    ("POST", "chat/visto"): lambda a, q, b: a.chat.visto(b["clave"]),
    ("POST", "chat/escribiendo"): lambda a, q, b: a.chat.escribiendo(b["clave"]),
    ("POST", "chat/borrar"): lambda a, q, b: a.chat.borrar(b["clave"], b.get("id", ""), bool(b.get("todos"))),
    ("POST", "chat/aceptar"): lambda a, q, b: a.chat.aceptar(b["clave"], bool(b["si"])),
    ("POST", "chat/bloquear"): lambda a, q, b: _fuera(a, b, a.chat.bloquear(b["clave"], bool(b["si"]))),
    ("POST", "chat/quitar"): lambda a, q, b: _fuera(a, b, a.chat.quitar(b["clave"])),
    ("GET", "escritorio/flujo"): lambda a, q, b: a.escritorio.flujo(g(q, "id")),
    ("POST", "escritorio/conectar"): lambda a, q, b: a.escritorio.conectar(b["clave"], str(b["contra"]), bool(b.get("control", True))),
    ("POST", "escritorio/orden"): lambda a, q, b: a.escritorio.orden(b),
    ("POST", "escritorio/cerrar"): lambda a, q, b: a.escritorio.cerrar_visor(b["id"]),
    ("POST", "escritorio/ajustes"): lambda a, q, b: a.escritorio.ajustes(b),
    ("POST", "escritorio/clave"): lambda a, q, b: a.escritorio.otra_clave() if b.get("otra") else a.escritorio.fijar_clave(str(b["propia"])),
    ("POST", "escritorio/responder"): lambda a, q, b: a.escritorio.responder(b["id"], b["permiso"]),
    ("POST", "escritorio/cortar"): lambda a, q, b: a.escritorio.cortar(),
    ("POST", "chat/persona"): lambda a, q, b: a.chat.cambiar(b["clave"], b.get("nombre"), b.get("comprobada")),
    ("POST", "chat/ajustes"): lambda a, q, b: a.chat.ajustes(b),
    ("POST", "movil/activar"): lambda a, q, b: a.movil.activar(bool(b["activar"])),
    ("POST", "movil/codigo"): lambda a, q, b: a.movil.olvidar_codigo() if b.get("olvidar") else a.movil.nuevo_codigo(),
    ("POST", "movil/quitar"): lambda a, q, b: a.movil.quitar(b["id"]),
    ("POST", "movil/ofrecer"): lambda a, q, b: a.movil.ofrecer(b["id"], b.get("rutas") or [], str(b.get("texto", ""))),
    ("POST", "conecta/activar"): lambda a, q, b: a.conecta.activar(bool(b["activar"])),
    ("POST", "conecta/contacto"): lambda a, q, b: a.conecta.contacto(b.get("nombre"), b.get("entrada") or b.get("codigo"),
                                                                      bool(b.get("quitar"))),
    ("POST", "conecta/nombre"): lambda a, q, b: a.conecta.nombre_publico(b.get("nombre", "")),
    ("POST", "conecta/numero-nuevo"): lambda a, q, b: {"usuario": a.conecta.cambiar_numero()},
    ("POST", "conecta/compartir"): lambda a, q, b: {"token": a.conecta.compartir(b["ruta"])},
    ("POST", "conecta/dejar"): lambda a, q, b: a.conecta.dejar_de_compartir(b["token"]),
    ("POST", "conecta/descargar"): lambda a, q, b: {"id": a.conecta.descargar_enlace(b["enlace"])},
    ("POST", "conecta/cancelar"): lambda a, q, b: a.conecta.cancelar_descarga(b["id"]),
}


SIN_LLAVE = {("GET", "/api/ping"), ("POST", "/api/entrar")}     # ¿está abierto?, y cambiar el pase por la llave


class Panel(BaseHTTPRequestHandler):
    server_version = "Nidus"

    paciencia = 10      # s para terminar de recibir lo que ya no interesa

    def log_message(self, *a):
        pass

    def finish(self):
        try:
            super().finish()
        except OSError:
            pass
        vaciar(self.request, self.paciencia)

    def end_headers(self):
        for k, v in CABECERAS.items():
            self.send_header(k, v)
        super().end_headers()

    def _permitido(self, api):
        puerto = self.server.server_port
        if self.headers.get("Host", "") not in (f"127.0.0.1:{puerto}", f"localhost:{puerto}"):
            return False
        ficha = self.headers.get("X-Nidus", "")
        return (not api or hmac.compare_digest(ficha.encode(), self.server.app.motor.cfg["panel"].encode())
                or bool(ficha) and (self.command, self.path) in SIN_LLAVE)

    def _json(self, datos, codigo=200):
        cuerpo = json.dumps(idiomas.salida(datos), ensure_ascii=False).encode("utf-8", "replace")     # un nombre raro no deja la ventana sin datos
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _bytes(self, tipo, datos):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(datos)

    def _flujo(self, trozos):
        """Respuesta sin fin conocido (el escritorio remoto): acaba cuando se cierra la conexión."""
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            for t in trozos:
                self.wfile.write(t)
        except OSError:
            pass        # cerraron la ventana
        finally:
            trozos.close()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        api = u.path.startswith("/api/")
        if not self._permitido(api):
            return self.send_error(403)
        if api:
            return self._api("GET", u.path[5:], urllib.parse.parse_qs(u.query), {})
        f = (WEB / (u.path.lstrip("/") or "index.html")).resolve()
        if f.parent != WEB or not f.is_file():
            return self.send_error(404)
        datos = idiomas.pagina(f.name) if f.suffix in (".html", ".js") else f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TIPOS.get(f.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(datos)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not self._permitido(True):
            return self.send_error(403)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/api/enviar/archivo":   # el archivo pasa en flujo, sin escribirse en disco
            try:
                self.server.app.ls.enviar_archivo(g(q, "sesion"), g(q, "id"), leer_cuerpo(self),
                                                  int(self.headers.get("Content-Length") or 0))
                return self._json({"ok": True})
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)}, 502)
        if u.path == "/api/chat/subir":   # soltado en la ventana, pegado o desde el móvil: pasa por el disco una vez
            try:
                return self._json({"id": self.server.app.chat.subir(g(q, "clave"), g(q, "nombre"), leer_cuerpo(self))})
            except (ValueError, OSError) as e:
                return self._json({"error": str(e)}, 400)
        try:
            cuerpo = json.loads(b"".join(leer_cuerpo(self, 2 * 1024 * 1024)) or b"{}")
            if not isinstance(cuerpo, dict):
                raise ValueError("se esperaba un objeto")
        except (ValueError, OSError, RecursionError):
            return self._json({"error": "Petición no válida"}, 400)
        self._api("POST", u.path[5:], q, cuerpo)

    def _ruta(self, metodo, ruta):
        return RUTAS.get((metodo, ruta))

    def _api(self, metodo, ruta, q, b):
        f = self._ruta(metodo, ruta)
        if not f:
            return self._json({"error": "No existe"}, 404)
        try:
            r = f(self.server.app, q, b)
            if isinstance(r, tuple):   # (tipo, bytes)
                return self._bytes(*r)
            if hasattr(r, "__next__"):
                return self._flujo(r)
            self._json(r if isinstance(r, dict) else {"ok": True})
        except RcError as e:
            msg = str(e)
            amable = {"motor": "El motor todavía se está iniciando. Espera unos segundos.",
                      "sin_conexion": "Sin conexión con la nube. Revisa tu internet.",
                      "reconectar": "La sesión con esa nube caducó: pulsa «Reconectar»."}.get(clasificar(msg), msg)
            self._json({"error": amable}, 502)
        except (ValueError, KeyError, TypeError) as e:
            self._json({"error": str(e) or "Datos incompletos"}, 400)
        except OSError as e:
            self._json({"error": f"{e.strerror or e}"}, 500)
        except Exception as e:  # noqa: BLE001 — un fallo nuestro se apunta y se dice; nunca deja la ventana esperando
            sistema.registrar(f"panel {ruta}", e)
            self._json({"error": "Algo falló dentro de Nidus. Ya quedó apuntado: vuelve a intentarlo."}, 500)


class ServidorPanel(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not sistema.WIN   # en Windows permitiría dos Nidus a la vez


def crear(app, puerto):
    s = ServidorPanel(("127.0.0.1", puerto), Panel)
    s.app = app
    return s
