"""Nidus · motor de respaldo en vivo.

Un único proceso `rclone rcd`, con la prioridad más baja, hace todo el trabajo con la nube.
Cada «trabajo» refleja una carpeta local (o algunas de sus entradas: carpetas y archivos sueltos)
en  <nube>:<espejo>  y guarda lo borrado y las versiones anteriores en  <nube>:<historial>
con la fecha en el nombre.

En vivo, los eventos del disco (watchdog) se agrupan por carpeta y solo se sincroniza lo tocado
(MaxDepth 1). Los renombrados se mueven dentro de la nube, sin volver a subirlos. Una revisión
completa periódica recoge lo que se haya escapado (o lo cambiado con Nidus cerrado).
Nada se borra en la nube: lo que sobra en el espejo pasa al historial.

Archivos con problemas: se apuntan uno a uno. Los que estaban cambiando o bloqueados se reintentan
solos; los ilegibles (sectores dañados) se pueden «rescatar» leyendo lo legible una sola vez, y los
que no tienes permiso para leer se pueden copiar como administrador.
"""
import base64
import contextlib
import csv
import errno
import fnmatch
import http.client
import json
import os
import platform
import posixpath
import re
import secrets
import shutil
import socket
import stat
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import idiomas
import sistema

APP_DIR = sistema.APP_DIR
DATOS = APP_DIR / "datos"

EXCLUIR_DEFECTO = [
    "node_modules", "__pycache__", ".venv", "venv", ".cache", ".Trash-*", "$RECYCLE.BIN",
    "System Volume Information", "*.tmp", "*.temp", "*.part", "*.crdownload", "~$*", ".~lock.*",
    "*.swp", ".DS_Store", "Thumbs.db",
]
# las llaves de tus nubes: nunca se suben ni se comparten, diga lo que diga la lista de «No copiar»
EXCLUIR_SIEMPRE = ["rclone.conf", ".rclone.conf", "rclone.conf.old", "rclone.conf[0-9]*"]
VELOCIDADES = {  # subida limitada; las descargas (restaurar) van a toda velocidad
    "silenciosa": {"bw": "512K:off", "transfers": 1, "checkers": 2},
    "equilibrada": {"bw": "2M:off", "transfers": 2, "checkers": 3},
    "rapida": {"bw": "8M:off", "transfers": 3, "checkers": 4},
    "maxima": {"bw": "off", "transfers": 4, "checkers": 8},
}
ESPERA_CALMA = 8        # s sin cambios antes de subir un lote
ESPERA_MAX = 60         # s máximos acumulando cambios
MAX_CARPETAS = 40       # con más carpetas tocadas que esto se mira si compensa una sola sincronización del ancestro común…
POR_CADA_UNA = 2        # …y solo compensa si no tiene más de estas carpetas por cada una tocada
JUNTAS = 50             # carpetas sueltas en cada comparación: en Drive, medido, 5,6 s y 31 peticiones cada una; 50 juntas, 10,8 s y 64
MAX_PROBLEMAS = 5000    # archivos con problemas que se recuerdan (cada uno se aparta con una regla de rclone)
MAX_EVENTOS = 5000      # más eventos pendientes que esto → revisión completa
ARRANQUE_ESPERA = 180   # s tras arrancar antes de la revisión completa (no competir con el arranque)
PERIODICO_MIN = 60      # min entre revisiones si no se puede vigilar en vivo
REINTENTOS = 5          # reintentos automáticos de un archivo con problemas (cada 10 min como mínimo)
SIN_REMEDIO = "danada", "nombre", "grande"     # repetirlo daría lo mismo hasta que cambie el archivo, su nombre o el disco
RESCATE_TROZO, RESCATE_FINO = 1024 * 1024, 64 * 1024
RESCATE_MAX_MALO = 64 * 1024 * 1024   # si hay más ilegible que esto, el rescate se detiene (no castigar el disco)
NO_PISAR = {"UpdateOlder": True}   # al restaurar, si tu archivo es más reciente, se conserva el tuyo
SITIO_NUEVO = 100 * 1024 * 1024    # lo que tiene que crecer el espacio libre para volver a intentarlo tras llenarse
SIN_FECHAS = 100 * 365 * 86400 * 10**9   # así dice rclone que una nube no guarda la fecha de los archivos
INTENTOS_TRAER = 5      # al traer una copia entera, las veces que se repite sola si algún archivo falla
CUPO = 1048576          # carpetas que Nidus pide a Linux poder vigilar a la vez
LLENA = ("«{}» está llena. La copia está en pausa y espera: compra más espacio, añade otra nube o libera sitio, y Nidus sigue solo. "
         "Lo ya subido está a salvo, y lo que cambies queda apuntado.")
SIN_RED = "Sin internet: la copia está en pausa. Nidus lo mira cada pocos segundos y sigue solo en cuanto vuelva."
# Dónde contesta cada nube. Solo se abre y se cierra la conexión, sin enviar nada, para saber si hay internet.
SERVIDORES = {"drive": "www.googleapis.com", "onedrive": "graph.microsoft.com", "dropbox": "api.dropboxapi.com",
              "mega": "g.api.mega.co.nz", "pcloud": "api.pcloud.com", "box": "api.box.com"}
GRAVEDAD = ["al_dia", "pausado", "pendiente", "revisando", "subiendo", "preparando", "problemas",
            "sin_conexion", "desconectado", "llena", "error", "reconectar"]
TERMINADO = "al_dia", "problemas"       # no queda nada por subir (lo que no se pudo leer está apuntado aparte y no se olvida al cerrar)


class RcError(Exception):
    pass


class Cancelado(Exception):
    pass


# ---------------------------------------------------------------- utilidades puras (con tests)
def sufijo():
    return time.strftime(" (%Y-%m-%d %H-%M-%S)")


def nombre_de_nube(nombre):
    """Con una sola letra no: en Windows, «d:» es el disco D, y la copia «en la nube» acabaría en él."""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{1,39}", nombre or ""):
        raise ValueError("Nombre no válido: usa de 2 a 40 letras, números, - o _.")


def unir(base, rel):
    return f"{base.rstrip('/')}/{rel}" if rel else base


def padre(rel):
    return posixpath.dirname(rel)


def dentro(rel, bases):
    return any(b == "" or rel == b or rel.startswith(b + "/") for b in bases)


def superiores(rels):
    """Quita las rutas que ya están dentro de otra de la lista."""
    out = []
    for r in sorted(set(rels), key=lambda x: (x.count("/") + (x != ""), x)):
        if not dentro(r, out):
            out.append(r)
    return out


def comun(rels):
    rels = list(rels)
    return "" if not rels or "" in rels else posixpath.commonpath(rels)


@lru_cache(maxsize=64)
def _compilar(patrones):
    may = str.lower if sistema.WIN else str
    regla = lambda p: fnmatch.translate(may(p))  # noqa: E731
    sueltos = re.compile("|".join(regla(p) for p in patrones if "/" not in p) or "(?!)")
    return sueltos, [(p.startswith("/"), [re.compile(regla(x)) for x in p.strip("/").split("/")]) for p in patrones if "/" in p]


def excluido(rel, patrones):
    """¿Lo aparta la lista de «No copiar»? Un patrón sin «/» vale para cualquier parte de la ruta; con «/», para varias partes
    seguidas (y si empieza por «/», solo desde la raíz del respaldo). Igual que los entiende rclone."""
    sueltos, largos = _compilar(tuple(patrones))
    partes = (rel.lower() if sistema.WIN else rel).split("/")
    if any(sueltos.match(x) for x in partes):
        return True
    for fijo, trozos in largos:
        sobra = len(partes) - len(trozos)
        for i in range(min(sobra, 0 if fijo else sobra) + 1):
            if all(t.match(x) for t, x in zip(trozos, partes[i:])):
                return True
    return False


def patrones_en(patrones, rel):
    """La lista de «No copiar» vista desde la subcarpeta `rel`: rclone, al sincronizar solo esa carpeta, no sabe dónde está."""
    if not rel:
        return list(patrones)
    out, partes = [], rel.split("/")
    for p in patrones:
        fijo, trozos = p.startswith("/"), p.strip("/").split("/")
        if not fijo:
            out.append(p)
        for n in range(1, len(trozos)):   # los n primeros trozos ya son esta carpeta: quedan los demás
            if (n == len(partes) if fijo else n <= len(partes)) and all(
                    excluido(x, [q]) for x, q in zip(partes[-n:], trozos)):
                out.append("/" + "/".join(trozos[n:]))
    return out


def patron_limpio(p):
    """Un renglón de «No copiar», escrito como lo entienden igual la vigilancia del disco y rclone."""
    limpio = p.strip().replace("\\", "/") if sistema.WIN else p.strip()
    limpio = re.sub(r"(/\*{0,2})+$", "", re.sub(r"^(\*\*/)+", "", re.sub("/+", "/", limpio)))
    if not limpio.strip("*/"):
        raise ValueError(f"«{p.strip()}» dejaría fuera todos tus archivos.")
    if "**" in limpio:
        raise ValueError(f"«{p.strip()}»: basta con un «*», que vale por cualquier parte de un nombre.")
    return limpio


def escapar_glob(nombre):
    return re.sub(r"([\\*?\[\]{}])", r"\\\1", nombre)


def glob_rclone(p):
    """El mismo patrón, como lo escribe rclone: «ninguno de estos» es [^…], y llaves, barras y corchetes sueltos van escapados
    (uno mal cerrado haría fallar toda la copia)."""
    return re.sub(r"\[(!?)([^\[\]/\\]+)\]|[][{}\\]",
                  lambda m: f"[{'^' if m[1] else ''}{m[2]}]" if m[2] else "\\" + m[0], p)


def reglas_filtro(excluir, anclados=(), solo=None):
    """Reglas de rclone: primero lo excluido; si solo se copian algunas entradas, solo esas."""
    reglas = []
    for p in excluir:
        p = glob_rclone(p)
        reglas += [f"- {p}", f"- {p}/**"]
    for a in anclados:
        reglas += [f"- /{escapar_glob(a)}", f"- /{escapar_glob(a)}/**"]
    if solo:
        for s in solo:
            e = escapar_glob(s)
            reglas += [f"+ /{e}", f"+ /{e}/**"]
        reglas.append("- **")
    return reglas


def ruta_l(p):
    """Ruta local absoluta con «/» y sin barra final (la raíz «/» queda en «»)."""
    return os.path.abspath(p).replace(os.sep, "/").rstrip("/")


def choque(a, solo_a, b, solo_b):
    """¿Dos selecciones (ruta + entradas elegidas, vacío = todo) cubren algo en común?"""
    if a == b:
        return not solo_a or not solo_b or bool(set(solo_a) & set(solo_b))
    for ext, solo_ext, inn in ((a, solo_a, b), (b, solo_b, a)):
        if dentro(inn, [ext]):
            resto = inn[len(ext):].lstrip("/")
            return not solo_ext or resto.split("/")[0] in solo_ext
    return False


def enviable(rel):
    """rclone recibe los nombres en UTF-8. Si alguno no lo es, la carpeta más cercana que sí se puede nombrar."""
    while True:
        try:
            rel.encode()
            return rel
        except UnicodeEncodeError:
            rel = padre(rel)


RAROS = re.compile(r"[*?\[\]{}\\\u201b\u2400-\u2426\uff00-\uffef]")


def juntable(rel):
    """¿Se puede nombrar esa carpeta en un filtro de rclone? Él cambia por dentro algunos signos (los de ancho completo, los de control…) y
    el filtro no la encontraría: ésas, y las que llevan comodines, se comparan solas, por su ruta."""
    return bool(rel) and rel.isprintable() and unicodedata.normalize("NFC", rel) == rel and not RAROS.search(rel)


def planificar(sucias, arboles, borradas, movidas, existe, caben=lambda rel, tope: True):
    """Convierte los eventos acumulados en el mínimo de operaciones.

    sucias: carpetas con archivos cambiados · arboles: carpetas nuevas (recursivo)
    borradas: carpetas borradas · movidas: [(origen, destino, es_carpeta)] · existe(rel) -> bool
    caben(rel, tope): ¿tiene esa carpeta, con todo lo de dentro, `tope` carpetas o menos?
    """
    sucias, arboles, borradas, ops = set(sucias), set(arboles), set(borradas), []
    for a, b, es_dir in movidas:
        if es_dir:   # lo anotado dentro antes de moverla lleva el nombre viejo
            for c in (sucias, arboles, borradas):
                viejas = {r for r in c if dentro(r, [a])}
                c |= {b + r[len(a):] for r in viejas}
                c -= {r for r in viejas if not existe(r)}
        elif padre(a) in sucias:   # quizá se editó antes de moverlo: la nube movería la versión vieja
            sucias.add(padre(b))
        if enviable(a) == a and enviable(b) == b:
            ops.append(("mover", a, b, es_dir))
        else:
            (arboles if es_dir else sucias).update((enviable(a), enviable(b)) if es_dir else (padre(a), padre(b)))
    for c in (sucias, borradas, arboles):
        raras = {r for r in c if enviable(r) != r}
        c -= raras
        arboles |= {enviable(r) for r in raras}
    faltan = {r for r in borradas | sucias | arboles if r and not existe(r)}
    archivar = superiores(faltan)
    ops += [("archivar", r) for r in archivar]
    vivas = (arboles | borradas) - faltan          # borradas y recreadas → subir enteras
    arb = superiores([r for r in vivas if not dentro(r, archivar)])
    sus = {r for r in sucias if r not in faltan and not dentro(r, archivar) and not dentro(r, arb)}
    # la carpeta común puede ser casi todo el disco: compararla entera por unas pocas dejaría esperando horas a lo demás
    if len(sus) > MAX_CARPETAS and caben(comun(sus), len(sus) * POR_CADA_UNA):
        arb, sus = superiores(arb + [comun(sus)]), set()
    return ops + [("arbol", r) for r in arb] + [("carpeta", r) for r in sorted(sus)]


def lote_de(ops):
    """Al revés que planificar: las operaciones que quedaron sin hacer vuelven a ser cambios pendientes."""
    lote = set(), set(), set(), []
    for tipo, *resto in ops:
        if tipo == "mover":
            lote[3].append(tuple(resto))
        else:
            lote[("carpeta", "arbol", "archivar").index(tipo)].add(resto[0])
    return lote


def repaso(lotes):
    """Lo subido en vivo durante una revisión completa se vuelve a comprobar: la revisión iba con una lista del disco de antes
    y pudo mandar al historial algo recién creado."""
    sucias, arboles, borradas = set(), set(), set()
    for s, a, b, movidas in lotes:
        sucias |= s
        arboles |= a
        borradas |= b
        for x, y, es_dir in movidas:
            if es_dir:
                arboles.add(y)
                borradas.add(x)
            else:
                sucias |= {padre(x), padre(y)}
    return sucias, arboles, borradas, []


CON_CLAVE_GOOGLE = ("drive", "google photos")
AUTORIZANDO = "_nidus_autorizando"   # nube provisional mientras se autoriza en el navegador; no se enseña

# Frases completas, nunca palabras sueltas: el mensaje trae la ruta del archivo («IMG_401.jpg», «videofiesta.mp4»).
CLASES_ERROR = [(c, re.compile(r, re.I)) for c, r in (
    ("reconectar", r"(?:error|status|code|http)[ :=(]*401\b|\b401 \(?unauthorized|invalid_grant|invalid credentials|"
                   r"maybe token expired|token (?:has )?expired|couldn't fetch token|empty token|rclone config reconnect|"
                   r"\b(?:invalid|unauthorized|deleted|disabled)_client\b"),   # la clave de la app ya no vale
    ("lectura", r"input/output error|cyclic redundancy|i/o device error|corrupted and unreadable"),
    ("motor", r"motor no disponible"),
    ("ritmo", r"rate ?limit ?exceeded|too many requests|(?:error|status|code|http)[ :=(]*429\b|"
              r"(?:daily|upload) ?limit ?exceeded|quota metric"),
    ("llena", r"storage ?quota|insufficient[ _]?(?:storage|space)|quota ?(?:exceeded|limit ?reached)|\bover ?quota\b|"
              r"storage[ _](?:limit|cap)[ _](?:exceeded|reached)|not enough (?:free )?space|no space left on device|remaining disk space"),
    ("sin_conexion", r"no such host|dial (?:tcp|udp)|network is unreachable|no route to host|connection (?:refused|reset|timed out)|"
                     r"i/o timeout|tls handshake|unexpected eof|: eof$|client\.timeout|timeout awaiting|deadline exceeded|"
                     r"temporary failure in name|server misbehaving|\bwsa(?:recv|send): "))]
GENERALES = ("reconectar", "sin_conexion", "motor", "ritmo", "llena")   # afectan a toda la nube, no a un archivo
# rclone no pudo abrir una entrada del disco: el nombre está en la carpeta, pero el archivo no (índice dañado, sin permiso…)
ENTRADA_MALA = re.compile(r"failed to (?:get info about directory entry|open directory|read directory)\b.*: "
                          r"\w+ (/.+|(?:\\\\\?\\)?[A-Za-z]:\\.+|\\\\.+): ([^:]+)$")

COPIA_FALLIDA = re.compile(r" ERROR : (.+?): (Failed to copy: .*)$")
RUTA_ERROR = re.compile(r"\b(?:open|read|lstat|stat|readdir|CreateFile) (\S.*?): ([^:]+)$")


@lru_cache
def mensajes_windows():
    """Los errores de Windows llegan en el idioma del PC («Acceso denegado.»): cada uno, con su texto de siempre."""
    if not sistema.WIN:
        return ()
    from ctypes import FormatError
    textos = ((FormatError(n).strip(" .\r\n").lower(), t) for n, t in (
        (2, "no such file"), (3, "no such file"), (5, "access is denied"), (32, "sharing violation"), (33, "sharing violation"),
        (39, "no space left on device"), (112, "no space left on device"), (23, "input/output error"), (1117, "input/output error"), (1392, "input/output error"), (1393, "input/output error")))
    return tuple((x, t) for x, t in textos if x and x != "<no description>")


def en_comun(msg):
    msg = msg.strip()
    fin = msg.rstrip(" .").lower()   # solo al final: lo de antes puede ser el nombre de un archivo
    return next((f"{msg} [{t}]" for x, t in mensajes_windows() if fin.endswith(x)), msg)


def clasificar(msg):
    msg = en_comun(msg)
    return next((c for c, r in CLASES_ERROR if r.search(msg)), "error")


def amable(msg):
    """Un error de rclone, explicado sin tecnicismos."""
    return {"reconectar": "La sesión con la nube caducó: reconéctala en «Nubes».",
            "sin_conexion": "Sin conexión con la nube. Revisa tu internet.",
            "ritmo": "La nube pide ir más despacio. Inténtalo en unos minutos.",
            "llena": "La nube está llena: compra más espacio, libera sitio o añade otra nube.",
            "motor": "El motor todavía se está iniciando. Espera unos segundos."}.get(clasificar(msg), msg[:300])


def sin_sitio(msg):
    m = en_comun(msg).lower()
    return any(x in m for x in ("no space left", "not enough space", "remaining disk space"))   # la última, de rclone al reservar el sitio


NOMBRE_MALO = re.compile(r"\b(?:file ?name|name|path)_? ?(?:is )?_?too_? ?long|(?:invalid|illegal) (?:characters?|(?:file ?)?name|byte sequence)|malformed_path|"
                         r"item_name_(?:invalid|too_long)|volume label syntax is incorrect")
MUY_GRANDE = re.compile(r"(?:file|entity|upload|object)(?: is)? too large|exceeds (?:the )?(?:maximum|max|limit)|max(?:imum)? (?:file|upload|object) size")


def clase_archivo(err):
    """Por qué no se pudo copiar un archivo concreto."""
    m = en_comun(err)
    ruta = RUTA_ERROR.search(m)
    m = (m.replace(ruta.group(1), "") if ruta else m).lower()   # el nombre del archivo no es la razón
    if "entrada dañada" not in m and any(s in m for s in ("input/output error", "i/o error", "i/o device error", "cyclic redundancy", "data error",
                                                          "bad sector", "corrupted and unreadable")):
        return "lectura"
    if any(s in m for s in ("permission denied", "access is denied", "operation not permitted")):
        return "permiso"
    if "entrada dañada" in m:
        return "danada"
    if any(s in m for s in ("being used by another process", "sharing violation", "locked", "resource busy")):
        return "bloqueado"
    if any(s in m for s in ("being updated", "size changed", "modified", "changed while")):
        return "cambiando"
    return "nombre" if NOMBRE_MALO.search(m) else "grande" if MUY_GRANDE.search(m) else "otro"


def omitido(p):
    """¿Ya se intentó todo (o lo decidió el usuario)? Se deja aparte con su razón, sin pedir nada. Si un día se puede, se copia solo."""
    if p["clase"] == "rescatado" or p["estado"]:
        return False
    return bool(p.get("omitido") or p.get("agotado") or p["clase"] in SIN_REMEDIO
                or (p["clase"] in ("bloqueado", "cambiando") and time.time() - p.get("desde", p["hora"]) > 86400))   # un día entero en uso


def igual_en_la_nube(x, firma):
    """¿La copia de la nube es este mismo archivo, sin cambios? Tamaño y fecha, como rclone (hay nubes que solo guardan segundos)."""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)$", x.get("ModTime") or "")
    if not m or not firma or x.get("Size") != firma[1]:
        return False
    seg = int(datetime.fromisoformat(m[1] + m[3].replace("Z", "+00:00")).timestamp())
    nano = int((m[2] or "0").ljust(9, "0")[:9])
    return firma[0] // 10 ** 9 == seg if not nano else abs(firma[0] - seg * 10 ** 9 - nano) < 10 ** 6


def sin_enlace(ruta, raiz, real):
    """macOS cuenta los cambios con la ruta de verdad (/private/tmp/x), aunque la carpeta elegida pase por un enlace (/tmp/x):
    se pone como la eligió el usuario; si no, parecían de otro sitio y la copia en vivo no se enteraba de nada."""
    if not ruta or real == raiz:
        return ruta
    try:
        r = os.path.relpath(ruta, real)
    except ValueError:      # Windows: una unidad de red o «subst» y su ruta de verdad están en discos distintos
        return ruta
    return ruta if r == ".." or r.startswith(".." + os.sep) else raiz if r == "." else os.path.join(raiz, r)


def se_abre(ruta):
    """¿Se puede abrir (o ya no está) una entrada que antes fallaba?"""
    try:
        ruta = larga(ruta)
        if stat.S_ISDIR(os.lstat(ruta).st_mode):
            os.scandir(ruta).close()
        return True
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False


def se_lee(ruta):
    """¿Se puede abrir para leerlo (o ya no está)? No lee nada: el disco no trabaja."""
    if not se_abre(ruta):
        return False
    try:   # sin esperar: una tubería sin nadie al otro lado dejaría esto colgado
        os.close(os.open(larga(ruta), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)))
        return True
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return os.path.isdir(larga(ruta))   # Windows no abre así las carpetas, y ya se han podido listar


def firma(ruta):
    try:
        s = os.lstat(larga(ruta))
        return s.st_mtime_ns, s.st_size
    except OSError:
        return None


def sigue_mal(p):
    """¿Volvería a fallar un archivo con problemas? Sin permiso o en uso, hasta que se pueda abrir; los demás, hasta que cambien.
    Mientras, se aparta: si no, por uno solo rclone no manda al historial nada de lo borrado."""
    if p["clase"] == "rescatado":
        return False
    if p["clase"] == "cambiando":   # sigue escribiéndose; en cuanto para unos segundos, se copia
        f = firma(p["ruta"])
        return bool(f) and abs(time.time_ns() - f[0]) < 5e9
    return firma(p["ruta"]) == p["firma"] if p["firma"] else not se_lee(p["ruta"])


def ruta_de_rclone(r):
    """rclone escribe las rutas de Windows con «\\\\?\\» delante."""
    return os.path.normpath(r.replace("/", os.sep).removeprefix("\\\\?\\"))


def ruta_del_error(msg):
    m = RUTA_ERROR.search(msg)
    ruta = ruta_de_rclone(m.group(1)) if m else ""
    return ruta if os.path.isabs(ruta) else ""


def larga(ruta):
    """Windows no encuentra las rutas de más de 260 letras sin este prefijo: parecerían borradas."""
    if not sistema.WIN or len(ruta) < 240 or ruta.startswith("\\\\?\\"):
        return ruta
    return "\\\\?\\UNC\\" + ruta[2:] if ruta.startswith("\\\\") else "\\\\?\\" + ruta


def existe_dir(ruta):
    """¿Sigue existiendo la carpeta? Un error de lectura (¿sector dañado?) cuenta como «existe»:
    solo se trata como borrado lo que de verdad no está, para no mandar nada al historial por un fallo del disco."""
    try:
        return stat.S_ISDIR(os.stat(larga(ruta)).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True


def vigilancia_viva(obs):
    """watchdog no avisa si uno de sus hilos muere (disco desmontado, carpeta retirada): la copia en vivo se apagaría en silencio."""
    hilos = [obs]
    for e in obs.emitters:
        hilos += [e, getattr(e, "_inotify", None)]
    return all(h.is_alive() for h in hilos if hasattr(h, "is_alive"))


def leer_json(f):
    """Lee un archivo de datos. El disco o el antivirus pueden negarlo un momento: se insiste antes de darlo por perdido."""
    for espera in (0.2, 0.5, 1, 2, 4, None):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("no es una configuración")
            return d
        except FileNotFoundError:
            raise
        except OSError:
            if espera is None:
                raise
            time.sleep(espera)


def reemplazar(de, a):
    for i in range(20):
        try:
            return os.replace(de, a)
        except PermissionError:   # Windows: el antivirus o el indexador lo tienen abierto un momento
            if not sistema.WIN or i == 19:
                raise
            time.sleep(0.1)


def no_encontrado(e):
    m = en_comun(str(e)).lower()
    return "not found" in m or "doesn't exist" in m or "no such file" in m


def resumen_stats(s):
    return {
        "bytes": s.get("bytes", 0), "total": s.get("totalBytes", 0), "velocidad": s.get("speed", 0),
        "eta": s.get("eta"), "hechos": s.get("transfers", 0), "total_archivos": s.get("totalTransfers", 0),
        "comprobados": s.get("checks", 0), "errores": s.get("errors", 0),
        "archivos": [x.get("name", "") for x in (s.get("transferring") or [])[:3]],
    }


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def leer_en(fd, pos, n):
    os.lseek(fd, pos, os.SEEK_SET)
    datos = b""
    while len(datos) < n:
        trozo = os.read(fd, n - len(datos))
        if not trozo:
            break
        datos += trozo
    return datos


def rescatar_flujo(fd, tam, escribir, progreso=lambda b: None):
    """Lee un archivo una sola vez saltando lo ilegible (se rellena con ceros). Devuelve los bytes perdidos.
    Ante un error, reintenta ese trozo de 1 MB en piezas de 64 KB, una vez cada una; nunca en bucle."""
    malo, pos = 0, 0
    while pos < tam:
        n = min(RESCATE_TROZO, tam - pos)
        try:
            datos = leer_en(fd, pos, n)
        except OSError:
            datos = b""
            for off in range(0, n, RESCATE_FINO):
                m = min(RESCATE_FINO, n - off)
                try:
                    datos += leer_en(fd, pos + off, m).ljust(m, b"\0")
                except OSError:
                    datos += b"\0" * m
                    malo += m
            if malo > RESCATE_MAX_MALO:
                raise OSError("Demasiadas zonas ilegibles: se detiene el rescate para no dañar más el disco")
        escribir(datos.ljust(n, b"\0"))
        pos += n
        progreso(pos)
    return malo


# ---------------------------------------------------------------- rclone
RCLONE = "v1.76.1"             # lo que se baja: versión fija y su suma (de https://downloads.rclone.org/v1.76.1/SHA256SUMS)
RCLONE_MINIMO = (1, 76, 1)     # el del sistema vale desde esta, que es la que pasa las pruebas completas
SUMAS_RCLONE = {
    "linux-386": "a0fce142e66a6f380e1dfde7810d0ab37e8f5bc0399897491f4f208c555969c7",
    "linux-amd64": "76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31",
    "linux-arm64": "3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698",
    "linux-arm-v7": "e50314809549402de2f8aa6173fb48d31af0f0c3bb05abebdd8a4cdbc3c5c05d",
    "osx-amd64": "e87e6578a46f1f4fc6c47f06cc998b738c6ef4499ead8409f1a85fef63386213",
    "osx-arm64": "f8a11796fca19cf93e8f2ea9975c63ce976b48975af3f3ccf734441479eac292",
    "windows-386": "7c54d5f4bbce65d766e6d407787ac0d6685ee7d8c7eeb5a488840463865ca812",
    "windows-amd64": "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8",
    "windows-arm64": "66b5f01604aa913284689a6b0c1111523c4d8317d47650232cf995a9fe50f805"}


def desbordes_windows(avisar):
    """Windows, cuando no puede anotar todos los cambios, contesta con 0 bytes o con el error 1022. Con el error, watchdog cree que han
    borrado la carpeta y deja de vigilar; con los 0 bytes, la versión 6 se calla."""
    try:
        from watchdog.observers import winapi
    except (ImportError, OSError):
        return

    def envolver(leer):
        def con_aviso(*a):
            try:
                r = leer(*a)
            except OSError as e:
                if getattr(e, "winerror", 0) != 1022:        # ERROR_NOTIFY_ENUM_DIR
                    raise
                r, a[5]._obj.value = 1, 0                    # a[5] = byref(bytes leídos): 0 es «se han perdido avisos»
            if not a[5]._obj.value:
                avisar()
            return r
        con_aviso.de_verdad = leer
        return con_aviso
    for nombre in ("ReadDirectoryChangesW", "ReadDirectoryChangesExW"):   # la segunda, solo en watchdog 7
        leer = getattr(winapi, nombre, None)
        if leer:
            setattr(winapi, nombre, envolver(getattr(leer, "de_verdad", leer)))


def desbordes(avisar):
    """Si llegan más cambios de los que caben en la cola de Linux, el sistema tira el resto y lo dice con un aviso que watchdog 6
    se calla (la 7 lo cuenta con on_events_lost)."""
    if sistema.WIN:
        return desbordes_windows(avisar)
    if sistema.SO != "Linux":
        return
    try:
        import watchdog.events
        from watchdog.observers.inotify_c import Inotify
        leer = Inotify._parse_event_buffer
    except (ImportError, AttributeError, OSError):   # sin watchdog o con otra versión
        return
    if hasattr(watchdog.events, "EventsLostEvent"):
        return
    leer = getattr(leer, "de_verdad", leer)

    def con_aviso(datos):
        for x in leer(datos):
            if x[0] == -1:
                avisar()
            yield x
    con_aviso.de_verdad = leer
    Inotify._parse_event_buffer = staticmethod(con_aviso)


def cupo_ampliable():
    """¿Serviría de algo pedir a Linux que deje vigilar más carpetas?"""
    try:
        with open("/proc/sys/fs/inotify/max_user_watches", encoding="ascii") as f:
            return int(f.read()) < CUPO and bool(shutil.which("pkexec"))
    except (OSError, ValueError):
        return False


def cupo_lleno(carpeta):
    """¿Deja Linux vigilar una carpeta más?"""
    if sistema.SO != "Linux":
        return False
    try:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer
        o = Observer()
        o.schedule(FileSystemEventHandler(), str(carpeta), recursive=False)
        try:
            o.start()
        finally:
            o.stop()
        o.join(3)
        return False
    except OSError as e:
        return e.errno == 28
    except ImportError:
        return False


class Rclone:
    """Proceso `rclone rcd` local con usuario y contraseña aleatorios, y su API."""

    def __init__(self, conf, cache=None):
        self.conf = Path(conf)
        self.cache = Path(cache or self.conf.parent / "cache")
        self.bin = None
        self.proc = None
        self.url = self.auth = self.version = ""
        self.estado, self.detalle = "parado", ""
        self.log = deque(maxlen=60)
        self.danadas = {}                # entradas del disco que rclone no pudo abrir: ruta → motivo
        self.fallidos = deque(maxlen=MAX_PROBLEMAS)   # (hora, nombre, error): core/transferred solo recuerda los 100 últimos
        self.fallo_general = (0.0, "")   # último error de la nube o de la red (hora, mensaje)

    def encontrar(self):
        """El rclone que se usará: el propio al día; si no, el del sistema si no es antiguo; si no, uno propio nuevo.
        Los antiguos tienen fallos de seguridad conocidos (la 1.60 de Ubuntu es de 2022)."""
        propio, v = sistema.binario_propio("rclone")
        if v == RCLONE:
            return propio
        ajeno = shutil.which("rclone")
        if ajeno and self.version_de(ajeno) >= RCLONE_MINIMO:
            return ajeno
        try:
            return self.descargar()
        except Exception as e:
            if not (propio or ajeno):
                raise
            sistema.registrar("Actualizar rclone", e)   # sin internet: mejor el antiguo que quedarse sin copia
            return propio or ajeno

    @staticmethod
    def version_de(ejecutable):
        try:
            r = subprocess.run([ejecutable, "version"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                               errors="replace", creationflags=sistema.FLAGS_HIJO, env=sistema.sin_config()).stdout
        except (OSError, subprocess.SubprocessError):
            return (0,)
        m = re.search(r"rclone v(\d+)\.(\d+)\.(\d+)", r)
        return tuple(map(int, m.groups())) if m else (0,)

    def env(self):
        # la caché, junto a lo demás de Nidus: ahí deja `serve sftp` su clave, y se va al desinstalar
        return dict(os.environ, RCLONE_CONFIG=str(self.conf), RCLONE_CACHE_DIR=str(self.cache))

    def descargar(self):
        """Baja a bin/ el rclone oficial fijado (~25 MB), con su suma comprobada."""
        arq = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64",
               "i386": "386", "i686": "386", "x86": "386", "armv7l": "arm-v7"}.get(platform.machine().lower(), "?")
        paquete = f"{'osx' if sistema.MAC else sistema.SO.lower()}-{arq}"
        self.estado, self.detalle = "descargando", "Descargando el motor de copia (rclone, ~25 MB)…"
        return sistema.instalar_binario("rclone", RCLONE, f"https://downloads.rclone.org/{RCLONE}/rclone-{RCLONE}-{paquete}.zip",
                                        SUMAS_RCLONE.get(paquete))

    def iniciar(self, flags):
        self.bin = self.encontrar()
        puerto, clave = puerto_libre(), secrets.token_urlsafe(18)
        env = dict(self.env(), RCLONE_RC_USER="nidus", RCLONE_RC_PASS=clave)  # fuera de la línea de órdenes
        self.estado, self.detalle = "iniciando", "Iniciando el motor…"
        self.proc = sistema.lanzar_motor(
            [self.bin, "rcd", f"--rc-addr=127.0.0.1:{puerto}", *flags],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._leer, args=(self.proc,), daemon=True).start()
        self.url = f"http://127.0.0.1:{puerto}/"
        self.auth = "Basic " + base64.b64encode(f"nidus:{clave}".encode()).decode()
        fin = time.time() + 60   # en PCs lentos (o el primer arranque en Windows) rclone tarda en responder
        while time.time() < fin:
            try:
                self.version = self.llamar("core/version", timeout=5).get("version", "")
                self.estado, self.detalle = "listo", ""
                return
            except RcError:
                if self.proc.poll() is not None:
                    break
                time.sleep(0.5)
        self.estado, self.detalle = "error", "rclone no arrancó: " + " ".join(list(self.log)[-3:])

    def _leer(self, proc):
        for linea in proc.stderr:
            linea = linea.rstrip()
            self.log.append(linea[:500])
            if " ERROR : " not in linea:
                continue
            m, copia = ENTRADA_MALA.search(linea), COPIA_FALLIDA.search(linea)
            if m:
                if len(self.danadas) < MAX_PROBLEMAS:
                    self.danadas[ruta_de_rclone(m.group(1))] = m.group(2)
            elif clasificar(linea) in GENERALES:
                self.fallo_general = (time.time(), linea.split(" ERROR : ", 1)[1][:300])
            elif copia:
                self.fallidos.append((time.time(), *copia.groups()))

    def vivo(self):
        return self.proc is not None and self.proc.poll() is None

    def llamar(self, cmd, timeout=60, **params):
        if not self.url:      # la ventana se abre antes de que esté: la primera vez hay que descargarlo
            raise RcError("motor no disponible: todavía se está preparando")
        req = urllib.request.Request(self.url + cmd, data=json.dumps(params).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": self.auth})
        try:
            with sistema.abrir_local(req, timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("error", str(e))
            except ValueError:
                msg = str(e)
            raise RcError(msg) from None
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise RcError(f"motor no disponible: {e}") from None

    def parar(self):
        if self.vivo():
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.estado = "parado"


# ---------------------------------------------------------------- trabajo de respaldo
class Trabajo:
    def __init__(self, c):
        c.setdefault("solo", [])
        if c.pop("archivo", False):   # formato antiguo: un archivo suelto
            c["origen"], c["solo"] = os.path.dirname(c["origen"]), [os.path.basename(c["origen"])]
        self.c = c
        self.lock = threading.Lock()
        self._vaciar()
        # carpetas que vienen del recorrido rápido: se concilian sus subcarpetas con la nube. No se vacía al tomar
        # un lote (la operación la consulta después); solo al usarla o si el disco se desconecta.
        self.escaneadas = set()
        self.estado, self.detalle = "preparando", "Preparando…"
        self.ultimo_ok = c.get("ultima_revision", 0)
        self.vivo = self.limite = False
        self.nota = ""
        self.observer = None
        self.ocupado = self.revisando = self.forzar = False
        self.ultimo_lote, self.tocadas = None, []   # lo subido en vivo durante una revisión: se repasa al acabar
        self.mal = []                # errores de las revisiones fallidas seguidas
        self.fuera = []              # discos montados dentro de lo elegido que ahora no están
        self.montadas = []           # de lo elegido, lo que estaba conectado al empezar a vigilar
        self.vigilancia_caida = 0.0
        self.perdidos = False        # el sistema avisó de que se perdieron eventos: hay que mirar el disco
        self.nuevas = False          # carpetas creadas desde la última comprobación del cupo de Linux
        self.fallos = 0
        self.reintento, self.pronto = 0.0, c.get("pronto", 0.0)
        self.vigilando_desde = 0.0   # registrando la vigilancia (lee las carpetas): la revisión espera
        self.arrancando = False      # buscando cambios tras arrancar o reconectar el disco
        self.montaje_intento = self.ultimo_escaneo = self.al_dia_pendiente = self.al_dia_guardado = 0.0
        self.excl = lambda rel: False
        self.sin_red = self.red_vista = 0.0   # desde cuándo no se llega a su nube y cuándo se miró
        self.avance, self.sin_sonda = 0, 0   # lo que rclone llevaba hecho la última vez, y cuántas veces avanzó «sin internet»
        self.cortar = False          # sin internet: que rclone suelte lo que está haciendo
        self.previo = None           # cómo estaba antes de quedarse sin internet
        self.libre, self.sitio_visto = None, 0.0   # con la nube llena: el sitio que le quedaba y cuándo se miró

    def _vaciar(self):
        self.sucias, self.arboles, self.borradas, self.movidas = set(), set(), set(), []
        self.primer = self.ultimo = 0.0

    @property
    def base_local(self):
        return self.c["origen"]

    def local(self, rel):
        return os.path.join(self.base_local, *rel.split("/")) if rel else self.base_local

    def rel(self, ruta):
        try:
            r = os.path.relpath(ruta, self.base_local)
        except ValueError:  # otra unidad en Windows
            return None
        return None if r == ".." or r.startswith(".." + os.sep) else ("" if r == "." else r.replace(os.sep, "/"))

    def cubre(self, rel):
        return not self.c["solo"] or rel.split("/")[0] in self.c["solo"]

    def cubre_vivo(self, rel):
        return not self.c["solo"] or rel.split("/")[0] in self.entradas_vivas()

    def entradas_vivas(self):
        """Lo elegido que se puede copiar ahora. Un disco elegido que no está montado se salta:
        si no, su copia en la nube pasaría entera al historial."""
        montajes = self.c.get("montajes", [])
        return [s for s in self.c["solo"] if s not in montajes or (os.path.ismount(self.local(s)) and self._el_de_siempre(s))]

    def _el_de_siempre(self, rel):
        """Dos discos pueden llamarse igual y montarse en el mismo sitio. La primera vez se apunta cuál es."""
        discos, cual = self.c.setdefault("discos", {}), sistema.identidad(sistema.dispositivo_de(self.local(rel)))
        if cual and not discos.get(rel):
            discos[rel] = cual
        return discos.get(rel, "") in ("", cual)

    def conectadas(self):
        """Lo que se puede copiar ahora: lo elegido y los discos montados dentro."""
        return self.entradas_vivas() + [r for r in self.c.get("interiores", {}) if r not in self.fuera]

    def mirar_interiores(self):
        """Discos montados DENTRO de lo elegido. Al desmontarse, su carpeta se queda vacía o desaparece: no es que se haya borrado
        nada, así que se aparta y su copia no se toca. Devuelve si hay alguno nuevo o que ya no se espera."""
        ahora, antes = time.time(), dict(self.c.get("interiores", {}))
        vistos = {r: ahora for r in sistema.montajes_en(self.base_local)
                  if self.cubre(r) and (r in self.fuera or not self.excl(r)) and r not in self.c.get("montajes", []) and self._el_de_siempre(r)}
        juntos, fuera = {**antes, **vistos}, []
        for r in [r for r in antes if r not in vistos]:
            try:   # un mes sin él y con cosas en su carpeta: ahora es una carpeta normal
                olvidado = ahora - antes[r] > 30 * 86400 and bool(os.listdir(self.local(r)))
            except OSError:
                olvidado = False
            if olvidado:
                juntos.pop(r)
                self.c.get("discos", {}).pop(r, None)
            else:
                fuera.append(r)
        self.fuera, self.c["interiores"] = fuera, juntos
        return set(juntos) != set(antes)

    def raices_vigilancia(self):
        """Solo se vigila lo elegido, no toda la carpeta que lo contiene."""
        if not self.c["solo"]:
            return [(self.base_local, True)]
        out = [(self.local(s), True) for s in self.entradas_vivas() if os.path.isdir(self.local(s))]
        if any(not os.path.isdir(self.local(s)) for s in self.c["solo"]):
            out.append((self.base_local, False))   # archivos sueltos: su carpeta, sin entrar en subcarpetas
        return out

    def caben(self, rel, tope):
        """¿Tiene la carpeta `rel` como mucho `tope` carpetas dentro, a cualquier profundidad? Deja de leer el disco en cuanto se pasa."""
        pila, vivas = [rel], set(self.entradas_vivas())
        while pila:
            r = pila.pop()
            try:
                with os.scandir(larga(self.local(r))) as it:
                    dentro_de_r = [f"{r}/{e.name}" if r else e.name for e in it if e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
            dentro_de_r = [x for x in dentro_de_r if (r or not self.c["solo"] or x in vivas) and not self.excl(x)]
            tope -= len(dentro_de_r)
            if tope < 0:
                return False
            pila += dentro_de_r
        return True

    def pendientes(self):
        return len(self.sucias) + len(self.arboles) + len(self.borradas) + len(self.movidas)

    def fijar(self, estado, detalle=""):
        self.estado, self.detalle = estado, detalle

    def aviso_disco(self, e, ruta=lambda r: r):
        """Lo que cuenta watchdog. Al mover o traer una carpeta añade un aviso «sintético» por cada cosa de dentro: sobran, porque la
        carpeta ya se mueve o se sube entera, y con miles parecían una avalancha (todo a subir otra vez en vez de moverse en la nube)."""
        tipo = e.event_type
        if getattr(e, "is_synthetic", False) or tipo in ("opened", "closed_no_write") or (e.is_directory and tipo == "modified"):
            return
        self.nuevas |= e.is_directory and tipo in ("created", "moved")
        self.evento(tipo, ruta(os.fsdecode(e.src_path)), ruta(os.fsdecode(getattr(e, "dest_path", "") or "")), e.is_directory)

    def evento(self, tipo, src, dst, es_dir):
        """Registra un evento del disco. tipo: created, modified, closed, deleted, moved."""
        a = self.rel(src)
        ok_a = bool(a) and self.cubre(a) and not self.excl(a)
        if tipo == "moved":
            b = self.rel(dst) if dst else None
            ok_b = bool(b) and self.cubre(b) and not self.excl(b)
            if ok_a and ok_b:
                return self._anotar(lambda: self.movidas.append((a, b, es_dir)))
            if ok_b:
                tipo, a, ok_a = "created", b, True
            elif ok_a:
                tipo = "deleted"
        if not ok_a:
            return
        if tipo == "deleted":
            if sistema.WIN and not es_dir:   # Windows no dice si era una carpeta: que se compare también lo que hay en la nube
                self.escaneadas.add(padre(a))
            self._anotar(lambda: self.borradas.add(a) if es_dir else self.sucias.add(padre(a)))
        elif tipo == "created" and es_dir:
            self._anotar(lambda: self.arboles.add(a))
        else:
            self._anotar(lambda: self.sucias.add(padre(a)))

    def _anotar(self, f):
        with self.lock:
            f()
            ahora = time.time()
            self.primer = self.primer or ahora
            self.ultimo = ahora
            if self.pendientes() > MAX_EVENTOS:   # avalancha: mejor una sincronización completa
                self._vaciar()
                self.arboles.add("")
                self.primer = self.ultimo = ahora
            if self.estado in TERMINADO:
                self.fijar("pendiente", "Cambios detectados, se subirán en unos segundos")

    def listo_para_lote(self, ahora):
        return (self.pendientes() and ahora >= self.reintento and not self.ocupado
                and (ahora - self.ultimo >= ESPERA_CALMA or ahora - self.primer >= ESPERA_MAX))

    def tomar(self):
        with self.lock:
            lote = self.ultimo_lote = (self.sucias, self.arboles, self.borradas, self.movidas)
            if self.revisando:
                self.tocadas.append(lote)
            self._vaciar()
            return lote

    def devolver(self, lote):
        with self.lock:
            s, a, b, m = lote
            self.sucias |= s
            self.arboles |= a
            self.borradas |= b
            self.movidas = m + self.movidas
            self.primer = self.primer or time.time()
            self.ultimo = self.ultimo or time.time()

    def ok(self):
        self.fallos, self.reintento, self.ultimo_ok = 0, 0.0, time.time()
        if not self.pendientes() and not self.ocupado and not self.revisando:
            self.fijar("al_dia", "")


# ---------------------------------------------------------------- motor
CARPETA_CIFRADA = "Nidus cifrado"


def trozos(upstreams):
    """rclone separa con espacios las nubes de una combinada, y pone entre comillas las que llevan alguno en el nombre."""
    return [u for u in next(csv.reader([upstreams], delimiter=" "), []) if u]


def juntar(partes):
    return " ".join('"' + p.replace('"', '""') + '"' if " " in p else p for p in partes)


def partes_de(remoto):
    """Las nubes en las que se apoya una combinada o una cifrada."""
    if remoto.get("type") == "union":
        return [u.split(":")[0] for u in trozos(remoto.get("upstreams", ""))]
    return [remoto.get("remote", "").split(":")[0]] if remoto.get("type") == "crypt" else None


class Motor:
    def __init__(self, datos=DATOS):
        self.datos = Path(datos)
        self.datos.mkdir(parents=True, exist_ok=True)
        self.cfg_path = self.datos / "config.json"
        self.cfg_anterior = self.datos / "config.json.anterior"
        self.cfg = self._cargar()
        self.lock = threading.RLock()
        self.rc = Rclone(self._ruta_conf(), self.datos / "cache")
        self.trabajos = [Trabajo(c) for c in self.cfg["trabajos"]]
        self.pausa_hasta = 0.0
        self.inicio = time.time()
        self.espera_arranque = ARRANQUE_ESPERA
        self.tareas = {}
        self._trayendo, self._traer_luego = None, 0.0
        self.oauth = {}
        self._oauth_proc = self._oauth_hilo = None
        self.espacio = {}
        self.nubes_estado = {}
        ids = {t.c["id"] for t in self.trabajos}
        self.problemas = {p["ruta"]: {**p, "firma": tuple(p["firma"]) if p["firma"] else None}
                          for p in self.cfg.get("problemas", []) if p["trabajo"] in ids}
        self.rc.danadas.update((r, p["error"]) for r, p in self.problemas.items() if p["clase"] == "danada")
        self._apuntados = set(self.problemas)
        self.analisis = {}
        self.ftp_proc = None
        self.ftp_error = ""
        self.parar_ev = threading.Event()
        self.avisados = set()
        self.por_guardar, self._guardado = False, 0.0   # el disco de Nidus estaba lleno: falta escribir los ajustes
        self._intento_rc = 0.0
        self._reparado = self._discos = self._cupo = 0.0
        self._hilos = {}
        self.sonda = 0.0             # desde cuándo vale la comprobación de internet: si rclone avanza sin ella, se deja una hora
        self.red_avisada, self._aviso_red = False, 0.0

    # ---------- configuración
    def _defecto(self):
        return {
            "equipo": f"Mi PC {sistema.NOMBRE_SO}", "trabajos": [], "velocidad": "equilibrada",
            "revision_horas": 24, "excluir": list(EXCLUIR_DEFECTO), "idioma": "auto",
            "localsend": {"activo": True, "alias": (socket.gethostname() or "Nidus")[:30],
                          "huella": "", "auto": False,       # la huella y su certificado los pone LocalSend._identidad
                          "carpeta": str(sistema.carpeta_descargas() / "Nidus")},
            "ftp": {"carpeta": "", "puerto": 2121, "solo_lectura": True, "cifrado": True,
                    "clave": secrets.token_urlsafe(12)},
            "internet": {"activo": False, "secreto": "", "contactos": [], "compartidos": {}, "nombre_publico": ""},
            "donacion": {"visto": 0, "callada": False},
            "chat": {"activo": True, "leidos": True, "desconocidos": True, "bluetooth": False},
            "escritorio": {"activo": False, "fija": {}, "sin_nadie": False, "control": True, "accesos": []},
            "movil": {"activo": False, "clave": "", "certificados": {}, "moviles": []},
        }

    def _cargar(self):
        cfg, leido, malas = self._defecto(), None, []
        for f in (self.cfg_path, self.cfg_anterior):
            try:
                leido = leer_json(f)
                break
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as e:
                malas.append((f, e))
        ilegible = next((e for _, e in malas if isinstance(e, OSError)), None)
        if leido is None and ilegible:   # está, pero no se deja leer: empezar de cero la pisaría y dejaría de copiar
            raise ilegible
        for f, e in malas:   # dañada: se aparta sin perder el original
            sistema.registrar("Configuración dañada", e)
            f.replace(f.with_name(f.name + ".danado"))
        if malas:
            sistema.notificar("Nidus · configuración dañada", "Se ha recuperado la anterior." if leido is not None else
                              "No se pudo leer y Nidus empieza de cero: revisa tus respaldos. La dañada queda en datos/config.json.danado.")
        if leido is None:
            return cfg
        f = leido.get("ftp") or {}
        if "cifrado" not in f and f.get("carpeta") == str(Path.home()) and not f.get("solo_lectura"):
            f.update(carpeta="", solo_lectura=True)   # antes venía de fábrica toda la carpeta personal y con escritura
        for k, v in cfg.items():   # lo que añadió una versión nueva toma su valor de fábrica
            if isinstance(v, dict):
                leido[k] = {**v, **(leido.get(k) or {})}
        return {**cfg, **leido}

    def guardar(self):
        """Escribe la nueva aparte y conserva la anterior: un corte de luz a mitad nunca deja a Nidus sin configuración."""
        with self.lock:
            self.cfg["trabajos"] = [t.c for t in self.trabajos]
            self.cfg["problemas"] = [{**p, "estado": ""} for p in list(self.problemas.values())]
            self._apuntados = set(self.problemas)
            texto, tmp = json.dumps(self.cfg, ensure_ascii=False, indent=1), self.cfg_path.with_suffix(".tmp")
            try:
                if not sistema.WIN:   # guarda la clave de tu código de Nidus Conecta: privado antes de escribir nada
                    tmp.touch(0o600)
                    tmp.chmod(0o600)
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(texto)
                    f.flush()
                    os.fsync(f.fileno())
            except OSError as e:   # el disco de Nidus, lleno: lo guardado antes sigue entero, la copia no se para y se repite solo
                if e.errno not in (errno.ENOSPC, getattr(errno, "EDQUOT", None)) and getattr(e, "winerror", None) not in (39, 112):
                    raise
                with contextlib.suppress(OSError):
                    tmp.unlink()
                self.por_guardar = True
                self._avisar("disco-lleno", "Nidus · el disco de este PC está lleno",
                             "Libera un poco de espacio: mientras tanto, Nidus no puede guardar sus ajustes. La copia sigue.")
                return
            if self.cfg_path.exists():
                reemplazar(self.cfg_path, self.cfg_anterior)
            reemplazar(tmp, self.cfg_path)
            self.por_guardar = False
            self.avisados.discard("disco-lleno")

    def _ruta_conf(self):
        """rclone.conf portable (datos/) si existe; si no, el del sistema; si no hay ninguno, portable."""
        portable = self.datos / "rclone.conf"
        if portable.exists():
            return portable
        if sistema.WIN:
            cand = [Path(os.environ.get("APPDATA", Path.home())) / "rclone" / "rclone.conf"]
        else:
            cand = [Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "rclone" / "rclone.conf"]
        cand.append(Path.home() / ".rclone.conf")
        return next((p for p in cand if p.exists()), portable)

    # ---------- ciclo de vida
    def iniciar(self, espera_arranque=ARRANQUE_ESPERA):
        self.espera_arranque = espera_arranque
        threading.Thread(target=self._arrancar_rclone, daemon=True).start()
        for t in self.trabajos:
            self._preparar(t)
        threading.Thread(target=self._bucle_vivo, daemon=True, name="vivo").start()
        threading.Thread(target=self._bucle_revision, daemon=True, name="revision").start()
        threading.Thread(target=self._bucle_red, daemon=True, name="red").start()

    def _flags(self):
        v = VELOCIDADES.get(self.cfg["velocidad"], VELOCIDADES["equilibrada"])
        return [f"--bwlimit={v['bw']}", "--tpslimit=6", "--tpslimit-burst=3", "--buffer-size=4M", "--use-mmap",
                "--retries=1", "--low-level-retries=10", "--contimeout=30s", "--timeout=5m",
                "--drive-stop-on-upload-limit", "--rc-job-expire-duration=1h", "--log-level=NOTICE", "--stats=0"]

    def _arrancar_rclone(self):
        self._intento_rc = time.time()
        try:
            self.rc.iniciar(self._flags())
        except Exception as e:  # sin internet para descargar, permisos…
            self.rc.estado, self.rc.detalle = "error", ("No se pudo preparar el motor de copia (rclone). Si es la primera vez, hace falta "
                                                        f"internet para descargarlo. Se reintenta solo cada 5 minutos. [{str(e)[:200]}]")
            return
        if self.rc.estado == "listo":   # comprobar ya las nubes: así se ve enseguida si hay que reconectar alguna
            try:
                for n in self.rc.llamar("config/dump"):
                    if n == AUTORIZANDO:   # Nidus se cerró a mitad de una autorización
                        self.rc.llamar("config/delete", name=n)
                    else:
                        self.medir_espacio(n)
            except RcError:
                pass

    def detener(self):
        self.cerrar_sesion()
        self.parar_ev.set()
        for t in self.trabajos:
            self._parar_vigilancia(t)
        self.ftp(False)
        if self._oauth_proc and self._oauth_proc.poll() is None:
            self._oauth_proc.kill()
        self.rc.parar()

    def pausado(self):
        return time.time() < self.pausa_hasta or self.parar_ev.is_set()

    def pausar(self, minutos):
        """minutos > 0: pausa temporal · 0: reanudar · < 0: hasta que el usuario reanude."""
        self.pausa_hasta = 0.0 if minutos == 0 else (1e18 if minutos < 0 else time.time() + minutos * 60)
        for t in self.trabajos:
            t.reintento = 0.0
            if not self.pausado() and t.estado == "pausado":
                self._retomar(t)

    def _retomar(self, t, detalle=""):
        t.fijar("pendiente" if t.pendientes() else "preparando" if t.forzar or not t.c.get("ultima_revision") else "al_dia", detalle)

    def _parado(self, t):
        """Se cortó lo que estaba haciendo: porque no hay internet o por una pausa."""
        if self.pausado():
            t.fijar("pausado", "En pausa")
        elif t.cortar:
            t.fijar("sin_conexion", SIN_RED)
        else:   # internet volvió mientras se cortaba
            self._retomar(t)

    # ---------- internet: se va y vuelve
    def _servidores(self, nube):
        """Los servidores de una nube (o de las que hay debajo, si es combinada o cifrada). Vacío: no la conocemos."""
        try:
            conf = self.rc.llamar("config/dump", timeout=5)
        except RcError:
            return []
        vistas, quedan = set(), [nube]
        while quedan:
            n = quedan.pop()
            if n not in vistas:
                vistas.add(n)
                quedan += partes_de(conf.get(n) or {}) or []
        return sorted({SERVIDORES[x] for n in vistas if (x := (conf.get(n) or {}).get("type")) in SERVIDORES})

    def _llega(self, t):
        """¿Hay internet hasta la nube de este respaldo? None: no se sabe (otra clase de nube, o un proxy) y lo dirá rclone."""
        servidores = self._servidores(t.c["nube"]) if time.time() >= self.sonda and not sistema.con_proxy() else []
        return sistema.se_llega(servidores) if servidores else None

    def _avance(self, t):
        total = 0
        for g, va in (("r-", t.revisando), ("v-", t.ocupado)):
            if va:
                try:
                    s = self.rc.llamar("core/stats", group=g + t.c["id"], timeout=3)
                except RcError:
                    continue
                total += sum(int(s.get(k) or 0) for k in ("bytes", "checks", "transfers"))
        return total

    def _bucle_red(self):
        while not self.parar_ev.wait(10):
            self._protegido(self._mirar_red)

    def _mirar_red(self):
        """Sin internet, rclone puede tardar horas en rendirse, archivo a archivo: se corta enseguida y se sigue en cuanto vuelve.
        Mientras la copia avanza no hace falta mirar nada; parada, se mira una vez por minuto."""
        if self.pausado() or self.rc.estado != "listo":
            return
        ahora = time.time()
        for t in list(self.trabajos):
            if (not t.c.get("activo", True) or t.arrancando
                    or t.estado not in ("al_dia", "pendiente", "subiendo", "revisando", "problemas", "sin_conexion")):
                continue
            parado = t.estado == "sin_conexion"
            if t.ocupado or t.revisando:
                antes, t.avance = t.avance, self._avance(t)
                if t.avance > antes:
                    if t.sin_red and self._llega(t) is False:   # lo que rclone ya tenía en la memoria, o la comprobación no vale aquí
                        t.sin_sonda += 1
                        if t.sin_sonda >= 6:
                            self.sonda, t.sin_red = ahora + 3600, 0.0
                    else:
                        t.sin_red = 0.0
                    continue
                t.sin_sonda = 0
            elif not parado and not t.sin_red and ahora - t.red_vista < 60:
                continue
            t.red_vista, llega = ahora, self._llega(t)
            if llega is False:
                t.sin_red = t.sin_red or ahora
                if parado or ahora - t.sin_red >= 20:
                    self._se_fue_internet(t)
            elif t.sin_red:
                t.sin_red = 0.0
                if parado:
                    self._volvio_internet(t)

    def _se_fue_internet(self, t):
        if t.estado != "sin_conexion":
            t.previo = None if t.ocupado or t.revisando else (t.estado, t.detalle)
            t.reintento = time.time() + 900   # aun así, rclone lo intenta de vez en cuando: él tiene la última palabra
        t.cortar = t.ocupado or t.revisando
        t.fijar("sin_conexion", SIN_RED)
        if not self.red_avisada and time.time() - self._aviso_red > 600:   # una conexión que va y viene no llena de avisos
            self.red_avisada, self._aviso_red = True, time.time()
            sistema.notificar("Nidus · sin internet", "La copia está en pausa. Seguirá sola en cuanto vuelva internet.")

    def _volvio_internet(self, t):
        t.cortar, t.reintento = False, 0.0
        if t.previo and not t.pendientes() and not t.forzar:
            t.fijar(*t.previo)
        else:
            self._retomar(t, "Ha vuelto internet: sigo con la copia…")
        t.previo = None
        if self.red_avisada and all(x.estado != "sin_conexion" for x in self.trabajos):
            self.red_avisada = False
            sistema.notificar("Nidus · ha vuelto internet", "La copia sigue por donde iba.")

    def velocidad(self, nombre):
        if nombre not in VELOCIDADES:
            raise ValueError("Velocidad desconocida")
        self.cfg["velocidad"] = nombre
        self.guardar()
        if self.rc.estado == "listo":
            self.rc.llamar("core/bwlimit", rate=VELOCIDADES[nombre]["bw"])

    # ---------- vigilancia en vivo
    def _anclados(self, origen, rel=""):
        """Los datos de Nidus, si están dentro de lo copiado, ni se vigilan ni se suben."""
        try:
            r = os.path.relpath(os.path.realpath(self.datos), os.path.realpath(os.path.join(origen, *rel.split("/")) if rel else origen))
        except ValueError:
            return []
        return [] if r.split(os.sep)[0] == ".." or r == "." else [r.replace(os.sep, "/")]

    def _excluir(self):
        return EXCLUIR_SIEMPRE + self.cfg["excluir"]

    def fijar_excluir(self, patrones):
        nuevos = [patron_limpio(p) for p in patrones if p.strip()]
        if set(self.cfg["excluir"]) - set(nuevos):   # lo que ya no se aparta aún no está en la nube
            for t in self.trabajos:
                t.forzar = True
                t.c.pop("al_dia_hasta", None)   # si se cierra Nidus antes de esa revisión, al abrirlo la hace
        self.cfg["excluir"] = nuevos

    def _sin_claves(self, carpeta):
        """La carpeta de datos de Nidus guarda tus claves: ni se copia ni se comparte."""
        if dentro(ruta_l(os.path.realpath(carpeta)), [ruta_l(os.path.realpath(self.datos))]):
            raise ValueError("Esa carpeta guarda las claves de Nidus: no se copia ni se comparte.")

    def _preparar(self, t):
        anclados = self._anclados(t.base_local)
        t.excl = lambda rel: excluido(rel, self._excluir()) or dentro(rel, anclados) or dentro(rel, t.fuera)
        if t.c.get("activo", True):
            self._relanzar(t, "Preparando…")

    def _relanzar(self, t, detalle):
        t.arrancando = True   # antes de lanzar el hilo: así nadie empieza otro recorrido del disco entretanto
        t.fijar("preparando", detalle)
        threading.Thread(target=self._protegido, args=(self._arrancar_trabajo, t), kwargs={"t": t}, daemon=True).start()

    # ---------- arranque, apagado y discos que se desconectan
    def _arrancar_trabajo(self, t):
        """Al arrancar o al volver el disco: primero la vigilancia en vivo (lo que cambie desde ahora lo ve ella)
        y después se busca lo cambiado desde la última vez, solo en el disco local. Sin cambios, no se sube nada."""
        t.arrancando = True
        try:
            if not self._accesible(t):
                t.montadas = t.conectadas()
                return self._desconectado(t)
            if t.mirar_interiores():
                self.guardar()
            t.montadas = t.conectadas()
            if not t.c.get("dispositivo"):
                d = sistema.dispositivo_de(t.base_local)
                if d:
                    t.c["dispositivo"] = d
                    self.guardar()
            self._vigilar(t)
            self._ausencias(t)
            if t.c.get("ultima_revision") and t.c.get("al_dia_hasta"):
                self._buscar_cambios(t, t.c["al_dia_hasta"])
            elif t.c.get("ultima_revision"):
                t.forzar = True   # no sabemos desde cuándo está al día: revisión completa
        finally:
            t.arrancando = False

    def _ausencias(self, t):
        """Un respaldo de varios discos sigue con los que están. De cada uno que falta se apunta hasta cuándo estaba al día, y al
        volver se busca desde ahí: con la fecha de los demás, lo cambiado en él mientras tanto no se vería."""
        ausentes, vivas = t.c.setdefault("ausentes", {}), t.conectadas()
        antes = dict(ausentes)
        for s in [*t.c.get("montajes", []), *t.c.get("interiores", {})]:
            if s not in vivas:
                ausentes.setdefault(s, t.c.get("al_dia_hasta", 0))
            elif s in ausentes:
                t.c["al_dia_hasta"] = min(t.c.get("al_dia_hasta", 0), ausentes.pop(s))
        if ausentes != antes:
            self.guardar()

    def _marcar_al_dia(self, t, cuando, guardar=False):
        """Todo lo anterior a «cuando» está en la nube. Se escribe como mucho cada 6 h (discos dañados)."""
        t.c["al_dia_hasta"] = cuando
        if guardar or cuando - t.al_dia_guardado > 6 * 3600:
            t.al_dia_guardado = cuando
            self.guardar()

    def _escanear(self, t, desde):
        """Carpetas con algo cambiado desde «desde», mirando solo fechas del disco local (sin tocar la nube).
        Una carpeta cambia su fecha al añadir, borrar, mover o renombrar algo dentro; un archivo, al modificarlo."""
        tope, sucias = desde - 300, set()   # margen: relojes y escrituras que estaban en curso
        vivas = set(t.entradas_vivas())     # una vez por recorrido (comprueba montajes)
        try:
            if os.stat(t.base_local).st_mtime > tope:
                sucias.add("")
        except OSError:
            return sucias
        pila = [("", t.base_local)]
        while pila and not self.parar_ev.is_set():
            rel_dir, ruta = pila.pop()
            try:
                with os.scandir(larga(ruta)) as it:
                    for e in it:
                        rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
                        if (t.c["solo"] and rel.split("/")[0] not in vivas) or t.excl(rel):
                            continue
                        try:
                            es_dir = e.is_dir(follow_symlinks=False)
                            # en Windows, la fecha de una carpeta en el listado de su padre puede estar desfasada (NTFS)
                            st = os.stat(e.path, follow_symlinks=False) if es_dir and sistema.WIN else e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        cambio = st.st_mtime > tope
                        if es_dir:
                            if cambio:
                                sucias.add(rel)
                            pila.append((rel, e.path))
                        elif cambio:
                            sucias.add(rel_dir)
            except OSError:
                continue
        return sucias

    def _buscar_cambios(self, t, desde):
        inicio = t.ultimo_escaneo = time.time()
        t.fijar("revisando", "Buscando cambios desde la última vez (solo en tu disco)…")
        sucias = self._escanear(t, desde)
        if self.parar_ev.is_set() or not self._accesible(t):
            return
        if sucias:
            with t.lock:
                t.sucias |= sucias
                t.escaneadas |= sucias
                t.primer, t.ultimo = t.primer or time.time(), time.time()
            t.al_dia_pendiente = inicio
            t.fijar("pendiente", f"Cambios en {len(sucias)} carpeta(s) desde la última vez: subiéndolos…")
        else:
            self._marcar_al_dia(t, inicio)
            self._cerrar(t)

    def _accesible(self, t):
        """¿El disco o la carpeta están ahí? (Un punto de montaje vacío no cuenta.)"""
        try:
            with os.scandir(t.base_local) as it:
                ok = next(it, None) is not None
        except OSError:
            return False
        punto = (t.c.get("dispositivo") or {}).get("punto") or "/"   # sin su disco montado, lo que haya ahí no es lo del dueño
        if ok and ((t.c.get("montado") and not os.path.ismount(t.base_local)) or (punto != "/" and not os.path.ismount(punto))):
            return False
        return ok and not self._otro_disco(t) and (not t.c["solo"] or bool(t.entradas_vivas()))

    @staticmethod
    def _otro_disco(t):
        """¿Hay otro disco en el sitio del suyo (dos USB con el mismo nombre, uno nuevo)? Tomarlo por él mandaría toda su copia al historial."""
        cual = sistema.identidad(t.c.get("dispositivo") or {})
        return bool(cual) and sistema.identidad(sistema.dispositivo_de(t.base_local)) != cual

    def _sigue_ahi(self, t, antes):
        """Al acabar de subir: si un disco se ha ido a mitad, lo que faltaba no se ha copiado aunque rclone no dé error."""
        if not self._origen_ok(t):
            return False
        if t.conectadas() != antes:
            t.fijar("pendiente", "Ha cambiado un disco mientras se copiaba: se vuelve a comprobar…")
            return False
        return True

    def _desconectado(self, t):
        if t.estado != "desconectado":
            self._parar_vigilancia(t)
            with t.lock:
                t._vaciar()   # lo que avisó la vigilancia al desmontarse el disco no es fiable: al volver se busca de nuevo
                t.escaneadas.clear()
            self._avisar("desconectado-" + t.c["id"], "Nidus · disco desconectado",
                         f"No encuentro «{t.c['origen']}». En la nube no se toca nada; Nidus seguirá solo cuando vuelva.")
        t.fijar("desconectado", "No encuentro el disco o la carpeta. En la nube no se toca nada; seguiré solo cuando vuelva."
                if not os.path.isdir(t.base_local) else "En el sitio de tu disco hay otro distinto. En la nube no se toca nada; seguiré solo "
                "cuando vuelva el de siempre. Si es tu disco nuevo, quita este respaldo y créalo otra vez: lo ya subido no se repite."
                if self._otro_disco(t) and os.path.ismount(t.c["dispositivo"].get("punto") or "/") else "El disco de esta carpeta no está montado. En la nube no se toca nada; seguiré solo "
                "cuando vuelva. Si la has pasado a otro disco, quita este respaldo y créalo otra vez: lo ya subido no se repite.")
        t.reintento = time.time() + 60

    def _vigilar_discos(self):
        """Cada 15 s: ¿se ha ido o ha vuelto algún disco? Si no está, intenta montarlo (sin pedir contraseña)."""
        ahora = time.time()
        if ahora - self._discos < 15:
            return
        self._discos = ahora
        for t in list(self.trabajos):
            if t.estado != "desconectado" and t.mirar_interiores():
                self.guardar()
        for t in list(self.trabajos):
            if not t.c.get("activo", True) or t.ocupado or t.revisando or t.arrancando or t.vigilando_desde:
                continue
            if t.estado == "desconectado":
                if self._accesible(t):
                    self.avisados.discard("desconectado-" + t.c["id"])
                    t.reintento = 0.0
                    self._relanzar(t, "El disco ha vuelto: buscando cambios…")
                elif t.c.get("dispositivo") and ahora - t.montaje_intento > 300:
                    t.montaje_intento = ahora
                    threading.Thread(target=sistema.montar, args=(t.c["dispositivo"],), daemon=True).start()
            elif not self._accesible(t):
                self._desconectado(t)
            elif t.conectadas() != t.montadas:   # uno de varios discos: se vigila y se busca solo en los que están
                self._relanzar(t, "Ha cambiado un disco: buscando cambios…")
            elif t.observer and not vigilancia_viva(t.observer):
                self._parar_vigilancia(t)
                if ahora - t.vigilancia_caida < 3600:   # se vuelve a intentar en el recorrido de cada hora
                    t.nota = "La vigilancia en vivo se corta una y otra vez: mientras tanto se revisa cada hora."
                else:
                    self._relanzar(t, "Recuperando la copia en vivo…")
                t.vigilancia_caida = ahora
            elif t.perdidos:
                t.perdidos = False
                if t.c.get("al_dia_hasta"):
                    self._protegido(self._buscar_cambios, t, t.c["al_dia_hasta"], t=t)
                else:
                    t.forzar = True
            else:
                self._comprobar_cupo(t, ahora)
                if t.vivo and not t.limite and t.estado in TERMINADO and not t.pendientes() and t.c.get("al_dia_hasta"):
                    self._marcar_al_dia(t, ahora)   # se escribe como mucho cada 6 h

    def montar(self, tid):
        """El usuario pide montar el disco (puede pedir la contraseña con la ventana del sistema)."""
        t = self.trabajo(tid)
        disp = t.c.get("dispositivo") or sistema.dispositivo_de(t.base_local)
        if not disp:
            raise ValueError("No sé qué disco es: conéctalo o ábrelo desde tu gestor de archivos.")
        if not sistema.montar(disp, interactivo=True):
            raise ValueError("No se pudo montar. ¿Está conectado el disco?")
        t.reintento = 0.0

    def cerrar_sesion(self):
        """Al cerrar o apagar: si todo estaba al día, se apunta hasta cuándo; el próximo arranque solo mira lo posterior."""
        cambio = False
        for t in self.trabajos:
            # (si acaba de volver un disco, aún no se ha mirado qué cambió en él: que lo busque el próximo arranque)
            if (t.vivo and not t.limite and not t.perdidos and t.estado in TERMINADO and not t.pendientes() and not t.ocupado
                    and set(t.conectadas()) <= set(t.montadas)):
                self._ausencias(t)   # el sistema puede haber desmontado ya alguno de sus discos
                t.c["al_dia_hasta"] = time.time()
            # con algo en marcha vale lo último que se dio por subido, que quizá aún no se había escrito
            cambio |= t.c.get("al_dia_hasta", 0) != t.al_dia_guardado
        if cambio:
            self.guardar()

    def _vigilar(self, t):
        self._parar_vigilancia(t)
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer
        except ImportError:
            t.vivo, t.nota = False, "Sin vigilancia en vivo (falta «watchdog»): se revisa cada hora."
            return
        if not os.path.isdir(t.base_local):
            t.vivo, t.nota = False, ""
            return
        t.vigilando_desde, t.limite, t.nota = time.time(), False, ""   # lo cuenta copia_viva

        class Manejador(FileSystemEventHandler):
            def __init__(self, raiz):
                self.raiz, self.real = raiz, os.path.realpath(raiz)

            def on_any_event(self, e):
                t.aviso_disco(e, lambda ruta: sin_enlace(ruta, self.raiz, self.real))

            def on_events_lost(self, _e):   # watchdog 7
                t.perdidos = True

        desbordes(self._perdidos)
        obs = Observer()
        try:
            for raiz, recursivo in t.raices_vigilancia():
                obs.schedule(Manejador(raiz), raiz, recursive=recursivo)
            obs.start()   # en Linux recorre las carpetas una vez para registrar la vigilancia
            t.observer, t.vivo, t.limite, t.nota = obs, True, False, ""
        except OSError as e:
            t.vivo, t.limite = False, e.errno == 28
            t.nota = ("Linux no deja vigilar tantas carpetas a la vez: mientras tanto se revisa cada hora."
                      if t.limite else f"Sin vigilancia en vivo ({e}): se revisa cada hora.")
            try:
                obs.stop()
            except Exception:
                pass
        finally:
            t.vigilando_desde = 0.0

    def _perdidos(self):
        for t in self.trabajos:
            t.perdidos = True

    def _comprobar_cupo(self, t, ahora):
        """Linux: con el cupo de carpetas vigiladas lleno, las que se crean después no se vigilan y nadie avisa. Entonces, además,
        se recorre el disco cada hora."""
        if not (t.vivo and not t.limite and (t.nuevas or ahora - self._cupo > 600)):
            return
        t.nuevas, self._cupo = False, ahora
        if cupo_lleno(self.datos):
            t.limite = True
            t.nota = "Linux no deja vigilar más carpetas: las nuevas se revisan cada hora."

    def _parar_vigilancia(self, t):
        if t.observer:
            try:
                t.observer.stop()
                t.observer.join(3)
            except Exception:
                pass
            t.observer, t.vivo = None, False

    def ampliar_vigilancia(self):
        """Linux: sube el límite de carpetas vigiladas (pide la contraseña con la ventana del sistema)."""
        if sistema.SO != "Linux" or not shutil.which("pkexec"):
            raise ValueError("Solo hace falta (y solo se puede) en Linux.")
        orden = (f"echo fs.inotify.max_user_watches={CUPO} > /etc/sysctl.d/90-nidus.conf && "
                 "sysctl -q -p /etc/sysctl.d/90-nidus.conf")
        try:
            if subprocess.run(["pkexec", "sh", "-c", orden], timeout=600).returncode != 0:
                raise ValueError("No se concedió el permiso.")
        except subprocess.TimeoutExpired:
            raise ValueError("No se respondió a la petición de contraseña.") from None
        for t in self.trabajos:
            if (t.limite or not t.vivo) and t.c.get("activo", True) and t.estado != "desconectado":
                self._relanzar(t, "Activando la copia en vivo…")

    # ---------- ejecución
    def _origen_ok(self, t):
        """Nunca sincronizar si el disco no está: un origen vacío vaciaría el espejo."""
        ok = self._accesible(t)
        if ok:
            t.mirar_interiores()
            vivas = t.entradas_vivas()
            faltan = [s for s in t.c.get("montajes", []) if s not in vivas] + t.fuera
            t.nota = f"{', '.join(faltan)}: no está conectado; su copia en la nube no se toca." if faltan else (
                "" if t.nota.endswith("no se toca.") else t.nota)
        if not ok:
            self._desconectado(t)
        return ok

    def correr(self, cmd, grupo, cancelar=None, **p):
        """Lanza una operación asíncrona en rclone y espera; se cancela si se pausa Nidus."""
        cancelar = cancelar or (lambda: self.pausado() or self._quitado(grupo) or self._sin_red(grupo))
        jid = self.rc.llamar(cmd, _async=True, _group=grupo, **p)["jobid"]
        espera, tope = 0.1, 0.5 if cmd.startswith("operations/") else 1.5
        while True:
            time.sleep(espera)   # lo corto acaba enseguida: renombrar cien archivos no puede costar un minuto
            espera = min(espera * 1.5, tope)
            s = self.rc.llamar("job/status", jobid=jid)
            if s.get("finished"):
                if s.get("success"):
                    return s.get("output") or {}
                raise RcError(s.get("error") or "error desconocido")
            if cancelar():
                try:
                    self.rc.llamar("job/stop", jobid=jid)
                    for _ in range(40):   # que suelte lo que tenía entre manos antes de seguir
                        if self.rc.llamar("job/status", jobid=jid, timeout=5).get("finished"):
                            break
                        time.sleep(0.25)
                except RcError:
                    pass   # el motor ya se cerró
                raise Cancelado()

    def _quitado(self, grupo):
        """¿Es de un respaldo que ya no está (grupos «r-», «v-» y «p-» más su id)? Seguiría subiendo sin que nadie lo viera."""
        return grupo[:2] in ("r-", "v-", "p-") and all(t.c["id"] != grupo[2:] for t in list(self.trabajos))

    def _sin_red(self, grupo):
        return grupo[:2] in ("r-", "v-") and any(t.cortar for t in list(self.trabajos) if t.c["id"] == grupo[2:])

    def _reiniciar_stats(self, grupo):
        try:
            self.rc.llamar("core/stats-reset", group=grupo)
        except RcError:   # el grupo aún no existe: nada que reiniciar
            pass

    def _caminos_nuevos(self):
        """rclone recuerda dónde está cada carpeta de la nube. Si alguien borra una desde la web, seguiría subiendo dentro de ella, en la
        papelera: al empezar los vuelve a buscar. Con algo en marcha no, que hay nubes (Dropbox) que cortarían lo que están subiendo."""
        if not self.rc.llamar("job/list").get("runningIds"):
            self.rc.llamar("fscache/clear")

    def _cfg_rc(self, historial):
        v = VELOCIDADES.get(self.cfg["velocidad"], VELOCIDADES["equilibrada"])
        return {"BackupDir": historial, "Suffix": sufijo(), "SuffixKeepExtension": True,
                "Transfers": v["transfers"], "Checkers": v["checkers"]}

    def _filtro(self, origen, solo, rel, aparte=None, juntas=()):
        """Lo que rclone no debe tocar al sincronizar la carpeta `rel` de un respaldo. `aparte`: rutas del disco que se saltan.
        `juntas`: solo los archivos de esas carpetas, sin entrar en sus subcarpetas."""
        pre = self._dentro_de(origen, rel)
        aparte = self._apartados(origen, rel) if aparte is None else aparte
        reglas = reglas_filtro(patrones_en(self._excluir(), rel), self._anclados(origen, rel)
                               + [r[len(pre):].replace(os.sep, "/") for r in sorted(aparte)], solo if not (rel or juntas) else None)
        return {"FilterRule": reglas + ([*(f"+ /{escapar_glob(j)}/*" for j in juntas), "- **"] if juntas else []),
                **({"IgnoreCase": True} if sistema.WIN else {})}

    @staticmethod
    def _dentro_de(origen, rel=""):
        base = os.path.normpath(os.path.join(origen, *rel.split("/")) if rel else origen)
        return base if base.endswith(os.sep) else base + os.sep

    def _apartados(self, origen, rel="", fallan=()):
        """Lo que ahora mismo no se puede copiar de esa carpeta: se aparta, y su copia en la nube se conserva."""
        pre = self._dentro_de(origen, rel)
        malas = {r for r, p in list(self.problemas.items()) if r.startswith(pre) and sigue_mal(p)}
        malas |= {r for t in list(self.trabajos) if t.base_local == origen for r in map(t.local, t.fuera) if r.startswith(pre)}
        return malas | {r for r in (*list(self.rc.danadas), *fallan) if r.startswith(pre)}

    @staticmethod
    def _bajo(ruta, rutas):
        return any((ruta + os.sep).startswith(r.rstrip(os.sep) + os.sep) for r in rutas)

    def _olvidar_reparadas(self, t):
        """Al empezar una revisión: lo que ya se puede abrir (o ya no está) deja de apartarse, y a lo demás se le dan más intentos."""
        pre = self._dentro_de(t.base_local)
        for r in list(self.rc.danadas):
            if r.startswith(pre) and se_abre(r):
                self.rc.danadas.pop(r, None)
                self.problemas.pop(r, None)
        for r, p in list(self.problemas.items()):
            if p["trabajo"] == t.c["id"] and not p["estado"] and r not in self.rc.danadas:
                if not os.path.lexists(larga(r)) or (not p["firma"] and p["clase"] != "rescatado" and se_lee(r)):
                    self.problemas.pop(r, None)
                else:
                    p["intentos"] = 0

    def _apuntar_danadas(self, t, antes=()):
        """Pone en la lista de problemas las entradas que rclone acaba de encontrar y no pudo abrir. Devuelve las nuevas."""
        pre = self._dentro_de(t.base_local)
        nuevas = {r for r in list(self.rc.danadas) if r.startswith(pre) and r not in antes}
        for r in nuevas:
            self._apuntar(t, r, f"entrada dañada: {self.rc.danadas.get(r, '')}")
        return nuevas

    def _limpio(self, t, grupo):
        """Tras un fallo ya resuelto: rclone lo sigue contando en ese grupo y, mientras lo cuente, no manda nada al historial."""
        self._recoger_problemas(t, grupo)
        self._reiniciar_stats(grupo)

    def _devolver_copias(self, t, rel, suf, hondo=True, juntas=(), idas=()):
        """rclone manda la versión anterior al historial ANTES de subir la nueva. Lo que se quedó sin subir (un fallo, una pausa, la
        nube llena) recupera su versión anterior: «Datos PC» nunca se queda sin un archivo. `suf`: la fecha de esa copia.
        `juntas`: solo mira en esas carpetas. `idas`: las que han dejado de estar en el disco a mitad; recuperan todo lo suyo."""
        esp, hist = self._remotos(t)
        pre, carpetas = rel + "/" if rel else "", {}

        def listar(remoto, **mas):
            return self.rc.llamar("operations/list", timeout=600, fs=remoto, remote="", **mas).get("list") or []
        try:
            for x in listar(unir(hist, rel), opt={"recurse": hondo, "filesOnly": True, "noModTime": True, "noMimeType": True},
                            _filter={"IncludeRule": [f"/{escapar_glob(j)}/*{suf}*" for j in juntas] or [f"*{suf}*"]}):
                bueno = "".join((pre + x["Path"]).rsplit(suf, 1))
                if padre(bueno) in idas or os.path.lexists(larga(ruta_de_rclone(t.local(bueno)))):   # lo borrado de verdad sí es del historial
                    carpetas.setdefault(padre(bueno), []).append((pre + x["Path"], bueno))
            for carpeta, pares in carpetas.items():
                try:
                    hay = {x["Name"] for x in listar(unir(esp, carpeta), opt={"noModTime": True, "noMimeType": True})}
                except RcError as e:
                    if not no_encontrado(e):
                        raise
                    hay = set()
                for guardado, bueno in pares:
                    if posixpath.basename(bueno) not in hay:
                        self.rc.llamar("operations/movefile", srcFs=hist, srcRemote=guardado, dstFs=esp, dstRemote=bueno)
        except RcError:
            pass   # sin nube o sin historial: la versión anterior sigue guardada allí y el reintento sube la nueva

    def _sincronizar(self, t, rel, grupo, cfg, juntas=()):
        try:
            self._sincronizar_tal_cual(t, rel, grupo, cfg, juntas)
        except (RcError, Cancelado):
            self._devolver_copias(t, rel, cfg["Suffix"], "MaxDepth" not in cfg, juntas, [j for j in juntas if not existe_dir(t.local(j))])
            raise
        # una carpeta que se va a mitad (la mueven, se suelta un disco) no se da por vaciada: de ella se encarga su propio aviso
        idas = [j for j in juntas if not existe_dir(t.local(j))]
        if idas:
            self._devolver_copias(t, rel, cfg["Suffix"], True, idas, idas)

    def _sincronizar_tal_cual(self, t, rel, grupo, cfg, juntas=()):
        """rclone sync de una carpeta. Un solo archivo que falle hace que rclone no mande al historial nada de lo borrado: se apuntan
        los que fallan y se repite una vez sin ellos (el respaldo entero no se relee: lo hará la próxima revisión, en una hora).
        `juntas`: solo los archivos de esas carpetas; si algo no cuadra, da error y quien llama las reparte."""
        esp, _ = self._remotos(t)
        origen, fallan, antes = t.local(rel), set(), set(self.rc.danadas) | set(self.problemas)
        if t.c["solo"] and not t.entradas_vivas():   # sin nada elegido delante, el filtro dejaría pasar la carpeta entera
            raise RcError("El disco no está conectado.")
        sueltas = {self._dentro_de(origen, j) for j in juntas} or ({self._dentro_de(origen)} if "MaxDepth" in cfg else ())
        for intento in (1, 2):
            desde, aparte = time.time(), self._apartados(t.base_local, rel, fallan)
            if juntas:
                if any(self._bajo(t.local(j), aparte) for j in juntas):   # apartarla dejaría fuera, sin decirlo, la carpeta entera
                    raise RcError("juntas")   # no lo ve nadie: _lote las reparte
                aparte = {r for r in aparte if os.path.dirname(r) + os.sep in sueltas}
            filtro = self._filtro(t.base_local, t.entradas_vivas(), rel, aparte, juntas)
            try:
                # una nube sin fechas (MEGA, WebDAV) solo compara el tamaño: antes, se sube lo que aquí es más nuevo que su copia
                # (sin lo que lleve fecha del futuro, que se subiría siempre)
                if self.rc.llamar("operations/fsinfo", fs=esp).get("Precision", 0) >= SIN_FECHAS:
                    self.correr("sync/copy", grupo, srcFs=origen, dstFs=unir(esp, rel), _config={**cfg, "UpdateOlder": True},
                                _filter={**filtro, "MinAge": "-1h"})
                self.correr("sync/sync", grupo, srcFs=origen, dstFs=unir(esp, rel), createEmptySrcDirs=True, _config=cfg, _filter=filtro)
            except RcError as e:
                if clasificar(str(e)) in GENERALES or (no_encontrado(e) and not existe_dir(origen)):
                    raise
                time.sleep(0.2)   # el aviso con la ruta llega por otro hilo
                if self.rc.fallo_general[0] >= desde:   # la causa era la nube o la red, no un archivo
                    raise RcError(self.rc.fallo_general[1]) from None
                fallan = self._apuntar_danadas(t, antes) | self._recoger_problemas(t, grupo, str(e), origen, desde)
                self._devolver_copias(t, rel, cfg["Suffix"], "MaxDepth" not in cfg, juntas)
                self._reiniciar_stats(grupo)
                if not fallan or (juntas and intento == 2):
                    raise
                if not (rel or juntas) or intento == 2:
                    if fallan - antes:   # con los de siempre no se insiste: ya van apartados
                        t.pronto = t.pronto or time.time() + 3600
                    return
            else:   # lo que no iba apartado ya está en la nube, aunque rclone no lo cuente (solo recuerda los 100 últimos)
                pre = self._dentro_de(origen)
                for r, p in list(self.problemas.items()):
                    if (r.startswith(pre) and r not in aparte and not p["estado"] and p["clase"] != "rescatado"
                            and (not sueltas or os.path.dirname(r) + os.sep in sueltas)):
                        self.problemas.pop(r, None)
                return

    def _remotos(self, t):
        return f"{t.c['nube']}:{t.c['espejo']}", f"{t.c['nube']}:{t.c['historial']}"

    def _op(self, t, op, grupo):
        esp, hist = self._remotos(t)
        tipo = op[0]
        if tipo == "mover":
            a, b, es_dir = op[1:]
            try:
                if es_dir:
                    self.correr("sync/move", grupo, srcFs=unir(esp, a), dstFs=unir(esp, b), deleteEmptySrcDirs=True,
                                _config=self._cfg_rc(unir(hist, b)))
                else:
                    self.correr("operations/movefile", grupo, srcFs=esp, srcRemote=a, dstFs=esp, dstRemote=b,
                                _config=self._cfg_rc(hist))
            except RcError as e:
                if not no_encontrado(e):
                    raise
                self._limpio(t, grupo)
                # aún no estaba en la nube: se sube normal en el próximo lote
                t.evento("created", t.local(b), "", es_dir)
            return
        rel = op[1]
        if tipo == "archivar":
            # justo antes de tocar la nube: si ha vuelto a aparecer o el disco no está, no se manda nada al historial
            t.mirar_interiores()
            if (existe_dir(t.local(rel)) or not self._accesible(t) or not t.cubre_vivo(rel) or dentro(rel, t.fuera)
                    or any(dentro(f, [rel]) for f in t.fuera)):
                return
            try:
                self.correr("sync/move", grupo, srcFs=unir(esp, rel), dstFs=unir(hist, rel) + sufijo(),
                            deleteEmptySrcDirs=True)
            except RcError as e:
                if not no_encontrado(e):
                    raise
                self._limpio(t, grupo)
            return
        rels = op[1:]   # varias carpetas sueltas van en una sola comparación, desde la raíz del respaldo
        juntas, rel = (rels, "") if len(rels) > 1 else ((), rel)
        cfg = self._cfg_rc(unir(hist, rel))
        conciliar = []
        if tipo == "carpeta":
            # juntas: las fechas de las carpetas se ponen en la revisión, y la cola es corta por lo mismo que en ella
            cfg.update({"NoUpdateDirModTime": True, "MaxBacklog": 100} if juntas else {"MaxDepth": 1})
            with t.lock:
                conciliar = [r for r in rels if r in t.escaneadas]
            for r in conciliar:
                self._conciliar(t, r, grupo)
        try:
            self._sincronizar(t, rel, grupo, cfg, juntas)
        except RcError as e:
            if juntas or not (no_encontrado(e) and not existe_dir(t.local(rel))):  # desapareció entretanto
                raise
            self._limpio(t, grupo)
        with t.lock:
            t.escaneadas.difference_update(conciliar)

    def _conciliar(self, t, rel, grupo):
        """Para las carpetas que encontró el recorrido rápido, compara sus subcarpetas con la nube:
        - las que siguen en la nube pero ya no están en el disco (borradas con Nidus cerrado) → al historial;
        - las que no están en la nube (movidas, renombradas o descomprimidas: conservan su fecha antigua) → se suben enteras.
        Si el disco se va a mitad, se para: una carpeta ilegible o desaparecida nunca cuenta como borrada."""
        if not self._accesible(t) or not existe_dir(t.local(rel)):
            return
        esp, _ = self._remotos(t)
        try:
            remotas = {x["Name"] for x in self.rc.llamar("operations/list", fs=esp, remote=rel,   # desde la raíz: rclone recuerda el camino
                                                          opt={"dirsOnly": True}, timeout=60).get("list", [])}
        except RcError as e:
            if not no_encontrado(e):
                raise
            remotas = set()
        locales = set()
        try:
            with os.scandir(larga(t.local(rel))) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            locales.add(e.name)
                    except OSError:
                        locales.add(e.name)   # no se pudo leer: por si acaso, cuenta como presente
        except OSError:
            return
        if any(enviable(n) != n for n in locales):   # rclone los guarda con otro nombre: que compare él
            return self._op(t, ("arbol", rel), grupo)
        sub = lambda n: posixpath.join(rel, n) if rel else n  # noqa: E731
        for n in sorted(remotas - locales):
            ruta = t.local(sub(n))
            if not t.cubre_vivo(sub(n)) or t.excl(sub(n)) or existe_dir(ruta) or os.path.lexists(larga(ruta)):
                continue
            if not self._accesible(t):
                return   # el disco se fue a mitad: no se archiva nada más
            self._op(t, ("archivar", sub(n)), grupo)
        for n in sorted(locales - remotas):
            if t.cubre_vivo(sub(n)) and not t.excl(sub(n)):
                self._op(t, ("arbol", sub(n)), grupo)

    def _recoger_problemas(self, t, grupo, error="", origen="", desde=0.0):
        """Apunta cada archivo que no se pudo copiar (y quita los que ya se copiaron). Devuelve las rutas de los que fallan.
        rclone solo recuerda los 100 últimos archivos: el que falla puede salir nada más en su registro o en el propio error."""
        fallan, pre = {}, self._dentro_de(t.base_local)
        try:
            lista = self.rc.llamar("core/transferred", group=grupo).get("transferred", [])
        except RcError:
            lista = []
        for x in lista:
            src = x.get("srcFs") or ""
            ruta = ruta_de_rclone(src + "/" + x.get("name", "")) if os.path.isabs(src) else ""
            if ruta.startswith(pre):
                if x.get("error"):
                    fallan[ruta] = x["error"]
                else:
                    self.problemas.pop(ruta, None)
        for hora, nombre, fallo in list(self.rc.fallidos) if origen else ():
            if hora >= desde:
                ruta = ruta_del_error(fallo)
                if not ruta.startswith(pre):
                    ruta = os.path.join(origen, *nombre.split("/"))
                if os.path.lexists(larga(ruta)):
                    fallan.setdefault(ruta, fallo)
        ruta = ruta_del_error(error)
        if not fallan and ruta.startswith(pre) and clase_archivo(error) != "otro":
            fallan[ruta] = error   # carpeta o archivo ilegible fuera de la lista de transferencias
        for ruta, fallo in fallan.items():
            self._apuntar(t, ruta, fallo)
        return set(fallan)

    def _apuntar(self, t, ruta, error):
        if ruta not in self.problemas and len(self.problemas) >= MAX_PROBLEMAS:
            return
        p = self.problemas.setdefault(ruta, {"ruta": ruta, "intentos": 0, "estado": "", "detalle": "", "desde": time.time()})
        fallo = self._fallo_de(ruta, error)
        if (fallo["clase"], fallo["firma"]) != (p.get("clase"), p.get("firma")):   # otra versión u otra razón: se vuelve a intentar todo
            p.pop("agotado", None)
            p.pop("en_nube", None)
        p.update(fallo, trabajo=t.c["id"], detalle=p["detalle"] if p["estado"] else "")

    @staticmethod
    def _fallo_de(ruta, error):
        clase = clase_archivo(error)
        cerrado = clase in ("permiso", "bloqueado") and not se_lee(ruta)
        return {"error": error[:300], "clase": clase, "hora": time.time(), "firma": None if cerrado else firma(ruta)}

    def _con_problemas(self, t):
        """Los que piden algo al usuario o aún se están intentando; los omitidos ya no."""
        return sum(1 for p in list(self.problemas.values()) if p["trabajo"] == t.c["id"] and p["clase"] != "rescatado" and not omitido(p))

    def _cerrar(self, t):
        """Fin de un lote o de una revisión: «al día», o lo que quede por hacer o por atender."""
        t.ok()
        if "llena-" + t.c["id"] in self.avisados:
            self.avisados.discard("llena-" + t.c["id"])
            sistema.notificar("Nidus · ya hay sitio en la nube", "La copia ha seguido sola y tus archivos se están subiendo.")
        if set(self.problemas) != self._apuntados:   # si no, tras reiniciar parecería que está todo protegido
            self.guardar()
        n = self._con_problemas(t)
        if t.ocupado:   # la copia en vivo sigue: ella dirá cómo acaba
            t.fijar("subiendo", "Subiendo cambios…")
        elif t.revisando:
            t.fijar("revisando", "Comprobando que todo esté en la nube…")
        elif t.pendientes():
            t.fijar("pendiente", "Cambios detectados, se subirán en unos segundos")
        elif t.mal:
            t.fijar("error", t.mal[-1])
        elif n:
            t.fijar("problemas", f"{n} archivos necesitan atención" if n > 1 else "1 archivo necesita atención")

    def _fallo(self, t, e):
        msg = str(e)
        clase = clasificar(msg)
        t.fallos += 1
        textos = {
            "reconectar": f"Hay que volver a conectar «{t.c['nube']}» (la sesión caducó).",
            "sin_conexion": "Sin conexión con la nube. Se reintentará solo.",
            "motor": "Reiniciando el motor…",
            "lectura": "Algunos archivos no se pudieron leer del disco. El resto está a salvo.",
            "ritmo": "La nube pide ir más despacio (límite de velocidad o diario). Nidus sigue solo en unos minutos.",
            "llena": LLENA.format(t.c["nube"]),
            "error": f"Error: {msg[:300]}",
        }
        espera = {"reconectar": 900, "sin_conexion": 60, "motor": 5, "lectura": 600, "ritmo": 600, "llena": 1800,
                  "error": 120}[clase]
        t.reintento = time.time() + (espera if clase == "llena" else min(espera * t.fallos, 900 if clase == "sin_conexion" else 3600))
        t.fijar({"motor": "preparando", "lectura": "problemas", "ritmo": "problemas"}.get(clase, clase), textos[clase])
        if clase == "reconectar":
            self.nubes_estado[t.c["nube"]] = "reconectar"
            self._avisar("reconectar-" + t.c["nube"], "Nidus necesita tu ayuda",
                         f"Vuelve a conectar «{t.c['nube']}» desde Nidus para seguir protegiendo tus archivos.")
        elif clase == "llena":
            t.libre, t.sitio_visto = None, 0.0   # se mide ya, para notar después que ha crecido
            self._avisar("llena-" + t.c["id"], "Nidus · nube llena: copia en pausa",
                         f"«{t.c['nube']}» no tiene sitio. Compra más espacio, añade otra nube o libera sitio, y Nidus sigue solo.")
        elif t.fallos >= 5 or len(t.mal) >= 3:   # no por un corte de un rato: solo si además la revisión lleva días sin salir
            dias = (time.time() - (t.c.get("ultima_revision") or t.c.get("creado") or time.time())) / 86400
            if dias > 2 + self.cfg["revision_horas"] / 24:
                self._avisar("atascado-" + t.c["id"], "Nidus · la copia no termina",
                             f"«{t.c['origen']}» lleva {int(dias)} días sin poder comprobarse entero. Abre Nidus para ver el motivo.")

    def _mirar_sitio(self, t):
        """Con la nube llena no se insiste subiendo: cada diez minutos se le pregunta cuánto sitio tiene y se sigue cuando crece de
        verdad (puede quedar algo libre y no caber un archivo grande). Si no lo dice, se prueba a subir cada media hora."""
        libre = self._medir(t.c["nube"])
        if libre is None or t.estado != "llena":
            return
        if t.libre is None:
            t.libre, t.reintento = libre, time.time() + 6 * 3600
        elif libre >= t.libre + SITIO_NUEVO:
            self._hay_sitio(t, "Ya hay sitio en la nube: sigo con la copia…")
        else:
            t.libre = min(t.libre, libre)

    def _hay_sitio(self, t, detalle):
        t.reintento, t.fallos, t.libre = 0.0, 0, None
        self._retomar(t, detalle)

    def seguir_ya(self, tid=None):
        """«Comprobar ahora» con la nube llena: prueba a subir lo que esperaba, sin repasar todo el disco."""
        for t in self.trabajos:
            if t.estado == "llena" and tid in (None, t.c["id"]):
                self._hay_sitio(t, "Comprobando si ya hay sitio en la nube…")

    def _avisar(self, clave, titulo, msg):
        if clave not in self.avisados:
            self.avisados.add(clave)
            sistema.notificar(titulo, msg)

    def _empezar(self, t):
        t.cortar, t.sin_red = False, 0.0
        if not (t.ocupado or t.revisando):
            t.avance = 0

    def _tanda(self, t, ops, cuantas):
        """Lo siguiente que toca: una operación, o hasta `cuantas` carpetas sueltas que se pueden comparar a la vez."""
        if ops[0][0] != "carpeta":
            return ops[:1]
        aparte, tanda = self._apartados(t.base_local), []
        for op in ops:   # detrás de una carpeta solo hay carpetas
            if juntable(op[1]) and existe_dir(t.local(op[1])) and not self._bajo(t.local(op[1]), aparte):
                tanda.append(op)
                if len(tanda) == cuantas:
                    break
            elif op is ops[0]:
                return [op]
        return tanda

    def _lote(self, t):
        self._empezar(t)
        t.ocupado = True   # antes de tomar los cambios: si ahora empieza una revisión, sabrá que esto iba a la vez
        hasta = t.al_dia_pendiente   # antes de tomarlos: lo que encontró esa búsqueda va entero en este lote
        lote, ops, fallidas, error, grupo = t.tomar(), None, [], None, "v-" + t.c["id"]
        try:
            if not self._origen_ok(t):
                return   # el disco se fue: al volver se buscan de nuevo los cambios (estos eventos ya no son fiables)
            vivas = set(t.entradas_vivas())
            vale = lambda r: not r or not t.c["solo"] or r.split("/")[0] in vivas  # noqa: E731
            lote = (*({r for r in c if vale(r)} for c in lote[:3]), [m for m in lote[3] if vale(m[0]) and vale(m[1])])
            ops = planificar(*lote, existe=lambda r: existe_dir(t.local(r)), caben=t.caben)
            t.fijar("subiendo", "Subiendo cambios…")
            self._reiniciar_stats(grupo)
            self._caminos_nuevos()
            antes = t.conectadas()
            cuantas = JUNTAS
            while ops:   # cada operación por separado (y las carpetas sueltas, por grupos): una que falla no frena las demás
                if not self._origen_ok(t):
                    return
                tanda = self._tanda(t, ops, cuantas)
                try:
                    self._op(t, ops[0] if len(tanda) == 1 else ("carpeta", *(rel for _, rel in tanda)), grupo)
                    cuantas = min(JUNTAS, cuantas * 2)
                except RcError as e:
                    clase = clasificar(str(e))
                    if clase in GENERALES:
                        raise
                    self._limpio(t, grupo)
                    if len(tanda) > 1:   # ¿cuál de ellas es? Se reparten hasta que la que falla se queda sola
                        cuantas = len(tanda) // 2
                        continue
                    if clase != "lectura":   # ilegible sin saber cuál: no se insiste, para no castigar el disco
                        fallidas.append(ops[0])
                        error = e
                ops = ops[1:] if len(tanda) == 1 else [op for op in ops if op not in tanda]
            self._recoger_problemas(t, grupo)
            if not self._sigue_ahi(t, antes):
                return
            if error and t.fallos < 2:
                raise error
            if error:   # tres veces seguidas: que no atasque lo demás; la revisión completa lo repasa todo
                t.mal.append(f"Error: {str(error)[:300]}")
                t.pronto = t.pronto or time.time() + 3600
            t.ocupado = False
            self._cerrar(t)
            if hasta and not t.mal and not t.revisando:   # lo que encontró la búsqueda ya está subido, aunque haya llegado algo más
                self._marcar_al_dia(t, hasta)
                if t.al_dia_pendiente == hasta:
                    t.al_dia_pendiente = 0.0
        except Exception as e:   # lo que quedó sin hacer vuelve a la cola: los cambios no se pierden
            t.devolver(lote if ops is None else lote_de(fallidas + ops))
            if isinstance(e, Cancelado):
                self._parado(t)
            elif isinstance(e, RcError):
                self._fallo(t, e)
            else:   # inesperado: lo apunta _protegido
                raise
        finally:
            t.ocupado = False

    def _revisar(self, t):
        if not self._origen_ok(t):
            return
        esp, hist = self._remotos(t)
        self._empezar(t)
        with t.lock:
            t.forzar, t.revisando = False, True
            t.tocadas = [t.ultimo_lote] if t.ocupado and t.ultimo_lote else []
        primera = not t.c.get("ultima_revision")
        t.fijar("revisando", "Primera copia: comparando con la nube y subiendo lo que falta…" if primera
                else "Comprobando que todo esté en la nube…")
        grupo = "r-" + t.c["id"]
        terminado = seguira = False
        inicio, antes = time.time(), t.conectadas()
        try:
            self._reiniciar_stats(grupo)
            self._caminos_nuevos()
            self.rc.llamar("operations/mkdir", fs=hist, remote="")  # si borraste el historial, vuelve
            self._olvidar_reparadas(t)
            # con una cola corta: rclone archiva la versión anterior al ponerlo en la cola, y una pausa las dejaría todas a medias
            self._sincronizar(t, "", grupo, {**self._cfg_rc(hist), **({} if primera else {"MaxBacklog": 100})})
            self._recoger_problemas(t, grupo)
            terminado = self._sigue_ahi(t, antes)
        except Cancelado:
            self._parado(t)
        except RcError as e:
            clase = clasificar(str(e))
            if clase == "lectura":
                terminado = self._sigue_ahi(t, antes)   # lo legible ya está subido: no releer en bucle
            else:
                self._fallo(t, e)
                if clase not in GENERALES:   # la copia en vivo no espera: solo se aplaza la siguiente revisión
                    t.mal.append(t.detalle)
                    t.pronto, t.reintento, seguira = time.time() + min(300 * 2 ** len(t.mal), 3600), 0.0, True
        finally:
            with t.lock:
                t.revisando = False
                tocadas, t.tocadas = t.tocadas, []
            if tocadas:
                t.devolver(repaso(tocadas))
            if not terminado and not seguira:
                t.forzar = True   # pausa, sin conexión o un fallo inesperado: se retoma en cuanto se pueda
        if terminado:
            t.mal, t.al_dia_pendiente = [], 0.0
            self.avisados.discard("atascado-" + t.c["id"])
            t.c["ultima_revision"], t.c["pronto"] = time.time(), t.pronto
            self._marcar_al_dia(t, inicio, guardar=True)   # todo lo anterior al inicio de la revisión está en la nube
            self._cerrar(t)

    def reintentar_motor(self):
        if self.rc.estado == "error":
            self.rc.estado, self.rc.detalle = "iniciando", "Preparando el motor de copia…"
            threading.Thread(target=self._arrancar_rclone, daemon=True).start()

    def _asegurar_rclone(self):
        if self.rc.estado == "listo" and not self.rc.vivo():
            self.rc.estado = "caido"
        if self.rc.estado == "caido" or (self.rc.estado == "error" and time.time() - self._intento_rc > 300):
            self._arrancar_rclone()
        return self.rc.estado == "listo"

    def _protegido(self, funcion, *args, t=None):
        """Un fallo inesperado se apunta y se reintenta más tarde: nunca detiene para siempre la copia."""
        try:
            return funcion(*args)
        except Exception as e:
            sistema.registrar(getattr(funcion, "__name__", "motor"), e)
            if t:
                t.fallos += 1
                t.reintento = time.time() + min(120 * t.fallos, 3600)
                t.fijar("error", f"Algo falló y Nidus lo reintentará solo: {str(e)[:200]}")

    def _aparte(self, nombre, funcion, *args, t=None):
        """En su propio hilo y de uno en uno por nombre: si el anterior no ha acabado, no empieza otro."""
        h = self._hilos.get(nombre)
        if h and h.is_alive():
            return False
        h = self._hilos[nombre] = threading.Thread(target=self._protegido, args=(funcion, *args), kwargs={"t": t}, daemon=True, name=nombre)
        h.start()
        return True

    def _bucle_vivo(self):
        while not self.parar_ev.wait(2):
            if self.pausado() or not self._protegido(self._asegurar_rclone):
                continue
            ahora = time.time()
            for t in list(self.trabajos):
                if t.c.get("activo", True) and t.listo_para_lote(ahora):
                    self._protegido(self._lote, t, t=t)

    def _bucle_revision(self):
        while not self.parar_ev.wait(5):
            self._protegido(self._vuelta_revision)

    def _vuelta_revision(self):
        self._vigilar_discos()
        if self.rc.estado == "listo" and any(x["estado"] == "en_curso" for x in list(self.tareas.values())):
            self.estado_tareas()   # con la ventana cerrada nadie pregunta, y rclone olvida el resultado al cabo de una hora
        if self.pausado() or self.rc.estado != "listo":
            return
        self._protegido(self._seguir_trayendo)
        ahora = time.time()
        if self.por_guardar and ahora - self._guardado > 60:
            self._guardado = ahora
            self._protegido(self.guardar)
        for t in list(self.trabajos):
            if t.estado == "llena" and t.c.get("activo", True) and ahora - t.sitio_visto >= 600:
                t.sitio_visto = ahora
                self._aparte("sitio-" + t.c["id"], self._mirar_sitio, t)
            if not t.c.get("activo", True) or ahora < t.reintento or t.estado == "desconectado" or t.revisando:
                continue
            if t.arrancando or (t.vigilando_desde and ahora - t.vigilando_desde < 1800):
                continue   # un solo recorrido del disco a la vez: primero cambios y vigilancia, después la revisión
            tras_arranque = ahora - self.inicio >= self.espera_arranque
            # la revisión completa sigue su propio calendario: el recorrido rápido no la retrasa
            vencida = tras_arranque and ahora - t.c.get("ultima_revision", 0) >= self.cfg["revision_horas"] * 3600
            if t.forzar or (vencida and not t.pronto) or (t.pronto and ahora >= t.pronto):
                if self._aparte("revisar", self._revisar, t, t=t):
                    t.pronto = 0.0
            elif ((not t.vivo or t.limite) and tras_arranque and t.c.get("al_dia_hasta")
                  and ahora - t.ultimo_escaneo >= PERIODICO_MIN * 60):
                # sin vigilancia en vivo: cada hora, solo el disco local. Si no es por el límite de Linux, se intenta recuperar
                self._protegido(*((self._buscar_cambios, t, t.c["al_dia_hasta"]) if t.limite and cupo_lleno(self.datos)
                                  else (self._arrancar_trabajo, t)), t=t)
        if ahora - self._reparado > 600:
            self._reparado = ahora
            self._aparte("reparar", self._reparar)

    def _reparar(self):
        self._reintentar_problemas(auto=True)
        self._mirar_en_la_nube()
        self._rescate_solo()

    # ---------- archivos con problemas: buscar la manera de copiarlos
    def _trabajo_de(self, p):
        return next((t for t in self.trabajos if t.c["id"] == p["trabajo"]), None)

    def _mirar_en_la_nube(self):
        """De lo que falla, ¿qué hay ya en la nube? Si es el mismo archivo sin cambios, no hay nada que copiar: deja la lista. De lo que
        se omite, se apunta si queda alguna copia, y solo se avisa de lo que no la tiene."""
        carpetas = {}
        for r, p in list(self.problemas.items()):
            t = self._trabajo_de(p)
            if t and "en_nube" not in p and not p["estado"] and p["clase"] != "rescatado":
                carpetas.setdefault((t, padre(t.rel(r))), []).append((r, p))
        for (t, carpeta), suyos in list(carpetas.items())[:60]:
            try:
                hay = {x["Name"]: x for x in self.rc.llamar("operations/list", fs=self._remotos(t)[0], remote=carpeta, timeout=600,
                                                            opt={"noMimeType": True}).get("list") or []}
            except RcError as e:
                if not no_encontrado(e):
                    break   # sin nube: a la próxima
                hay = {}
            for r, p in suyos:
                x = hay.get(posixpath.basename(t.rel(r)))
                if x and not x.get("IsDir") and igual_en_la_nube(x, firma(r)):
                    self.problemas.pop(r, None)
                else:
                    p["en_nube"] = bool(x)
        solos = sum(1 for p in list(self.problemas.values()) if omitido(p) and p.get("en_nube") is False and not p.get("avisado") and not p.get("omitido"))
        if solos:
            for p in list(self.problemas.values()):
                if omitido(p) and p.get("en_nube") is False:
                    p["avisado"] = True
            sistema.notificar("Nidus · archivos omitidos", f"{solos} archivos no se pueden copiar y no tienen copia en la nube. Abre Nidus para ver por qué."
                              if solos > 1 else "Un archivo no se puede copiar y no tiene copia en la nube. Abre Nidus para ver por qué.")
        if carpetas or solos:
            self.guardar()

    def _reintentar_problemas(self, auto, ruta=None, clase=None):
        for r, p in list(self.problemas.items()):
            if (ruta and r != ruta) or p.get("estado") or p["clase"] == "rescatado":
                continue
            if not auto and not ruta and (not omitido(p) if clase else omitido(p)) or (clase and p["clase"] != clase):
                continue
            if p["clase"] == "danada" or r in self.rc.danadas:   # solo se comprueba si el usuario lo pide
                if auto:
                    continue
                if not se_abre(r):
                    p["hora"] = time.time()
                    continue
                self.rc.danadas.pop(r, None)
            if auto and (p["clase"] in ("lectura", *SIN_REMEDIO) or p.get("omitido") or p["intentos"] >= REINTENTOS or time.time() - p["hora"] < 300
                         or (not p["firma"] and not se_lee(r))):
                continue   # ilegibles: que lo pida el usuario (no castigar el disco); sin permiso o en uso: en cuanto se pueda abrir
            self._copiar_uno(r, p)
        for t in self.trabajos:
            if t.estado == "problemas" and not t.reintento and not self._con_problemas(t):
                self._cerrar(t)   # era lo último que faltaba

    def _copiar_uno(self, ruta, p):
        t = self._trabajo_de(p)
        if not t or not os.path.exists(ruta):
            self.problemas.pop(ruta, None)
            return
        esp, hist = self._remotos(t)
        rel = t.rel(ruta)
        p["estado"], es_dir, grupo = "copiando", os.path.isdir(ruta), "p-" + t.c["id"]
        cfg = self._cfg_rc(unir(hist, rel) if es_dir else hist)
        try:
            if es_dir:   # una carpeta que no se pudo leer
                self.correr("sync/copy", grupo, srcFs=ruta, dstFs=unir(esp, rel), createEmptySrcDirs=True,
                            _config=cfg, _filter=self._filtro(t.base_local, [], rel))
            else:
                carpeta = os.path.dirname(ruta)
                # si el archivo no paraba de cambiar, se copia tal cual esté en ese momento
                src = f":local,no_check_updated=true:{carpeta}" if p["clase"] == "cambiando" else carpeta
                self.correr("operations/copyfile", grupo, srcFs=src, srcRemote=os.path.basename(ruta),
                            dstFs=esp, dstRemote=rel, _config=cfg)
            self.problemas.pop(ruta, None)
        except (Cancelado, RcError) as e:
            self._devolver_copias(t, rel if es_dir else padre(rel), cfg["Suffix"], es_dir)
            if isinstance(e, Cancelado):
                p["estado"] = ""
                return
            if clasificar(str(e)) in GENERALES:   # falla la nube o internet, no el archivo: no cuenta como intento suyo
                p.update(estado="", hora=time.time())
                return
            p.update(self._fallo_de(ruta, str(e)), intentos=p["intentos"] + 1, estado="")
            if p["intentos"] >= REINTENTOS and p["clase"] != "permiso":   # el permiso lo puede dar el usuario
                p["agotado"] = True

    def reintentar(self, ruta=None, clase=None):
        """Un archivo, todos los omitidos por una misma razón o, sin nada, los que piden atención."""
        threading.Thread(target=self._reintentar_problemas, args=(False, ruta, clase), daemon=True).start()

    def _subir_flujo(self, p, abrir_lectura, etiqueta):
        """Sube un archivo leyéndolo con abrir_lectura() → (escribir_en, terminar). Antes guarda la versión de la nube."""
        t = self._trabajo_de(p)
        ruta = p["ruta"]
        esp, hist = self._remotos(t)
        rel = t.rel(ruta)
        p.update(estado=etiqueta, detalle="Preparando…")
        temporal = rel + ".nidus-parte"
        rcat = None
        try:
            rcat = subprocess.Popen([self.rc.bin, "rcat", f"{esp}/{temporal}"], env=self.rc.env(), stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=sistema.FLAGS_HIJO)
            detalle = abrir_lectura(rcat.stdin)
            rcat.stdin.close()
            if rcat.wait() != 0:
                raise OSError((rcat.stderr.read() or b"").decode(errors="replace")[-200:] or "rclone rcat falló")
            try:   # solo ahora: la copia que hubiera en la nube (quizá sana) va al historial
                self.rc.llamar("operations/movefile", srcFs=esp, srcRemote=rel, dstFs=hist,
                               dstRemote=re.sub(r"(\.[^./]+)?$", lambda m: sufijo() + (m.group(1) or ""), rel, count=1))
            except RcError as e:
                if not no_encontrado(e):
                    raise
            self.rc.llamar("operations/movefile", srcFs=esp, srcRemote=temporal, dstFs=esp, dstRemote=rel)
            ns = os.stat(ruta).st_mtime_ns   # misma fecha que el original: la próxima revisión no vuelve a leerlo
            sello = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ns // 10 ** 9)) + f".{ns % 10 ** 9:09d}"
            subprocess.run([self.rc.bin, "touch", "--no-create", f"--timestamp={sello}", f"{esp}/{rel}"], env=self.rc.env(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, creationflags=sistema.FLAGS_HIJO)
            p.update(clase="rescatado", estado="", detalle=detalle)
        except (OSError, RcError, subprocess.SubprocessError) as e:
            if rcat and rcat.poll() is None:
                rcat.kill()   # nada a medias llega a la copia buena
            try:
                self.rc.llamar("operations/deletefile", fs=esp, remote=temporal)
            except RcError:
                pass
            p.update(estado="", detalle=f"No se pudo: {str(e)[:200]}")

    def rescatar(self, ruta):
        """Lee lo legible de un archivo dañado (una sola pasada) y lo sube; lo ilegible queda en ceros."""
        p = self.problemas.get(ruta)
        if not p or not self._trabajo_de(p) or not os.path.isfile(ruta):
            raise ValueError("Ese archivo ya no está en la lista.")
        if p.get("estado"):
            raise ValueError("Ya se está copiando ese archivo.")
        p["estado"] = "rescatando"
        threading.Thread(target=self._subir_flujo, args=(p, self._lector_rescate(p), "rescatando"), daemon=True).start()

    def _rescate_solo(self):
        """«Que suban sí o sí» (P1): cada archivo ilegible se rescata solo una vez en la vida, de uno en uno. Si la nube ya
        tiene una copia no se toca: puede estar entera, y la rescatada llevaría ceros (ese caso lo decide el usuario)."""
        for ruta, p in list(self.problemas.items()):
            t = self._trabajo_de(p)
            if p["clase"] != "lectura" or p.get("estado") or omitido(p) or not t or not os.path.isfile(ruta):
                continue
            hechos = self.cfg.setdefault("rescates", {})
            marca = str(os.stat(ruta).st_mtime_ns)
            if hechos.get(ruta) == marca:
                p["agotado"] = True
                continue
            if self.rc.llamar("operations/stat", fs=self._remotos(t)[0], remote=t.rel(ruta)).get("item"):
                p["agotado"] = p["en_nube"] = True
                continue
            hechos[ruta] = marca
            while len(hechos) > 2000:
                hechos.pop(next(iter(hechos)))
            self.guardar()   # antes de leer: si el disco cuelga el PC, al volver no se repite
            self._subir_flujo(p, self._lector_rescate(p), "rescatando")
            return

    def _lector_rescate(self, p):
        ruta = p["ruta"]
        tam = os.path.getsize(ruta)

        def leer(salida):
            fd = os.open(ruta, os.O_RDONLY | getattr(os, "O_BINARY", 0))
            try:
                malo = rescatar_flujo(fd, tam, salida.write,
                                      lambda b: p.update(detalle=f"Rescatando… {int(100 * b / max(tam, 1))} %"))
            finally:
                os.close(fd)
            return "Copiado entero: el disco ya lo leyó bien." if not malo else \
                f"Rescatado. {malo // 1024} KB ilegibles se rellenaron con ceros; el resto está a salvo."
        return leer

    def copiar_admin(self, ruta):
        """Linux: copia un archivo que tu usuario no puede leer, pidiendo la contraseña de administrador."""
        p = self.problemas.get(ruta)
        if p and os.path.isdir(ruta):
            raise ValueError("Es una carpeta: da permiso de lectura a tu usuario sobre ella y pulsa «Reintentar todos».")
        if not p or not self._trabajo_de(p) or not os.path.isfile(ruta):
            raise ValueError("Ese archivo ya no está en la lista.")
        if p.get("estado"):
            raise ValueError("Ya se está copiando ese archivo.")
        if sistema.SO != "Linux" or not shutil.which("pkexec"):
            raise ValueError("Da permiso de lectura a tu usuario sobre ese archivo y pulsa «Reintentar».")

        def leer(salida):
            r = subprocess.run(["pkexec", "cat", "--", ruta], stdout=salida, stderr=subprocess.PIPE, timeout=3600)
            if r.returncode != 0:
                raise OSError("No se concedió el permiso de administrador.")
            return "Copiado con permiso de administrador."
        threading.Thread(target=self._subir_flujo, args=(p, leer, "copiando"), daemon=True).start()

    def descartar_problema(self, ruta):
        """El usuario no quiere que se le pregunte más por él: se omite para siempre (o, si ya está resuelto, deja la lista)."""
        p = self.problemas.get(ruta)
        if p and p["clase"] == "rescatado":
            self.problemas.pop(ruta, None)
        elif p:
            p["omitido"] = True
        self.guardar()

    def omitidos(self):
        return [{"ruta": p["ruta"], "clase": p["clase"], "en_nube": p.get("en_nube"), "error": p["error"].removeprefix("entrada dañada: ")}
                for p in sorted(list(self.problemas.values()), key=lambda p: p["ruta"]) if omitido(p)]

    # ---------- elegir qué proteger y calcular antes de empezar
    def carpetas_existentes(self, nube):
        """Carpetas que ya hay en la nube bajo «Mi PC …» (para seguir el esquema que ya tengas)."""
        try:
            r = self.rc.llamar("operations/list", fs=nube + ":", remote=self.cfg["equipo"], opt={"dirsOnly": True}, timeout=30)
            return {x["Name"] for x in r.get("list", [])}
        except RcError:
            return set()

    def rutas_sugeridas(self, origen, nube=None, solo=(), existentes=None, extra=()):
        base = self.cfg["equipo"].strip("/")
        existentes = existentes or set()
        datos_n = "Datos PC"
        resp_n = "Respaldo" if "Respaldo" in existentes and "Respaldo PC" not in existentes else "Respaldo PC"
        p = Path(origen)
        nombre = p.name or (f"Disco {p.drive[0]}" if p.drive else "Sistema")
        juntas = self._comparten(nube) if nube else ()
        usados = [(t.c["espejo"], t.c["historial"], t.c["solo"]) for t in self.trabajos if not nube or t.c["nube"] in juntas]
        usados += [(x["espejo"], x["historial"], x["solo"]) for x in extra]

        def libre(esp, hist):
            return not any(choque(esp, solo, e, s) or choque(hist, solo, h, s) or dentro(esp, [h]) or dentro(h, [esp])
                           or dentro(hist, [e]) or dentro(e, [hist]) for e, h, s in usados)
        opciones = []
        if os.path.ismount(origen) and str(p) != "/":
            opciones.append((f"{base}/{datos_n}", f"{base}/{resp_n}"))
        opciones += [(f"{base}/{datos_n}/{nombre}", f"{base}/{resp_n}/{nombre}"),
                     (f"{base}/{datos_n} - {nombre}", f"{base}/{resp_n} - {nombre}")]
        for esp, hist in opciones:
            if libre(esp, hist):
                return esp, hist
        n = secrets.token_hex(2)
        return f"{base}/{datos_n} - {nombre} {n}", f"{base}/{resp_n} - {nombre} {n}"

    def _ya_hay(self, nube, espejo, solo):
        """¿Hay ya una copia en ese sitio de la nube? Puede ser de este PC o de otro con el mismo sistema: solo lo sabe el dueño."""
        try:
            hay = {x["Name"] for x in self.rc.llamar("operations/list", fs=nube + ":", remote=espejo, timeout=60,
                                                      opt={"noModTime": True, "noMimeType": True}).get("list") or []}
        except RcError as e:
            if no_encontrado(e):
                return False
            raise ValueError("No se pudo mirar qué hay en la nube: " + amable(str(e))) from None
        return bool(hay & set(solo) if solo else hay)

    def planificar_seleccion(self, items, nube, aparte=False):
        """Lo elegido (discos, carpetas, archivos) → grupos por carpeta, cada uno un respaldo. `aparte`: lo que hay en la nube es de
        otro PC, así que este usa desde ahora una carpeta con su nombre."""
        if aparte:
            pc = re.sub(r"[^\w .-]", "", socket.gethostname() or "").strip(" .")[:30] or secrets.token_hex(2)
            nuevo = f"Mi PC {sistema.NOMBRE_SO} - {pc}"
            self.cfg["equipo"] = nuevo if self.cfg["equipo"] != nuevo else f"{nuevo} {secrets.token_hex(2)}"
            self.guardar()
        # un enlace no se copia: se protege aquello a lo que lleva
        rutas = sorted({os.path.realpath(i) if os.path.islink(i) else os.path.abspath(i) for i in items if i})
        if not rutas:
            raise ValueError("Elige al menos una carpeta, un disco o un archivo.")
        for r in rutas:
            if not os.path.exists(r):
                raise ValueError(f"«{r}» ya no existe.")
        rutas = [r for r in rutas if not any(r != o and dentro(ruta_l(r), [ruta_l(o)]) for o in rutas)]
        grupos = {}
        for r in rutas:
            grupos.setdefault(os.path.dirname(r) or r, []).append(r)
        existentes = self.carpetas_existentes(nube) if nube else set()
        plan = []
        for carpeta, rs in sorted(grupos.items()):
            if len(rs) == 1 and os.path.isdir(rs[0]):
                origen, solo = rs[0], []
            else:
                origen, solo = carpeta, sorted(os.path.basename(r) for r in rs)
            esp, hist = self.rutas_sugeridas(origen, nube, solo, existentes, extra=plan)
            plan.append({"origen": origen, "solo": solo, "espejo": esp, "historial": hist,
                         "ya_hay": bool(nube) and self._ya_hay(nube, esp, solo)})
        return plan

    def analizar(self, origen, solo, nube, espejo):
        """Cuenta lo que hay en el PC y lo que ya está en la nube (para seguir sin repetir) y el espacio libre."""
        aid = secrets.token_hex(4)
        st = self.analisis[aid] = {"id": aid, "estado": "calculando", "local": None, "nube": None, "libre": None,
                                   "error": "", "inicio": time.time(), "_jobs": []}
        filtro = self._filtro(origen, solo, "")

        def medir(clave, **p):
            try:
                jid = self.rc.llamar("operations/size", _async=True, _filter=filtro, **p)["jobid"]
                st["_jobs"].append(jid)
                while st["estado"] == "calculando":
                    time.sleep(1.5)
                    s = self.rc.llamar("job/status", jobid=jid)
                    if s.get("finished"):
                        if s.get("success"):
                            st[clave] = s.get("output") or {"count": 0, "bytes": 0}
                        elif no_encontrado(s.get("error", "")):
                            st[clave] = {"count": 0, "bytes": 0}   # aún no hay nada en la nube
                        else:
                            st["error"] = amable(s.get("error", ""))
                        return
            except RcError as e:
                st["error"] = amable(str(e))

        def correr_analisis():
            hilos = [threading.Thread(target=medir, args=("local",), kwargs={"fs": origen}, daemon=True),
                     threading.Thread(target=medir, args=("nube",), kwargs={"fs": f"{nube}:{espejo}", "_config": {"UseListR": True}}, daemon=True)]
            for h in hilos:
                h.start()
            try:
                st["libre"] = self.rc.llamar("operations/about", fs=nube + ":", timeout=45).get("free")
            except RcError:
                pass
            for h in hilos:
                h.join()
            if st["estado"] == "calculando":
                st["estado"] = "error" if st["error"] else "listo"
        threading.Thread(target=correr_analisis, daemon=True).start()
        for a in [a for a, x in list(self.analisis.items()) if time.time() - x["inicio"] > 3600]:
            self.analisis.pop(a, None)
        return aid

    def cancelar_analisis(self, aid):
        st = self.analisis.get(aid)
        if st and st["estado"] == "calculando":
            st["estado"] = "cancelado"
            for j in st["_jobs"]:
                try:
                    self.rc.llamar("job/stop", jobid=j)
                except RcError:
                    pass

    def crear_trabajo(self, origen, nube, espejo="", historial="", solo=None):
        origen = os.path.abspath(origen)
        solo = sorted(set(solo or []))
        if os.path.isfile(origen):   # un archivo suelto: su carpeta, solo con ese archivo
            origen, solo = os.path.dirname(origen), [os.path.basename(origen)]
        if not os.path.isdir(origen):
            raise ValueError("Esa carpeta no existe.")
        self._sin_claves(origen)
        if sistema.WIN and len(nube) == 1:   # una que ya estuviera en su rclone.conf
            nombre_de_nube(nube)
        for s in solo:
            if s in ("", ".", "..") or "/" in s or os.sep in s or not os.path.exists(os.path.join(origen, s)):
                raise ValueError(f"«{s}» no está en {origen}.")
            if os.path.islink(os.path.join(origen, s)):
                raise ValueError(f"«{s}» es un enlace, y los enlaces no se copian. Elige {os.path.realpath(os.path.join(origen, s))}.")
        for t in self.trabajos:
            if choque(ruta_l(origen), solo, ruta_l(t.c["origen"]), t.c["solo"]):
                raise ValueError(f"Parte de lo elegido ya está protegido en «{t.c['origen']}». Quita ese respaldo "
                                 "primero para no subir dos veces lo mismo.")
        if not espejo or not historial:
            espejo, historial = self.rutas_sugeridas(origen, nube, solo, self.carpetas_existentes(nube))
        espejo, historial = espejo.strip().strip("/"), historial.strip().strip("/")
        if not espejo or not historial or dentro(espejo, [historial]) or dentro(historial, [espejo]):
            raise ValueError("La carpeta espejo y la de eliminados deben ser distintas y no estar una dentro de otra.")
        juntas = self._comparten(nube)
        for t in self.trabajos:
            e, h, s = t.c["espejo"], t.c["historial"], t.c["solo"]
            if t.c["nube"] in juntas and (choque(espejo, solo, e, s) or choque(historial, solo, h, s) or dentro(espejo, [h])
                                        or dentro(h, [espejo]) or dentro(historial, [e]) or dentro(e, [historial])):
                raise ValueError("Esas carpetas de la nube ya las usa otro respaldo.")
        if ruta_l((self.cfg.get("traer") or {}).get("destino", "")) == ruta_l(origen):
            if self.cfg["traer"]["estado"] == "trayendo":
                raise ValueError("Todavía se están trayendo los archivos de la nube a esa carpeta. Espera a que acabe o cancélalo.")
            del self.cfg["traer"]
        c = {"id": secrets.token_hex(4), "origen": origen, "solo": solo, "nube": nube, "espejo": espejo,
             "historial": historial, "activo": True, "creado": time.time(), "ultima_revision": 0,
             "dispositivo": sistema.dispositivo_de(origen),
             "montado": os.path.ismount(origen) and ruta_l(origen) != "",
             "montajes": [s for s in solo if os.path.ismount(os.path.join(origen, s))]}
        t = Trabajo(c)
        t.forzar = True
        with self.lock:
            self.trabajos.append(t)
            self.guardar()
        self._preparar(t)
        return c

    def trabajo(self, tid):
        t = next((t for t in self.trabajos if t.c["id"] == tid), None)
        if not t:
            raise ValueError("Ese respaldo no existe.")
        return t

    def quitar_trabajo(self, tid):
        t = self.trabajo(tid)
        self._parar_vigilancia(t)
        with self.lock:
            self.trabajos.remove(t)
            self.guardar()
        for r in [r for r, p in list(self.problemas.items()) if p["trabajo"] == tid]:
            self.problemas.pop(r, None)

    def revisar_ya(self, tid=None):
        for t in self.trabajos:
            if tid in (None, t.c["id"]):
                t.forzar, t.reintento = True, 0.0

    # ---------- nubes
    def nubes(self):
        d = self.rc.llamar("config/dump")
        d.pop(AUTORIZANDO, None)
        return [{"nombre": n, "tipo": v.get("type", ""), "estado": self.nubes_estado.get(n, ""),
                 "espacio": self.espacio.get(n),
                 # la clave de Google que rclone comparte entre todos deja de funcionar durante 2026
                 "clave": "" if v.get("type") not in CON_CLAVE_GOOGLE else "propia" if any(
                     v.get(k) for k in ("client_id", "service_account_file", "service_account_credentials")) else "compartida",
                 "partes": partes_de(v)}
                for n, v in sorted(d.items())]

    def medir_espacio(self, nombre):
        threading.Thread(target=self._medir, args=(nombre,), daemon=True).start()

    def _medir(self, nombre):
        """Mide el espacio de una nube, lo apunta para la ventana y devuelve lo libre (None si no se sabe)."""
        try:
            a = self.rc.llamar("operations/about", fs=nombre + ":", timeout=45)
            self.espacio[nombre] = {"total": a.get("total"), "usado": a.get("used"), "libre": a.get("free"), "hora": time.time()}
            if self.nubes_estado.get(nombre) == "reconectar":
                self.nubes_estado.pop(nombre, None)
            return a.get("free")
        except RcError as e:
            self.espacio[nombre] = {"error": str(e)[:200], "hora": time.time()}
            if clasificar(str(e)) == "reconectar":
                self.nubes_estado[nombre] = "reconectar"

    def cancelar_autorizacion(self):
        """rclone usa siempre el puerto 53682: hay una autorización a la vez. Espera a que la anterior recoja lo suyo."""
        if self._oauth_proc and self._oauth_proc.poll() is None:
            self._oauth_proc.motivo = "La autorización se canceló."
            self._oauth_proc.kill()
        if self._oauth_hilo:
            self._oauth_hilo.join(10)

    def _oauth(self, nombre, remoto, al_acabar=None):
        """Autoriza `remoto` en el navegador (Google, OneDrive, Dropbox…) con la CLI de rclone. `al_acabar(bien)` guarda
        o deshace, antes de dar el resultado a la ventana."""
        self.cancelar_autorizacion()
        st = {"estado": "esperando", "url": "", "error": "", "inicio": time.time()}
        self.oauth[nombre] = st
        env = self.rc.env()
        with contextlib.suppress(OSError):   # la página que ve en el navegador al acabar; si falta, sale la de rclone
            env[f"RCLONE_CONFIG_{remoto.upper()}_CONFIG_TEMPLATE"] = idiomas.pagina("nube.html").decode()
        p = sistema.lanzar_motor([self.rc.bin, "config", "reconnect", remoto + ":", "--auto-confirm"], env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace")
        p.motivo = ""
        self._oauth_proc = p

        def caduca():
            if p.poll() is None:
                p.motivo = "Pasaron 10 minutos sin respuesta."
                p.kill()
        tope = threading.Timer(600, caduca)
        tope.daemon = True
        tope.start()

        def seguir():
            ultimas = deque(maxlen=4)
            with p.stdout:
                for linea in p.stdout:
                    ultimas.append(linea.strip())
                    m = re.search(r"(http://127\.0\.0\.1:53682/auth\S*)", linea)
                    if m and not st["url"]:
                        st["url"] = m.group(1)
            bien = p.wait() == 0
            tope.cancel()
            try:
                if al_acabar:
                    al_acabar(bien)
            except RcError as e:
                bien = False
                ultimas.append(str(e))
            if bien:
                st["estado"] = "ok"
                vuelven = {nombre}   # y las cifradas o combinadas que se apoyan en ella
                try:
                    self.rc.llamar("fscache/clear")
                    nubes = self.nubes()
                    for _ in nubes:
                        vuelven |= {n["nombre"] for n in nubes if vuelven & set(n["partes"] or [])}
                except RcError:
                    pass
                for n in vuelven:
                    self.nubes_estado.pop(n, None)
                    self.avisados.discard("reconectar-" + n)
                for t in self.trabajos:
                    if t.c["nube"] in vuelven and t.estado != "desconectado":
                        t.reintento, t.fallos = 0.0, 0
                self.medir_espacio(nombre)
            else:
                st["error"] = p.motivo or self._motivo_oauth(list(ultimas))
                st["estado"] = "error"
        self._oauth_hilo = threading.Thread(target=seguir, daemon=True)
        self._oauth_hilo.start()
        return st

    @staticmethod
    def _motivo_oauth(lineas):
        """Por qué no se autorizó, en claro: rclone mezcla el motivo con avisos y ayuda."""
        texto = " ".join(lineas)
        if re.search("address already in use|Only one usage of each socket address", texto):
            return "Otro programa está usando el puerto 53682 (puede ser otra autorización de rclone a medias). Ciérralo e inténtalo de nuevo."
        if "access_denied" in texto:
            return "No se dio permiso en el navegador."
        linea = next((x for x in reversed(lineas) if x), "")
        return re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d (NOTICE|ERROR|CRITICAL|INFO) *: *", "", linea)[-300:] or "rclone se cerró sin decir por qué."

    def _autorizar(self, nombre, tipo, params, nueva):
        """Se autoriza una nube provisional y solo si sale bien se guarda con su nombre: cancelar no deja nada a medias y
        cambiar la clave de una nube en uso no corta su copia. Los datos van por la API de rclone y no por la línea de
        órdenes, que cualquiera en este PC puede leer."""
        self._motor_listo()
        self.cancelar_autorizacion()
        self.rc.llamar("config/create", name=AUTORIZANDO, type=tipo, parameters=params,
                       opt={"obscure": True, "nonInteractive": True})

        def acabar(bien):
            try:
                if bien:
                    datos = self.rc.llamar("config/get", name=AUTORIZANDO)
                    datos.pop("type", None)
                    if not nueva:   # de una nube que ya existe solo cambian la clave y la sesión
                        datos = {k: v for k, v in datos.items() if k in ("client_id", "client_secret", "token")}
                    self.rc.llamar("config/create" if nueva else "config/update", name=nombre, parameters=datos,
                                   opt={"noObscure": True, "nonInteractive": True}, **({"type": tipo} if nueva else {}))
            finally:
                self.rc.llamar("config/delete", name=AUTORIZANDO)
        return self._oauth(nombre, AUTORIZANDO, acabar)

    def _motor_listo(self):
        if self.rc.estado != "listo":
            raise ValueError("El motor todavía se está preparando. Espera unos segundos.")

    @staticmethod
    def _clave_google(tipo, params):
        """La clave propia de Google: o los dos datos, con su forma, o ninguno."""
        cid, secreto = params.get("client_id", "").strip(), params.get("client_secret", "").strip()
        if tipo not in CON_CLAVE_GOOGLE or not (cid or secreto):
            return
        if not re.fullmatch(r"\d+(-[a-z0-9]+)?\.apps\.googleusercontent\.com", cid):
            raise ValueError("El ID de cliente no es correcto: termina en «.apps.googleusercontent.com».")
        if not re.fullmatch(r"[A-Za-z0-9_-]{10,100}", secreto):
            raise ValueError("Falta el secreto del cliente, o no es correcto: suele empezar por «GOCSPX-».")
        params.update(client_id=cid, client_secret=secreto)

    def cambiar_clave(self, nombre, cid, secreto):
        """Pone una clave propia de Google a una nube que ya está conectada."""
        tipo = next((n["tipo"] for n in self.nubes() if n["nombre"] == nombre), None)
        if tipo not in CON_CLAVE_GOOGLE:
            raise ValueError("Esa nube no es de Google.")
        if not (cid and secreto):
            raise ValueError("Escribe los dos datos: el ID y el secreto.")
        params = {"client_id": str(cid), "client_secret": str(secreto)}
        self._clave_google(tipo, params)
        for k in ("scope", "root_folder_id", "team_drive"):   # se pide el mismo permiso que ya tenía
            v = self.rc.llamar("config/get", name=nombre).get(k)
            if v:
                params[k] = v
        return self._autorizar(nombre, tipo, params, nueva=False)

    def conectar(self, nombre, tipo, params, oauth):
        nombre_de_nube(nombre)
        if any(n["nombre"] == nombre for n in self.nubes()):
            raise ValueError("Ya hay una nube con ese nombre.")
        params = {k: str(v) for k, v in (params or {}).items() if str(v).strip()}
        if oauth:
            self._clave_google(tipo, params)
            return self._autorizar(nombre, tipo, params, nueva=True)
        r = self.rc.llamar("config/create", name=nombre, type=tipo, parameters=params,
                           opt={"obscure": True, "nonInteractive": True})
        try:
            if (r or {}).get("State"):
                raise RcError("Este servicio necesita más datos: usa «Otro servicio» o `rclone config`.")
            self.rc.llamar("operations/list", fs=nombre + ":", remote="", opt={"dirsOnly": True}, timeout=45)
        except RcError as e:
            self.rc.llamar("config/delete", name=nombre)
            raise ValueError(f"No se pudo conectar: {e}") from None
        self.medir_espacio(nombre)
        return {"estado": "ok"}

    def reconectar(self, nombre):
        self._motor_listo()
        if nombre not in [n["nombre"] for n in self.nubes()]:
            raise ValueError("Esa nube ya no existe.")
        partes = next(n["partes"] for n in self.nubes() if n["nombre"] == nombre)
        if partes:      # la sesión es de la nube de debajo
            raise ValueError(f"Reconecta «{'» o «'.join(partes)}»: «{nombre}» se apoya en ella.")
        return self._oauth(nombre, nombre)

    def quitar_nube(self, nombre, sin_clave=False):
        """`sin_clave`: el dueño confirma que ya guardó la clave de una nube cifrada (sin ella, esa copia no la abre nadie)."""
        if any(t.c["nube"] == nombre for t in self.trabajos):
            raise ValueError("Esa nube la usa un respaldo. Quita primero el respaldo.")
        nubes = self.nubes()
        otra = next((n["nombre"] for n in nubes if nombre in (n["partes"] or [])), None)
        if otra:
            raise ValueError(f"«{otra}» se apoya en esa nube. Quita antes «{otra}».")
        if not sin_clave and any(n["nombre"] == nombre and n["tipo"] == "crypt" for n in nubes):
            raise ValueError("Esa nube está cifrada: guarda antes su clave. Sin ella, nadie podrá leer esa copia.")
        self.rc.llamar("config/delete", name=nombre)
        self.espacio.pop(nombre, None)
        if self.cfg.get("cifradas", {}).pop(nombre, None):
            self.guardar()

    def cifrar(self, nombre, base, clave="", sal=""):
        """Una nube cifrada dentro de otra (`crypt` de rclone): se cifra aquí, así que el servicio no ve ni los nombres. Sin
        `clave` es nueva y Nidus la inventa (160 bits); con `clave` se vuelve a abrir la que ya hay, por ejemplo en otro PC."""
        self._motor_listo()
        nombre_de_nube(nombre)
        nubes = {n["nombre"]: n for n in self.nubes()}
        if nombre in nubes:
            raise ValueError("Ya hay una nube con ese nombre.")
        if base not in nubes or nubes[base]["tipo"] == "crypt":
            raise ValueError("Elige la nube donde se guardará.")
        clave, nueva = clave.strip(), not clave.strip()
        try:
            hay = self.rc.llamar("operations/list", fs=base + ":", remote=CARPETA_CIFRADA, timeout=60).get("list")
        except RcError as e:
            if not no_encontrado(str(e)):
                raise
            hay = []
        if nueva and hay:
            raise ValueError(f"En «{base}» ya hay una copia cifrada. Escribe su clave para abrirla.")
        if not nueva and not hay:
            raise ValueError(f"En «{base}» no hay ninguna copia cifrada que abrir.")
        if nueva:
            clave = "-".join("".join(secrets.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(4)) for _ in range(8))
        self.rc.llamar("config/create", name=nombre, type="crypt",
                       parameters={"remote": f"{base}:{CARPETA_CIFRADA}", "password": clave, **({"password2": sal} if sal else {}),
                                   "filename_encryption": "standard", "directory_name_encryption": "true"},
                       opt={"obscure": True, "nonInteractive": True})
        try:    # con otra clave, rclone no da error: se salta lo que no entiende y, por azar, 1 de cada 256 nombres sale con letras sin sentido
            if hay and not any(x["Name"].isprintable() and "\ufffd" not in x["Name"] for x in
                               self.rc.llamar("operations/list", fs=nombre + ":", remote="", timeout=60).get("list") or []):
                raise ValueError("Esa no es la clave de la copia cifrada.")
            if nueva:   # deja algo dentro: así, en otro PC, una clave equivocada se nota aunque aún no haya copias
                self.rc.llamar("operations/mkdir", fs=nombre + ":", remote="Nidus", timeout=60)
        except (RcError, ValueError):
            self.rc.llamar("config/delete", name=nombre)
            raise
        self.cfg.setdefault("cifradas", {})[nombre] = clave      # para poder volver a verla: rclone.conf también la lleva
        self.guardar()
        self.medir_espacio(nombre)
        return {"clave": clave}

    def clave_de(self, nombre):
        c = self.cfg.get("cifradas", {}).get(nombre)
        if not c:
            raise ValueError("Esa nube no se cifró desde este Nidus: su clave la tiene quien la creó.")
        return c

    def combinar(self, nombre, partes):
        if len(set(partes)) < 2:
            raise ValueError("Elige al menos dos nubes.")
        nombre_de_nube(nombre)
        nubes = {n["nombre"] for n in self.nubes()}
        if nombre in nubes:   # rclone la sustituiría sin avisar, con su cuenta dentro
            raise ValueError("Ya hay una nube con ese nombre.")
        if not set(partes) <= nubes:
            raise ValueError("Alguna de esas nubes ya no existe.")
        # mfs: cada archivo nuevo va a la nube con más espacio libre → el espacio se suma
        self.rc.llamar("config/create", name=nombre, type="union",
                       parameters={"upstreams": juntar(p + ":" for p in partes), "create_policy": "mfs"},
                       opt={"nonInteractive": True})
        self.medir_espacio(nombre)

    def _comparten(self, nube):
        """Las nubes cuyos archivos acaban en el mismo sitio que los de esa: ella, las que la forman y las combinadas en las que está."""
        if all(t.c["nube"] == nube for t in self.trabajos):
            return {nube}
        try:
            conf = self.rc.llamar("config/dump")
        except RcError:
            return {nube}

        def sitios(n):
            d = conf.get(n) or {}
            return {n}.union(*map(sitios, partes_de(d))) if d.get("type") == "union" else {n}
        return {nube} | {n for n in conf if sitios(n) & sitios(nube)}

    def ampliar(self, nube, otra):
        """Suma `otra` a una nube que se llenó. La copia sigue en las mismas carpetas, sin subir nada otra vez: lo que ya estaba se queda
        en la llena y lo nuevo va a la que tenga más sitio. Si está cifrada, se amplía la de debajo y lo nuevo también va cifrado."""
        self._motor_listo()
        conf = self.rc.llamar("config/dump")
        conf.pop(AUTORIZANDO, None)
        if nube not in conf or otra not in conf:
            raise ValueError("Esa nube ya no existe.")

        def apoyos(n):
            return {n}.union(*map(apoyos, (x for x in partes_de(conf.get(n) or {}) or [] if x in conf)))
        base, cifrada = nube, None
        while conf[base].get("type") == "crypt":
            cifrada, base = base, partes_de(conf[base])[0]
            if base not in conf:
                raise ValueError(f"«{nube}» no se puede ampliar: no está dentro de otra nube.")
        if apoyos(base) & apoyos(otra):
            raise ValueError(f"«{otra}» y «{nube}» usan el mismo espacio: elige otra nube.")
        ya = conf[base].get("type") == "union"
        dentro_de = lambda n: conf[n]["remote"].partition(":")[2]  # noqa: E731
        suyos = [t for t in self.trabajos if t.c["nube"] == base and (ya or not cifrada)]
        cifradas = [n for n, v in conf.items() if v.get("type") == "crypt" and partes_de(v)[0] == base and (ya or n == cifrada)]
        rutas = {r for t in suyos for r in (t.c["espejo"], t.c["historial"])} | set(map(dentro_de, cifradas))
        self._sirve_para_ampliar(otra, rutas)
        habia = {r: self._nombres(base, r) for r in rutas}
        partes = [self._sin_llenar(u) for u in (trozos(conf[base]["upstreams"]) if ya else [base + ":"])] + [otra + ":"]
        if ya:
            junta, antes = base, {"upstreams": conf[base]["upstreams"]}
            self._cambiar_nube(junta, {"upstreams": juntar(partes)})
        else:
            raiz = re.sub(r"[^A-Za-z0-9_-]", "-", base)[:28] + "-ampliada"
            junta = next(n for n in (raiz, *(f"{raiz}-{i}" for i in range(2, 99))) if n not in conf)
            self.rc.llamar("config/create", name=junta, type="union", parameters={"upstreams": juntar(partes), "create_policy": "mfs"},
                           opt={"nonInteractive": True})
            if cifrada:
                self._cambiar_nube(cifrada, {"remote": f"{junta}:{dentro_de(cifrada)}"})
        try:    # antes de fiarle la copia: que se abra y que lo que había siga a la vista
            if any(habia[r] - self._nombres(junta, r) for r in rutas):
                raise ValueError("No se pudo ampliar: al juntarlas no se veía toda la copia. No se ha cambiado nada.")
        except (RcError, ValueError):
            if ya:
                self._cambiar_nube(junta, antes)
            else:
                if cifrada:
                    self._cambiar_nube(cifrada, {"remote": conf[cifrada]["remote"]})
                self.rc.llamar("config/delete", name=junta)
            raise
        if not ya and not cifrada:
            with self.lock:
                for t in suyos:
                    t.c["nube"] = junta
                self.guardar()
        self.nubes_estado.pop(junta, None)
        self.medir_espacio(junta)
        cambia = base if ya else cifrada
        usan = {junta} | {n for n in conf if cambia in apoyos(n)}
        for t in self.trabajos:
            if t.estado == "llena" and t.c["nube"] in usan:
                self._hay_sitio(t, f"Añadida «{otra}»: sigo con la copia…")
        return {"nube": junta}

    def _cambiar_nube(self, nombre, datos):
        self.rc.llamar("config/update", name=nombre, parameters=datos, opt={"noObscure": True, "nonInteractive": True})
        self.rc.llamar("fscache/clear")   # si no, rclone seguiría usando la de antes

    def _nombres(self, nube, ruta):
        """Lo que hay en una carpeta de la nube; vacío si no existe."""
        try:
            return {x["Name"] for x in self.rc.llamar("operations/list", fs=nube + ":", remote=ruta, timeout=120,
                                                       opt={"noModTime": True, "noMimeType": True}).get("list") or []}
        except RcError as e:
            if no_encontrado(e):
                return set()
            raise ValueError("No se pudo mirar qué hay en la nube: " + amable(str(e))) from None

    def _sirve_para_ampliar(self, otra, rutas):
        """La nube que se suma pasa a formar parte de la copia: no puede quitarle nada de lo que ya tenía."""
        es = self.rc.llamar("operations/fsinfo", fs=otra + ":", timeout=60)
        if not (es["Features"].get("Move") or es["Features"].get("Copy")):
            raise ValueError(f"«{otra}» no sabe mover archivos dentro de ella, y sin eso no se pueden guardar las versiones. Elige otra nube.")
        if es.get("Precision", 0) >= SIN_FECHAS:
            raise ValueError(f"«{otra}» no guarda la fecha de los archivos y Nidus podría no ver algún cambio. Elige otra nube.")
        juntas = self._comparten(otra)
        otras = [x for t in self.trabajos if t.c["nube"] in juntas for x in (t.c["espejo"], t.c["historial"])]
        for r in rutas:
            if any(dentro(r, [x]) or dentro(x, [r]) for x in otras) or self._nombres(otra, r):
                raise ValueError(f"En «{otra}» ya hay una copia en «{r}». Se mezclarían las dos: elige otra nube.")

    def _sin_llenar(self, parte):
        """Una nube que no dice cuánto sitio le queda (`::nc`: no crear ahí): rclone la tomaría por infinita y lo nuevo iría a la llena."""
        nombre, _, resto = parte.partition(":")
        if resto.endswith((":nc", ":ro")):
            return parte
        try:
            libre = self.rc.llamar("operations/about", fs=nombre + ":", timeout=45).get("free")
        except RcError as e:
            if clasificar(str(e)) in ("sin_conexion", "reconectar", "motor", "ritmo"):
                raise
            libre = None
        return parte if libre is not None else parte + ":nc"

    def tipos(self):
        prov = self.rc.llamar("config/providers").get("providers", [])
        return sorted(({"tipo": p["Name"], "descripcion": p.get("Description", "")} for p in prov
                       if p["Name"] not in ("local", "memory", "alias", "cache", "tardigrade")), key=lambda x: x["descripcion"].lower())

    def listar_nube(self, nube, ruta):
        r = self.rc.llamar("operations/list", fs=nube + ":", remote=ruta, timeout=60)
        items = [{"nombre": x["Name"], "ruta": x["Path"], "dir": x["IsDir"], "tam": x.get("Size", -1),
                  "fecha": x.get("ModTime", "")} for x in r.get("list", [])]
        items.sort(key=lambda x: (not x["dir"], x["nombre"].lower()))
        return items[:2000]

    # ---------- transferencias (restaurar, explorador)
    def transferir(self, etiqueta, cmd, **p):
        jid = self.rc.llamar(cmd, _async=True, **p)["jobid"]
        self.tareas[jid] = {"id": jid, "etiqueta": etiqueta, "inicio": time.time(), "estado": "en_curso",
                            "error": "", "progreso": None}
        return jid

    def restaurar(self, nube, ruta, destino):
        destino = os.path.abspath(destino)
        os.makedirs(destino, exist_ok=True)
        return self.transferir(f"Restaurar «{ruta or nube}» en {destino}", "sync/copy", srcFs=unir(nube + ":", ruta),
                               dstFs=destino, createEmptySrcDirs=True, _config=NO_PISAR)

    # ---------- PC nuevo: traer lo que protegía el otro y seguir con la misma copia
    def copias(self, nube):
        """Las copias completas que hay en esa nube («Mi PC …/Datos PC»), cada una con su carpeta de eliminados."""
        def carpetas(ruta):
            r = self.rc.llamar("operations/list", fs=nube + ":", remote=ruta, timeout=60,
                               opt={"dirsOnly": True, "noModTime": True, "noMimeType": True})
            return sorted(x["Name"] for x in r.get("list") or [])
        hay = []
        try:
            for pc in carpetas(""):
                if not pc.startswith("Mi PC ") and pc != self.cfg["equipo"]:
                    continue
                dentro_de = carpetas(pc)
                for c in dentro_de:
                    if c == "Datos PC" or c.startswith("Datos PC - "):
                        cola = c[len("Datos PC"):]
                        eliminados = "Respaldo" + cola if "Respaldo" + cola in dentro_de and f"Respaldo PC{cola}" not in dentro_de else "Respaldo PC" + cola
                        hay.append({"nube": nube, "espejo": f"{pc}/{c}", "historial": f"{pc}/{eliminados}"})
        except RcError as e:
            raise ValueError("No se pudo mirar qué hay en la nube: " + amable(str(e))) from None
        return hay

    def traer(self, nube, espejo, historial, destino):
        """Trae esa copia entera a este PC. Puede durar días: se apunta para seguir sola pase lo que pase (`_seguir_trayendo`)."""
        destino = os.path.abspath(destino)
        if (self.cfg.get("traer") or {}).get("estado") == "trayendo":
            raise ValueError("Ya se están trayendo archivos de la nube. Espera a que acabe o cancélalo.")
        self._sin_claves(destino)
        juntas = self._comparten(nube)
        for t in self.trabajos:
            if choque(ruta_l(destino), [], ruta_l(t.c["origen"]), t.c["solo"]) or (t.c["nube"] in juntas and choque(espejo, [], t.c["espejo"], t.c["solo"])):
                raise ValueError(f"Esa carpeta o esa copia ya se usa en «{t.c['origen']}». Para recuperar algo suyo, usa «Restaurar».")
        os.makedirs(destino, exist_ok=True)
        with self.lock:
            self.cfg["traer"] = {"nube": nube, "espejo": espejo, "historial": historial, "destino": destino, "estado": "trayendo",
                                 "error": "", "fallos": 0, "dispositivo": sistema.dispositivo_de(destino)}
            self.guardar()
        self._trayendo, self._traer_luego = None, 0.0
        self._seguir_trayendo()

    def _seguir_trayendo(self):
        """Si Nidus se reinicia, el disco se va o la nube falla, sigue solo: lo que ya está aquí no se vuelve a bajar."""
        tr = self.cfg.get("traer")
        if not tr or tr["estado"] != "trayendo" or time.time() < self._traer_luego:
            return
        tarea = self.tareas.get(self._trayendo)
        if tarea is None:
            cual = sistema.identidad(tr["dispositivo"] or {})
            if not os.path.isdir(tr["destino"]) or cual and sistema.identidad(sistema.dispositivo_de(tr["destino"])) != cual:
                tr["error"] = "No encuentro el disco donde se estaban dejando. En cuanto vuelva, sigo."
                return
            libre = shutil.disk_usage(tr["destino"]).free
            if "libre" in tr and libre < tr["libre"] + 2 * SITIO_NUEVO:   # sin sitio: esperar no cuenta como fallo ni castiga el disco
                tr["libre"], self._traer_luego = min(tr["libre"], libre), time.time() + 60
                return
            tr.pop("libre", None)
            self.avisados.discard("traer-lleno")
            tr["error"] = ""
            self._trayendo = self.restaurar(tr["nube"], tr["espejo"], tr["destino"])
        elif tarea["estado"] != "en_curso":
            self._trayendo = None
            if tarea["estado"] == "ok":
                tr["estado"] = "listo"
                sistema.notificar("Nidus · tus archivos ya están aquí", "Abre Nidus para seguir con la copia en vivo desde este PC.")
            elif tarea.get("lleno"):
                tr["libre"] = shutil.disk_usage(tr["destino"]).free
                tr["error"] = "No queda sitio en el disco de este PC. En cuanto lo haya, sigo por donde iba."
                self._avisar("traer-lleno", "Nidus · el disco de este PC está lleno",
                             "He dejado de traer tus archivos. Libera espacio y sigo solo, por donde iba.")
            else:
                tr["fallos"] += 1
                tr["error"] = amable(tarea["error"])
                self._traer_luego = time.time() + min(60 * tr["fallos"], 900)
                if tr["fallos"] >= INTENTOS_TRAER and clasificar(tarea["error"]) not in ("sin_conexion", "ritmo", "reconectar", "motor"):
                    tr["estado"] = "incompleto"
            self.guardar()

    def dejar_de_traer(self):
        """Cancelar, o quitar el aviso cuando ya acabó. Lo que ya bajó se queda en el PC."""
        with self.lock:
            tr, jid, self._trayendo = self.cfg.pop("traer", None), self._trayendo, None
            self.guardar()
        if tr and jid and tr["estado"] == "trayendo":
            self.cancelar_tarea(jid)

    def descargar(self, nube, ruta, es_dir, destino):
        nombre = posixpath.basename(ruta.rstrip("/")) or nube
        if es_dir:
            return self.transferir(f"Descargar «{nombre}»", "sync/copy", srcFs=unir(nube + ":", ruta),
                                   dstFs=os.path.join(destino, nombre), createEmptySrcDirs=True, _config=NO_PISAR)
        return self.transferir(f"Descargar «{nombre}»", "operations/copyfile", srcFs=nube + ":", srcRemote=ruta,
                               dstFs=destino, dstRemote=nombre, _config=NO_PISAR)

    def subir(self, local, nube, ruta):
        """Si en la nube ya hay uno con ese nombre y distinto, no se pisa: se queda al lado, con la fecha en el nombre."""
        local = os.path.abspath(local)
        nombre = os.path.basename(local)
        cfg = {"Suffix": sufijo(), "SuffixKeepExtension": True}
        if os.path.isdir(local):
            self._sin_claves(local)
            return self.transferir(f"Subir «{nombre}»", "sync/copy", srcFs=local, dstFs=unir(f"{nube}:{ruta}", nombre),
                                   createEmptySrcDirs=True, _config=cfg,
                                   _filter={"FilterRule": reglas_filtro(EXCLUIR_SIEMPRE, self._anclados(local))})
        self._sin_claves(os.path.dirname(local))
        return self.transferir(f"Subir «{nombre}»", "operations/copyfile", srcFs=os.path.dirname(local),
                               srcRemote=nombre, dstFs=f"{nube}:{ruta}", dstRemote=nombre, _config=cfg)

    def cancelar_tarea(self, jid):
        if int(jid) == self._trayendo:      # si no, a la vuelta siguiente se pondría otra vez a traer
            return self.dejar_de_traer()
        self.rc.llamar("job/stop", jobid=int(jid))

    def estado_tareas(self):
        ahora = time.time()
        for jid, t in list(self.tareas.items()):
            if t["estado"] != "en_curso":
                if ahora - t.setdefault("fin", ahora) > 6 * 3600:   # desde que acabó: una de siete horas se borraba sin que nadie la viera
                    self.tareas.pop(jid, None)
                continue
            try:
                s = self.rc.llamar("job/status", jobid=jid)
                t["progreso"] = resumen_stats(self.rc.llamar("core/stats", group=f"job/{jid}"))
                if s.get("finished"):
                    t["estado"] = "ok" if s.get("success") else "error"
                    t["lleno"] = sin_sitio(s.get("error", ""))
                    t["error"] = ("El disco de este PC está lleno. Libera espacio y repítelo: lo que ya llegó no se baja otra vez."
                                  if t["lleno"] else s.get("error", ""))
            except RcError as e:
                if self.rc.vivo() and "motor no disponible" in str(e):
                    continue               # tardó en contestar: sigue trabajando
                t["estado"], t["error"] = "error", str(e)[:300]
        return sorted(self.tareas.values(), key=lambda x: -x["inicio"])

    # ---------- servidor FTP (compartir una carpeta en la red local)
    def ftp(self, activar, carpeta=None, puerto=None, solo_lectura=None, cifrado=None):
        """Comparte una carpeta en la red local: por SFTP (cifrado) o, para aparatos que no lo entienden, por FTP."""
        if self.ftp_proc and self.ftp_proc.poll() is None:
            self.ftp_proc.terminate()
            try:
                self.ftp_proc.wait(5)   # que suelte el puerto, por si se vuelve a activar
            except subprocess.TimeoutExpired:
                self.ftp_proc.kill()
                self.ftp_proc.wait()
        self.ftp_proc, self.ftp_error = None, ""
        f = self.cfg["ftp"]
        if carpeta is not None:
            f.update(carpeta=str(carpeta), puerto=int(puerto or 2121), solo_lectura=bool(solo_lectura), cifrado=bool(cifrado))
            self.guardar()
        if not activar:
            return
        if not f["carpeta"]:
            raise ValueError("Elige antes la carpeta que quieres compartir.")
        if not os.path.isdir(f["carpeta"]):
            raise ValueError("La carpeta a compartir no existe.")
        self._sin_claves(f["carpeta"])
        if not (self.rc.bin or shutil.which("rclone")):
            raise ValueError("El motor todavía se está preparando. Espera unos segundos.")
        p = int(f["puerto"])
        try:
            with socket.create_server(("0.0.0.0", p)):
                pass
        except OSError:
            raise ValueError(f"El puerto {p} lo está usando otro programa. Elige otro.") from None
        cmd = [self.rc.bin or shutil.which("rclone"), "serve", "sftp" if f["cifrado"] else "ftp", f["carpeta"], f"--addr=0.0.0.0:{p}",
               "--user=nidus", "--authorized-keys=" if f["cifrado"] else f"--passive-port={p + 1}-{p + 10}"]
        cmd += [f"--filter={r}" for r in reglas_filtro(EXCLUIR_SIEMPRE, self._anclados(f["carpeta"]))]
        cmd += ["--read-only"] if f["solo_lectura"] else []
        self.ftp_proc = sistema.lanzar_motor(
            cmd, env=dict(self.rc.env(), RCLONE_PASS=f["clave"]), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        for _ in range(300):     # hasta que atienda o se cierre: la primera vez hace sus claves, y en un PC cargado tarda
            time.sleep(.1)
            if self.ftp_proc.poll() is not None:
                break
            with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", p), 1):
                break
        else:
            self.ftp_proc.kill()
            self.ftp_proc.wait()
        if self.ftp_proc.poll() is not None:
            with self.ftp_proc.stderr as s:
                self.ftp_error = (s.read() or "")[-300:]
            self.ftp_proc = None
            raise ValueError(f"No se pudo compartir la carpeta: {self.ftp_error}")
        # se leen sus avisos: si nadie lo hace, al llenarse la tubería el servidor se queda parado
        threading.Thread(target=lambda s: deque(s, maxlen=0) is not None and s.close(), args=(self.ftp_proc.stderr,), daemon=True).start()

    def estado_ftp(self):
        f = self.cfg["ftp"]
        activo = bool(self.ftp_proc and self.ftp_proc.poll() is None)
        return {"activo": activo, "carpeta": f["carpeta"], "puerto": f["puerto"], "solo_lectura": f["solo_lectura"],
                "cifrado": f["cifrado"], "usuario": "nidus", "clave": f["clave"],
                "direccion": f"{'sftp' if f['cifrado'] else 'ftp'}://{sistema.ip_local()}:{f['puerto']}",
                "error": self.ftp_error}

    # ---------- estado para la ventana y la bandeja
    def copia_viva(self, t, estado):
        """Lo que se dice de la copia en vivo de un respaldo: está activa, activándose, en pausa o no. Nunca dos cosas a la vez."""
        if estado == "desconectado":
            return "", ""
        if t.vigilando_desde or (t.arrancando and not t.vivo):
            return "activando", "Activando la copia en vivo: Nidus está registrando tus carpetas. Puede tardar unos minutos."
        if not t.vivo:
            return "no", "Copia en vivo sin activar"
        if estado in ("pausado", "sin_conexion", "llena"):
            return "pausa", "Copia en vivo en pausa: Nidus apunta los cambios y los sube al seguir"
        if t.limite:
            return "parcial", "Copia en vivo activa, menos en las carpetas nuevas"
        return "activa", "Copia en vivo activa"

    def estado(self):
        problemas, grupos, omite = [], {}, {}
        for p in list(self.problemas.values()):   # copia: otros hilos los cambian mientras tanto
            if not omitido(p):
                problemas.append(p)
                continue
            g = grupos.setdefault(p["clase"], {"clase": p["clase"], "n": 0, "en_nube": 0, "sin_copia": 0})
            g["n"] += 1
            g["en_nube"] += p.get("en_nube") is True
            g["sin_copia"] += p.get("en_nube") is False
            omite[p["trabajo"]] = omite.get(p["trabajo"], 0) + 1
        trabajos = []
        for t in list(self.trabajos):
            estado = t.estado
            con_problemas = self._con_problemas(t)
            if self.pausado() and estado not in ("reconectar", "desconectado"):
                estado = "pausado"
            elif estado == "al_dia" and con_problemas:
                estado = "problemas"
            prog = None
            if (t.ocupado or t.revisando) and self.rc.estado == "listo":
                try:
                    prog = resumen_stats(self.rc.llamar("core/stats", group=("r-" if t.revisando else "v-") + t.c["id"], timeout=3))
                except RcError:
                    pass
            trabajos.append({**t.c, "estado": estado, "detalle": t.detalle, "ultimo_ok": t.ultimo_ok, "vivo": t.vivo,
                             "viva": self.copia_viva(t, estado), "ampliar": t.limite and cupo_ampliable(), "nota": t.nota, "pendientes": t.pendientes(), "progreso": prog,
                             "problemas": con_problemas, "omitidos": omite.get(t.c["id"], 0)})
        peor = max((x["estado"] for x in trabajos), key=GRAVEDAD.index, default="sin_trabajos")
        if self.rc.estado in ("descargando", "iniciando", "error"):
            peor = "preparando" if self.rc.estado != "error" else "error"
        return {
            "general": peor, "trabajos": trabajos, "pausa_hasta": self.pausa_hasta if self.pausado() else 0,
            "motor": {"estado": self.rc.estado, "detalle": self.rc.detalle, "version": self.rc.version,
                      "config": str(self.rc.conf)},
            "problemas": [dict(p) for p in sorted(problemas, key=lambda p: -p["hora"])[:100]],
            "omitidos": sorted(grupos.values(), key=lambda g: -g["n"]),
            "analisis": {k: {c: v for c, v in list(a.items()) if not c.startswith("_")} for k, a in list(self.analisis.items())},
            "oauth": {k: dict(v) for k, v in list(self.oauth.items())}, "nubes_estado": dict(self.nubes_estado),
            "velocidad": self.cfg["velocidad"], "equipo": self.cfg["equipo"],
            "traer": {**{k: v for k, v in self.cfg["traer"].items() if k != "dispositivo"}, "tarea": self._trayendo} if self.cfg.get("traer") else None,
        }
