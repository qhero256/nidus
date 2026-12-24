"""Nidus · directorio sin servidor propio: número, nombre o enlace → código de Nidus Conecta.

- Los registros son paquetes DNS firmados (pkarr) en la DHT pública de BitTorrent, publicados y leídos a
  través de relés pkarr. Solo guardan direcciones; nunca archivos.
- Cada Nidus tiene una FICHA firmada con una clave que solo él tiene (semilla_propia): nadie más puede
  escribirla ni bloquearla. Tus contactos la guardan, así que te encuentran aunque cambie tu código.
- El NÚMERO y el NOMBRE son atajos públicos que apuntan a la ficha. Como cualquiera puede calcular su
  entrada, alguien podría ocuparla (bloquearla), pero nunca suplantarte: el número sale de scrypt(tu clave
  pública + una sal) y al conectar el otro Nidus firma un reto. Si te bloquean el número, se cambia la sal y
  tienes uno nuevo al instante, sin perder contactos.
- Ed25519 en Python puro (RFC 8032), para firmar sin dependencias.
"""
import base64
import functools
import hashlib
import http.client
import re
import secrets
import struct
import threading
import time
import urllib.request

import sistema

RELES = ["https://relay.pkarr.org", "https://pkarr.pubky.app", "https://pkarr.pubky.org", "https://dns.iroh.link/pkarr"]
CADUCA = 3 * 3600   # s: un registro más antiguo se considera abandonado (Nidus lo renueva cada hora)
FUTURO = 600        # s: un registro fechado más adelante que esto es falso y se ignora

# ---------------------------------------------------------------- Ed25519 (RFC 8032)
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _inv(x):
    return pow(x, _P - 2, _P)


def _x(y, signo):
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        if signo:
            raise ValueError("punto no válido")
        return 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    if (x * x - x2) % _P:
        raise ValueError("punto no válido")
    return _P - x if (x & 1) != signo else x


_BY = 4 * _inv(5) % _P
_BX = _x(_BY, 0)
_B = (_BX, _BY, 1, _BX * _BY % _P)


def _sumar(p, q):
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _por(s, p):
    q = (0, 1, 1, 0)
    while s:
        if s & 1:
            q = _sumar(q, p)
        p, s = _sumar(p, p), s >> 1
    return q


@functools.lru_cache(maxsize=8)
def _dobles(p):
    d = [p]
    for _ in range(383):
        d.append(_sumar(d[-1], d[-1]))
    return d


def _por_secreto(s, p=_B):
    """s·p sin que lo que tarda diga nada de `s`: siempre las mismas sumas, y tanto `s` como las coordenadas van disfrazados
    con números al azar distintos cada vez (sumar un múltiplo de 8·L no cambia el resultado)."""
    s += secrets.randbits(128) * 8 * _L
    z = secrets.randbelow(_P - 1) + 1
    q = (0, z, z, 0)
    for i, d in enumerate(_dobles(p)):
        q = (q, _sumar(q, d))[s >> i & 1]
    return q


def _cod(p):
    zi = _inv(p[2])
    x, y = p[0] * zi % _P, p[1] * zi % _P
    return (y | (x & 1) << 255).to_bytes(32, "little")


def _decod(b):
    y = int.from_bytes(b, "little")
    signo, y = y >> 255, y & ((1 << 255) - 1)
    if y >= _P:
        raise ValueError("punto no válido")
    x = _x(y, signo)
    return x, y, 1, x * y % _P


def _hash(*partes):
    return int.from_bytes(hashlib.sha512(b"".join(partes)).digest(), "little")


def _expandir(semilla):
    h = hashlib.sha512(semilla).digest()
    a = int.from_bytes(h[:32], "little") & ((1 << 254) - 8) | (1 << 254)
    return a, h[32:]


@functools.lru_cache(maxsize=8)      # siempre las mismas pocas semillas, y cada cuenta son milisegundos de CPU
def publica(semilla):
    return _cod(_por_secreto(_expandir(semilla)[0]))


def firmar(semilla, mensaje):
    a, prefijo = _expandir(semilla)
    pub = _cod(_por_secreto(a))
    r = _hash(prefijo, mensaje) % _L
    rr = _cod(_por_secreto(r))
    return rr + ((r + _hash(rr, pub, mensaje) * a) % _L).to_bytes(32, "little")


def verificar(pub, mensaje, firma):
    if len(firma) != 64 or len(pub) != 32:
        return False
    try:
        a, r = _decod(pub), _decod(firma[:32])
    except ValueError:
        return False
    s = int.from_bytes(firma[32:], "little")
    if s >= _L:
        return False
    p, q = _por(s, _B), _sumar(r, _por(_hash(firma[:32], pub, mensaje) % _L, a))
    return (p[0] * q[2] - q[0] * p[2]) % _P == 0 and (p[1] * q[2] - q[1] * p[2]) % _P == 0


# ---------------------------------------------------------------- números y nombres
@functools.lru_cache(maxsize=256)
def numero(pub, sal=b""):
    """12 cifras derivadas de la clave pública: «4829-1350-7716».
    Con scrypt (lento y con mucha memoria a propósito): buscar otra clave que dé el mismo número costaría
    miles de años de cálculo, así que el número no se puede falsificar.
    El largo de cada parte es fijo: si no, clave y sal podrían repartirse de otra forma y dar el número de otra persona."""
    if len(pub) != 32 or len(sal) not in (0, 8):
        raise ValueError("Los datos de ese equipo no son válidos: posible suplantación.")
    h = hashlib.scrypt(bytes(pub) + bytes(sal), salt=b"nidus-numero-v1", n=2 ** 14, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=8)
    n = int.from_bytes(h, "big") % 10 ** 12
    s = f"{n:012d}"
    return f"{s[:4]}-{s[4:8]}-{s[8:]}"


def normalizar_numero(texto):
    cifras = re.sub(r"[\s.-]", "", texto or "")
    return f"{cifras[:4]}-{cifras[4:8]}-{cifras[8:]}" if re.fullmatch(r"\d{12}", cifras) else None


def normalizar_nombre(texto):
    n = re.sub(r"\s+", "-", (texto or "").strip().lower())
    return n if re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,39}", n) else None


def usuario(nombre, num):
    """«@leo#ybndrfg8»: el nombre que elige cada uno y su número de siempre, escrito en 8 letras. Lo que identifica es el código: sale de la
    clave del equipo, así que nadie puede quedarse con el de otro. El nombre solo ayuda a reconocerlo."""
    n = int(num.replace("-", ""))
    return (f"@{nombre}" if nombre else "") + "#" + "".join(_Z32[(n >> 5 * i) & 31] for i in range(7, -1, -1))


def leer_usuario(texto):
    """«@leo#ybndrfg8» → («leo», «4829-1350-7716»). None si no tiene esa forma; ValueError si el código no puede ser de nadie."""
    nombre, almohadilla, codigo = (texto or "").strip().lower().partition("#")
    if not almohadilla:
        return None
    nombre = nombre.strip().removeprefix("@").strip()
    codigo = re.sub(r"[\s-]", "", codigo).translate(str.maketrans("0l2v", "o1zu"))   # las que se confunden al leerlo o dictarlo
    if len(codigo) != 8 or any(c not in _Z32 for c in codigo) or (nombre and not normalizar_nombre(nombre)):
        raise ValueError("Ese usuario está mal escrito. Es así: @nombre#código, con 8 letras o números en el código.")
    n = functools.reduce(lambda a, c: a * 32 + _Z32.index(c), codigo, 0)
    if n >= 10 ** 12:
        raise ValueError("El código de ese usuario está mal escrito: revísalo con esa persona.")
    return normalizar_nombre(nombre) or "", normalizar_numero(f"{n:012d}")


def semilla_entrada(clave):
    """Clave de directorio pública (cualquiera puede calcularla): «n:4829-1350-7716» o «a:leo»."""
    return hashlib.sha256(b"nidus-directorio-v1\x00" + clave.encode()).digest()


def semilla_propia(semilla_identidad):
    """Clave de la ficha propia: se deriva de tu identidad secreta, así que solo tú puedes escribir en ella."""
    return hashlib.sha256(b"nidus-directorio-propio-v2\x00" + semilla_identidad).digest()


def reto_firmable(reto, sal=b""):
    return b"nidus-reto-v2" + reto + sal


def clave_en_ticket(ticket, clave):
    """¿El código (ticket de iroh) lleva a ese equipo? El identificador del equipo (su clave pública) va dentro
    del ticket, y la conexión cifrada solo se completa con quien tiene la clave privada."""
    for prefijo in ("endpoint", "node"):
        if ticket.startswith(prefijo):
            cuerpo = ticket[len(prefijo):].upper()
            try:
                datos = base64.b32decode(cuerpo + "=" * (-len(cuerpo) % 8))
            except ValueError:
                return False
            return len(clave) == 32 and bytes(clave) in datos[:48]
    return False


# ---------------------------------------------------------------- pkarr: paquete DNS firmado
_Z32 = "ybndrfg8ejkmcpqxot1uwisza345h769"


def z32(datos):
    bits, n = int.from_bytes(datos, "big"), len(datos) * 8
    relleno = (5 - n % 5) % 5
    bits, n = bits << relleno, n + relleno
    return "".join(_Z32[(bits >> (n - 5 * (i + 1))) & 31] for i in range(n // 5))


def de_z32(texto):
    texto = (texto or "").strip().lower()
    if not texto or any(c not in _Z32 for c in texto):
        raise ValueError("Texto z-base-32 no válido")
    bits = 0
    for c in texto:
        bits = bits * 32 + _Z32.index(c)
    total = len(texto) * 5
    return (bits >> (total % 8)).to_bytes(total // 8, "big")


def _nombre_dns(nombre):
    return b"".join(bytes([len(e)]) + e for e in (p.encode() for p in nombre.split("."))) + b"\x00"


def paquete(pub, campos):
    """Respuesta DNS con un registro TXT «_nidus.<clave>» por campo, con el texto «clave=valor»."""
    nombre = _nombre_dns(f"_nidus.{z32(pub)}")
    rrs = b""
    for k, v in campos.items():
        t = f"{k}={v}".encode()
        rdata = b"".join(bytes([len(t[i:i + 255])]) + t[i:i + 255] for i in range(0, len(t), 255))
        rrs += nombre + struct.pack(">HHIH", 16, 1, 3600, len(rdata)) + rdata
    return struct.pack(">HHHHHH", 0, 0x8400, 0, len(campos), 0, 0) + rrs


def _saltar_nombre(datos, i):
    while True:
        n = datos[i]
        if n == 0:
            return i + 1
        if n & 0xC0 == 0xC0:   # puntero de compresión
            return i + 2
        i += n + 1


def leer_paquete(datos):
    qd, an = struct.unpack(">HH", datos[4:8])
    i = 12
    for _ in range(qd):
        i = _saltar_nombre(datos, i) + 4
    campos = {}
    for _ in range(an):
        i = _saltar_nombre(datos, i)
        tipo, _clase, _ttl, largo = struct.unpack(">HHIH", datos[i:i + 10])
        i += 10
        if tipo == 16:
            j, texto = i, b""
            while j < i + largo:
                texto += datos[j + 1:j + 1 + datos[j]]
                j += 1 + datos[j]
            k, _, v = texto.decode(errors="replace").partition("=")
            campos[k] = v
        i += largo
    return campos


def carga_firmada(semilla, campos, ahora=None):
    pub = publica(semilla)
    pkt = paquete(pub, campos)
    if len(pkt) >= 1000:
        raise ValueError("Registro demasiado grande")
    seq = int((ahora or time.time()) * 1_000_000)
    firma = firmar(semilla, b"3:seqi%de1:v%d:" % (seq, len(pkt)) + pkt)
    return pub, firma + struct.pack(">Q", seq) + pkt


def leer_carga(pub, carga):
    """Devuelve (campos, segundos de antigüedad) si la firma es válida."""
    if len(carga) < 72:
        raise ValueError("Respuesta corta")
    firma, seq, pkt = carga[:64], struct.unpack(">Q", carga[64:72])[0], carga[72:]
    if not verificar(pub, b"3:seqi%de1:v%d:" % (seq, len(pkt)) + pkt, firma):
        raise ValueError("Firma no válida")
    edad = time.time() - seq / 1_000_000
    if edad < -FUTURO:
        raise ValueError("Registro con fecha futura: no es de fiar")
    try:
        return leer_paquete(pkt), edad
    except (IndexError, struct.error, UnicodeError) as e:
        raise ValueError(f"Paquete mal formado: {e}") from None


# ---------------------------------------------------------------- relés
def _peticion(metodo, url, cuerpo=None, timeout=15):
    req = urllib.request.Request(url, data=cuerpo, method=metodo,
                                 headers={"Content-Type": "application/pkarr.org/relays#payload", "User-Agent": "nidus"})
    try:
        with sistema.abrir_url(req, timeout) as r:
            return r.status, r.read(65536)       # una entrada no pasa de 1 KB: un relé averiado no llena la memoria
    except http.client.HTTPException as e:
        raise OSError(f"Respuesta no válida del relé: {e}") from None


def publicar(clave_entrada, campos):
    return publicar_semilla(semilla_entrada(clave_entrada), campos)


def publicar_semilla(semilla, campos):
    """Publica en todos los relés a la vez; basta con que uno lo acepte."""
    pub, carga = carga_firmada(semilla, campos)
    ok = []

    def uno(rele):
        try:
            if _peticion("PUT", f"{rele}/{z32(pub)}", carga)[0] in (200, 204):
                ok.append(rele)
        except OSError:
            pass
    hilos = [threading.Thread(target=uno, args=(r,), daemon=True) for r in RELES]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(20)
    return bool(ok)


def resolver(clave_entrada):
    """(campos, antigüedad en s) o None si nadie lo ha publicado (o lo que hay no es válido)."""
    return resolver_pub(publica(semilla_entrada(clave_entrada)))


def comprobar(clave_entrada, esperado):
    """¿La entrada pública es exactamente la nuestra (todos sus campos)? «propia», «vacia» o «ajena» (bloqueada)."""
    pub = publica(semilla_entrada(clave_entrada))
    vista = False
    for rele in RELES:
        try:
            estado, cuerpo = _peticion("GET", f"{rele}/{z32(pub)}")
        except OSError:
            continue   # incluye 404: nada publicado en ese relé
        vista = True
        try:
            campos = leer_carga(pub, cuerpo)[0] if estado == 200 else {}
            if campos and all(campos.get(k) == v for k, v in esperado.items()):
                return "propia"
        except ValueError:
            pass
    return "ajena" if vista else "vacia"


def resolver_pub(pub):
    for rele in RELES:
        try:
            estado, cuerpo = _peticion("GET", f"{rele}/{z32(pub)}")
            if estado == 200:
                return leer_carga(pub, cuerpo)
        except (OSError, ValueError):
            continue
    return None
