#!/usr/bin/env python3
"""Los textos propios de las apps de Android y de iPhone, en los idiomas de Nidus.

En el código van en español dentro de t("…"). Las traducciones viven en herramientas/apps/<idioma>.txt, una por línea y en el orden de es.txt
(las que ya usa Nidus salen de idiomas/). Este guion apunta las frases nuevas, avisa de las que faltan y escribe lo que lee cada sistema:
android/res/values-XX/textos.xml y ios/Nidus/XX.lproj/*.strings. Tras cambiar un texto: python3 herramientas/frases_apps.py
"""
import plistlib
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import idiomas  # noqa: E402

LISTAS = RAIZ / "herramientas" / "apps"
CARPETA = {"en": "values", "id": "values-in", "fil": "values-b+fil"}   # si el teléfono está en otro idioma, inglés
COMPARTIR = "Enviar a mi PC"   # el nombre en el menú «Compartir»: lo lee Android, no el código


def frases(archivos):
    return list(dict.fromkeys(x for f in archivos for x in re.findall(r'(?<![\w.])t\("([^"\\]*)"', f.read_text(encoding="utf-8"))))


def de_android():
    return frases(sorted((RAIZ / "android").rglob("*.java")))


def de_iphone():
    return frases(sorted((RAIZ / "ios" / "Nidus").glob("*.swift")))


def permisos():
    """Lo que dice iPhone al pedir cada permiso."""
    d = plistlib.loads((RAIZ / "ios" / "Nidus" / "Info.plist").read_bytes())
    return {k: v for k, v in d.items() if k.endswith("UsageDescription")}


def lista(c):
    p = LISTAS / f"{c}.txt"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def propias():
    """Las que no están ya en idiomas/."""
    de_nidus = set(idiomas.leer("es"))
    return [x for x in dict.fromkeys([*de_android(), *de_iphone(), COMPARTIR, *permisos().values()]) if x not in de_nidus]


def diccionario(c):
    return {**dict(zip(idiomas.leer("es"), idiomas.leer(c))), **dict(zip(lista("es"), lista(c)))}


def generados():
    """{archivo: contenido} de todo lo que leen las dos apps."""
    def xml(s):
        s = escape(s).replace("\\", "\\\\").replace("'", "\\'").replace('"', '\\"')
        return "\\" + s if s[:1] in "?@" else s

    def par(k, v):
        return '"%s" = "%s";\n' % tuple(x.replace("\\", "\\\\").replace('"', '\\"') for x in (k, v))
    sale, android, iphone = {}, de_android(), de_iphone()
    for c in idiomas.IDIOMAS:
        d = diccionario(c)
        x = '<?xml version="1.0" encoding="utf-8"?>\n<!-- Lo escribe herramientas/frases_apps.py: no se toca a mano. -->\n<resources>\n'
        x += f'    <string name="enviar">{xml(d[COMPARTIR])}</string>\n'
        if c == "en":
            x += '    <string-array name="claves" translatable="false">\n' + "".join(f"        <item>{xml(k)}</item>\n" for k in android) + "    </string-array>\n"
        x += '    <string-array name="textos">\n' + "".join(f"        <item>{xml(d[k])}</item>\n" for k in android) + "    </string-array>\n</resources>\n"
        sale[RAIZ / "android" / "res" / CARPETA.get(c, "values-" + c) / "textos.xml"] = x
        p = RAIZ / "ios" / "Nidus" / ("zh-Hans.lproj" if c == "zh" else c + ".lproj")
        sale[p / "Localizable.strings"] = "".join(par(k, d[k]) for k in iphone)
        sale[p / "InfoPlist.strings"] = "".join(par(k, d[v]) for k, v in permisos().items())
    sale[RAIZ / "android" / "res" / "xml" / "idiomas.xml"] = (
        '<?xml version="1.0" encoding="utf-8"?>\n<locale-config xmlns:android="http://schemas.android.com/apk/res/android">\n'
        + "".join(f'    <locale android:name="{c}" />\n' for c in idiomas.IDIOMAS) + "</locale-config>\n")
    return sale


def guardar(p, texto):
    if not p.exists() or p.read_text(encoding="utf-8") != texto:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texto, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    ahora, antes, faltan = propias(), lista("es"), 0
    for c in idiomas.IDIOMAS:
        d = dict(zip(antes, lista(c)))
        nuevas = ahora if c == "es" else [d.get(k, "") for k in ahora]
        guardar(LISTAS / f"{c}.txt", "\n".join(nuevas) + "\n")
        for k in (k for k, v in zip(ahora, nuevas) if not v):
            faltan += 1
            print(c, "falta:", k)
    if faltan:
        sys.exit(1)
    for p, texto in generados().items():
        guardar(p, texto)
    print(len(ahora), "frases propias, en", len(idiomas.IDIOMAS), "idiomas")
