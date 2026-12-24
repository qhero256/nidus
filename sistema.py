"""Nidus · integración con el sistema operativo (Linux, Windows, macOS).

Prioridad baja, inicio automático, notificaciones, abrir carpetas e IP local.
Solo biblioteca estándar.
"""
import contextlib
import functools
import hashlib
import html
import io
import json
import os
import platform
import plistlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import idiomas

SO = platform.system()  # "Linux", "Windows" o "Darwin"
WIN = SO == "Windows"
MAC = SO == "Darwin"
APP_DIR = Path(__file__).resolve().parent
NOMBRE_SO = {"Darwin": "Mac"}.get(SO, SO)

# Para que rclone y los procesos hijos no abran ventanas ni compitan con el usuario.
FLAGS_HIJO = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)) if WIN else 0


# ---------------------------------------------------------------- registro de errores
REGISTRO = None            # lo fija nidus.py (datos/errores.log); en las pruebas no se escribe nada
REGISTRO_MAX = 256 * 1024
_registro_lock = threading.Lock()
_registrado = {}           # última vez que se apuntó cada error: uno que se repite no llena el disco


def registrar(origen, error):
    """Apunta un error inesperado (texto o excepción) en datos/errores.log, con tope de tamaño. Nunca falla."""
    if not REGISTRO:
        return
    try:
        texto = "".join(traceback.format_exception(error)) if isinstance(error, BaseException) else str(error)
        ahora = time.time()
        with _registro_lock:
            clave = (origen, texto[-300:])
            if ahora - _registrado.get(clave, 0) < 3600:
                return
            if len(_registrado) > 500:
                _registrado.clear()
            _registrado[clave] = ahora
            f = Path(REGISTRO)
            if f.exists() and f.stat().st_size > REGISTRO_MAX:
                f.write_bytes(f.read_bytes()[-REGISTRO_MAX // 2:])
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8", errors="replace") as s:
                s.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} · {origen}\n{texto.rstrip()[-4000:]}\n\n")
    except Exception:
        pass


def bajar_prioridad():
    """CPU y disco con la prioridad más baja. Se llama al arrancar, antes de crear hilos,
    porque en Linux los hilos y los procesos hijos (rclone) heredan la prioridad."""
    try:
        if WIN:
            import ctypes
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p     # sin esto, el identificador se trunca a 32 bits y falla
            k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            yo = k.GetCurrentProcess()
            k.SetPriorityClass(yo, 0x00004000)   # BELOW_NORMAL_PRIORITY_CLASS
            k.SetPriorityClass(yo, 0x00100000)   # PROCESS_MODE_BACKGROUND_BEGIN: también disco y memoria al mínimo
        else:
            os.nice(10)
            if SO == "Linux" and shutil.which("ionice"):
                subprocess.run(["ionice", "-c3", "-p", str(os.getpid())], check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def comando_hijo(cmd):
    """En macOS, el disco con la prioridad más baja (como ionice en Linux); la red no se frena."""
    if MAC and shutil.which("taskpolicy"):
        return ["taskpolicy", "-d", "throttle"] + cmd
    return cmd


# ---------------------------------------------------------------- ¿está Nidus en marcha en esta carpeta?
EN_MARCHA = "en-marcha"    # en datos/: lo bloquea el proceso padre mientras vive, también si Nidus se cayó y va a reabrirse
CERRARSE = "cerrarse"      # en datos/: pide al proceso padre que no lo reabra


def candado(ruta):
    """Bloquea ese archivo y lo devuelve abierto; None si lo tiene otro proceso. Al morir su dueño, el sistema lo suelta."""
    try:
        f = open(ruta, "ab")
    except OSError:
        return None
    try:
        if WIN:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


# ---------------------------------------------------------------- motores: rclone y dumbpipe no sobreviven a Nidus
MOTORES = None             # lo fija nidus.py (datos/motores.pid); en las pruebas no se escribe nada
_motores, _motores_lock, _motores_cerrados = [], threading.RLock(), False


def lanzar_motor(cmd, **k):
    """Abre un programa que trabaja por su cuenta (rclone, dumbpipe) y apunta su número, para que el proceso padre lo
    cierre si Nidus se cae: si quedara suelto, seguiría copiando a la vez que el siguiente."""
    with _motores_lock:
        if _motores_cerrados:
            raise OSError("Nidus se está cerrando.")
        p = subprocess.Popen(comando_hijo(cmd), creationflags=FLAGS_HIJO, **k)
        _motores[:] = [x for x in _motores if x.poll() is None] + [p]
        if MOTORES:
            try:
                Path(MOTORES).write_text(" ".join(str(x.pid) for x in _motores), encoding="ascii")
            except OSError:
                pass
    return p


def cerrar_motores():
    """Al salir: se cierran todos y ya no se abre ninguno más, aunque otro hilo estuviera a punto de hacerlo."""
    global _motores_cerrados
    with _motores_lock:
        _motores_cerrados = True
        for p in _motores:
            if p.poll() is None:
                p.terminate()


def cerrar_huerfanos():
    """Lo llama el proceso padre cuando Nidus ha terminado, sea como sea."""
    try:
        pids = [int(x) for x in Path(MOTORES).read_text(encoding="ascii").split()]
        os.unlink(MOTORES)
    except (OSError, ValueError, TypeError):
        return
    for pid in pids:
        try:   # el sistema reutiliza los números: solo si sigue siendo uno de los nuestros
            if SO == "Linux":
                nombre = Path(f"/proc/{pid}/comm").read_text(encoding="utf-8", errors="replace")
            else:
                orden = ["tasklist", "/FI", f"PID eq {pid}", "/NH"] if WIN else ["ps", "-p", str(pid), "-o", "comm="]
                nombre = subprocess.run(orden, capture_output=True, text=True, errors="replace", timeout=15,
                                        creationflags=FLAGS_HIJO).stdout
            if re.search("rclone|dumbpipe", nombre, re.I):
                os.kill(pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError):
            pass


def version():
    """«2.0.N»: el archivo VERSION de una copia empaquetada o, en desarrollo, el número de commits."""
    f = APP_DIR / "VERSION"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    try:
        n = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=APP_DIR, capture_output=True, text=True,
                           timeout=5, creationflags=FLAGS_HIJO).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        n = ""
    return f"2.0.{n}" if n else "2.0"


@functools.lru_cache(maxsize=1)
def _sin_proxy():
    import urllib.request
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def abrir_local(req, timeout):
    """Peticiones a este mismo PC: nunca por el proxy del sistema, que recibiría las llaves (o no sabría llegar)."""
    return _sin_proxy().open(req, timeout=timeout)


def se_llega(servidores, espera=5):
    """¿Contesta alguno? Se abre la conexión y se cierra, sin enviar nada."""
    for s in servidores:
        try:
            socket.create_connection((s, 443), espera).close()
            return True
        except OSError:
            pass
    return False


def con_proxy():
    import urllib.request
    return bool({"https", "http", "all"} & set(urllib.request.getproxies()))


def abrir_url(req, timeout):
    """Peticiones a internet. El Python de python.org para Mac viene sin certificados raíz: se usan los del sistema."""
    import urllib.request
    if not MAC:
        return urllib.request.urlopen(req, timeout=timeout)
    import ssl
    contexto = ssl.create_default_context()
    if not contexto.cert_store_stats()["x509_ca"] and os.path.exists("/etc/ssl/cert.pem"):
        contexto.load_verify_locations("/etc/ssl/cert.pem")
    return urllib.request.urlopen(req, timeout=timeout, context=contexto)


def descargar(url, timeout=120, sha256=""):
    """Descarga identificándose como Nidus: algunos servidores (p. ej. el de rclone) rechazan a «Python-urllib».
    Con `sha256`, lo que no sea exactamente ese archivo se rechaza."""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": f"Nidus/{version()} (copia de seguridad; +https://rclone.org)"})
    with abrir_url(req, timeout) as r:
        datos = r.read()
    if sha256 and hashlib.sha256(datos).hexdigest() != sha256:
        raise RuntimeError(f"lo descargado de {url.split('/')[2]} no es el archivo oficial esperado (la suma no coincide); no se ha instalado")
    return datos


# ---------------------------------------------------------------- programas propios (rclone, dumbpipe) en bin/
if WIN:
    CUENTA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Nidus"
else:
    CUENTA = Path.home() / ("Library/Application Support/com.nidus.app" if MAC else ".local/share/nidus")


def carpetas_propias(cual):
    """Dónde guarda Nidus lo que baja («bin» o «lib»): en su carpeta y, si desde ahí no se ejecuta (un USB «noexec», un
    NTFS comprimido en Linux) o no se puede escribir, en la cuenta del usuario. Si ya hubo que usarla, va primero."""
    aqui, cuenta = APP_DIR / cual, CUENTA / cual
    return [cuenta, aqui] if cuenta.is_dir() else [aqui, cuenta]


_ARRANCAN = set()


def sin_config():
    """Solo por preguntarle la versión, rclone crea ~/.config/rclone si no se le dice que no.
    En Windows, «NUL» en mayúsculas: con el «nul» de `os.devnull`, rclone se cierra con un error y parecía que no arrancaba."""
    return dict(os.environ, RCLONE_CONFIG="NUL" if WIN else os.devnull)


def arranca(ruta):
    """¿Se ejecuta de verdad desde donde está? Que el archivo exista y esté entero no basta."""
    try:
        sello = str(ruta), os.stat(ruta).st_mtime_ns
        if sello not in _ARRANCAN:
            if subprocess.run([str(ruta), "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=60, creationflags=FLAGS_HIJO, env=sin_config()).returncode:
                return False
            _ARRANCAN.add(sello)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def binario_propio(nombre):
    """(ruta, versión) del programa que Nidus bajó y que aquí se ejecuta, o (None, "")."""
    for carpeta in carpetas_propias("bin"):
        ruta = carpeta / (nombre + (".exe" if WIN else ""))
        if arranca(ruta):
            try:
                return str(ruta), json.loads((carpeta / "versiones.json").read_text(encoding="utf-8")).get(nombre, "")
            except (OSError, ValueError, AttributeError):
                return str(ruta), ""
    return None, ""


def instalar_binario(nombre, version_fija, url, sha256):
    """Baja un .zip o .tar.gz con versión y suma fijadas en el código, y deja solo su ejecutable donde se pueda ejecutar."""
    import tarfile
    import zipfile
    if not sha256:
        raise RuntimeError(f"no hay una versión comprobada de {nombre} para este equipo ({SO} {platform.machine()})")
    datos, fichero = io.BytesIO(descargar(url, 600, sha256)), nombre + (".exe" if WIN else "")
    if url.endswith(".zip"):
        with zipfile.ZipFile(datos) as z:
            contenido = z.read(next(m for m in z.namelist() if m.split("/")[-1] == fichero))
    else:
        with tarfile.open(fileobj=datos) as t:
            contenido = t.extractfile(next(m for m in t.getmembers() if m.isfile() and m.name.split("/")[-1] == fichero)).read()
    fallo = None
    for carpeta in carpetas_propias("bin"):
        destino, nuevo = carpeta / fichero, carpeta / ("nuevo-" + fichero)
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            nuevo.write_bytes(contenido)
            nuevo.chmod(0o755)
            if arranca(nuevo):
                os.replace(nuevo, destino)   # de golpe: nunca queda un ejecutable a medias
                _anotar_version(carpeta / "versiones.json", nombre, version_fija)
                return str(destino)
            fallo = fallo or RuntimeError(f"{nombre} se ha descargado, pero no se ejecuta en este equipo")
        except OSError as e:
            fallo = e
        finally:
            with contextlib.suppress(OSError):
                nuevo.unlink(missing_ok=True)
                carpeta.rmdir()              # solo si se ha quedado vacía
    raise fallo


def _anotar_version(registro, nombre, version_fija):
    try:
        v = json.loads(registro.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        v = {}
    registro.write_text(json.dumps({**v, nombre: version_fija}), encoding="utf-8")


def python_sin_consola():
    exe = Path(sys.executable)
    if WIN and exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        return str(exe.parent / "pythonw.exe")
    return str(exe)


# ---------------------------------------------------------------- inicio automático
_DESKTOP = Path.home() / ".config" / "autostart" / "nidus.desktop"
_PLIST = Path.home() / "Library" / "LaunchAgents" / "com.nidus.app.plist"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _orden_arranque():
    return [python_sin_consola(), str(APP_DIR / "nidus.py"), "--segundo-plano"]


def autoarranque_activo():
    if WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                winreg.QueryValueEx(k, "Nidus")
            return True
        except OSError:
            return False
    return (_PLIST if MAC else _DESKTOP).exists()


def fijar_autoarranque(activar):
    """Una sola entrada «Nidus» por sistema. Se reescribe con la ruta actual (app portable)."""
    cmd = _orden_arranque()
    if WIN:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            if activar:
                winreg.SetValueEx(k, "Nidus", 0, winreg.REG_SZ, " ".join(f'"{c}"' if " " in c else c for c in cmd))
            else:
                try:
                    winreg.DeleteValue(k, "Nidus")
                except OSError:
                    pass
        return activar
    destino = _PLIST if MAC else _DESKTOP
    if not activar:
        destino.unlink(missing_ok=True)
        return False
    destino.parent.mkdir(parents=True, exist_ok=True)
    if MAC:
        args = "".join(f"<string>{html.escape(c)}</string>" for c in cmd)
        destino.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>'
            f"<key>Label</key><string>com.nidus.app</string><key>ProgramArguments</key><array>{args}</array>"
            "<key>RunAtLoad</key><true/><key>ProcessType</key><string>Background</string></dict></plist>\n",
            encoding="utf-8")
    else:
        destino.write_text(_entrada_desktop(cmd, autostart=True), encoding="utf-8")
    return True


def _entrada_desktop(cmd, autostart=False):
    exec_ = " ".join(f'"{c}"' for c in cmd)
    extra = "X-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=30\n" if autostart else ""
    return ("[Desktop Entry]\nType=Application\nName=Nidus\nGenericName=" + idiomas.t("Copia de seguridad en la nube") + "\n"
            "Comment=" + idiomas.t("Copia en vivo de tus carpetas en la nube") + "\n"
            f"Exec={exec_}\nIcon={APP_DIR / 'web' / 'icono.svg'}\nTerminal=false\n"
            f"Categories=Utility;Archiving;\nStartupNotify=false\n{extra}")


def instalar_menu_linux():
    """Acceso en el menú de aplicaciones de Linux. Se reescribe solo si la ruta cambió."""
    if SO != "Linux":
        return
    f = Path.home() / ".local" / "share" / "applications" / "nidus.desktop"
    contenido = _entrada_desktop([python_sin_consola(), str(APP_DIR / "nidus.py")])
    try:
        if not f.exists() or f.read_text(encoding="utf-8") != contenido:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(contenido, encoding="utf-8")
    except OSError:
        pass


def renovar_autoarranque():
    """La app es portable: si su carpeta se movió, la entrada de inicio apunta a donde ya no está y Nidus no se abriría solo."""
    try:
        if WIN:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                puesta = winreg.QueryValueEx(k, "Nidus")[0]
        else:
            puesta = html.unescape((_PLIST if MAC else _DESKTOP).read_text(encoding="utf-8"))
        if str(APP_DIR / "nidus.py") not in puesta:
            fijar_autoarranque(True)
    except OSError:   # no se inicia con el sistema: nada que renovar
        pass


# ---------------------------------------------------------------- utilidades
def notificar(titulo, mensaje, ajeno=False):
    """Notificación del escritorio. Solo para cosas importantes: Nidus debe pasar desapercibido.
    «ajeno»: el mensaje lo escribió otra persona, y va tal cual."""
    titulo, mensaje = idiomas.t(titulo), mensaje if ajeno else idiomas.t(mensaje)
    try:
        if WIN:
            # El texto puede venir de otro equipo (alias, mensaje): va en variables de entorno, nunca dentro de la
            # orden. PowerShell también cierra comillas con ’ ‘ ‚ ‛, así que escapar solo «'» permitía ejecutar código.
            ps = ("Add-Type -AssemblyName System.Windows.Forms; $n=New-Object System.Windows.Forms.NotifyIcon;"
                  "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
                  "$n.ShowBalloonTip(6000,$env:NIDUS_TITULO,$env:NIDUS_MENSAJE,[System.Windows.Forms.ToolTipIcon]::Info);"
                  "Start-Sleep 7;$n.Dispose()")
            env = dict(os.environ, NIDUS_TITULO=titulo.replace("\0", ""), NIDUS_MENSAJE=mensaje.replace("\0", ""))
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], env=env,
                             creationflags=FLAGS_HIJO)
        elif MAC:
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e", f'display notification "{esc(mensaje)}" with title "{esc(titulo)}"'])
        elif shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "Nidus", "-i", str(APP_DIR / "web" / "icono.svg"), "--", titulo, mensaje])
    except Exception:
        pass


def abrir(ruta):
    """Abre una carpeta, archivo o URL con la aplicación predeterminada."""
    try:
        if WIN:
            os.startfile(ruta)  # noqa: S606 - ruta elegida por el usuario
        else:
            subprocess.Popen(["open" if MAC else "xdg-open", str(ruta)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def ip_local():
    """IP de este equipo en la red local (no envía ningún paquete)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def raices():
    """Discos y carpetas de inicio para el explorador."""
    casa = Path.home()
    out = [{"nombre": idiomas.t("Carpeta personal"), "ruta": str(casa)}]
    for n in ("Escritorio", "Desktop", "Documentos", "Documents", "Imágenes", "Pictures", "Descargas", "Downloads"):
        if (casa / n).is_dir():
            out.append({"nombre": n, "ruta": str(casa / n)})
    if WIN:
        out += [{"nombre": idiomas.t(f"Disco {l}:"), "ruta": f"{l}:\\"} for l in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{l}:\\")]
    else:
        bases = [Path("/Volumes")] if MAC else [Path("/media") / casa.name, Path("/run/media") / casa.name, Path("/mnt")]
        for b in bases:
            try:
                out += [{"nombre": d.name, "ruta": str(d)} for d in sorted(b.iterdir()) if d.is_dir()]
            except OSError:
                pass
        out.append({"nombre": idiomas.t("Todo el sistema"), "ruta": "/"})
    return out


def identidad(disp):
    """Lo que distingue a un disco de otro que esté en el mismo sitio («» si no se sabe)."""
    return disp.get("uuid") or disp.get("volumen") or ""


@functools.lru_cache(maxsize=64)
def _uuid_mac(punto, _sello):
    r = subprocess.run(["diskutil", "info", "-plist", punto], capture_output=True, timeout=20)
    return plistlib.loads(r.stdout).get("VolumeUUID", "") if r.returncode == 0 else ""


def _volumen(ruta):
    """Windows y macOS: la unidad que contiene la ruta y su número de serie. {} si es la del sistema."""
    ruta = os.path.realpath(ruta)
    if WIN:
        import ctypes
        raiz, n = os.path.splitdrive(ruta)[0] + "\\", ctypes.c_uint32()
        if raiz[:2].upper() == os.environ.get("SystemDrive", "C:").upper():
            return {}
        ok = ctypes.windll.kernel32.GetVolumeInformationW(raiz, None, 0, ctypes.byref(n), None, None, None, 0)
        return {"punto": raiz, "volumen": f"{n.value:08X}"} if ok else {}
    while not os.path.ismount(ruta):
        ruta = os.path.dirname(ruta)
    if not ruta.startswith("/Volumes/"):
        return {}
    s = os.stat(ruta)
    uuid = _uuid_mac(ruta, (s.st_dev, getattr(s, "st_birthtime", 0)))
    return {"punto": ruta, "volumen": uuid} if uuid else {}


def dispositivo_de(ruta):
    """Disco que contiene la ruta: dónde está montado y cuál es (`identidad`), para no confundirlo con otro que ocupe su sitio y,
    en Linux, volver a montarlo. {} si es el del sistema o no se sabe."""
    if SO != "Linux":
        try:
            return _volumen(ruta)
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            return {}
    ruta, mejor = os.path.realpath(ruta), None
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
            for linea in f:
                partes = linea.split()
                punto = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), partes[4])
                fuente = partes[partes.index("-") + 2]
                if (ruta == punto or ruta.startswith(punto.rstrip("/") + "/")) and (not mejor or len(punto) > len(mejor[0])):
                    mejor = (punto, fuente)
        if not mejor or mejor[0] == "/" or not mejor[1].startswith("/dev/"):
            return {}
        real = os.path.realpath(mejor[1])
        uuid = next((u.name for u in Path("/dev/disk/by-uuid").iterdir() if os.path.realpath(u) == real), "")
        return {"punto": mejor[0], "uuid": uuid} if uuid else {}
    except (OSError, ValueError, IndexError):
        return {}


def montajes_en(ruta):
    """Discos (también los de red) montados DENTRO de una carpeta, como rutas relativas con «/». Linux; en otros, []."""
    if SO != "Linux":
        return []
    raiz, out = os.path.realpath(ruta).rstrip("/") + "/", set()
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
            for linea in f:
                partes = linea.split()
                punto = re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), partes[4])
                fuente = partes[partes.index("-") + 2]
                if punto.startswith(raiz) and (":" in fuente or fuente.startswith(("/dev/", "//"))) and not fuente.startswith("/dev/loop"):
                    out.add(punto[len(raiz):])
    except (OSError, ValueError, IndexError):
        pass
    return sorted(out)


def montar(disp, interactivo=False):
    """Intenta montar el disco. Sin interacción no pide contraseña (solo funciona si el sistema lo permite)."""
    if SO != "Linux" or not disp.get("uuid") or not shutil.which("udisksctl"):
        return False
    dev = f"/dev/disk/by-uuid/{disp['uuid']}"
    if not os.path.exists(dev):
        return False   # desenchufado: hay que esperar a que lo conecten
    cmd = ["udisksctl", "mount", "-b", dev] + ([] if interactivo else ["--no-user-interaction"])
    try:
        return subprocess.run(cmd, capture_output=True, timeout=300 if interactivo else 30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def carpeta_descargas():
    casa = Path.home()
    for n in ("Descargas", "Downloads"):
        if (casa / n).is_dir():
            return casa / n
    return casa
