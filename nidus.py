#!/usr/bin/env python3
"""Nidus · copia de seguridad en vivo en la nube, y envío de archivos de PC a PC.

    python3 nidus.py                  abre Nidus (bandeja del sistema + ventana)
    python3 nidus.py --segundo-plano  al encender el PC: solo la bandeja, sin ventana
    python3 nidus.py --ventana        solo la ventana (la abre la bandeja)
    python3 nidus.py --hijo           uso interno: Nidus de verdad; el proceso padre lo vuelve a abrir si se cae
    python3 nidus.py --preparar       instala las dependencias opcionales en lib/ (lo usan los lanzadores)
    python3 nidus.py --desinstalar    quita Nidus de este PC sin dejar rastro (con --cerrar solo lo cierra): instalar.py

Una sola instancia: si Nidus ya está en marcha, una segunda ejecución solo muestra la ventana.
"""
import sys

if sys.version_info < (3, 10):   # los de antes ya no reciben arreglos de seguridad (y el de macOS no trae TLS 1.3)
    print("Nidus necesita Python 3.10 o más nuevo. Descárgalo de https://www.python.org/downloads/")
    sys.exit(3)

import errno
import faulthandler
import hashlib
import http.client
import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import idiomas
import sistema

APP_DIR = Path(__file__).resolve().parent
ESTE = f"{sys.platform}-py{sys.version_info[0]}{sys.version_info[1]}"
LIB = next((c / ESTE for c in sistema.carpetas_propias("lib") if (c / ESTE).is_dir()), APP_DIR / "lib" / ESTE)
if LIB.is_dir():   # dependencias portables instaladas por el lanzador
    sys.path.insert(0, str(LIB))

PUERTO = 8766
URL = f"http://127.0.0.1:{PUERTO}/"
COLORES = {"ok": (16, 163, 127), "activo": (37, 99, 235), "pausa": (120, 128, 140),
           "aviso": (234, 140, 22), "error": (225, 45, 70)}
TONO = {"al_dia": "ok", "sin_trabajos": "pausa", "pausado": "pausa", "pendiente": "activo", "revisando": "activo",
        "subiendo": "activo", "preparando": "activo", "problemas": "aviso", "sin_conexion": "aviso", "llena": "aviso",
        "desconectado": "aviso", "error": "error", "reconectar": "error"}


def preparar():
    """Primera vez: dependencias opcionales en lib/ (portable, sin tocar el sistema). Sin ellas Nidus funciona igual."""
    requisitos, marca = APP_DIR / "requirements.txt", LIB / "requisitos.sha256"
    sello = hashlib.sha256(requisitos.read_bytes()).hexdigest()
    if LIB.is_dir():   # ya instaladas: solo se renuevan si esta versión de Nidus trae otras
        if (marca.exists() and marca.read_text().strip() == sello) or nidus_en_marcha():
            return
    elif all(importlib.util.find_spec(m) for m in ("PIL", "pystray", "watchdog")):
        return   # las trae el sistema
    print(idiomas.t("Preparando Nidus (unas dependencias pequeñas)…"))
    nueva = LIB.with_name(LIB.name + ".nueva")   # aparte: si la descarga falla, lo que había sigue entero
    shutil.rmtree(nueva, ignore_errors=True)
    # versiones y sumas exactas, y solo paquetes ya hechos: nada de fuera ejecuta código al instalarse
    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = subprocess.run([sys.executable, *pip(tmp), "install", "--quiet", "--disable-pip-version-check", "--no-cache-dir",
                                "--retries", "1", "--require-hashes", "--only-binary=:all:", "--target", str(nueva),
                                "-r", str(requisitos)]).returncode
        except (OSError, RuntimeError) as e:
            print(e)
            r = 1
    if r:
        shutil.rmtree(nueva, ignore_errors=True)
        print(idiomas.t("Aviso: no se pudieron instalar; Nidus funcionará sin icono en la bandeja o sin copia en vivo."
                        if not LIB.is_dir() else "Aviso: no se pudieron renovar; Nidus sigue con las que tenía."))
        return
    (nueva / marca.name).write_text(sello)
    destino = LIB
    if not se_cargan(nueva):      # desde esta carpeta el sistema no deja ejecutar nada: a la cuenta del usuario
        destino = sistema.CUENTA / "lib" / ESTE
        destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(destino, ignore_errors=True)
    shutil.move(nueva, destino)


def se_cargan(carpeta):
    """¿Se pueden usar desde ahí? Pillow trae código compilado, y hay discos desde los que no se carga."""
    return subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from PIL import _imaging", str(carpeta)],
                          stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=sistema.FLAGS_HIJO).returncode == 0


PIP = ("https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl",
       "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb")


def pip(tmp):
    """Debian, Ubuntu y Mint traen Python sin pip: se usa el oficial, con su suma comprobada, solo para esto y sin instalarlo."""
    if importlib.util.find_spec("pip"):
        return ["-m", "pip"]
    rueda = Path(tmp) / PIP[0].rsplit("/", 1)[1]
    rueda.write_bytes(sistema.descargar(PIP[0], sha256=PIP[1]))
    return [str(rueda / "pip")]


def nidus_en_marcha():
    try:
        req = urllib.request.Request(URL + "api/ping", headers={"X-Nidus": "1"})
        with sistema.abrir_local(req, 2) as r:
            return b"nidus" in r.read()
    except (OSError, http.client.HTTPException):   # en ese puerto hay otra cosa, que ni siquiera habla HTTP
        return False


def puerto_libre():
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex(("127.0.0.1", PUERTO)) != 0


def pase():
    """Permiso de un uso para la ventana. Lo pide quien puede leer la configuración de Nidus, que solo lee su dueño."""
    try:
        llave = json.loads((APP_DIR / "datos" / "config.json").read_text(encoding="utf-8"))["panel"]
        req = urllib.request.Request(URL + "api/pase", b"{}", {"X-Nidus": llave})
        with sistema.abrir_local(req, 5) as r:
            return json.load(r)["pase"]
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return ""       # la ventana lo dirá


def abrir_ventana(seccion=""):
    subprocess.Popen([sistema.python_sin_consola(), str(APP_DIR / "nidus.py"), "--ventana", seccion],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), start_new_session=not sistema.WIN)


# ---------------------------------------------------------------- ventana propia
def ventana(seccion=""):
    if seccion == "cerrar":      # lo pide instalar.py. Las de Edge o Chrome son del navegador y no se tocan
        return _ventana_gtk(f"{URL}#pase=&cerrar") if sistema.SO == "Linux" else None
    url = f"{URL}#pase={pase()}&{seccion}"
    if sistema.SO == "Linux" and _ventana_gtk(url):
        return
    try:   # pywebview, si está instalado (opcional)
        import webview
        webview.create_window("Nidus", url, width=1120, height=760, min_size=(820, 560))
        webview.start()
        return
    except Exception:
        pass
    if _ventana_app(url):
        return
    import webbrowser
    abierto = webbrowser.open(url)
    if sistema.WIN and not abierto:   # Windows sin navegador (versiones recortadas): al menos, decir qué hacer
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, "Nidus está funcionando, pero este Windows no tiene navegador para enseñar su ventana.\n\n"
                                            "Instala Edge, Chrome o Firefox y vuelve a abrir Nidus desde su icono.", "Nidus", 0x40)


def _ventana_gtk(url):
    """Ventana nativa con WebKitGTK (viene con la mayoría de escritorios Linux)."""
    # Con gráficas NVIDIA o híbridas, el renderizador DMA-BUF de WebKitGTK deja la ventana en blanco.
    # Esta interfaz no necesita GPU: se pinta por software (más compatible y consume menos).
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
    # Ni vídeo ni sonido: sin examinar los módulos de GStreamer (hasta 10 s la primera vez) y sin dejar nada en ~/.cache ni en ~/.nv
    os.environ.update(GST_REGISTRY_DISABLE="yes", MESA_SHADER_CACHE_DISABLE="true", __GL_SHADER_DISK_CACHE="0", CUDA_CACHE_DISABLE="1")
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gio, GLib, Gtk, WebKit2
    except (ImportError, ValueError):
        return False
    GLib.set_prgname("nidus")
    GLib.set_application_name("Nidus")
    app = Gtk.Application(application_id="org.nidus.Ventana", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def externo(_vista, decision, tipo):
        if tipo == WebKit2.PolicyDecisionType.NAVIGATION_ACTION or tipo == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            destino = decision.get_navigation_action().get_request().get_uri()
            if not destino.startswith(URL):
                sistema.abrir(destino)   # enlaces externos (p. ej. autorizar una nube) en el navegador
                decision.ignore()
                return True
        return False

    def mostrar(app_, linea):
        args = linea.get_arguments()   # [programa, pase y sección]; una 2.ª ventana llega aquí por D-Bus
        if args[-1].endswith("&cerrar"):      # Nidus se va de este PC
            for w in app_.get_windows():
                w.destroy()
            return 0
        destino = URL + (f"#{args[1]}" if len(args) > 1 and args[1] else "")
        if app_.get_windows():
            w = app_.get_windows()[0]
            w.vista.load_uri(destino)       # solo cambia lo de detrás de «#»: la página no se recarga
            w.present()
            return 0
        w = Gtk.ApplicationWindow(application=app_, title="Nidus")
        w.set_default_size(1120, 760)
        w.set_size_request(820, 560)
        try:
            w.set_icon_from_file(str(APP_DIR / "web" / "icono.svg"))
        except GLib.Error:
            pass
        vista = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())      # no guarda nada en el disco
        ajustes = vista.get_settings()
        ajustes.set_enable_developer_extras(False)
        try:
            ajustes.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
        except (AttributeError, TypeError):
            pass
        vista.connect("decide-policy", externo)
        vista.connect("context-menu", lambda *a: True)
        vista.load_uri(destino)
        w.vista = vista
        w.add(vista)
        w.show_all()
        return 0

    app.connect("command-line", mostrar)
    app.run(["nidus", url.split("#")[1] if "#" in url else ""])
    return True


def _ventana_app(url):
    """Edge, Chrome, Chromium o Brave en modo aplicación: ventana sin pestañas ni barra de direcciones."""
    if sistema.WIN:
        cands = [os.path.expandvars(p) for p in (r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
                                                 r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
                                                 r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                                                 r"%LocalAppData%\Google\Chrome\Application\chrome.exe")]
    elif sistema.MAC:
        cands = [f"/Applications/{n}.app/Contents/MacOS/{n}" for n in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")]
    else:
        cands = [shutil.which(n) or "" for n in ("chromium", "chromium-browser", "google-chrome", "brave-browser", "microsoft-edge")]
    exe = next((c for c in cands if c and os.path.exists(c)), None)
    if not exe:
        return False
    subprocess.Popen([exe, f"--app={url}", "--window-size=1120,760"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     cwd=Path.home())      # Windows no deja borrar ni mover la carpeta en la que trabaja un programa
    return True


# ---------------------------------------------------------------- bandeja del sistema
def icono(tono):
    from PIL import Image, ImageDraw
    s = 256
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    forma = Image.new("L", (s, s), 0)   # la misma nube que web/icono.svg
    f = ImageDraw.Draw(forma)
    for x, y, r in ((74, 150, 58), (138, 108, 72), (196, 156, 52)):
        f.ellipse((x - r, y - r, x + r, y + r), fill=255)
    f.rectangle((74, 150, 196, 208), fill=255)
    base = COLORES[tono]
    claro, oscuro = [int(v + (255 - v) * .22) for v in base], [int(v * .84) for v in base]
    for y in range(s):   # de claro a oscuro, para que se distinga en paneles claros y oscuros
        k = y / (s - 1)
        d.line((0, y, s, y), fill=tuple(int(a + (b - a) * k) for a, b in zip(claro, oscuro)) + (255,))
    img.putalpha(forma)
    w = (255, 255, 255, 255)
    if tono == "ok":
        d.line([(98, 152), (126, 178), (176, 124)], fill=w, width=20, joint="curve")
    elif tono == "activo":
        d.polygon([(134, 92), (176, 140), (148, 140), (148, 184), (120, 184), (120, 140), (92, 140)], fill=w)
    elif tono == "pausa":
        d.rounded_rectangle((108, 118, 126, 182), 5, fill=w)
        d.rounded_rectangle((142, 118, 160, 182), 5, fill=w)
    else:
        d.rounded_rectangle((124, 104, 144, 160), 8, fill=w)
        d.ellipse((122, 168, 146, 192), fill=w)
    return img.resize((64, 64), Image.LANCZOS)


def hace(t):
    if not t:
        return "aún no"
    m = int((time.time() - t) / 60)
    return "hace un momento" if m < 1 else f"hace {m} min" if m < 60 else f"hace {m // 60} h" if m < 1440 else f"hace {m // 1440} d"


def texto_estado(e):
    g = e["general"]
    if g == "sin_trabajos":
        return "Abre Nidus para proteger tus carpetas"
    if e.get("pausa_hasta"):
        return "En pausa"
    activos = [t for t in e["trabajos"] if t["estado"] in ("subiendo", "revisando")]
    if activos and activos[0].get("progreso") and activos[0]["progreso"]["total"]:
        p = activos[0]["progreso"]
        return f"Subiendo… {int(100 * p['bytes'] / max(p['total'], 1))} %"
    omitidos = sum(g["n"] for g in e.get("omitidos", ()))
    todo = "Todo protegido" if not omitidos else "Al día, con un archivo omitido" if omitidos == 1 else f"Al día, con {omitidos} archivos omitidos"
    textos = {"al_dia": f"{todo} · {hace(max((t['ultimo_ok'] for t in e['trabajos']), default=0))}",
              "pendiente": "Cambios detectados", "revisando": "Comprobando la copia…", "subiendo": "Subiendo cambios…",
              "preparando": "Preparando…", "reconectar": "Hay que reconectar una nube", "sin_conexion": "Sin internet: copia en pausa",
              "llena": "Nube llena: copia en pausa",
              "desconectado": "Disco desconectado", "problemas": "Algunos archivos necesitan atención", "error": "Necesita tu atención"}
    return textos.get(g, g)


def hasta_manana(ahora=None):
    """Minutos que faltan para las 8:00 de mañana (o de hoy, si aún es de madrugada)."""
    a = ahora or datetime.now()
    return (a.replace(hour=8, minute=0, second=0, microsecond=0) + timedelta(days=a.hour >= 5) - a).total_seconds() / 60


def bandeja(motor, app):
    """Icono de la bandeja hasta «Salir de Nidus». Si el icono falla o el panel del escritorio se reinicia, la copia
    sigue y se vuelve a poner: antes, Nidus se cerraba en silencio."""
    salida = threading.Event()
    while not salida.is_set():
        try:
            _icono_bandeja(motor, salida, app)
        except Exception as e:
            sistema.registrar("bandeja", e)
        if not salida.is_set() and motor.parar_ev.wait(60):
            return


def quitar_icono(ic):
    """Fuera de la bandeja (Windows lo dejaría muerto hasta pasar el ratón), y con él la imagen que pystray guarda en la carpeta temporal."""
    ic.visible = False
    getattr(ic, "_remove_fs_icon", lambda: None)()


def _icono_bandeja(motor, salida, app):
    try:
        import pystray
        from pystray import Menu, MenuItem as Item
    except Exception:
        print(idiomas.t(f"Nidus funcionando sin icono de bandeja. Ventana: {URL}"))
        motor.parar_ev.wait()
        return

    def estado():
        try:
            return motor.estado()
        except Exception:
            return {"general": "preparando", "trabajos": []}

    def pausar(min_):
        return lambda *_: motor.pausar(min_() if callable(min_) else min_)

    def salir(ic, _):
        salida.set()
        ic.visible = False
        ic.stop()

    def opcion(texto, *a, **k):      # se pregunta cada vez: el idioma puede cambiar con Nidus abierto
        return Item(lambda _: idiomas.t(texto() if callable(texto) else texto), *a, **k)

    menu = Menu(
        opcion(lambda: texto_estado(estado()), None, enabled=False),
        opcion(lambda: f"Cortar a {app.escritorio.sesion.nombre}" if app.escritorio.sesion else "", lambda *_: app.escritorio.cortar(),
             visible=lambda _: bool(app.escritorio.sesion)),
        Menu.SEPARATOR,
        opcion("Abrir Nidus", lambda *_: abrir_ventana(), default=True),
        opcion("Enviar archivos…", lambda *_: abrir_ventana("enviar")),
        opcion("Sincronizar ahora", lambda *_: motor.revisar_ya(), enabled=lambda _: bool(motor.trabajos)),
        opcion(lambda: "Reanudar copia" if motor.pausado() else "Pausar copia", Menu(
            opcion("Reanudar", pausar(0), visible=lambda _: motor.pausado()),
            opcion("30 minutos", pausar(30)), opcion("2 horas", pausar(120)), opcion("Hasta mañana a las 8:00", pausar(hasta_manana)),
            opcion("Hasta que la reanude", pausar(-1)))),
        Menu.SEPARATOR,
        opcion("Iniciar al encender el PC", lambda *_: sistema.fijar_autoarranque(not sistema.autoarranque_activo()),
             checked=lambda _: sistema.autoarranque_activo()),
        opcion("Salir de Nidus", salir),
    )
    ic = pystray.Icon("nidus", icono("pausa"), "Nidus", menu)

    def refrescar():
        ultimo = None
        while not motor.parar_ev.is_set() and not fin.is_set():
            e = estado()
            tono = TONO.get(e["general"], "activo") if not e.get("pausa_hasta") else "pausa"
            dentro = app.escritorio.sesion
            txt = idiomas.t(f"{dentro.nombre} está en este PC" if dentro else texto_estado(e))
            if (tono, txt) != ultimo:
                ultimo = (tono, txt)
                try:
                    ic.icon, ic.title = icono(tono), f"Nidus · {txt}"
                    ic.update_menu()
                except Exception:
                    pass
            time.sleep(3)
    fin = threading.Event()
    app.quitar_icono = lambda: quitar_icono(ic)
    threading.Thread(target=refrescar, daemon=True).start()
    try:
        ic.run()
    finally:
        fin.set()


# ---------------------------------------------------------------- si se cae, se vuelve a abrir
ESPERAS = (5, 15, 60, 300)   # segundos antes de volver a abrir; tras 10 min funcionando se empieza de nuevo


def supervisar(args, lanzar=subprocess.Popen, dormir=time.sleep, reloj=time.time):
    """Proceso padre mínimo. Si Nidus termina bien (Salir, apagar el PC), termina; si se cae, lo vuelve a abrir."""
    hijo, cerrando, caidas = None, threading.Event(), 0

    def cerrar(*_):
        cerrando.set()
        if hijo and hijo.poll() is None:
            hijo.terminate()
    if threading.current_thread() is threading.main_thread():
        for s in ("SIGTERM", "SIGHUP"):
            s = getattr(signal, s, None)
            if s and signal.getsignal(s) is not signal.SIG_IGN:
                signal.signal(s, cerrar)
        signal.signal(signal.SIGINT, lambda *_: None)   # Ctrl+C ya le llega al hijo (con SIG_IGN lo heredaría ignorado)
    if puerto_libre():   # si está ocupado, hay otro Nidus que tarda en contestar, y ese rclone es suyo
        sistema.cerrar_huerfanos()   # si el PC se apagó de golpe o alguien cerró los dos procesos, pudo quedar un rclone de antes
    while not cerrando.is_set():
        inicio = reloj()
        hijo = lanzar([sys.executable, str(APP_DIR / "nidus.py"), "--hijo", *args],
                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        codigo = hijo.wait()
        if codigo:   # si terminó bien, ya los cerró él (o había otro Nidus en marcha, y son suyos)
            sistema.cerrar_huerfanos()   # un rclone suelto seguiría copiando a la vez que el siguiente
        if codigo == 0 or cerrando.is_set() or not (APP_DIR / "nidus.py").exists():      # ya no está: la borraron o quitaron el USB
            return
        caidas = 1 if reloj() - inicio > 600 else caidas + 1
        espera = ESPERAS[min(caidas, len(ESPERAS)) - 1]
        sistema.registrar("caída", f"Nidus terminó con código {codigo} tras {reloj() - inicio:.0f} s "
                                   f"(caída {caidas}); se vuelve a abrir en {espera} s")
        if caidas == 3:
            sistema.notificar("Nidus se está cerrando solo", "Sigue intentando abrirse. El motivo está en datos/errores.log.")
        if not esperar(espera, dormir):
            return
        args = ["--segundo-plano"]   # al volver no se abre la ventana sola


def esperar(segundos, dormir):
    """False si entretanto piden cerrar Nidus (al quitarlo o ponerlo al día) o su carpeta ya no está."""
    aviso = APP_DIR / "datos" / sistema.CERRARSE
    aviso.unlink(missing_ok=True)      # uno viejo no cuenta
    for _ in range(segundos):
        dormir(1)
        if aviso.exists() or not (APP_DIR / "nidus.py").exists():
            return False
    return True


# ---------------------------------------------------------------- arranque
def avisar(titulo, texto):
    print(f"{idiomas.t(titulo)}. {idiomas.t(texto)}", file=sys.stderr)
    sistema.notificar(titulo, texto)


def se_puede_escribir():
    """Una carpeta de solo lectura (un ZIP sin extraer, un DVD, /Applications de otro) dejaría a Nidus sin guardar nada."""
    datos = APP_DIR / "datos"
    try:
        datos.mkdir(exist_ok=True)
        prueba = datos / f".prueba-{os.getpid()}"
        os.close(os.open(prueba, os.O_CREAT | os.O_WRONLY, 0o600))
        prueba.unlink()
        return True
    except OSError as e:
        return e.errno == errno.ENOSPC   # sin espacio no es falta de permiso: Nidus se abre y lo dice


def main():
    args = sys.argv[1:]
    idiomas.poner(idiomas.elegido(APP_DIR))
    if {"--instalar", "--cerrar", "--desinstalar", "--uninstall"} & set(args):
        import instalar
        return instalar.main(args)
    if "--preparar" in args:
        return preparar()
    if "--ventana" in args:
        resto = [a for a in args if a != "--ventana"]
        return ventana(resto[0] if resto else "")
    segundo_plano = "--segundo-plano" in args
    sistema.REGISTRO = APP_DIR / "datos" / "errores.log"
    sistema.MOTORES = APP_DIR / "datos" / "motores.pid"
    if nidus_en_marcha():
        if not segundo_plano:
            abrir_ventana()
        return
    if "--hijo" not in args:
        if not se_puede_escribir():
            avisar("Nidus no puede abrirse", f"No tiene permiso para guardar sus ajustes en {APP_DIR}. Mueve su carpeta a otro sitio "
                   "(por ejemplo, a tus Documentos) y ábrelo desde ahí.")
            return 1
        en_marcha = sistema.candado(APP_DIR / "datos" / sistema.EN_MARCHA)      # abierto (y bloqueado) hasta que esto termine
        try:
            os.chdir(Path.home())      # Windows no deja borrar la carpeta en la que está un proceso, ni expulsar su USB
        except (OSError, RuntimeError):
            pass
        try:
            return supervisar(args)
        finally:
            if en_marcha:
                en_marcha.close()
    sys.excepthook = lambda _t, e, _tb: sistema.registrar("nidus", e)
    threading.excepthook = lambda a: a.exc_type is SystemExit or sistema.registrar(
        f"hilo {a.thread.name if a.thread else '?'}", a.exc_value)

    sistema.bajar_prioridad()   # antes de crear hilos: los hilos y rclone la heredan
    from localsend import LocalSend
    from motor import Motor
    from p2p import Conecta
    import servidor

    motor = Motor()
    try:   # un cierre brusco de una biblioteca nativa (GTK, bandeja) también deja su rastro
        faulthandler.enable(os.fdopen(os.open(sistema.REGISTRO, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a"))
    except OSError:
        pass
    ls = LocalSend(motor.cfg["localsend"], motor.guardar)
    conecta = Conecta(motor.cfg["internet"], motor.guardar, ls)
    app = servidor.App(motor, ls, conecta)
    try:
        srv = servidor.crear(app, PUERTO)
    except OSError:   # otra instancia ganó la carrera… o el puerto es de otro programa
        for _ in range(10):
            if nidus_en_marcha():
                if not segundo_plano:
                    abrir_ventana()
                return
            time.sleep(0.5)
        return avisar("Nidus no puede abrirse", f"Otro programa está usando el puerto {PUERTO} de este PC. Ciérralo y abre Nidus otra vez.")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def apagado(*_):   # el sistema cierra la sesión o se apaga: guardar hasta cuándo estaba todo al día
        signal.signal(signal.SIGTERM, signal.SIG_IGN)   # el aviso llega dos veces: del sistema y del proceso padre
        try:
            motor.cerrar_sesion()
        finally:
            sistema.cerrar_motores()
            os._exit(0)
    signal.signal(signal.SIGTERM, apagado)

    def terminar():
        for paso in (app.quitar_icono, app.movil.apagar, app.escritorio.detener, app.chat.detener, conecta.detener, ls.detener,
                     motor.detener, srv.shutdown, sistema.cerrar_motores):
            try:
                paso()
            except Exception as e:   # si falla uno, los demás también se cierran (y el proceso padre no lo reabre)
                sistema.registrar("al salir", e)
        os._exit(0)
    app.terminar = lambda: threading.Timer(0.3, terminar).start()      # después de contestar a quien lo pide
    hup = getattr(signal, "SIGHUP", None)
    if hup and signal.getsignal(hup) is not signal.SIG_IGN:   # respetar el nohup de los lanzadores
        signal.signal(hup, apagado)
    motor.iniciar(espera_arranque=180 if segundo_plano else 60)
    threading.Thread(target=ls.iniciar, daemon=True).start()
    threading.Thread(target=conecta.iniciar, daemon=True).start()
    app.escritorio.avisar = lambda: abrir_ventana("escritorio")   # alguien pide entrar: que se vea aunque Nidus esté en la bandeja
    app.chat.iniciar()
    app.movil.iniciar()
    sistema.instalar_menu_linux()
    sistema.renovar_autoarranque()
    if not motor.cfg.get("autoarranque_configurado"):   # primera vez: un único arranque con el sistema
        sistema.fijar_autoarranque(True)
        motor.cfg["autoarranque_configurado"] = True
        motor.guardar()
    if not segundo_plano:
        abrir_ventana()
    try:
        bandeja(motor, app)
    finally:
        terminar()


if __name__ == "__main__":
    sys.exit(main())
