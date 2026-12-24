"""Idiomas de Nidus. El código está escrito en español y se traduce al salir, en el último paso: la ventana (web/) al servirla,
y los mensajes del programa en la API, los avisos y la bandeja. Así ninguna decisión del código depende del idioma.
Cada idioma es idiomas/<código>.txt: una frase por línea, en el mismo orden que idiomas/es.txt (lo hace herramientas/frases.py).
En una frase, {0} es un dato, <1>…</1> una etiqueta con atributos (sus atributos nunca pasan por la traducción)."""
import functools, json, locale, os, re, subprocess, sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
IDIOMAS = {"es": "Español", "en": "English", "pt": "Português", "fr": "Français", "it": "Italiano", "tr": "Türkçe", "el": "Ελληνικά",
           "ar": "العربية", "fa": "فارسی", "hi": "हिन्दी", "id": "Bahasa Indonesia", "fil": "Filipino", "ja": "日本語", "zh": "简体中文"}
DERECHA = {"ar", "fa"}
# Lo que se traduce de cada respuesta de la API. Los nombres de archivo y los mensajes de las personas, nunca.
CAMPOS = {"error", "detalle", "nota", "message", "motivo", "frase", "aviso", "etiqueta", "viva"}
# En los archivos de idiomas/, detrás de esta línea van las frases del programa; delante, las que solo están en la ventana
CORTE = "== PROGRAMA =="
EN_LINEA = {"b", "i", "a", "code", "strong", "em", "u", "kbd"}
ATRIBUTOS = {"title", "placeholder", "aria-label", "alt", "data-ayuda"}
LETRAS = re.compile(r"[^\W\d_]{2,}")
_PALABRA = re.compile(r"[\w$]+")
_ANTES_RE = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do", "await", "yield"}
_ETIQUETA = re.compile(r"</?([a-zA-Z0-9!-]+)")
_ATRIBUTO = re.compile(r"([\w-]+)=([\"'])")
actual, _dic, _prog, _patrones = "es", {}, {}, []


def del_sistema():
    """El idioma de la persona, según su sistema; inglés si Nidus no lo tiene."""
    v = ""
    try:
        if os.name == "nt":
            import ctypes
            v = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
        elif sys.platform == "darwin":
            v = (re.findall(r"[\w-]+", subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=5).stdout) or [""])[0]
        else:
            v = next((x for x in (os.environ.get(k, "") for k in ("LC_ALL", "LC_MESSAGES", "LANG")) if x), "")
    except (OSError, subprocess.SubprocessError, AttributeError):
        pass
    c = re.split(r"[_.@-]", v)[0].lower()
    c = {"tl": "fil", "in": "id"}.get(c, c)
    return c if c in IDIOMAS else "en"


def leer(codigo):
    return (RAIZ / "idiomas" / f"{codigo}.txt").read_text(encoding="utf-8").splitlines()


def elegido(carpeta):
    """El que se eligió en los ajustes de esa copia de Nidus."""
    try:
        return str(json.loads((Path(carpeta) / "datos" / "config.json").read_text(encoding="utf-8")).get("idioma") or "auto")
    except (OSError, ValueError, AttributeError):
        return "auto"


def poner(ajuste="auto"):
    """Fija el idioma. «auto» o uno desconocido: el del sistema."""
    global actual, _dic, _prog, _patrones
    c = os.environ.get("NIDUS_IDIOMA") or ajuste
    c = c if c in IDIOMAS else del_sistema()
    dic, prog = {}, {}
    if c != "es":
        try:
            es, otro = leer("es"), leer(c)
            if c in DERECHA:   # «38 GB» y no «GB 38»: una marca invisible lo deja de izquierda a derecha
                otro = [re.sub(r"(?:(?<![\d.])\d[\d.]*|\{\d\}) [KMG]B", "\u200e\\g<0>", x) for x in otro]
            n = es.index(CORTE)
            dic, prog = ({e: o for e, o in zip(es[a:b], otro[a:b]) if o} for a, b in ((0, n), (n + 1, None)))
        except (OSError, ValueError):
            c = "es"
    pat = [(k, v) for k, v in prog.items() if "{0}" in k]
    pat.sort(key=lambda x: -len(re.sub(r"\{\d+\}", "", x[0])))
    _patrones = [(re.compile("(.*?)".join(re.escape(p) for p in re.split(r"\{\d+\}", k)), re.S), v) for k, v in pat]
    actual, _dic, _prog = c, dic | prog, prog
    t.cache_clear(); pagina.cache_clear()
    return c


def _rellenar(frase, datos):
    if actual in DERECHA:   # cada dato, aislado: una ruta o un número no se mezclan con la frase
        datos = [f"\u2068{x}\u2069" if x else x for x in datos]
    return re.sub(r"\{(\d+)\}", lambda m: datos[int(m[1])] if int(m[1]) < len(datos) else m[0], frase)


@functools.lru_cache(4096)
def t(texto, hondo=0):
    """La frase en el idioma elegido. Lo que no es una frase de Nidus (un error del sistema, un nombre) sale como estaba."""
    if not _dic or not texto or len(texto) > 1000:
        return texto
    if "\n" in texto:
        return "\n".join(t(l, hondo) for l in texto.split("\n"))
    s = texto.strip()
    v = (_prog if hondo else _dic).get(s)   # dentro de otra frase puede venir un nombre de archivo: ahí, solo lo que dice el programa
    if v:
        return texto.replace(s, v, 1)
    for r, v in _patrones:
        m = r.fullmatch(s)
        if m:
            return _rellenar(v, [t(x, hondo + 1) if hondo < 3 else x for x in m.groups()])
    return texto


def salida(o):
    """Una respuesta de la API, con sus mensajes en el idioma elegido."""
    if not _dic:
        return o
    if isinstance(o, dict):
        return {k: _campo(v) if k in CAMPOS else salida(v) for k, v in o.items()}
    return [salida(x) for x in o] if isinstance(o, (list, tuple)) else o


def _campo(v):
    return t(v) if isinstance(v, str) else [_campo(x) for x in v] if isinstance(v, (list, tuple)) else salida(v)


# --- La ventana: se cambian las frases dentro del propio HTML y JavaScript, por su sitio exacto ---
def trocear(s, i=0, fin=None):
    """Las cadenas y plantillas de un JavaScript: ('cad', ini, fin) o ('pla', ini, fin, partes), con partes ('t', ini, fin) o ('e', ini, fin, dentro)."""
    n, sale, prev, hondo = len(s), [], "", 0
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif s.startswith("//", i):
            i = s.find("\n", i) if "\n" in s[i:] else n
        elif s.startswith("/*", i):
            i = s.index("*/", i) + 2
        elif c in "'\"":
            j = i + 1
            while s[j] != c:
                j += 2 if s[j] == "\\" else 1
            sale.append(("cad", i, j + 1)); i, prev = j + 1, "cad"
        elif c == "`":
            j = ini = i + 1
            partes = []
            while s[j] != "`":
                if s[j] == "\\":
                    j += 2
                elif s.startswith("${", j):
                    if j > ini:
                        partes.append(("t", ini, j))
                    dentro, k = trocear(s, j + 2, "}")
                    partes.append(("e", j, k + 1, dentro)); j = ini = k + 1
                else:
                    j += 1
            if j > ini:
                partes.append(("t", ini, j))
            sale.append(("pla", i, j + 1, partes)); i, prev = j + 1, "pla"
        elif c == "/" and (not prev or prev in _ANTES_RE or prev[-1] in "(,=:[!&|?{};+-*%<>~^"):
            j, clase = i + 1, False   # una expresión regular
            while s[j] != "/" or clase:
                clase = True if s[j] == "[" else False if s[j] == "]" else clase
                j += 2 if s[j] == "\\" else 1
            m = _PALABRA.match(s, j + 1)
            i, prev = m.end() if m else j + 1, "re"
        elif m := _PALABRA.match(s, i):
            prev, i = m[0], m.end()
        else:
            if c == "}" and fin == "}" and not hondo:
                return sale, i
            hondo += {"{": 1, "}": -1}.get(c, 0)
            prev, i = c, i + 1
    return sale, i


def _emitir(l, sale):
    """Una frase: quita los espacios y las etiquetas que la envuelven entera, y numera sus datos y sus etiquetas con atributos."""
    while True:
        while l and l[0][0].isspace():
            l = l[1:]
        while l and l[-1][0].isspace():
            l = l[:-1]
        if len(l) < 3 or l[0][0][:1] != "<" or l[-1][0][:2] != "</":
            break
        h = 0
        for k, x in enumerate(l):
            h += 0 if x[0][:1] != "<" or len(x[0]) < 2 else -1 if x[0][1] == "/" else 1
            if not h:
                break
        if k < len(l) - 1:
            break
        l = l[1:-1]
    huecos, etiquetas, pila, out = [], [], [], []
    for x, a, b in l:
        if x == "\0":
            out.append("{%d}" % len(huecos)); huecos.append((a, b))
        elif x[0] == "<" and len(x) > 1:
            if x[1] == "/":
                out.append(pila.pop())
            elif re.fullmatch(r"<\w+>", x):
                out.append(x); pila.append("</" + x[1:])
            else:
                etiquetas.append((a, b)); out.append(f"<{len(etiquetas)}>"); pila.append(f"</{len(etiquetas)}>")
        else:
            out.append(x)
    clave = re.sub(r"\s+", " ", "".join(out))
    if LETRAS.search(re.sub(r"<[^>]*>|\{\d+\}|&\w+;", " ", clave)):
        sale.append((clave, l[0][1], l[-1][2], huecos, etiquetas))


def _frase(l, sale):
    """Corta por las etiquetas sin pareja: lo que queda entre ellas son frases distintas."""
    pila, bien = [], set()
    for k, (x, *_) in enumerate(l):
        if x[0] == "<" and len(x) > 1:
            q = _ETIQUETA.match(x)[1]
            if x[1] != "/":
                pila.append((q, k))
            elif any(p[0] == q for p in pila):
                while pila[-1][0] != q:
                    pila.pop()
                bien |= {pila.pop()[1], k}
    ini = 0
    for k, (x, *_) in enumerate(l):
        if x[0] == "<" and len(x) > 1 and k not in bien:
            _emitir(l[ini:k], sale); ini = k + 1
    _emitir(l[ini:], sale)


def frases_html(s, trozos):
    """Las frases de un HTML (o de una plantilla con HTML): [(clave, ini, fin, huecos, etiquetas)]."""
    sale, seg, etiqueta, atributo, valor = [], [], None, None, None
    for tr in trozos:
        i, b = tr[1], tr[2]
        if tr[0] == "e":
            if etiqueta is None and "<" not in s[i:b] and re.search(r"\bico\(", s[i:b]):
                _frase(seg, sale); seg = []   # un icono separa frases
            elif valor is not None:
                valor.append(("\0", i, b))
            elif etiqueta is None:
                seg.append(("\0", i, b))
            continue
        while i < b:
            c = s[i]
            if etiqueta is None:
                m = _ETIQUETA.match(s, i, b) if c == "<" else None
                if m:
                    etiqueta, i = (m[1].lower(), i), m.end()
                else:
                    k = i + 2 if c == "\\" else i + 1
                    seg.append((s[i:k], i, k)); i = k
            elif valor is not None:
                if c == comilla:
                    if atributo in ATRIBUTOS:
                        _emitir(valor, sale)
                    valor = None
                else:
                    valor.append((c, i, i + 1))
                i += 1
            elif c == ">":
                i += 1
                if etiqueta[0] in EN_LINEA:
                    seg.append((s[etiqueta[1]:i], etiqueta[1], i))
                else:
                    _frase(seg, sale); seg = []
                    if etiqueta[0] in ("style", "script") and s[etiqueta[1] + 1] != "/":   # ahí no hay frases
                        i = max(i, s.find("</" + etiqueta[0], i, b))
                etiqueta = None
            elif m := _ATRIBUTO.match(s, i, b):
                atributo, comilla, valor, i = m[1], m[2], [], m.end()
            else:
                i += 1
    _frase(seg, sale)
    return sale


def frases_js(s):
    """Las frases de un JavaScript: las de sus plantillas y sus cadenas sueltas."""
    def mirar(l):
        for x in l:
            a, b = x[1] + 1, x[2] - 1
            if x[0] == "pla":
                yield from frases_html(s, x[3])
                for p in x[3]:
                    if p[0] == "e":
                        yield from mirar(p[3])
            elif "<" in s[a:b] and ">" in s[a:b]:
                yield from frases_html(s, [("t", a, b)])
            elif k := s[a:b].strip():
                a = s.index(k, a)
                yield k, a, a + len(k), [], []
    return list(mirar(trocear(s)[0]))


def frases(nombre, s):
    return frases_html(s, [("t", 0, len(s))]) if nombre.endswith(".html") else frases_js(s)


def cambiar(nombre, s, dic):
    """El archivo con sus frases traducidas. Una plantilla puede ir dentro de un hueco de otra: se cambia de dentro afuera."""
    html = nombre.endswith(".html")
    cambios = sorted((x for x in frases(nombre, s) if x[0] in dic), key=lambda x: (x[1], -x[2]))

    def tramo(a, b, l):
        out = []
        while l:
            x = l.pop(0)
            k, ini, fin, huecos, etiquetas = x
            dentro = []
            while l and l[0][1] < fin:
                dentro.append(l.pop(0))
            out.append(s[a:ini]); a = fin
            v = dic[k]
            if not html:   # dentro de una cadena o una plantilla de JavaScript
                v = re.sub(r"['\"`]", lambda m: "\\" + m[0], v)

            def poner_(m):
                if m[1] is not None:
                    h = huecos[int(m[1])]
                    return tramo(*h, [y for y in dentro if h[0] <= y[1] < h[1]])
                h = etiquetas[int(m[2]) - 1]
                return s[h[0]:h[1]]
            v = re.sub(r"\{(\d+)\}|<(\d+)>", poner_, v)
            out.append(re.sub(r"</(\d+)>", lambda m: "</" + _ETIQUETA.match(s, etiquetas[int(m[1]) - 1][0])[1] + ">", v))
        return "".join(out) + s[a:b]
    return tramo(0, len(s), cambios)


@functools.lru_cache(16)
def pagina(nombre):
    """Un archivo de la ventana (web/), en el idioma elegido."""
    s = (RAIZ / "web" / nombre).read_text(encoding="utf-8")
    if _dic and nombre.endswith((".html", ".js")):
        s = cambiar(nombre, s, _dic).replace('<html lang="es"', f'<html lang="{actual}"' + (' dir="rtl"' if actual in DERECHA else ""), 1)
    return s.encode()
