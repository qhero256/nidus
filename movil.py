"""Nidus · móvil: la misma ventana de Nidus en el teléfono (app de Android o navegador), servida por este PC en su red.

Seguridad (es la única puerta de Nidus que da a la red con mando sobre este PC):
- Apagado de fábrica. Solo TLS 1.3 y solo para direcciones de la red de casa o de una VPN, nunca de internet.
- Cada móvil se vincula una vez con un código de un solo uso que caduca en 10 minutos y muere a los 5 fallos. Después lleva
  su propia llave, de la que aquí solo se guarda la huella; quitarlo de la lista corta en el acto lo que tenga abierto.
- La app fija la clave de este PC y la comprueba con el código, así que nadie puede ponerse en medio ni la primera vez.
- Las funciones se permiten una a una (PERMITIDAS). Un móvil perdido no puede ver claves, crear ni quitar copias o nubes,
  abrir el escritorio remoto a otros ni recorrer el disco.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import canal
import escritorio
import idiomas
import localsend
import servidor
import sistema
from localsend import guardar_flujo, leer_cuerpo, partes_seguras

PUERTO = 8767
LETRAS = "abcdefghjkmnpqrstuvwxyz23456789"     # sin las que se confunden al teclearlas
DIA = 86400
VALE = 600                  # s que dura un código (da tiempo a instalar la app)
FALLOS = 5
SIN_USO = 90 * DIA          # un móvil olvidado deja de valer
DIAS_CERT = 397             # más, y los iPhone no lo admiten
MOVILES = 10
CONEXIONES, POR_IP = 48, 16
SIN_SESION, CON_SESION = 15, 75     # s de silencio admitidos
PLAZO = 20                  # s en total para quien no está vinculado
MARGEN = 200 * 1024 * 1024  # lo que se deja libre en el disco al recibir
APK = sistema.APP_DIR / "android" / "nidus.apk"
PC = escritorio.ESTE_PC     # este PC, como destino de un envío o del escritorio remoto
PUBLICOS = {"/vincular.js": "vincular.js", "/estilo.css": "estilo.css", "/icono.svg": "icono.svg", "/icono-movil.png": "icono-movil.png"}


def version_app():
    """La de la app de Android que lleva este Nidus (0 si no la lleva)."""
    try:
        return int(json.loads(APK.with_name("apk.json").read_text())["version"]) if APK.is_file() else 0
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def limpiar(codigo):
    return re.sub(r"[^a-z0-9]", "", str(codigo).lower()[:60])


def _huella(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def _sello(k, papel, huella, reto):
    return hmac.new(k, f"{papel}|{huella}|{reto}".encode(), "sha256").hexdigest()


def _derivada(codigo):
    return hashlib.pbkdf2_hmac("sha256", codigo.encode(), b"nidus-movil", 200_000)


class Movil:
    """Los móviles vinculados y el servidor que los atiende."""

    def __init__(self, app, cfg, guardar, puerto=PUERTO):
        self.app, self.cfg, self.guardar, self.puerto = app, cfg, guardar, puerto
        app.escritorio.moviles = lambda clave: next((m["nombre"] for m in cfg["moviles"] if escritorio.clave_movil(m["id"]) == clave), "")
        self.lock = threading.RLock()
        self.srv = self.udp = self.codigo = None
        self.error = ""
        self.entregas = {}      # token → archivo listo para que lo baje un móvil
        self.contextos = {}     # ip → contexto TLS
        self.vivas = {}         # petición en marcha → id del móvil
        self.apuntado = {}      # id del móvil → la última visita que está en el disco
        self.nube_libre = threading.BoundedSemaphore(2)
        self.nombre_red = re.sub(r"[^a-z0-9-]", "-", socket.gethostname().split(".")[0].lower()).strip("-") or "nidus"

    # ---------- encender y apagar
    def iniciar(self):
        if self.cfg.get("activo"):
            self.encender()

    def activar(self, si):
        self.cfg["activo"] = bool(si)
        self.guardar()
        self.apagar()
        if si:
            self.encender()
            if self.error:
                raise ValueError(self.error)

    def encender(self):
        with self.lock:
            if self.srv:
                return
            self.error = ""
            if not self.cfg.get("clave"):
                self.cfg["clave"] = f"{secrets.randbelow(canal._n - 1) + 1:064x}"
                self.guardar()
            try:
                srv = self.srv = Servidor(self)
            except OSError as e:
                self.error = f"No se pudo abrir el puerto {self.puerto}: {e.strerror or e}."
                return
            try:
                u = self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                u.bind(("0.0.0.0", self.puerto))
                threading.Thread(target=self._responder_busqueda, args=(u,), daemon=True).start()
            except OSError:         # sin esto la app no encuentra sola al PC, pero la dirección escrita sigue valiendo
                self.udp = None
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def apagar(self):
        with self.lock:
            srv, udp, self.srv, self.udp, self.codigo = self.srv, self.udp, None, None, None
        if udp:
            try:
                udp.shutdown(socket.SHUT_RDWR)      # despierta a _responder_busqueda: cerrar no basta y el puerto seguiría ocupado
            except OSError:
                pass
            udp.close()
        if srv:
            srv.shutdown()
            srv.server_close()
        for h in list(self.vivas):
            h.cortar()

    # ---------- la clave de este PC y sus certificados
    @property
    def huella(self):
        """SHA-256 de la clave pública: lo que fija la app. No cambia al renovar el certificado."""
        d = self.cfg.get("clave")
        if not d:
            return ""
        if getattr(self, "_h", ("",))[0] != d:
            self._h = (d, hashlib.sha256(canal.spki(int(d, 16))).hexdigest())
        return self._h[1]

    def contexto(self, ip):
        """Un certificado por dirección, guardado: si cambiara en cada arranque, el teléfono volvería a avisar cada vez.
        `ip` es la de este PC en esa conexión, o "" si el móvil entró por el nombre «equipo.local»."""
        with self.lock:
            hecho, todos = self.contextos.get(ip), self.cfg.setdefault("certificados", {})
            g = todos.get(ip)
            if not g or g["hasta"] < time.time() + 30 * DIA or g.get("equipo") != self.nombre_red:
                cert = canal.certificado(int(self.cfg["clave"], 16), ip, self.nombre_red + ".local", DIAS_CERT)[0]
                g, hecho = {"cert": base64.b64encode(cert).decode(), "hasta": int(time.time()) + (DIAS_CERT - 1) * DIA, "equipo": self.nombre_red}, None
                todos.pop(ip, None)
                while len(todos) >= 8:
                    self.contextos.pop(next(iter(todos)), None)
                    todos.pop(next(iter(todos)))
                todos[ip] = g
                self.guardar()
            if not hecho:
                hecho = canal.contexto_con(ssl.DER_cert_to_PEM_cert(base64.b64decode(g["cert"])), canal.clave_pem(int(self.cfg["clave"], 16)))
                hecho.minimum_version = ssl.TLSVersion.TLSv1_3
                hecho.sni_callback = self._por_nombre
                self.contextos[ip] = hecho
            return hecho

    def _por_nombre(self, sock, nombre, _ctx):
        if nombre and nombre.lower() == self.nombre_red + ".local":
            sock.context = self.contexto("")

    # ---------- vincular
    def nuevo_codigo(self):
        if not self.srv:
            raise ValueError("Enciende antes el acceso desde el móvil.")
        self._caducados()
        if len(self.cfg["moviles"]) >= MOVILES:
            raise ValueError(f"Ya hay {MOVILES} móviles. Quita alguno que no uses.")
        ip = sistema.ip_local()
        if ip.startswith("127."):
            raise ValueError("Este PC no está conectado a ninguna red. Conéctalo a la wifi o al router y prueba otra vez.")
        c = "".join(secrets.choice(LETRAS) for _ in range(12))
        url = f"https://{ip}:{self.puerto}/#v={c}"
        with self.lock:
            self.codigo = {"texto": c, "k": _derivada(c), "hasta": time.time() + VALE, "fallos": 0, "direccion": f"{ip}:{self.puerto}", "qr": qr(url)}

    def olvidar_codigo(self):
        self.codigo = None

    def vincular(self, b, viejo=None):
        """El navegador manda el código. La app, solo la prueba de que lo sabe, atada a la clave que ve en la conexión: si hay
        alguien en medio, la clave es otra y la prueba no sirve. Devuelve (token, respuesta)."""
        with self.lock:
            c = self.codigo
            if not c or time.time() > c["hasta"]:
                self.codigo = None
                raise ValueError("Ese código ya no vale. Pide otro en Nidus, en el PC.")
            app, reto = "prueba" in b, str(b.get("reto", ""))
            if app:
                bien = 32 <= len(reto) <= 128 and hmac.compare_digest(_sello(c["k"], "movil", self.huella, reto).encode(), str(b["prueba"]).encode())
            else:
                bien = hmac.compare_digest(limpiar(b.get("codigo", "")).encode(), c["texto"].encode())
            if not bien:
                c["fallos"] += 1
                if c["fallos"] >= FALLOS:
                    self.codigo = None
                raise ValueError("Ese código no es correcto. Mira que sea el que se ve ahora en el PC.")
            self.codigo = None
            token = secrets.token_urlsafe(32)
            nombre = "".join(x for x in str(b.get("nombre", "")) if x.isprintable()).strip()[:40] or "Móvil"
            m = {"id": secrets.token_hex(8), "nombre": nombre, "tipo": "app" if app else "web", "hash": _huella(token),
                 "creado": int(time.time()), "visto": int(time.time())}
            self.cfg["moviles"].append(m)
            self.guardar()
        if viejo:               # el mismo teléfono, vinculado de nuevo
            self.quitar(viejo["id"])
        sistema.notificar("Nidus · móvil vinculado", f"«{nombre}» ya puede usar Nidus en este PC. Si no has sido tú, quítalo en «Tu móvil».")
        return token, {"ok": True, "pc": self.app.ls.cfg["alias"], "prueba": _sello(c["k"], "pc", self.huella, reto) if app else ""}

    def _caducados(self):
        for m in [m for m in self.cfg["moviles"] if time.time() - m["visto"] > SIN_USO]:
            self.quitar(m["id"])

    def de_token(self, token):
        if not token:
            return None
        h, ahora = _huella(token), time.time()
        for m in list(self.cfg["moviles"]):
            if hmac.compare_digest(m["hash"], h):
                if ahora - m["visto"] > SIN_USO:
                    self.quitar(m["id"])
                    return None
                escrito = self.apuntado.setdefault(m["id"], m["visto"])
                m["visto"] = int(ahora)
                if ahora - escrito > DIA:           # al disco, como mucho una vez al día
                    self.apuntado[m["id"]] = m["visto"]
                    self.guardar()
                return m
        return None

    def quitar(self, quien):
        with self.lock:
            self.cfg["moviles"][:] = [m for m in self.cfg["moviles"] if m["id"] != quien]
            self.entregas = {t: e for t, e in self.entregas.items() if e["movil"] != quien}
            self.guardar()
        for h, m in list(self.vivas.items()):
            if m == quien:
                h.cortar()
        self.app.escritorio.expulsar_movil(quien)

    # ---------- que la app encuentre este PC aunque cambie su dirección
    def _responder_busqueda(self, u):
        ultimas = []
        while True:
            try:
                d, de = u.recvfrom(64)
            except ConnectionResetError:    # Windows: el último al que se respondió ya no estaba
                continue
            except OSError:
                return
            ultimas = [t for t in ultimas if time.time() - t < 1]
            if len(d) != 22 or not d.startswith(b"nidus?") or ipaddress.ip_address(de[0]).is_global or len(ultimas) >= 10:
                continue
            ultimas.append(time.time())
            try:
                u.sendto(json.dumps({"nidus": d[6:].hex(), "nombre": self.app.ls.cfg["alias"], "puerto": self.puerto, "huella": self.huella}).encode(), de)
            except OSError:
                pass

    # ---------- archivos
    def _entrega(self, movil, dura, **que):
        ahora = time.time()
        with self.lock:
            self.entregas = {t: e for t, e in self.entregas.items() if e["hasta"] > ahora}
            if len(self.entregas) >= 500:
                raise ValueError("Hay demasiados archivos esperando. Baja o descarta alguno.")
            t = secrets.token_urlsafe(24)
            self.entregas[t] = {"movil": movil, "hasta": ahora + dura, "hora": ahora, "oferta": False, **que}
        return t

    def ofrecer(self, movil, rutas=(), texto=""):
        """Del PC al móvil: queda esperando un día (o hasta que Nidus se cierre)."""
        if not any(m["id"] == movil for m in self.cfg["moviles"]):
            raise ValueError("Ese móvil ya no está vinculado.")
        for r in rutas:
            if not os.path.isfile(r):
                raise ValueError("Elige archivos sueltos: las carpetas no se pueden mandar enteras al móvil.")
        for r in rutas:
            self._entrega(movil, DIA, oferta=True, ruta=os.path.abspath(r), nombre=os.path.basename(r), tam=os.path.getsize(r))
        if texto.strip():
            self._entrega(movil, DIA, oferta=True, texto=texto.strip()[:localsend.TEXTO], nombre="", tam=0)

    def ofertas(self, movil):
        ahora = time.time()
        return [{"id": t, "nombre": e["nombre"], "tam": e["tam"], "hora": e["hora"], "texto": e.get("texto", ""), "bajado": e.get("bajado", False)}
                for t, e in list(self.entregas.items()) if e["movil"] == movil and e["oferta"] and e["hasta"] > ahora]

    def esperan(self, movil):
        """La hora de cada cosa que el móvil todavía no ha bajado."""
        return [o["hora"] for o in self.ofertas(movil) if not o["bajado"]]

    def descartar(self, movil, quien):
        with self.lock:
            if self.entregas.get(quien, {}).get("movil") == movil:
                del self.entregas[quien]

    def nube(self, nombre):
        """Solo las nubes conectadas: rclone también admite «:local:» y otras que darían acceso al disco de este PC."""
        if nombre not in self.app.motor.rc.llamar("config/dump"):
            raise ValueError("Esa nube no está conectada en el PC.")
        return nombre

    def bajar(self, movil, b):
        """Prepara un archivo para el móvil y devuelve su dirección, que solo vale para él y durante 10 minutos."""
        de = b.get("de")
        if de == "nube":
            nube, ruta = self.nube(b["nube"]), str(b["ruta"]).strip("/")
            x = self.app.motor.rc.llamar("operations/stat", fs=nube + ":", remote=ruta).get("item")
            if not x or x.get("IsDir"):
                raise ValueError("Ese archivo ya no está en la nube." if not x else "Entra en la carpeta y elige los archivos.")
            que = {"nube": nube, "ruta": ruta, "nombre": x["Name"], "tam": x.get("Size", -1)}
        else:
            if de == "recibido":
                ruta = next((r["ruta"] for r in list(self.app.ls.recibidos) if r.get("ruta") == b["ruta"]), "")
            else:
                ruta = self.app.chat.archivo(b["clave"], b["id"])
            if not os.path.isfile(ruta):
                raise ValueError("Ese archivo ya no está en el PC.")
            que = {"ruta": ruta, "nombre": os.path.basename(ruta), "tam": os.path.getsize(ruta)}
        return {"url": "/descargar/" + self._entrega(movil, 600, **que), "nombre": que["nombre"]}

    def abrir_nube(self, e):
        return self._rclone(["cat", f"{e['nube']}:{e['ruta']}"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)

    def _rclone(self, args, **k):
        rc = self.app.motor.rc
        binario = rc.bin or shutil.which("rclone")
        if not binario:
            raise ValueError("El motor todavía se está preparando. Espera unos segundos.")
        return subprocess.Popen(sistema.comando_hijo([binario, *args, "--log-level=ERROR", "--low-level-retries=10", "--contimeout=30s"]),
                                env=rc.env(), stderr=subprocess.PIPE, creationflags=sistema.FLAGS_HIJO, **k)

    def recibir(self, movil, nombre, trozos, tam):
        """Del móvil a la carpeta de recibidos de este PC."""
        carpeta = Path(self.app.ls.cfg["carpeta"])
        carpeta.mkdir(parents=True, exist_ok=True)
        if tam + MARGEN > shutil.disk_usage(carpeta).free:
            raise ValueError("No cabe en el disco del PC.")
        destino = guardar_flujo(carpeta.joinpath(*partes_seguras(nombre)), trozos, tam)
        self.app.ls.recibidos.appendleft({"de": movil["nombre"], "nombre": destino.name, "ruta": str(destino), "tam": destino.stat().st_size, "hora": time.time()})
        sistema.notificar("Nidus · recibido", f"Un archivo de {movil['nombre']}: {destino.name}")
        return {"nombre": destino.name}

    def texto(self, movil, texto):
        texto = str(texto).strip()
        if not texto:
            raise ValueError("Escribe algo.")
        if len(texto) > localsend.TEXTO:
            raise ValueError("Es demasiado largo para un mensaje. Guárdalo en un archivo y mándalo así.")
        self.app.ls.recibidos.appendleft({"de": movil["nombre"], "texto": texto, "hora": time.time()})
        sistema.notificar(f"Mensaje de {movil['nombre']}", texto[:200], ajeno=True)

    def subir_nube(self, nube, ruta, nombre, trozos, tam):
        """Del móvil a la nube sin pasar por el disco de este PC. Nunca pisa nada: si el nombre existe, busca otro."""
        nube, ruta, nombre = self.nube(nube), ruta.strip("/"), partes_seguras(nombre)[-1]
        hay = {i["nombre"] for i in self.app.motor.listar_nube(nube, ruta)}
        base, ext = os.path.splitext(nombre)
        libre, n = nombre, 2
        while libre in hay:
            libre, n = f"{base} ({n}){ext}", n + 1
        remoto = f"{ruta}/{libre}" if ruta else libre
        p = self._rclone(["rcat", f"{nube}:{remoto}", f"--size={tam}"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        entero = False
        try:
            for t in trozos:
                p.stdin.write(t)
            p.stdin.close()
            if p.wait(1800):
                raise BrokenPipeError
            entero = True
        except BrokenPipeError:             # rclone terminó antes de tiempo: su motivo
            motivo = p.stderr.read(4000).decode(errors="replace").strip().split("\n")[-1]
            raise ValueError("La nube no lo aceptó: " + (motivo[-200:] or "prueba otra vez.")) from None
        finally:
            if p.poll() is None:            # el móvil se fue a medias
                p.kill()
            p.wait()
            try:
                p.stdin.close()
            except OSError:                 # quedaba algo por escribir en un rclone que ya no está
                pass
            p.stderr.close()
            if not entero:
                self._quitar_medio(nube, remoto, tam)
        return {"nombre": libre}

    def _quitar_medio(self, nube, remoto, tam):
        """Drive y parecidos no crean nada si se corta la subida; un FTP, un disco de red o SFTP dejan el trozo. El nombre era nuevo: solo puede ser ese trozo."""
        rc = self.app.motor.rc
        try:
            x = rc.llamar("operations/stat", fs=nube + ":", remote=remoto).get("item")
            if x and not x.get("IsDir") and 0 <= x.get("Size", -1) < tam:
                rc.llamar("operations/deletefile", fs=nube + ":", remote=remoto)
        except Exception as e:              # sin conexión con la nube: queda apuntado
            sistema.registrar(f"móvil: no se pudo quitar el trozo de «{remoto}»", e)

    # ---------- lo que se ve
    def estado(self):
        """Para la ventana del PC."""
        c = self.codigo
        if c and time.time() > c["hasta"]:
            c = self.codigo = None
        dentro = set(self.vivas.values())
        return {"activo": bool(self.srv), "error": self.error, "direccion": f"{self.nombre_red}.local:{self.puerto}", "apk": APK.is_file(),
                "codigo": c and {"texto": "-".join(c["texto"][i:i + 4] for i in (0, 4, 8)), "hasta": c["hasta"], "direccion": c["direccion"], "qr": c["qr"]},
                "moviles": [{**{k: m[k] for k in ("id", "nombre", "tipo", "creado", "visto")}, "dentro": m["id"] in dentro, "esperan": len(self.esperan(m["id"]))}
                            for m in self.cfg["moviles"]]}

    def estado_movil(self, yo):
        """Lo mismo que ve la ventana, sin claves ni nada que el móvil no pueda usar."""
        e = self.app.estado()
        esc = e["escritorio"]
        return {**{k: e[k] for k in ("general", "trabajos", "pausa_hasta", "problemas", "omitidos", "nubes_estado", "velocidad", "equipo", "tareas", "enviar", "version", "chat")},
                "motor": {k: e["motor"][k] for k in ("estado", "detalle", "version")}, "donacion": {"toca": False}, "ftp": {"activo": False},
                "autoarranque": False, "analisis": {}, "oauth": {},
                "conecta": {"activo": e["conecta"]["activo"], "estado": e["conecta"]["estado"], "usuario": e["conecta"]["usuario"], "contactos": [], "compartidos": [], "descargas": [], "bloqueado": {}},
                "destinos": [{"id": PC, "nombre": self.app.ls.cfg["alias"] or "Tu PC", "via": "red", "tipo": "desktop", "contacto": False}]
                + [{k: v for k, v in d.items() if k != "codigo"} for d in e["destinos"]],
                "escritorio": {"impide": esc["impide"], "activo": esc["activo"], "fija": esc["fija"], "sesion": esc["sesion"], "pendiente": None, "accesos": []},
                "movil": {"nombre": yo["nombre"], "pc": self.app.ls.cfg["alias"], "ofertas": self.ofertas(yo["id"]), "app": version_app()}}

    def avisos(self, yo):
        """Lo mínimo para que la app avise con una notificación, sin gastar batería. Con la cantidad va una marca de lo último, que
        siempre crece: así se avisa de algo nuevo aunque haya lo mismo que antes, y nunca dos veces de lo mismo."""
        chat, archivos = self.app.chat.estado(), self.esperan(yo["id"])
        return {"mensajes": chat["nuevos"], "archivos": len(archivos),
                "solicitudes": len(self.app.ls.estado()["solicitudes"]), "copia": self.app.motor.estado()["general"],
                "ultimo": {"mensajes": chat["llegada"], "archivos": int(max(archivos, default=0) * 1000)}}


# ---------------------------------------------------------------- lo que puede pedir un móvil
PERMITIDAS = {("GET", r) for r in ("ping", "nubes", "omitidos", "chat/estado", "chat/mensajes", "chat/persona", "chat/imagen", "escritorio/flujo")} | {("POST", r) for r in (
    "pausa", "velocidad", "trabajo/revisar", "trabajo/seguir", "problema/reintentar", "tarea/cancelar", "enviar/buscar", "enviar/responder", "enviar/preparar",
    "chat/iniciar", "chat/enviar", "chat/descargar", "chat/parar", "chat/visto", "chat/escribiendo", "chat/borrar", "chat/aceptar", "chat/bloquear", "chat/persona",
    "escritorio/orden", "escritorio/cerrar", "escritorio/cortar")}


def _contacto(m, _yo, _q, b):
    return m.app.conecta.contacto(b.get("nombre"), b.get("entrada"), False)


PROPIAS = {     # (móviles, este móvil, consulta, cuerpo): las que aquí hacen otra cosa que en la ventana del PC
    ("GET", "estado"): lambda m, yo, q, b: m.estado_movil(yo),
    ("GET", "avisos"): lambda m, yo, q, b: m.avisos(yo),
    ("GET", "nube/ls"): lambda m, yo, q, b: {"items": m.app.motor.listar_nube(m.nube(servidor.g(q, "nube")), servidor.g(q, "ruta"))},
    ("POST", "enviar/texto"): lambda m, yo, q, b: m.texto(yo, b["texto"]) if b["destino"] == PC else m.app.ls.enviar_texto(m.app.equipo(b["destino"]), b["texto"]),
    ("POST", "conecta/contacto"): _contacto,
    ("POST", "bajar"): lambda m, yo, q, b: m.bajar(yo["id"], b),
    ("POST", "oferta/descartar"): lambda m, yo, q, b: m.descartar(yo["id"], b["id"]),
    ("POST", "escritorio/conectar"): lambda m, yo, q, b: m.app.escritorio.conectar(b["clave"], str(b["contra"]), bool(b.get("control", True)), yo),
    ("POST", "salir"): lambda m, yo, q, b: m.quitar(yo["id"]),
}


class Peticion(servidor.Panel):
    error_message_format = ('<!DOCTYPE html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                            '<title>Nidus</title><p style="font:17px/1.5 sans-serif;margin:2em">%(explain)s</p></html>')
    protocol_version = "HTTP/1.1"       # una conexión TLS para muchas peticiones
    timeout = SIN_SESION
    yo = None

    # ---------- la conexión
    def setup(self):
        crudo = self.request
        crudo.settimeout(8)
        self._reloj = threading.Timer(PLAZO, self.cortar)
        self._reloj.daemon = True
        self._reloj.start()
        try:
            self.request = self.server.movil.contexto(crudo.getsockname()[0]).wrap_socket(crudo, server_side=True)
        except BaseException:
            self._reloj.cancel()
            raise
        super().setup()

    def finish(self):
        self._reloj.cancel()
        self.server.movil.vivas.pop(self, None)
        self.paciencia = 10 if self.yo else 2
        try:
            super().finish()
        finally:
            self.request.close()

    def cortar(self):
        try:
            socket.socket.shutdown(self.request, socket.SHUT_RDWR)      # por debajo de TLS: otro hilo puede estar escribiendo
        except OSError:
            pass

    def send_response(self, codigo, mensaje=None):
        super().send_response(codigo, mensaje)
        if codigo >= 400:               # puede quedar cuerpo sin leer: la conexión no se reutiliza
            self.send_header("Connection", "close")

    # ---------- quién y desde dónde
    def _permitido(self, api):
        """El nombre pedido tiene que ser el de este PC (contra DNS rebinding) y la petición, de su propia página."""
        m, puerto = self.server.movil, self.server.server_port
        host = self.headers.get("Host", "").lower()
        if host not in (f"{self.connection.getsockname()[0]}:{puerto}", f"{m.nombre_red}.local:{puerto}"):
            return False
        if self.headers.get("Origin", f"https://{host}").lower() != f"https://{host}":
            return False
        return not api or (self.headers.get("X-Nidus") == "1" and self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none"))

    def _negado(self, api):
        que = "Entra con la dirección que sale en «Tu móvil», en el Nidus de tu PC."
        return self._json({"error": que}, 403) if api else self.send_error(403, explain=idiomas.t(que))

    def _identificar(self):
        """El móvil de esta petición, o None. Se comprueba en cada una: quitarlo tiene efecto inmediato."""
        m, self.yo = self.server.movil, None
        for parte in self.headers.get("Cookie", "").split(";"):
            k, _, v = parte.strip().partition("=")
            if k == "__Host-nidus" and v:
                self.yo = m.de_token(v)
                break
        if self.yo:
            m.vivas[self] = self.yo["id"]
            self._reloj.cancel()
            self.connection.settimeout(CON_SESION)
            if self.yo not in m.cfg["moviles"]:     # lo quitaron justo ahora
                self.yo = None
        return self.yo

    # ---------- páginas y archivos
    def do_GET(self):
        ruta = urllib.parse.urlparse(self.path).path
        if not self._permitido(ruta.startswith("/api/")):
            return self._negado(ruta.startswith("/api/"))
        yo = self._identificar()
        if ruta == "/nidus.apk" and APK.is_file():
            if not yo:          # sin vincular: tiempo de sobra para bajarla, no para quedarse
                self.close_connection = True
                self._reloj.cancel()
                self._reloj = threading.Timer(300, self.cortar)
                self._reloj.daemon = True
                self._reloj.start()
            return self._adjunto("Nidus.apk", APK.stat().st_size, open(APK, "rb"), "application/vnd.android.package-archive")
        if yo and ruta.startswith("/descargar/"):
            return self._descargar(ruta[11:])
        if ruta in ("/", "/index.html"):
            pagina = idiomas.pagina("index.html" if yo else "vincular.html").decode()
            return self._bytes("text/html; charset=utf-8", pagina.replace('<html ', f'<html class="movil{" con-apk" if APK.is_file() else ""}"', 1).encode())
        if yo:
            return super().do_GET()
        if ruta.startswith("/api/"):
            return self._json({"error": "Vincula este móvil otra vez."}, 401)
        if ruta in PUBLICOS:
            f = servidor.WEB / PUBLICOS[ruta]
            return self._bytes(servidor.TIPOS[f.suffix], idiomas.pagina(f.name) if f.suffix == ".js" else f.read_bytes())
        self.send_error(404, explain=idiomas.t("Aquí no hay nada."))

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not self._permitido(True):
            return self._negado(True)
        yo = self._identificar()
        if u.path == "/vincular":
            return self._vincular(yo)
        if not yo:
            return self._json({"error": "Vincula este móvil otra vez."}, 401)
        if u.path not in ("/api/subir", "/api/nube/subir"):
            return super().do_POST()
        q, m, g = urllib.parse.parse_qs(u.query), self.server.movil, servidor.g
        try:
            tam = int(self.headers.get("Content-Length") or -1)
            if tam < 0:
                raise ValueError("Falta el tamaño del archivo.")
            trozos = leer_cuerpo(self, tam)
            if u.path == "/api/subir":
                r = m.recibir(yo, g(q, "nombre"), trozos, tam)
            else:
                with _turno(m.nube_libre):
                    r = m.subir_nube(g(q, "nube"), g(q, "ruta"), g(q, "nombre"), trozos, tam)
            self._json(r)
        except ConnectionError:
            self.close_connection = True        # se fue a medias: ya no hay a quién responder
        except (ValueError, OSError, servidor.RcError, subprocess.SubprocessError) as e:
            self._json({"error": str(e)}, 400)

    def _vincular(self, yo):
        self.server.movil.vivas.pop(self, None)     # si sustituye al vínculo anterior, que no se corte a sí misma
        try:
            b = json.loads(b"".join(leer_cuerpo(self, 4096)) or b"{}")
            if not isinstance(b, dict):
                raise ValueError("Petición no válida")
            token, r = self.server.movil.vincular(b, yo)
        except (ValueError, OSError, RecursionError) as e:
            return self._json({"error": "Petición no válida" if isinstance(e, (json.JSONDecodeError, RecursionError)) else str(e)}, 400)
        self._galleta = f"__Host-nidus={token}; Path=/; Max-Age=34560000; Secure; HttpOnly; SameSite=Strict"
        self._json(r)

    _galleta = ""

    def end_headers(self):
        if self._galleta:
            self.send_header("Set-Cookie", self._galleta)
            self._galleta = ""
        super().end_headers()

    def _ruta(self, metodo, ruta):
        if (metodo, ruta) == ("POST", "salir"):
            self.server.movil.vivas.pop(self, None)
            self._galleta = "__Host-nidus=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict"
        f = PROPIAS.get((metodo, ruta))
        if f:
            return lambda _a, q, b: f(self.server.movil, self.yo, q, b)
        return super()._ruta(metodo, ruta) if (metodo, ruta) in PERMITIDAS else None

    def _descargar(self, token):
        m = self.server.movil
        e = m.entregas.get(token)
        if not e or e["movil"] != self.yo["id"] or e["hasta"] < time.time() or e.get("texto"):
            return self._json({"error": "Ese archivo ya no está listo para bajar. Pídelo otra vez."}, 404)
        self._empezado = False
        try:
            if "nube" not in e:
                f = open(e["ruta"], "rb")
                e["bajado"] = self._adjunto(e["nombre"], os.fstat(f.fileno()).st_size, f) or e.get("bajado", False)
                return None
            with _turno(m.nube_libre):
                p = m.abrir_nube(e)
                try:
                    self._adjunto(e["nombre"], e["tam"], p.stdout, bien=lambda: p.wait(60) == 0)
                finally:
                    p.kill()
                    p.wait()
                    p.stderr.close()
        except (ValueError, OSError, servidor.RcError, subprocess.SubprocessError) as x:
            self.close_connection = True
            if not self._empezado:      # aún se puede decir qué pasó; con el archivo a medias, solo cortar
                falta = isinstance(x, FileNotFoundError)
                self._json({"error": "Ese archivo ya no está en el PC." if falta else getattr(x, "strerror", None) or str(x)}, 404 if falta else 503)

    _empezado = False

    def _adjunto(self, nombre, tam, f, tipo="application/octet-stream", bien=lambda: True):
        """Un archivo para guardar, nunca para abrir en la página. Sin tamaño conocido (documentos de Google) va por trozos y,
        si algo falla a medias, no se manda el final: así el móvil sabe que está incompleto."""
        with f:
            trozo = f.read(65536 if tam < 0 else min(65536, tam))       # antes de prometer nada: la nube puede fallar aquí
            if not trozo and (tam > 0 or not bien()):
                raise OSError("No se pudo leer el archivo. Prueba otra vez.")
            self._empezado = True
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(nombre, safe="", errors="replace"))
            self.send_header("Cache-Control", "no-store")
            self.send_header(*(("Content-Length", str(tam)) if tam >= 0 else ("Transfer-Encoding", "chunked")))
            self.end_headers()
            falta = tam
            while trozo:
                self.wfile.write(trozo if tam >= 0 else b"%x\r\n%b\r\n" % (len(trozo), trozo))
                falta -= len(trozo)
                trozo = f.read(65536 if tam < 0 else min(65536, falta))
            if (tam >= 0 and falta) or not bien():
                self.close_connection = True
                return False
            if tam < 0:
                self.wfile.write(b"0\r\n\r\n")
            return True


class _turno:
    """Como mucho dos archivos a la vez entre la nube y los móviles."""

    def __init__(self, s):
        self.s = s

    def __enter__(self):
        if not self.s.acquire(timeout=30):
            raise ValueError("Hay otros archivos en camino. Prueba en un momento.")

    def __exit__(self, *_):
        self.s.release()


class Servidor(localsend.Servidor):
    """Con los mismos topes que el de la red local, más bajos: aunque el router abra el puerto, desde fuera no se entra."""
    allow_reuse_address = not sistema.WIN
    topes = CONEXIONES, POR_IP

    def __init__(self, movil):
        self.movil, self.app = movil, movil.app
        super().__init__(("0.0.0.0", movil.puerto), Peticion)
        movil.puerto = self.server_port

    def handle_error(self, _request, _de):
        e = sys.exc_info()[1]
        if not isinstance(e, (OSError, ValueError)):    # cortes, saludos a medias o sin TLS: normal en una red
            sistema.registrar("móvil", e)


# ---------------------------------------------------------------- código QR (versión 4, corrección M: hasta 62 bytes)
def _tablas():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i] = exp[i + 255] = x
        log[x] = i
        x = x << 1 ^ (0x11D if x & 128 else 0)
    return exp, log


def _correccion(datos, n=18):
    exp, log = _tablas()
    gen = [1]
    for i in range(n):          # producto de (x − αⁱ)
        gen = [a ^ (exp[log[b] + i] if b else 0) for a, b in zip(gen + [0], [0] + gen)]
    r = list(datos) + [0] * n
    for i in range(len(datos)):
        if r[i]:
            c = log[r[i]]
            for j, g in enumerate(gen):
                r[i + j] ^= exp[log[g] + c] if g else 0
    return r[len(datos):]


MASCARAS = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3, lambda x, y: (y // 2 + x // 3) % 2,
            lambda x, y: x * y % 2 + x * y % 3, lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2)
LADO = 33


def qr_matriz(texto):
    d = texto.encode()
    if len(d) > 62:
        raise ValueError("Demasiado largo para el código QR.")
    bits = f"0100{len(d):08b}" + "".join(f"{b:08b}" for b in d) + "0000"
    bits += "0" * (-len(bits) % 8)
    palabras = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)][:64]
    palabras += [0xEC, 0x11] * 32
    a, b = palabras[:32], palabras[32:64]
    todo = [x for par in zip(a, b) for x in par] + [x for par in zip(_correccion(a), _correccion(b)) for x in par]
    datos = "".join(f"{x:08b}" for x in todo) + "0" * 7

    fijo = [[None] * LADO for _ in range(LADO)]
    for cx, cy in ((3, 3), (LADO - 4, 3), (3, LADO - 4)):       # las tres esquinas y su margen
        for y in range(max(0, cy - 4), min(LADO, cy + 5)):
            for x in range(max(0, cx - 4), min(LADO, cx + 5)):
                fijo[y][x] = int(max(abs(x - cx), abs(y - cy)) in (0, 1, 3))
    for y in range(24, 29):
        for x in range(24, 29):
            fijo[y][x] = int(max(abs(x - 26), abs(y - 26)) != 1)
    for i in range(8, LADO - 8):
        fijo[6][i] = fijo[i][6] = 1 - i % 2
    formato = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]      # (columna, fila), del bit 0 al 14
    copia = [(LADO - 1 - i, 8) for i in range(8)] + [(8, LADO - 7 + i) for i in range(7)]
    for x, y in formato + copia:
        fijo[y][x] = 0
    fijo[LADO - 8][8] = 1

    huecos, x, sube = [], LADO - 1, True
    while x > 0:
        x -= x == 6
        for y in (range(LADO - 1, -1, -1) if sube else range(LADO)):
            huecos += [(c, y) for c in (x, x - 1) if fijo[y][c] is None]
        x, sube = x - 2, not sube

    def con(k):
        m = [f[:] for f in fijo]
        for (x, y), bit in zip(huecos, datos):
            m[y][x] = int(bit) ^ (not MASCARAS[k](x, y))
        r = v = k                   # corrección M = 00, y la máscara
        for _ in range(10):
            r = r << 1 ^ (r >> 9) * 0x537
        f = (v << 10 | r) ^ 0x5412
        for i, ((x1, y1), (x2, y2)) in enumerate(zip(formato, copia)):
            m[y1][x1] = m[y2][x2] = f >> i & 1
        return m
    return min((con(k) for k in range(8)), key=_penaliza)


def _penaliza(m):
    p, lineas = 0, ["".join(map(str, f)) for f in m] + ["".join(map(str, c)) for c in zip(*m)]
    for s in lineas:
        p += sum(len(t.group()) - 2 for t in re.finditer(r"0{5,}|1{5,}", s))
        p += 40 * sum(s.startswith(t, i) for i in range(LADO - 10) for t in ("10111010000", "00001011101"))
    p += 3 * sum(m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1] for y in range(LADO - 1) for x in range(LADO - 1))
    return p + 10 * int(abs(sum(map(sum, m)) * 100 / LADO ** 2 - 50) // 5)


def qr(texto):
    """El QR como trazado de un SVG de 33 × 33."""
    return "".join(f"M{x} {y}h1v1h-1z" for y, f in enumerate(qr_matriz(texto)) for x, v in enumerate(f) if v)
