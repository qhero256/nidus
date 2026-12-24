"""Las frases de Nidus y sus traducciones: python3 herramientas/frases.py
Lee la ventana (web/) y el programa, escribe idiomas/es.txt y pone cada idioma en el mismo orden: conserva lo ya traducido y deja
vacías las líneas que falten. «--faltan IDIOMA» las enseña. Una prueba exige que todo esté al día y sin huecos."""
import ast, re, sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import idiomas

VENTANA = "index.html", "nube.html", "vincular.html", "app.js", "chat.js", "escritorio.js", "vincular.js"
PROGRAMA = "motor.py", "servidor.py", "movil.py", "chat.py", "p2p.py", "directorio.py", "localsend.py", "canal.py", "bluetooth.py", "escritorio.py", "sistema.py", "nidus.py", "instalar.py"
LETRAS = re.compile(r"[^\W\d_]{2,}")
# Cadenas del código que parecen frases y no lo son: teclas, selectores, marcas y nombres que van igual en todos los idiomas
NO_SON = set("""Escape Enter Tab Backspace Shift Control Alt Meta Dead Delete AltLeft AltRight ControlLeft ControlRight ShiftLeft PrintScreen Left Right
KeyW KeyV KeyC Ko Mo Go To Po NumLock CapsLock ScrollLock Insert Home End Nidus nidus Drive Dropbox OneDrive Box Koofr Bitcoin Qhero WebDAV SFTP FTP Unidentified
Android Suffix Transfers Checkers State Name Path Size Description Authorization Connection Host Upgrade Paired Xtst Xinerama Darwin Mac Library
Contents Programs Applications Publisher Resources Microsoft Windows Local Gtk Chromium Desktop Documents Pictures Downloads Escritorio Documentos
Imágenes Descargas Respaldo Sistema""".split()) | set("""Google Drive|Yandex Disk|Proton Drive|Binance Pay|Bitcoin (BTC)|Solana (SOL)|Nidus {0}|Nidus · {0}
Nidus Conecta|Nidus cifrado|Alt + Tab|Alt + F4|Ctrl + W|System Volume Information|Start Menu|Google Chrome|Microsoft Edge|Brave Browser|Datos PC
Respaldo PC|Respaldo{0}|Respaldo PC{0}|Mi PC {0}|Mi PC {0} - {1}|google photos|no such file|access is denied|sharing violation|permission denied
operation not permitted|being used by another process|resource busy|being updated|size changed|changed while|i/o device error|cyclic redundancy
data error|bad sector|corrupted and unreadable|Ethereum (ETH)|Esc|…apps.googleusercontent.com|Mi iPhone|Mi iPad|Mi Android|{0}  (sudo rm {1})
no space left on device|no space left|not enough space|remaining disk space|Move|Copy|Features""".replace("\n", "|").split("|"))
NO_ES = re.compile(r"^(use strict|\{\{|a:not|button,|menu |menubar|\(min|\(max|\(poin|\(pref|data-|https?:|[.#\[][\w-]|[\w-]+/[\w.+-]+(;|$)|Content-|X-)|^[\w-]+=|[<{]\w+>?$|\\u|^input|^svg|\||^(echo |Nidus/|default-src|INSERT|CREATE|UNIQUE|Basic |Python\{|Escape Digit|GOCSPX|nidus:|<!DOCTYPE|<\?xml|<plist)")
CALLADAS = {"removeprefix", "registrar", "anotar", "compile", "print_exc", "run", "Popen", "getattr", "encode", "startswith", "endswith", "split", "replace", "execute", "sub", "search", "match", "fullmatch", "findall"}


def humana(s):
    """¿Es una frase que lee una persona? (una cadena suelta del código)"""
    v = re.sub(r"\{\d+\}", " ", s).strip()
    if s in NO_SON or not LETRAS.search(v) or NO_ES.search(s):
        return False
    return bool(re.search(r"[áéíóúñÁÉÍÓÚÑ¿¡«…]| · ", v) or re.match(r"[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+( |[.:,!?]?$)", v) or re.search(r"[a-záéíóúñ]{2,}[,:]? [a-záéíóúñ]{2,}", v) or re.match(r"\d+ ([a-z]{3,}|[KMG]B/s$)", v))


def de_la_ventana():
    sale = {}
    for f in VENTANA:
        s = (RAIZ / "web" / f).read_text(encoding="utf-8")
        for clave, a, b, huecos, etiquetas in idiomas.frases(f, s):
            suelta = f.endswith(".js") and s[a - 1] in "'\"" and s[b:b + 1] == s[a - 1]
            if clave == "Escritorio" and f == "index.html" or clave not in NO_SON and (humana(clave) if suelta or "{" not in clave and " " not in clave else not NO_ES.search(clave)):
                sale.setdefault(clave, f)
    return sale


def _clave(n):
    """La frase de una cadena, un f"…" o una suma de cadenas; None si no lo es."""
    k, out = 0, []

    def andar(n):
        nonlocal k
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
        elif isinstance(n, ast.JoinedStr):
            for v in n.values:
                andar(v)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            andar(n.left); andar(n.right)
        else:
            out.append("{%d}" % k); k += 1
    andar(n)
    s = "".join(out)
    while "{}" in s:   # las que se rellenan después, con .format
        s, k = s.replace("{}", "{%d}" % k, 1), k + 1
    return s


def del_programa():
    sale = {}
    for f in PROGRAMA:
        a = ast.parse((RAIZ / f).read_text(encoding="utf-8"))
        fuera = set()
        for n in ast.walk(a):   # va de fuera adentro
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr):
                fuera.add(n.body[0].value)
            if isinstance(n, ast.Compare) or isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) in CALLADAS:
                fuera |= {x for x in ast.walk(n) if isinstance(x, (ast.Constant, ast.JoinedStr, ast.BinOp))}
            if n in fuera or not (isinstance(n, (ast.JoinedStr, ast.Constant)) or isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add)):
                continue
            clave = _clave(n)
            if isinstance(n, ast.BinOp):   # sus trozos no son frases aparte
                h = [n]
                while h:
                    x = h.pop()
                    if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add):
                        fuera.add(x); h += [x.left, x.right]
                    elif isinstance(x, (ast.JoinedStr, ast.Constant)):
                        fuera.add(x); h += [] if isinstance(x, ast.Constant) else [v for v in x.values if isinstance(v, ast.Constant)]
            elif isinstance(n, ast.JoinedStr):
                fuera |= {v for v in n.values if isinstance(v, ast.Constant)}
            for l in clave.split("\n"):
                if humana(l.strip()):
                    sale.setdefault(l.strip(), f"{f}:{n.lineno}")
    return sale


def todas():
    p = del_programa()
    return [k for k in de_la_ventana() if k not in p] + [idiomas.CORTE] + list(p)


if __name__ == "__main__":
    D = RAIZ / "idiomas"
    if sys.argv[1:2] == ["--faltan"]:
        print("\n".join(f"{n}\t{e}" for n, (e, o) in enumerate(zip(idiomas.leer("es"), idiomas.leer(sys.argv[2])), 1) if not o))
        sys.exit()
    D.mkdir(exist_ok=True)
    antes, ahora = idiomas.leer("es") if (D / "es.txt").exists() else [], todas()
    for c in idiomas.IDIOMAS:
        p = D / f"{c}.txt"
        dic = dict(zip(antes, idiomas.leer(c))) if p.exists() else {}
        dic[idiomas.CORTE] = idiomas.CORTE
        lineas = ahora if c == "es" else [dic.get(k, "") for k in ahora]
        texto = "\n".join(lineas) + "\n"
        if not p.exists() or p.read_text(encoding="utf-8") != texto:
            p.write_text(texto, encoding="utf-8", newline="\n")
        if c != "es":
            print(c, "faltan", lineas.count(""), "de", len(ahora) - 1)
