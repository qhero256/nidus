#!/usr/bin/env python3
"""Prueba las apps de Android y de iPhone contra un Nidus de verdad (lo usa .github/workflows/apps.yml).

    python3 tests/apps.py pc                     abre Nidus en este equipo, con el acceso desde el móvil encendido; con «corta» detrás, la primera descarga falla al empezar
    python3 tests/apps.py codigo                 «dirección código» para vincular un móvil
    python3 tests/apps.py archivo                le ofrece un archivo al próximo móvil que se vincule
    python3 tests/apps.py android app.apk FOTOS  instala la app en el emulador y la recorre; con «anuncios» detrás, comprueba también los de prueba de Google
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "herramientas"))


def suyo(texto):
    """Un texto propio de la app, como sale en el emulador, que está en inglés. La ventana del PC, en español."""
    import frases_apps
    return re.escape(frases_apps.diccionario("en")[texto])


# ---------- el PC
def api(ruta, **cuerpo):
    llave = json.loads((RAIZ / "datos/config.json").read_text(encoding="utf-8"))["panel"]
    p = urllib.request.Request(f"http://127.0.0.1:8766/api/{ruta}", json.dumps(cuerpo).encode() if cuerpo else None, {"X-Nidus": llave})
    with urllib.request.urlopen(p, timeout=60) as r:
        return json.load(r)


def espera(que, dura=60, cada=1.0):
    """Lo que devuelva `que` en cuanto valga."""
    fin, error = time.time() + dura, None
    while time.time() < fin:
        try:
            if (r := que()):
                return r
        except (OSError, KeyError, ValueError, AssertionError, subprocess.SubprocessError, ET.ParseError) as e:
            error = e
        time.sleep(cada)
    raise SystemExit(f"✗ No llega: {que.__doc__ or que.__name__} ({error})")


# Nidus de verdad, salvo que corta sin responder toda descarga del primer medio segundo: la app tiene que volver a pedirla sola
CORTA = """
import runpy, sys, time
sys.path.insert(0, sys.argv[1])
import movil
bien, desde = movil.Peticion._descargar, []
def descargar(self, token):
    desde.append(time.monotonic())
    corta = desde[-1] - desde[0] < .6
    with open("datos/descargas.log", "a") as f:
        print(f"{desde[-1] - desde[0]:.2f} s", "cortada" if corta else "servida", file=f)
    if corta:
        self.close_connection = True
        return self.cortar()
    return bien(self, token)
movil.Peticion._descargar = descargar
sys.argv = [sys.argv[1] + "/nidus.py", "--hijo", "--segundo-plano"]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def pc(corta=""):
    orden = ["-c", CORTA, str(RAIZ)] if corta else [str(RAIZ / "nidus.py"), "--segundo-plano"]
    subprocess.Popen([sys.executable, "-B", *orden], cwd=RAIZ, start_new_session=True, env={**os.environ, "NIDUS_IDIOMA": "es"},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    espera(lambda: api("estado"), 180)
    api("movil/activar", activar=True)
    print("Nidus abierto:", api("estado")["movil"]["direccion"])


def codigo():
    api("movil/codigo", nuevo=True)
    c = api("estado")["movil"]["codigo"]
    return c["direccion"], c["texto"]


def archivo(antes=None):
    f = Path(tempfile.gettempdir()) / "hola desde el PC.txt"
    f.write_text("Hola desde el PC\n" * 1000, encoding="utf-8")
    moviles = lambda: [m["id"] for m in api("estado")["movil"]["moviles"]]  # noqa: E731
    antes = moviles() if antes is None else antes
    nuevo = espera(lambda: [m for m in moviles() if m not in antes], 600)[-1]
    api("movil/ofrecer", id=nuevo, rutas=[str(f)])


# ---------- el teléfono
def adb(*args, texto=True):
    return subprocess.run(["adb", *args], capture_output=True, text=texto, timeout=90, check=True).stdout


class Telefono:
    def __init__(self, fotos):
        self.fotos, self.n = Path(fotos), 0
        self.fotos.mkdir(parents=True, exist_ok=True)

    def foto(self, nombre):
        self.n += 1
        (self.fotos / f"{self.n:02}-{nombre}.png").write_bytes(adb("exec-out", "screencap", "-p", texto=False))
        print(f"  {time.strftime('%X')} {nombre}", flush=True)

    def ver(self):
        """[(texto, izquierda, arriba, derecha, abajo, clase, paquete)] de lo que hay en la pantalla."""
        x = adb("exec-out", "uiautomator", "dump", "/dev/tty")
        x = x[x.index("<?xml"):x.rindex(">") + 1]
        return [((n.get("text") or n.get("content-desc") or "").strip(), *map(int, re.findall(r"\d+", n.get("bounds"))), n.get("class"), n.get("package"))
                for n in ET.fromstring(x).iter("node")]

    def busca(self, texto, dura=40):
        """Lo que diga `texto` (expresión regular entera). Si sale varias veces, lo de más abajo: el menú va al pie."""
        def esta():
            hay = [n for n in self.ver() if re.fullmatch(texto, n[0], re.S) and n[3] > n[1] and n[4] > n[2]]
            return max(hay, key=lambda n: n[2]) if hay else None
        esta.__doc__ = f"«{texto}» en la pantalla"
        try:
            return espera(esta, dura, 0.5)
        except SystemExit:
            self.foto("fallo")
            print([n[0] for n in self.ver() if n[0]], file=sys.stderr)
            raise

    def toca(self, texto, dura=40):
        n = self.busca(texto, dura)
        adb("shell", "input", "tap", str((n[1] + n[3]) // 2), str((n[2] + n[4]) // 2))
        time.sleep(1.2)

    def arriba(self):
        """Dónde empieza la ventana del PC: más abajo si hay un banner encima."""
        return max((n for n in self.ver() if n[5] == "android.webkit.WebView"), key=lambda n: (n[3] - n[1]) * (n[4] - n[2]))[2]

    def delante(self):
        return re.search(r"(?:topResumedActivity|mResumedActivity)[^\n]*", adb("shell", "dumpsys", "activity", "activities"))[0]


def bien(vale, que):
    print(("  ✓ " if vale else "  ✗ ") + que, flush=True)
    if not vale:
        raise SystemExit(f"✗ {que}")


def android(apk, fotos, anuncios):
    t = Telefono(fotos)
    adb("install", "-r", apk)
    sdk = int(adb("shell", "getprop", "ro.build.version.sdk"))
    print(f"Android {adb('shell', 'getprop', 'ro.build.version.release').strip()} (API {sdk})")
    permisos = adb("shell", "dumpsys", "package", "net.qhero.nidus")
    bien("RECEIVE_BOOT_COMPLETED" in permisos, "conserva el permiso para avisar tras encender el móvil")
    bien("READ_BASIC_PHONE_STATE" not in permisos, "no pide el estado del teléfono")
    bien(("com.google.android.gms.permission.AD_ID" in permisos) == anuncios, "identificador de publicidad: " + ("solo en la app con anuncios" if anuncios else "no lo pide"))
    if sdk >= 33:
        adb("shell", "pm", "grant", "net.qhero.nidus", "android.permission.POST_NOTIFICATIONS")
    donde, clave = codigo()
    adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", f"'nidus://vincular?d={donde}&c={clave}'", "net.qhero.nidus")
    if t.busca(suyo("Vincular") + "|" + suyo("Falta una actualización"))[0] != suyo("Vincular"):      # el WebView de fábrica de ese Android es demasiado viejo
        t.foto("falta-actualizar")
        bien(sdk < 33 and t.busca(suyo("Abrir Play Store")) and t.busca(suyo("Ya está")), "avisa de que hay que actualizar el navegador del teléfono, y no sigue")
        return
    t.busca(suyo("Vincular"))
    t.foto("vincular")
    t.toca(suyo("Vincular"))
    t.busca("Actividad", 60)
    t.foto("inicio")
    moviles = api("estado")["movil"]["moviles"]
    bien(len(moviles) == 1 and moviles[0]["tipo"] == "app", "vinculado como app")
    if anuncios:
        time.sleep(15)
    t.toca("Chat")
    sin = t.arriba()
    t.foto("chat")
    t.toca("Ajustes")
    con = t.arriba()
    t.foto("ajustes")
    bien((con > sin + 60) == anuncios, f"banner arriba en Ajustes: {'sí' if anuncios else 'no'}; en el chat, nunca")
    t.toca("Actividad")
    t.toca("Inicio")
    bien("AdActivity" not in t.delante(), "sin anuncio a pantalla completa recién abierta")
    t.toca("(Apoyar|Donar).*")
    t.foto("apoyar")
    adb("shell", "input", "keyevent", "BACK")
    if anuncios:
        t.toca("Actividad")
        falta = 185                       # el límite de verdad: 3 minutos de uso y 6 cambios de sección
        for sec in ("Recuperar|Nube", "Chat", "Actividad"):
            time.sleep(falta / 3)
            t.toca(sec)
        t.toca("Inicio")
        time.sleep(3)
        t.foto("completo")
        bien("AdActivity" in t.delante(), "anuncio a pantalla completa al volver a Inicio tras usarla de verdad")
        if any(n[0] == "Got it" for n in t.ver()):      # el aviso de Android la primera vez que algo ocupa toda la pantalla
            t.toca("Got it")
        for _ in range(10):         # se cierra con su ✕; «atrás» no siempre le vale a Google
            time.sleep(5)
            if "AdActivity" not in t.delante():
                break
            t.toca("Close") if any(n[0] == "Close" for n in t.ver()) else adb("shell", "input", "keyevent", "BACK")
        t.busca("Actividad")
        t.foto("tras-el-anuncio")
        for sec in ("Actividad", "Chat", "Ajustes", "Actividad", "Chat", "Actividad", "Inicio"):
            t.toca(sec)
        bien("AdActivity" not in t.delante(), "el siguiente no sale hasta pasados 10 minutos")
    adb("shell", "input", "keyevent", "HOME")
    time.sleep(2)
    adb("shell", "am", "start", "-W", "-n", "net.qhero.nidus/.Principal")
    t.busca("Actividad")
    bien("nidus/.Principal" in t.delante(), "al volver a la app no salta ningún anuncio")
    archivo(antes=())         # al que se acaba de vincular
    t.toca("Enviar.*")
    t.busca("hola desde el PC.txt.*")
    t.foto("oferta")
    api("movil/quitar", id=api("estado")["movil"]["moviles"][-1]["id"])
    t.busca(suyo("Vincular"), 60)
    t.foto("quitado-en-el-pc")
    bien(not re.search(r"FATAL EXCEPTION.*\n.*Process: net\.qhero\.nidus", adb("logcat", "-d", "-s", "AndroidRuntime")), "ningún cierre inesperado")


if __name__ == "__main__":
    que, *resto = sys.argv[1:]
    if que == "android":
        android(resto[0], resto[1], "anuncios" in resto[2:])
    elif que == "codigo":
        print(*codigo())
    else:
        {"pc": pc, "archivo": archivo}[que](*resto)
