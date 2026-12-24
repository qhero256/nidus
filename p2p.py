"""Nidus Conecta · enviar y compartir archivos de PC a PC por internet, directo y cifrado.

Usa dumbpipe (iroh, de n0-computer): una conexión QUIC cifrada de extremo a extremo entre los dos
PCs, que perfora el router cuando puede; si no, un relé reenvía los paquetes cifrados sin guardar nada.
Ningún archivo se aloja en ningún servidor.

Cada Nidus publica su servidor de recepción local (el mismo protocolo que LocalSend) con
`dumbpipe listen-tcp`. Su «código» es el ticket que imprime, y es estable gracias a IROH_SECRET.
Además tiene un número de 12 cifras y, si quieres, un nombre propio, publicados en el directorio
sin servidor (directorio.py). Al conectar, el otro Nidus demuestra con una firma que es el dueño del número.
"""
import collections
import hashlib
import http.client
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import canal
import directorio
import sistema
from localsend import API, Manejador, Servidor, guardar_flujo, limpio, partes_seguras

DUMBPIPE = "v0.40.4"      # versión fijada: un cambio de la CLI no rompe Nidus sin avisar
SUMAS_DUMBPIPE = {        # SHA-256 de cada paquete, publicados por GitHub para esa versión
    "darwin-aarch64.tar.gz": "5d445cc123d9d615ae12f0e2a8e98d256cbc0692ff43b44d7418df6abccb6a77",
    "darwin-x86_64.tar.gz": "4152777ec2a53aa625db23eaeb0315d01f8c06074c7564f0970f079a5ca60c99",
    "linux-aarch64.tar.gz": "71da64f13fec9f429626ea42df36d91fbed3b3b8e8dedd4038f41661d0eed9d7",
    "linux-x86_64.tar.gz": "579cca9f0a52fe5ffff4e5872afa70c5d7c35f9400e271d5fdfc2f2eb0799d46",
    "windows-x86_64.zip": "aee3d236629c7d6858a41880b82e840a374ad69080adc004ef94834114f5a10a"}
PREFIJO = "nidus:"
ENLACE_CONTACTO = "nidus-contacto:"   # + clave de la ficha propia (no se puede bloquear)
INACTIVO = 300            # s antes de cerrar un túnel saliente sin uso
REPUBLICAR = 3600         # s entre publicaciones en el directorio


def valido(codigo):
    return bool(re.fullmatch(r"[a-z0-9]{20,}", codigo or ""))


def parsear_enlace(enlace):
    e = (enlace or "").strip()
    e = e[len(PREFIJO):] if e.startswith(PREFIJO) else e
    ticket, _, token = e.strip("/").partition("/")
    if not valido(ticket) or not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Ese enlace no es un enlace de Nidus válido.")
    return ticket, token


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


DURA_ENLACE = 7 * 86400     # s: lo que vale un enlace para compartir


class Conecta:
    def __init__(self, cfg, guardar, ls):
        self.cfg = cfg            # «internet»: activo, secreto, contactos, compartidos, nombre_publico
        self.cfg.setdefault("nombre_publico", "")
        self.guardar, self.ls = guardar, ls
        ls.conecta = self
        self.ticket = ""
        self.proc = self.servidor = None
        self.estado, self.error = "apagado", ""
        self.publicado = {"hora": 0, "ok": False, "ticket": ""}
        self.bloqueado = {}       # {"numero": bool, "nombre": bool}: si otro ocupó nuestra entrada pública
        self.tuneles = {}
        self.descargas = {}
        self.lock, self._creando = threading.Lock(), threading.Lock()
        self._firmas = collections.deque(maxlen=20)      # cuándo se firmaron los últimos retos
        self.turno, self.preparando = threading.RLock(), threading.Lock()     # encender y apagar, de uno en uno
        self._bucles = False
        self.formato_ok = None   # ¿nuestro propio código lleva nuestra clave? (se comprueba al obtenerlo)

    # ---------- identidad
    @property
    def semilla(self):
        with self._creando:      # la piden varios hilos a la vez: que no nazcan dos
            if not self.cfg.get("secreto"):
                self.cfg["sal_numero"] = secrets.token_hex(8)
                self.cfg["secreto"] = secrets.token_hex(32)   # identidad permanente = tu código y tu número
                self.guardar()
        return bytes.fromhex(self.cfg["secreto"])

    @property
    def clave(self):
        return directorio.publica(self.semilla)

    @property
    def sal(self):
        """Cambiar la sal da un número nuevo sin cambiar de identidad (por si alguien bloquea el actual)."""
        if "sal_numero" not in self.cfg:   # quien ya tenía identidad conserva su número de siempre (sin sal)
            self.cfg["sal_numero"] = ""
            self.guardar()
        return bytes.fromhex(self.cfg["sal_numero"])

    @property
    def numero(self):
        return directorio.numero(self.clave, self.sal)

    @property
    def usuario(self):
        return directorio.usuario(self.cfg.get("nombre_publico"), self.numero)

    @property
    def clave_ficha(self):
        return directorio.publica(directorio.semilla_propia(self.semilla))

    @property
    def enlace_contacto(self):
        return ENLACE_CONTACTO + directorio.z32(self.clave_ficha)

    def identidad(self, reto):
        """Demuestra al otro Nidus que somos los dueños de nuestro número: firmamos su reto (y nuestra sal)."""
        if not re.fullmatch(r"[0-9a-f]{32,128}", reto or ""):
            return 400, {"message": "Reto no válido"}
        ahora = time.monotonic()
        if len(self._firmas) == self._firmas.maxlen and ahora - self._firmas[0] < 1:
            return 429, {"message": "Demasiadas peticiones"}      # firmar cuesta CPU y lo puede pedir cualquiera
        self._firmas.append(ahora)
        firma = directorio.firmar(self.semilla, directorio.reto_firmable(bytes.fromhex(reto), self.sal))
        return 200, {"clave": self.clave.hex(), "firma": firma.hex(), "sal": self.sal.hex(), "numero": self.numero,
                     "ficha": self.clave_ficha.hex(), "alias": self.ls.cfg["alias"]}

    # ---------- dumbpipe
    def binario(self):
        return sistema.binario_propio("dumbpipe")[0] or shutil.which("dumbpipe")

    def preparar_binario(self):
        """El dumbpipe fijado. Uno propio de otra versión se cambia; si no se puede (sin internet), se sigue con el que hay."""
        propio, v = sistema.binario_propio("dumbpipe")
        if v == DUMBPIPE or (not propio and self.binario()):
            return
        try:
            self.descargar_binario()
        except Exception as e:
            if not propio:
                raise
            sistema.registrar("Actualizar dumbpipe", e)

    def descargar_binario(self):
        maquina = platform.machine().lower()
        arq = "aarch64" if maquina in ("arm64", "aarch64") and not sistema.WIN else "x86_64"   # Windows ARM lo emula
        if maquina not in ("arm64", "aarch64", "x86_64", "amd64"):
            arq = maquina   # sin paquete: se dice claro en vez de bajar uno que no arranca
        paquete = f"{sistema.SO.lower()}-{arq}.{'zip' if sistema.WIN else 'tar.gz'}"
        self.estado = "descargando"
        sistema.instalar_binario("dumbpipe", DUMBPIPE, "https://github.com/n0-computer/dumbpipe/releases/download/"
                                 f"{DUMBPIPE}/dumbpipe-{DUMBPIPE}-{paquete}", SUMAS_DUMBPIPE.get(paquete))

    def activar(self, si):
        self.cfg["activo"] = bool(si)
        self.guardar()
        threading.Thread(target=self._aplicar, daemon=True).start()

    def _aplicar(self):
        """Lo que diga el ajuste ahora: con dos pulsaciones seguidas manda la última, acabe antes el hilo que acabe."""
        with self.turno:
            if not self.cfg.get("activo"):
                return self.detener()
        self.iniciar()

    def iniciar(self):
        if not self.cfg.get("activo") or (self.proc and self.proc.poll() is None):
            return
        self.error = ""
        try:
            with self.preparando:       # fuera de «turno»: bajarlo puede tardar y apagar no debe esperar
                self.preparar_binario()
            with self.turno:
                if not self.cfg.get("activo"):          # lo apagaron mientras se bajaba
                    self.estado = "apagado"
                elif not self.proc or self.proc.poll() is not None:
                    self._lanzar()
        except Exception as e:
            self.estado, self.error = "error", f"No se pudo activar Nidus Conecta: {e}"

    def _lanzar(self):
        semilla = self.semilla
        if not self.servidor:
            srv = Servidor(("127.0.0.1", 0), Manejador)
            srv.ls, srv.conecta = self.ls, self
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.servidor = srv
        if not self._bucles:
            self._bucles = True
            threading.Thread(target=self._limpiar_tuneles, daemon=True).start()
            threading.Thread(target=self._publicar_bucle, daemon=True).start()
        self.estado = "conectando"
        self.proc = sistema.lanzar_motor(
            [self.binario(), "listen-tcp", "--host", f"127.0.0.1:{self.servidor.server_address[1]}", "-v"],
            env=dict(os.environ, IROH_SECRET=semilla.hex(), RUST_LOG="error"), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        threading.Thread(target=self._leer, args=(self.proc,), daemon=True).start()

    def _leer(self, proc):
        for linea in proc.stderr:
            linea = linea.strip()
            m = re.match(r"dumbpipe connect-tcp (?:.*\s)?(\S+)$", linea)
            if m and valido(m.group(1)):
                self.ticket, self.estado, self.error = m.group(1), "listo", ""   # con -v el último es el corto
                self.formato_ok = directorio.clave_en_ticket(self.ticket, self.clave)
                if not self.formato_ok:
                    self.error = ("Aviso: el formato del código de iroh ha cambiado; la comprobación extra de identidad "
                                  "queda reducida a la firma. Actualiza Nidus.")
            elif "Failed to connect to the home relay" in linea:
                self.error = "Sin conexión a internet por ahora: se reintentará solo."
        if proc is self.proc and self.cfg.get("activo"):
            self.estado = "error"
            self.error = self.error or "El túnel se cerró; reintentando…"
            threading.Timer(30, self.iniciar).start()

    def detener(self):
        with self.turno:
            p, self.proc = self.proc, None
            if p and p.poll() is None:
                p.terminate()
            with self.lock:
                for t in self.tuneles.values():
                    if t["proc"].poll() is None:
                        t["proc"].terminate()
                self.tuneles.clear()
            self.estado, self.ticket = "apagado", ""

    def tunel(self, codigo):
        """Puerto local que lleva, cifrado, hasta el Nidus de ese código."""
        if not valido(codigo):
            raise ValueError("Ese código no es válido.")
        if codigo == self.ticket:
            raise ValueError("Ese código es el tuyo.")
        if not self.binario():
            raise ValueError("Activa primero «Por internet (Nidus Conecta)».")
        with self.lock:
            t = self.tuneles.get(codigo)
            if not t or t["proc"].poll() is not None:
                puerto = puerto_libre()
                env = {k: v for k, v in os.environ.items() if k != "IROH_SECRET"}  # nunca dos procesos con tu identidad
                p = sistema.lanzar_motor([self.binario(), "connect-tcp", "--addr", f"127.0.0.1:{puerto}", codigo],
                                         env=dict(env, RUST_LOG="error"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
                t = self.tuneles[codigo] = {"proc": p, "puerto": puerto, "uso": time.time(), "nuevo": True}
            t["uso"] = time.time()
        if t.pop("nuevo", False):
            for _ in range(75):
                if t["proc"].poll() is not None:
                    raise ValueError("No se pudo abrir el túnel con ese código.")
                try:
                    socket.create_connection(("127.0.0.1", t["puerto"]), 0.2).close()
                    break
                except OSError:
                    time.sleep(0.2)
        return t["puerto"]

    def listo(self):
        """¿Se puede llegar a otros por internet ahora mismo?"""
        return bool(self.cfg.get("activo") and self.binario())

    def sigue_en_uso(self, codigo):
        t = self.tuneles.get(codigo)   # copia local: otro hilo puede quitarlo
        if t:
            t["uso"] = time.time()

    def _limpiar_tuneles(self):
        while True:
            time.sleep(60)
            with self.lock:
                for codigo, t in list(self.tuneles.items()):
                    if time.time() - t["uso"] > INACTIVO or t["proc"].poll() is not None:
                        if t["proc"].poll() is None:
                            t["proc"].terminate()
                        self.tuneles.pop(codigo)

    def _get(self, puerto, ruta, timeout=30):
        c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=timeout)
        try:
            c.request("GET", ruta)
            r = c.getresponse()
            return r.status, r.read(1024 * 1024)
        finally:
            c.close()

    def verificar(self, codigo, clave_esperada=None):
        """Abre el túnel y pide al otro Nidus que firme un reto. Devuelve (clave, número, alias, ficha)."""
        reto = secrets.token_bytes(32)
        estado, cuerpo = self._get(self.tunel(codigo), f"/nidus/identidad?reto={reto.hex()}")
        if estado != 200:
            raise ValueError("Ese equipo no es un Nidus actualizado.")
        d = json.loads(cuerpo)
        clave, sal, firma = bytes.fromhex(d["clave"]), bytes.fromhex(d.get("sal", "")), bytes.fromhex(d["firma"])
        if not (directorio.verificar(clave, directorio.reto_firmable(reto, sal), firma)
                or directorio.verificar(clave, b"nidus-reto-v1" + reto, firma)):   # Nidus de la versión anterior
            raise ValueError("La firma del otro equipo no es válida: posible suplantación.")
        if self.formato_ok is not False and not directorio.clave_en_ticket(codigo, clave):
            # alguien podría reenviar el reto al equipo real: el código debe llevar a esa misma clave
            raise ValueError("Ese código no pertenece a ese equipo: posible suplantación.")
        if clave_esperada and clave.hex() != clave_esperada:
            raise ValueError("Ese equipo no es el de tu contacto (su identidad ha cambiado).")
        ficha = str(d.get("ficha", ""))
        return clave.hex(), directorio.numero(clave, sal), limpio(d.get("alias"), 40), ficha if re.fullmatch(r"[0-9a-f]{64}", ficha) else ""

    # ---------- directorio: tu número y tu nombre
    def _publicar(self):
        """Ficha propia (solo nosotros podemos escribirla) + atajos públicos (número y nombre) que apuntan a ella."""
        if not self.ticket:
            return False
        k, sal = self.clave.hex(), self.sal.hex()
        ok = directorio.publicar_semilla(directorio.semilla_propia(self.semilla),
                                         {"v": "2", "t": self.ticket, "k": k, "s": sal, "n": self.numero})
        entradas, bloqueado, nombre = {"numero": "n:" + self.numero}, {}, self.cfg.get("nombre_publico")
        if nombre and self.cfg.get("nombre_ajeno") and self._de_otro(nombre):
            bloqueado["nombre"] = True          # ya era de otra persona cuando se eligió: no se le quita
        elif nombre:
            entradas["nombre"] = "a:" + nombre
            if self.cfg.pop("nombre_ajeno", False):
                self.guardar()
        puntero = {"v": "2", "q": self.clave_ficha.hex(), "k": k, "s": sal}
        for tipo, entrada in entradas.items():
            directorio.publicar(entrada, puntero)
            bloqueado[tipo] = directorio.comprobar(entrada, puntero) == "ajena"   # otro la ocupó o la cambió: avisar
        self.bloqueado = bloqueado
        self.publicado = {"hora": time.time(), "ok": ok, "ticket": self.ticket}
        return ok

    def cambiar_numero(self):
        """Número nuevo (si alguien bloqueó el actual). Los contactos que ya tienes no se ven afectados."""
        self.cfg["sal_numero"] = secrets.token_hex(8)
        self.guardar()
        self.bloqueado.pop("numero", None)
        threading.Thread(target=self._publicar, daemon=True).start()
        return self.usuario

    def _publicar_bucle(self):
        while True:
            if self.cfg.get("activo") and self.ticket and (
                    self.ticket != self.publicado["ticket"] or time.time() - self.publicado["hora"] > REPUBLICAR
                    or (not self.publicado["ok"] and time.time() - self.publicado["hora"] > 120)):
                try:
                    self._publicar()
                except (OSError, ValueError, http.client.HTTPException):
                    self.publicado = {"hora": time.time(), "ok": False, "ticket": self.ticket}
            time.sleep(20)

    def nombre_publico(self, nombre):
        """El nombre de tu usuario (p. ej. «leo»). Puede repetirse, porque lo que identifica es el código de detrás. Si otra persona lo
        tiene ya a secas en el directorio, no se le quita: a ti se te encuentra con el usuario completo."""
        nombre = (nombre or "").strip().removeprefix("@")
        if not nombre:
            self.cfg.update(nombre_publico="", nombre_ajeno=False)
            self.bloqueado.pop("nombre", None)
            self.guardar()
            return {"usuario": self.usuario, "ocupado": False}
        n = directorio.normalizar_nombre(nombre)
        if not n:
            raise ValueError("Usa de 3 a 40 letras, números, puntos o guiones (sin espacios ni tildes).")
        ocupado = self._de_otro(n)
        self.cfg.update(nombre_publico=n, nombre_ajeno=ocupado)
        self.bloqueado["nombre"] = ocupado
        self.guardar()
        threading.Thread(target=self._publicar, daemon=True).start()
        return {"usuario": self.usuario, "ocupado": ocupado}

    def _de_otro(self, nombre):
        previo = directorio.resolver("a:" + nombre)
        return bool(previo and previo[0].get("k") != self.clave.hex() and previo[1] < directorio.CADUCA)

    def _ficha(self, q):
        """La ficha que solo su dueño puede escribir (no se puede bloquear): su código actual, clave y número."""
        r = directorio.resolver_pub(q)
        if not r:
            raise ValueError("No encuentro su ficha. ¿Tiene Nidus abierto con «Por internet» activado?")
        f = r[0]
        try:
            k, sal = bytes.fromhex(f["k"]), bytes.fromhex(f.get("s", ""))
        except (KeyError, ValueError):
            raise ValueError("Su ficha está dañada.") from None
        if not valido(f.get("t", "")):
            raise ValueError("Su ficha no tiene un código válido.")
        if self.formato_ok is not False and not directorio.clave_en_ticket(f["t"], k):
            raise ValueError("Su ficha apunta a otro equipo: posible suplantación.")
        return {"codigo": f["t"], "clave": k.hex(), "numero": directorio.numero(k, sal), "ficha": q.hex()}

    def resolver(self, entrada):
        """Usuario (@leo#código), enlace de contacto, número, nombre o código → {codigo, clave, numero, ficha}, comprobado. Con un nombre a
        secas va además «nombre»: que la ficha sea buena no dice que sea de quien buscas, porque los nombres los ocupa cualquiera."""
        entrada = (entrada or "").strip()
        if entrada.startswith(ENLACE_CONTACTO):
            try:
                q = directorio.de_z32(entrada[len(ENLACE_CONTACTO):])
            except ValueError:
                raise ValueError("Ese enlace de contacto no es válido.") from None
            return self._ficha(q)
        limpio = entrada.replace(" ", "")
        if valido(limpio) and len(limpio) > 40:
            return {"codigo": limpio, "clave": "", "numero": "", "ficha": ""}
        usuario = directorio.leer_usuario(entrada)
        num = usuario[1] if usuario else directorio.normalizar_numero(entrada)
        nombre = None if num else directorio.normalizar_nombre(entrada.removeprefix("@"))
        if not num and not nombre:
            raise ValueError("Escribe su usuario completo (@nombre#código), su número de 12 cifras o su enlace de contacto.")
        que = "usuario" if usuario else "número" if num else "nombre"
        pide = "Pídele su enlace de contacto: ese no se puede bloquear."
        r = directorio.resolver("n:" + num if num else "a:" + nombre)
        if not r:
            raise ValueError(f"No encuentro ese {que}. ¿Tiene Nidus abierto con «Por internet» activado? "
                             f"Si es así, puede que alguien lo haya bloqueado. {pide}")
        p = r[0]
        if p.get("v") == "1" and "q" not in p:   # entrada de la versión anterior: apunta directo al código
            try:
                k = bytes.fromhex(p["k"])
            except (KeyError, ValueError):
                raise ValueError(f"Ese {que} está bloqueado o dañado en el directorio. {pide}") from None
            if (num and directorio.numero(k) != num) or not valido(p.get("t", "")) or (
                    self.formato_ok is not False and not directorio.clave_en_ticket(p["t"], k)):
                raise ValueError(f"Ese {que} no coincide con su dueño: está bloqueado o falsificado. {pide}")
            return {"codigo": p["t"], "clave": k.hex(), "numero": directorio.numero(k), "ficha": "", "nombre": nombre}
        try:
            k, sal, q = bytes.fromhex(p["k"]), bytes.fromhex(p.get("s", "")), bytes.fromhex(p["q"])
        except (KeyError, ValueError):
            raise ValueError(f"Ese {que} está bloqueado o dañado en el directorio. {pide}") from None
        if directorio.numero(k, sal) != num and num:
            raise ValueError(f"Ese {que} no coincide con su dueño: está bloqueado o falsificado. {pide}")
        info = self._ficha(q)
        if info["clave"] != k.hex():
            raise ValueError(f"Ese {que} no coincide con su ficha: está bloqueado o falsificado. {pide}")
        return {**info, "nombre": nombre}

    # ---------- contactos
    def equipo(self, codigo, nombre=""):
        return {"ip": "127.0.0.1", "puerto": self.tunel(codigo.strip()), "protocolo": "http",
                "alias": nombre or "tu contacto", "huella": codigo}

    def _completar(self, c):
        """Pide al otro Nidus su huella de red local (la de su certificado), para reconocerlo cuando esté en tu misma red.
        Viene por el túnel, que ya ha demostrado quién es."""
        try:
            estado, cuerpo = self._get(self.tunel(c["codigo"]), "/api/localsend/v2/info", 20)
            if estado == 200:
                c["huella"] = limpio(json.loads(cuerpo).get("fingerprint"), 80)
                self.guardar()
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            pass

    def contacto(self, nombre, entrada, quitar=False):
        entrada = (entrada or "").strip()
        if quitar:
            self.cfg["contactos"] = [c for c in self.cfg["contactos"] if c["codigo"] != entrada]
            return self.guardar()
        info = self.resolver(entrada)
        if info["codigo"] == self.ticket or info["clave"] == self.clave.hex():
            raise ValueError("Ese eres tú.")
        if info.get("nombre"):      # no se guarda nada hasta que el dueño confirme con esa persona su usuario completo
            return {"confirmar": info["nombre"], "usuario": directorio.usuario(info["nombre"], info["numero"]),
                    "entrada": ENLACE_CONTACTO + directorio.z32(bytes.fromhex(info["ficha"])) if info["ficha"] else info["numero"]}
        escrito = (directorio.leer_usuario(entrada) or [""])[0]
        c = {"nombre": ((nombre or "").strip() or escrito)[:40], "codigo": info["codigo"], "numero": info["numero"],
             "clave": info["clave"], "ficha": info.get("ficha", ""), "huella": "", "verificado": False}
        try:   # si está conectado ahora, se comprueba ya su identidad (y su ficha la dice él mismo)
            c["clave"], c["numero"], alias, ficha = self.verificar(c["codigo"], info["clave"] or None)
            c["ficha"] = ficha or c["ficha"]
            c["verificado"] = True
            c["nombre"] = c["nombre"] or alias
        except (OSError, http.client.HTTPException):
            pass   # no está conectado: se comprobará al enviarle algo
        except ValueError as e:
            if "suplantación" in str(e) or "identidad" in str(e):
                raise   # nunca guardar a quien no demuestra ser quien dice
            # sin conexión o sin Conecta activado todavía: se comprobará al enviarle algo
        c["nombre"] = c["nombre"] or (c["numero"] or "Contacto")
        self.cfg["contactos"] = [x for x in self.cfg["contactos"] if x["codigo"] != c["codigo"]
                                 and not (c["numero"] and x.get("numero") == c["numero"])] + [c]
        self.guardar()
        if c["verificado"]:
            threading.Thread(target=self._completar, args=(c,), daemon=True).start()
        return {"codigo": c["codigo"], "usuario": directorio.usuario("", c["numero"]) if c["numero"] else "", "verificado": c["verificado"],
                "nombre": c["nombre"]}

    def destino(self, codigo):
        """Misma red → directo por la red local (más rápido). Si no → por internet. Siempre cifrado, y solo si demuestra que
        es él: en la red local con el certificado de su huella, que cualquiera puede anunciar pero nadie más puede usar."""
        c = next((c for c in self.cfg["contactos"] if c["codigo"] == codigo), None)
        if not c:
            raise ValueError("Ese contacto ya no existe.")
        d, impostor = self.ls.dispositivos.get(c.get("huella") or "-"), None
        if d and d["protocolo"] == "https" and time.time() - d["visto"] < 900:
            try:
                self.ls._peticion(d, "GET", f"{API}/info", None, 5)
                return {**d, "alias": c["nombre"], "contacto": c["clave"]}
            except canal.Suplantacion as e:
                impostor = e
            except (OSError, http.client.HTTPException):
                pass      # ya no está en la red
        try:
            return self._por_internet(c)
        except ValueError as e:
            raise impostor or e from None

    def _por_internet(self, c):
        sin_conexion = False
        try:
            c["clave"], c["numero"], _, ficha = self.verificar(c["codigo"], c.get("clave") or None)
            c["ficha"] = ficha or c.get("ficha", "")
        except (OSError, http.client.HTTPException):
            sin_conexion = True
        except ValueError as e:
            if "suplantación" in str(e) or "identidad" in str(e):
                raise   # nunca enviar a quien no demuestra ser tu contacto
            sin_conexion = True
        if sin_conexion:
            # quizá su código cambió: se busca en su ficha (no se puede bloquear) o, si no la hay, por su número
            if c.get("ficha"):
                nuevo = self._ficha(bytes.fromhex(c["ficha"]))
            elif c.get("numero"):
                nuevo = self.resolver(c["numero"])
            else:
                raise ValueError(f"No se pudo conectar con {c['nombre']} (¿tiene Nidus abierto?).")
            if c.get("clave") and nuevo["clave"] != c["clave"]:
                raise ValueError("La identidad de ese contacto ha cambiado: no se envía nada.")
            c["codigo"] = nuevo["codigo"]
            try:
                c["clave"], c["numero"], _, _ = self.verificar(c["codigo"], c.get("clave") or None)
            except (OSError, http.client.HTTPException):
                raise ValueError(f"No se pudo conectar con {c['nombre']} (¿tiene Nidus abierto?).") from None
        c["verificado"] = True
        self.guardar()
        if c.get("huella"):
            threading.Thread(target=self._completar, args=(c,), daemon=True).start()     # por si ha cambiado
        else:
            self._completar(c)
        return {**self.equipo(c["codigo"], c["nombre"]), "contacto": c["clave"]}

    # ---------- quién envía
    def _envio(self, para, archivos):
        return b"nidus-envio-v2\0" + bytes.fromhex(para) + hashlib.sha256(json.dumps(archivos, sort_keys=True).encode()).digest()

    def credencial(self, para, archivos):
        """Para que tu contacto sepa que el envío es tuyo. `para` es su clave de identidad, no lo que anuncia en la red: así, quien
        lo recibe no puede reenviárselo a otro como si fuera tuyo. Solo vale para esos archivos."""
        return {"clave": self.clave.hex(), "firma": directorio.firmar(self.semilla, self._envio(para, archivos)).hex()}

    def reconocer(self, credencial, archivos):
        """El nombre que le diste a ese contacto, o "" si no lo es o no lo demuestra. El que dice de sí mismo no cuenta."""
        d = credencial if isinstance(credencial, dict) else {}
        c = next((c for c in self.cfg["contactos"] if c.get("clave") and c["clave"] == d.get("clave")), None)
        try:
            bien = c and directorio.verificar(bytes.fromhex(c["clave"]), self._envio(self.clave.hex(), archivos), bytes.fromhex(d["firma"]))
        except (KeyError, TypeError, ValueError):
            bien = False
        return c["nombre"] if bien else ""

    # ---------- compartir por enlace
    def compartir(self, ruta):
        if not os.path.isfile(ruta):
            raise ValueError("Elige un archivo.")
        token = secrets.token_hex(16)
        self._caducar()
        self.cfg["compartidos"][token] = {"ruta": ruta, "nombre": os.path.basename(ruta), "creado": time.time()}
        self.guardar()
        return token

    def _caducar(self):
        """Un enlace olvidado no se queda abierto para siempre."""
        c, ahora = self.cfg["compartidos"], time.time()
        for t in [t for t, x in list(c.items()) if ahora - x.get("creado", 0) > DURA_ENLACE]:
            c.pop(t, None)

    def dejar_de_compartir(self, token):
        self.cfg["compartidos"].pop(token, None)
        self.guardar()

    def servir_compartido(self, h, token):
        self._caducar()
        c = self.cfg["compartidos"].get(token)
        if not c or not os.path.isfile(c["ruta"]):
            return h._json(404, {"message": "Ese enlace ya no se comparte"})
        h.send_response(200)
        h.send_header("Content-Type", "application/octet-stream")
        h.send_header("Content-Length", str(os.path.getsize(c["ruta"])))
        h.send_header("X-Nombre", urllib.parse.quote(c["nombre"]))
        h.end_headers()
        with open(c["ruta"], "rb") as f:
            shutil.copyfileobj(f, h.wfile, 65536)
        sistema.notificar("Nidus Conecta", f"Alguien ha descargado «{c['nombre']}» con tu enlace.")

    def descargar_enlace(self, enlace):
        ticket, token = parsear_enlace(enlace)
        did = secrets.token_hex(4)
        st = self.descargas[did] = {"id": did, "nombre": "…", "bytes": 0, "total": 0, "estado": "conectando",
                                    "error": "", "ruta": "", "inicio": time.time()}

        def bajar():
            try:
                c = http.client.HTTPConnection("127.0.0.1", self.tunel(ticket), timeout=90)
                c.request("GET", f"/nidus/compartido/{token}")
                r = c.getresponse()
                if r.status != 200:
                    raise ValueError("Ese enlace ya no se comparte." if r.status == 404 else f"El otro PC respondió {r.status}.")
                total, carpeta = r.getheader("Content-Length") or "", Path(self.ls.cfg["carpeta"])
                if not re.fullmatch(r"\d{1,16}", total, re.A):
                    raise ValueError("El otro PC no dice cuánto ocupa el archivo: no se descarga.")
                total = int(total)
                nombre = partes_seguras(limpio(urllib.parse.unquote(r.getheader("X-Nombre", "archivo")), 200))[-1]
                carpeta.mkdir(parents=True, exist_ok=True)
                if shutil.disk_usage(carpeta).free < total + 200 * 1024 * 1024:
                    raise ValueError("No hay sitio en el disco para ese archivo.")
                if st["estado"] == "conectando":
                    st.update(nombre=nombre, total=total, estado="descargando")

                def trozos():
                    while trozo := r.read(65536):
                        if st["estado"] == "cancelada":
                            raise ValueError("Cancelada.")
                        st["bytes"] += len(trozo)
                        self.sigue_en_uso(ticket)
                        yield trozo
                    if st["bytes"] != total or st["estado"] == "cancelada":
                        raise ValueError("La descarga se cortó; vuelve a intentarlo.")
                destino = guardar_flujo(carpeta / nombre, trozos(), total)
                st.update(estado="ok", ruta=str(destino))
            except (OSError, http.client.HTTPException, ValueError) as e:
                if st["estado"] != "cancelada":
                    st.update(estado="error", error=str(e) if isinstance(e, ValueError) else (
                        f"No se pudo guardar: {e.strerror}." if isinstance(e, OSError) and e.filename else
                        "No se pudo conectar con el otro PC (¿tiene Nidus abierto y Conecta activado?)."))
        threading.Thread(target=bajar, daemon=True).start()
        return did

    def cancelar_descarga(self, did):
        st = self.descargas.get(did)
        if st and st["estado"] in ("conectando", "descargando"):
            st.update(estado="cancelada", error="Cancelada")

    def estado_ui(self):
        self._caducar()
        return {
            "activo": bool(self.cfg.get("activo")), "estado": self.estado, "error": self.error, "codigo": self.ticket,
            "numero": self.numero if self.cfg.get("secreto") else "", "usuario": self.usuario if self.cfg.get("secreto") else "", "nombre_publico": self.cfg.get("nombre_publico", ""),
            "enlace_contacto": self.enlace_contacto if self.cfg.get("secreto") else "", "bloqueado": dict(self.bloqueado),
            "publicado": self.publicado, "contactos": self.cfg["contactos"],
            "compartidos": [{"token": t, "nombre": c["nombre"], "ruta": c["ruta"], "existe": os.path.isfile(c["ruta"]),
                             "caduca": c.get("creado", 0) + DURA_ENLACE,
                             "enlace": f"{PREFIJO}{self.ticket}/{t}" if self.ticket else ""}
                            for t, c in list(self.cfg["compartidos"].items())],
            "descargas": sorted(self.descargas.values(), key=lambda d: -d["inicio"])[:10],
        }
