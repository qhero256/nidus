"""Nidus · canal seguro: por aquí hablan entre sí dos Nidus (chat y escritorio remoto), sea cual sea el camino.

- Camino: la red local, el túnel de Nidus Conecta (internet) o Bluetooth. El canal no se fía de ninguno.
- TLS 1.3 con un certificado de usar y tirar (cada arranque de Nidus crea el suyo): cifrado con secreto hacia adelante.
- Identidad: los dos firman con su clave Ed25519 la huella de ese certificado, los retos y las dos claves. Quien se ponga
  en medio tendría otro certificado, así que las firmas no le sirven: ni puede leer ni hacerse pasar por nadie.
- Clave del escritorio remoto: SPAKE2+ (RFC 9383) sobre edwards25519. La clave nunca viaja, y quien escuche o suplante
  a uno de los dos no se lleva nada con lo que probar claves en su casa: cada intento pasa por el otro equipo.
"""
import contextlib
import functools
import hashlib
import hmac
import json
import os
import queue
import secrets
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time

import directorio

RUTA = "/nidus/canal"
MAX_JSON = 256 * 1024
MAX_SALUDO = 16 * 1024      # hasta saber quién es, nadie ocupa más
MAX_BIN = 8 * 1024 * 1024     # un cuadro entero de una pantalla muy grande
ESPERA = 25                   # s por lectura mientras se saludan
SALUDO = 45                  # s para el saludo entero
SILENCIO = 90                 # s sin noticias del otro (manda latidos): conexión muerta
LATIDO = 30


class ErrorCanal(ValueError):
    """Fallo que se puede enseñar tal cual al usuario."""


class Suplantacion(ErrorCanal):
    """El otro lado no demuestra ser quien dice."""


# ---------------------------------------------------------------- certificado P-256 de usar y tirar, sin dependencias
_p = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
_n = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _ec_suma(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % _p == 0:
            return None
        m = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, _p) % _p
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, _p) % _p
    x = (m * m - a[0] - b[0]) % _p
    return x, (m * (a[0] - x) - a[1]) % _p


def _ec_por(k, punto):
    r, k = None, k + secrets.randbits(128) * _n     # el mismo punto, pero lo que tarda ya no dice nada de la clave
    while k:
        if k & 1:
            r = _ec_suma(r, punto)
        punto, k = _ec_suma(punto, punto), k >> 1
    return r


def _der(tag, *partes):
    c = b"".join(partes)
    n = len(c)
    largo = bytes([n]) if n < 128 else (lambda b: bytes([0x80 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + largo + c


def _entero(n):
    return _der(2, n.to_bytes(n.bit_length() // 8 + 1, "big"))


_CURVA, _FIRMA = bytes.fromhex("06082a8648ce3d030107"), bytes.fromhex("300a06082a8648ce3d040302")


def _publica(d):
    x, y = _ec_por(d, _G)
    return b"\x00\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def spki(d):
    """La clave pública de `d` como va en el certificado: su huella no cambia aunque el certificado se renueve."""
    return _der(0x30, _der(0x30, bytes.fromhex("06072a8648ce3d0201"), _CURVA), _der(3, _publica(d)))


def certificado(d=0, ip="", equipo="", dias=0):
    """(certificado DER, clave PEM) autofirmados. Entre dos Nidus el nombre y las fechas dan igual: la identidad la prueban
    las firmas. Con `ip`, `equipo` y `dias` sale uno que admiten los navegadores (el del móvil)."""
    d = d or secrets.randbelow(_n - 1) + 1
    extras, fechas = b"", (b"200101000000Z", b"491231235959Z")
    if dias:
        fechas = [time.strftime("%y%m%d%H%M%SZ", time.gmtime(time.time() + n * 86400)).encode() for n in (-1, dias - 1)]
        nombres = _der(0x30, _der(0x87, bytes(map(int, ip.split(".")))) if ip else b"", _der(0x82, equipo.encode()))
        extras = _der(0xA3, _der(0x30, _der(0x30, bytes.fromhex("0603551d11"), _der(4, nombres)),                        # SAN
                                 _der(0x30, bytes.fromhex("0603551d25"), _der(4, bytes.fromhex("300a06082b06010505070301")))))  # servidor web
    nombre = _der(0x30, _der(0x31, _der(0x30, bytes.fromhex("0603550403"), _der(0x0C, b"nidus"))))
    tbs = _der(0x30, _der(0xA0, _entero(2)), _entero(secrets.randbits(120) | 1), _FIRMA, nombre,
               _der(0x30, *(_der(0x17, f) for f in fechas)), nombre, spki(d), extras)
    h, r, s = int.from_bytes(hashlib.sha256(tbs).digest(), "big"), 0, 0
    while not r or not s:
        k = secrets.randbelow(_n - 1) + 1
        r = _ec_por(k, _G)[0] % _n
        s = pow(k, -1, _n) * (h + r * d) % _n
    return _der(0x30, tbs, _FIRMA, _der(3, b"\x00", _der(0x30, _entero(r), _entero(s)))), clave_pem(d)


def clave_pem(d):
    der = _der(0x30, _entero(1), _der(4, d.to_bytes(32, "big")), _der(0xA0, _CURVA), _der(0xA1, _der(3, _publica(d))))
    return ssl.DER_cert_to_PEM_cert(der).replace("CERTIFICATE", "EC PRIVATE KEY")


def contexto_con(cert_pem, clave_pem, lado=ssl.PROTOCOL_TLS_SERVER):
    """Contexto TLS con ese certificado. `ssl` solo carga claves desde un archivo: vive un instante, 0600 y en RAM si se
    puede. Como cliente no comprueba nada: quien lo use tiene que comparar la huella del otro."""
    c = ssl.SSLContext(lado)
    if lado == ssl.PROTOCOL_TLS_CLIENT:
        c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    else:                   # sin reanudar sesiones: cada conexión se identifica entera. Y si el otro se va sin leer sus vales, macOS no se entera
        c.num_tickets = 0
    f, ruta = tempfile.mkstemp(dir="/dev/shm" if sys.platform == "linux" and os.path.isdir("/dev/shm") else None)   # mkstemp: solo su dueño lo lee
    try:
        with os.fdopen(f, "w") as a:
            a.write(clave_pem + cert_pem)
        c.load_cert_chain(ruta)
    finally:
        os.unlink(ruta)
    return c


@functools.lru_cache(maxsize=1)
def _servidor():
    cert, clave = certificado()
    c = contexto_con(ssl.DER_cert_to_PEM_cert(cert), clave)
    c.minimum_version = ssl.TLSVersion.TLSv1_3
    return c, hashlib.sha256(cert).digest()


@functools.lru_cache(maxsize=1)
def _cliente():
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE   # se comprueba después, con las firmas
    c.minimum_version = ssl.TLSVersion.TLSv1_3
    return c


# ---------------------------------------------------------------- el canal
class Canal:
    """Tramas JSON o binarias sobre TLS. Se puede leer desde un hilo y escribir desde otros a la vez: el objeto TLS (que no
    lo admite) se toca siempre con `_tls_libre`, y la red se espera fuera de ese cerrojo."""

    def __init__(self, sock, ctx, servidor, via=""):
        self.sock, self.via = sock, via
        self._ent, self._sal = ssl.MemoryBIO(), ssl.MemoryBIO()
        self._tls = ctx.wrap_bio(self._ent, self._sal, server_side=servidor)
        self._tls_libre, self._turno = threading.Lock(), threading.Lock()
        self._cuenta, self._dentro = threading.Lock(), 0     # hilos que están leyendo o escribiendo en la red ahora mismo
        self._buf = bytearray()
        self.abierto, self.cortado = True, False      # cortado: lo cerró este lado, y lo que quedara por leer ya no vale
        self.clave = self.para = ""
        self.uso = self.desde = time.time()     # última trama de verdad (sin contar latidos) y cuándo nació
        self.entrante = servidor
        self.en_uso = lambda: None    # lo llama cada latido: por internet, mantiene vivo el túnel

    def _meter(self):
        with self._en_la_red():
            d = self.sock.recv(65536)
        if not d:
            raise ConnectionError("El otro equipo cerró la conexión.")
        with self._tls_libre:
            self._ent.write(d)

    def _negociar(self):
        while True:
            try:
                self._tls.do_handshake()
                falta = False
            except ssl.SSLWantReadError:
                falta = True
            if self._sal.pending:
                with self._en_la_red():
                    self.sock.sendall(self._sal.read())
            if not falta:
                return
            self._meter()

    def enviar(self, datos):
        """dict → trama JSON; bytes → trama binaria."""
        binaria = not isinstance(datos, dict)
        cuerpo = datos if binaria else json.dumps(datos, ensure_ascii=False, separators=(",", ":")).encode()
        if len(cuerpo) > (MAX_BIN if binaria else MAX_JSON):
            raise ErrorCanal("Mensaje demasiado grande.")
        trama = memoryview(struct.pack(">BI", binaria, len(cuerpo)) + cuerpo)
        with self._turno:
            if not self.abierto:
                raise ConnectionError("El canal está cerrado.")
            try:
                while trama:
                    with self._tls_libre:
                        n = self._tls.write(trama[:262144])
                        cifrado = self._sal.read()
                    with self._en_la_red():
                        self.sock.sendall(cifrado)
                    trama = trama[n:]
            except (OSError, ValueError):
                self._soltar()   # una trama a medias estropea todo lo que venga detrás (lo ya recibido aún se puede leer)
                raise
        if datos != {"t": "."}:
            self.uso = time.time()

    def _leer(self, n):
        while len(self._buf) < n:
            try:
                with self._tls_libre:
                    d = self._tls.read(262144)
                if not d:
                    raise ConnectionError("El otro equipo cerró la conexión.")
                self._buf += d
            except ssl.SSLWantReadError:
                self._meter()
        d = bytes(self._buf[:n])
        del self._buf[:n]
        return d

    def recibir(self):
        """La siguiente trama (dict o bytes). Los latidos no salen de aquí."""
        while True:
            if self.cortado:
                raise ConnectionError("El canal está cerrado.")
            tipo, n = struct.unpack(">BI", self._leer(5))
            if tipo > 1 or n > (MAX_SALUDO if not self.clave else MAX_BIN if tipo else MAX_JSON):
                raise ErrorCanal("Trama no válida.")
            d = self._leer(n)
            if tipo:
                self.uso = time.time()
                return d
            try:
                d = json.loads(d)
            except (ValueError, RecursionError):
                d = None
            if not isinstance(d, dict):
                raise ErrorCanal("Trama no válida.")
            if d.get("t") != ".":
                self.uso = time.time()
                return d

    def cerrar(self):
        self.cortado = True
        self._soltar()

    @contextlib.contextmanager
    def _en_la_red(self):
        with self._cuenta:
            self._dentro += 1
        try:
            yield
        finally:
            with self._cuenta:
                self._dentro -= 1
                ultimo = not self._dentro and not self.abierto
            if ultimo:
                self._cerrar_sock()

    def _soltar(self):
        """Corta la conexión. Si otro hilo está dentro, la cierra él al salir: en macOS, cerrarla por debajo lo dejaba dormido."""
        with self._cuenta:
            self.abierto = False
            nadie = not self._dentro
        try:
            self.sock.shutdown(socket.SHUT_RDWR)      # despierta a quien lea o escriba
        except OSError:
            pass
        if nadie:
            self._cerrar_sock()

    def _cerrar_sock(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def latir(self):
        """Un latido cada 30 s mientras siga abierto: así cada lado nota enseguida si el otro desapareció."""
        def f():
            while self.abierto:
                time.sleep(LATIDO)
                try:
                    self.en_uso()
                    self.enviar({"t": "."})
                except (OSError, ValueError):
                    return
        self.sock.settimeout(SILENCIO)
        threading.Thread(target=f, daemon=True).start()


class Tubo:
    """Un extremo de un canal dentro de este mismo Nidus: el móvil vinculado que mira este PC. No sale a la red (el tramo
    hasta el móvil ya va por TLS), así que habla como `Canal`, pero sin cifrar otra vez."""
    via = "movil"

    def __init__(self, clave):
        self.clave, self.cola, self.otro, self.abierto, self.cortado = clave, queue.Queue(64), None, True, False

    def enviar(self, datos):
        while self.abierto:
            try:
                return self.otro.cola.put(datos, timeout=0.5)
            except queue.Full:
                pass
        raise ConnectionError("El canal está cerrado.")

    def recibir(self):
        while not self.cortado:
            try:
                return self.cola.get(timeout=0.5 if self.abierto else 0)
            except queue.Empty:
                if not self.abierto:
                    break
        raise ConnectionError("Se cortó la conexión.")

    def cerrar(self):
        self.cortado = True
        self.abierto = self.otro.abierto = False

    def latir(self):
        pass


def tubo(quien_entra, anfitrion):
    """(lado de quien entra, lado del anfitrión). Cada lado lleva en `clave` la del otro, como en `Canal`."""
    a, b = Tubo(anfitrion), Tubo(quien_entra)
    a.otro, b.otro = b, a
    return a, b


def _firmado(papel, cert, reto_s, reto_c, clave_s, clave_c, para):
    return b"\0".join((b"nidus-canal-v1", papel, cert.hex().encode(), reto_s, reto_c, clave_s, clave_c, para.encode()))


def clave_buena(hexa):
    """¿Es una clave Ed25519 de verdad? Las de orden pequeño valdrían para cualquiera: fuera."""
    try:
        pub = bytes.fromhex(hexa)
        if len(pub) != 32 or pub.hex() != hexa:
            return False
        p = directorio._por(8, directorio._decod(pub))
        return p[0] % directorio._P != 0
    except (ValueError, TypeError):
        return False


def mensaje(c):
    """La siguiente trama, que durante un saludo solo puede ser JSON."""
    d = c.recibir()
    if not isinstance(d, dict):
        raise ErrorCanal("Saludo no válido.")
    return d


def _campo(d, k, n=64):
    v = d.get(k) if isinstance(d, dict) else None
    if not isinstance(v, str) or len(v) != n or any(c not in "0123456789abcdef" for c in v):
        raise ErrorCanal("El otro equipo no habla como un Nidus.")
    return v


def abrir(sock, semilla, para, esperada="", via=""):
    """Lado que llama. `esperada`: la clave del contacto; si contesta otro, no se sigue (ni se le dice quiénes somos)."""
    sock.settimeout(ESPERA)
    c = Canal(sock, _cliente(), False, via)
    try:
        c._negociar()
        cert = hashlib.sha256(c._tls.getpeercert(True)).digest()
        hola = mensaje(c)
        clave_s, reto_s = _campo(hola, "clave"), _campo(hola, "reto")
        if esperada and clave_s != esperada:
            raise Suplantacion("Quien contesta no es tu contacto: su identidad no coincide. No se ha enviado nada.")
        clave_c, reto_c = directorio.publica(semilla).hex(), secrets.token_hex(32)
        if clave_s == clave_c:
            raise ErrorCanal("Ese eres tú.")
        c.enviar({"clave": clave_c, "reto": reto_c, "para": para})
        datos = (cert, reto_s.encode(), reto_c.encode(), clave_s.encode(), clave_c.encode(), para)
        firma = _campo(mensaje(c), "firma", 128)
        if not clave_buena(clave_s) or not directorio.verificar(bytes.fromhex(clave_s), _firmado(b"servidor", *datos), bytes.fromhex(firma)):
            raise Suplantacion("La firma del otro equipo no es válida: posible suplantación.")
        c.enviar({"firma": directorio.firmar(semilla, _firmado(b"cliente", *datos)).hex()})
        r = mensaje(c)
        if r.get("ok") is not True:
            raise ErrorCanal(str(r.get("error") or "El otro equipo no aceptó la conexión.")[:200])
        c.clave, c.para = clave_s, para
        c.latir()
        return c
    except BaseException:
        c.cerrar()
        raise


def aceptar(sock, semilla, admite, via=""):
    """Lado que escucha. `admite(clave, para)` devuelve "" o el motivo para decir que no."""
    sock.settimeout(ESPERA / 2)      # menos que quien llama: un turno vale más que la paciencia
    ctx, cert = _servidor()
    c = Canal(sock, ctx, True, via)
    try:
        c._negociar()
        clave_s, reto_s = directorio.publica(semilla).hex(), secrets.token_hex(32)
        c.enviar({"v": 1, "clave": clave_s, "reto": reto_s})
        hola = mensaje(c)
        clave_c, reto_c, para = _campo(hola, "clave"), _campo(hola, "reto"), str(hola.get("para"))[:20]
        datos = (cert, reto_s.encode(), reto_c.encode(), clave_s.encode(), clave_c.encode(), para)
        c.enviar({"firma": directorio.firmar(semilla, _firmado(b"servidor", *datos)).hex()})
        firma = _campo(mensaje(c), "firma", 128)
        if not clave_buena(clave_c) or not directorio.verificar(bytes.fromhex(clave_c), _firmado(b"cliente", *datos), bytes.fromhex(firma)):
            raise Suplantacion("Firma no válida.")
        no = "Ese eres tú." if clave_c == clave_s else admite(clave_c, para)
        if no:
            c.enviar({"error": no})
            raise ErrorCanal(no)
        c.enviar({"ok": True})
        c.clave, c.para = clave_c, para
        c.latir()
        return c
    except BaseException:
        c.cerrar()
        raise


def marcar(ip, puerto, espera=10):
    """Conexión TCP con otro Nidus, ya cambiada de HTTP al canal. Entra por el servidor de siempre: ningún puerto nuevo."""
    s = socket.create_connection((ip, puerto), espera)
    try:
        s.settimeout(ESPERA)
        s.sendall(f"POST {RUTA} HTTP/1.1\r\nHost: nidus\r\nConnection: Upgrade\r\nUpgrade: nidus-canal\r\nContent-Length: 0\r\n\r\n".encode())
        r = b""
        while not r.endswith(b"\r\n\r\n"):   # de uno en uno: lo que venga detrás ya es del canal
            b = s.recv(1)
            if not b or len(r) > 4096:
                raise ErrorCanal("Ese equipo no tiene un Nidus con chat: que lo actualice.")
            r += b
        if b" 101 " not in r.split(b"\r\n", 1)[0]:
            raise ErrorCanal("Ese equipo no tiene un Nidus con chat: que lo actualice.")
        return s
    except BaseException:
        s.close()
        raise


def _cortar(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass      # ya se había cerrado


class Puerta:
    """Reparte los canales que llegan. Pocos saludos a la vez y pocos canales de desconocidos: firmar cuesta CPU, cualquiera
    de la red puede llamar y nadie debe poder ocupar el sitio de tus contactos."""

    def __init__(self, semilla):
        self.semilla = semilla        # función: la identidad se crea la primera vez que hace falta
        self.servicios = {}           # "chat" → (admite(clave), atiende(canal))
        self.conocido = lambda clave: False      # lo pone el chat: ¿es de los tuyos?
        self.turno = threading.Condition()
        self.saludando, self.abiertos = [], []   # de dónde viene cada saludo; (clave, conocido) de cada canal

    def _cabe(self, clave, conocido):
        claves = [k for k, _ in self.abiertos]
        return len(claves) < 64 and claves.count(clave) < 4 and (conocido or sum(not c for _, c in self.abiertos) < 16)

    def _admite(self, clave, para):
        s = self.servicios.get(para)
        if not s:
            return "Ese Nidus no ofrece esa función."
        return s[0](clave) or ("" if self._cabe(clave, self.conocido(clave)) else "Ese Nidus está ocupado. Prueba en un momento.")

    def _saludar(self, sock, via):
        """El saludo, por turnos: hasta 3 a la vez desde un mismo equipo (por internet todos llegan por el túnel) y 32 en total."""
        origen = via
        if via == "red":
            try:
                origen = sock.getpeername()[0]
            except (OSError, IndexError):
                pass
        tope = 16 if via == "internet" else 3
        with self.turno:
            if not self.turno.wait_for(lambda: len(self.saludando) < 32 and self.saludando.count(origen) < tope, 5):
                raise ConnectionError("Demasiados saludos a la vez.")
            self.saludando.append(origen)
        reloj = threading.Timer(SALUDO, _cortar, (sock,))   # quien va byte a byte no se queda el turno
        reloj.daemon = True
        try:
            reloj.start()
            return aceptar(sock, self.semilla(), self._admite, via)
        finally:
            reloj.cancel()
            with self.turno:
                self.saludando.remove(origen)
                self.turno.notify_all()

    def atender(self, sock, via):
        try:
            c = self._saludar(sock, via)
            sitio = None
            try:
                conocido = self.conocido(c.clave)
                with self.turno:
                    if not self._cabe(c.clave, conocido):    # otros entraron mientras saludaba
                        return
                    sitio = (c.clave, conocido)
                    self.abiertos.append(sitio)
                self.servicios[c.para][1](c)
            finally:
                c.cerrar()
                if sitio:
                    with self.turno:
                        self.abiertos.remove(sitio)
        except (OSError, ValueError):
            pass   # se fue, no era un Nidus o no demostró quién es


def codigo_seguridad(a, b):
    """40 cifras iguales en los dos equipos: si coinciden al compararlas en persona o por teléfono, no hay nadie en medio."""
    h = b"nidus-seguridad-v1" + b"".join(sorted((bytes.fromhex(a), bytes.fromhex(b))))
    for _ in range(5000):
        h = hashlib.sha512(h).digest()
    return " ".join(f"{int.from_bytes(h[i:i + 5], 'big') % 100000:05d}" for i in range(0, 40, 5))


# ---------------------------------------------------------------- SPAKE2+ (RFC 9383) sobre edwards25519
# M y N salen de la receta del RFC 9382 (apéndice B): nadie conoce su logaritmo. La prueba vuelve a generarlos.
_M = directorio._decod(bytes.fromhex("d048032c6ea0b6d697ddc2e86bda85a33adac920f1bf18e1b0c6d166a5cecdaf"))
_N = directorio._decod(bytes.fromhex("d3bfb518f44f3430f29d0c92af503865a1ed3281dc69b35dd868ba85f886c4ab"))
_L = directorio._L


def _menos(p):
    return -p[0] % directorio._P, p[1], p[2], -p[3] % directorio._P


def _secretos(clave, sal):
    h = hashlib.scrypt(clave.encode("utf-8"), salt=b"nidus-escritorio-v1" + sal, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=80)
    return int.from_bytes(h[:40], "big") % _L, int.from_bytes(h[40:], "big") % _L


def pake_registro(clave):
    """Lo que guarda el equipo de esa clave: ni la clave ni nada con lo que se pueda entrar (solo comprobar a quien la sabe)."""
    sal = secrets.token_bytes(16)
    w0, w1 = _secretos(clave, sal)
    return {"sal": sal.hex(), "w0": f"{w0:064x}", "l": directorio._cod(directorio._por_secreto(w1)).hex()}


def _punto(b):
    if not isinstance(b, str) or len(b) != 64:
        raise ErrorCanal("Saludo no válido.")
    return directorio._decod(bytes.fromhex(b))


def _pake_claves(ids, x, y, z, v, w0):
    if z[0] % directorio._P == 0 or v[0] % directorio._P == 0:
        raise ErrorCanal("Saludo no válido.")
    tt = b"".join(struct.pack("<Q", len(p)) + p for p in (
        b"nidus-escritorio-v1", *ids, x, y, directorio._cod(z), directorio._cod(v), w0.to_bytes(32, "big")))
    k = hashlib.sha512(tt).digest()
    return (hmac.new(k[:32], b"quien entra" + y, "sha256").hexdigest(), hmac.new(k[32:], b"anfitrion" + x, "sha256").hexdigest())


def pake_entrar(canal, clave, ids):
    """Quien se conecta. ids: (clave pública de quien entra, la del anfitrión), ya probadas por el canal."""
    sal = mensaje(canal)
    if sal.get("t") != "clave":
        raise ErrorCanal(str(sal.get("error") or "Ese equipo no permite entrar.")[:200])
    w0, w1 = _secretos(clave, bytes.fromhex(_campo(sal, "sal", 32)))
    por, suma = directorio._por_secreto, directorio._sumar
    a = secrets.randbelow(_L - 1) + 1
    x = directorio._cod(suma(por(a, directorio._B), por(w0, _M)))
    canal.enviar({"x": x.hex()})
    r = mensaje(canal)
    y = suma(_punto(r.get("y")), _menos(por(w0, _N)))
    prueba, suya = _pake_claves(ids, x, bytes.fromhex(r["y"]), por(8 * a, y), por(8 * w1, y), w0)
    canal.enviar({"prueba": prueba})
    r = mensaje(canal)
    if not hmac.compare_digest(str(r.get("prueba", "")).encode(), suya.encode()):
        raise ErrorCanal(str(r.get("error") or "Clave incorrecta.")[:200])


def pake_comprobar(canal, reg, ids):
    """El anfitrión, con lo que guardó `pake_registro`. Devuelve si quien entra sabe la clave."""
    w0 = int(reg["w0"], 16)
    canal.enviar({"t": "clave", "sal": reg["sal"]})
    por, suma = directorio._por_secreto, directorio._sumar
    x = _punto(mensaje(canal).get("x"))
    b = secrets.randbelow(_L - 1) + 1
    y = directorio._cod(suma(por(b, directorio._B), por(w0, _N)))
    canal.enviar({"y": y.hex()})
    limpio = suma(x, _menos(por(w0, _M)))
    suya, mia = _pake_claves(ids, directorio._cod(x), y, por(8 * b, limpio), por(8 * b, _punto(reg["l"])), w0)
    if not hmac.compare_digest(str(mensaje(canal).get("prueba", "")).encode(), suya.encode()):
        return False
    canal.enviar({"prueba": mia})
    return True
