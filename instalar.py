"""Instalar, poner al día y quitar Nidus: lo mismo en los tres sistemas, y sin dejar rastro.

    nidus.py --instalar CARPETA     copia Nidus a CARPETA; si ya estaba, lo pone al día (lo usan install.sh e install.ps1)
    nidus.py --cerrar               cierra el Nidus de esta carpeta
    nidus.py --desinstalar [--si]   quita Nidus de esta carpeta y todo lo que puso fuera de ella

Reglas: solo se borra lo que creó Nidus, y nada mientras siga en marcha. Nunca se toca lo que hay en la nube, lo recibido
de otros equipos, la configuración de rclone que ya tenía el PC ni una carpeta de código (con .git).
"""
import configparser
import html
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import sistema

APP_DIR = sistema.APP_DIR
PANEL = "http://127.0.0.1:8766/api/"
LISTA = "ARCHIVOS.txt"                       # lo que forma parte del programa; la escribe herramientas/empaquetar.py
DEL_USO = ("datos", "lib", "bin")            # lo que Nidus crea al usarlo
MARCA_PYTHON = Path("lib") / "python-de-nidus.txt"     # la deja instalar_python.ps1: versión del Python que puso Nidus
SYSCTL = Path("/etc/sysctl.d/90-nidus.conf")
_CLAVE_APPS = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
# Hasta la 2.0.5 la ventana de Linux guardaba esto en ~/.local/share/nidus y ~/.cache/nidus; ahora no escribe nada
_DE_LA_VENTANA = ("hsts-storage.sqlite", "mediakeys", "storage", "CacheStorage", "WebKitCache", "cookies", "databases",
                  "localstorage", "serviceworkers", "deviceidhashsalts", "itp")


def _en_espanol():
    if sistema.WIN:
        import ctypes
        return ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x0A
    idioma = next((v for v in (os.environ.get(k) for k in ("LC_ALL", "LC_MESSAGES", "LANG")) if v), "")
    if sistema.MAC and idioma[:2] in ("", "C", "C."):
        try:
            idioma = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            pass
    return idioma[:2].lower() == "es"


def T(es, en):
    return es if _en_espanol() else en


def decir(es, en):
    print(T(es, en), flush=True)


def lista(carpeta):
    """Los archivos del programa en esa carpeta. Vacía si no es una copia empaquetada (o es de antes de la 2.0.6)."""
    try:
        rutas = (Path(carpeta) / LISTA).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    # `anchor` y no `is_absolute`: para Windows «/etc/x» o «C:x» no son absolutas, pero sí se salen de la carpeta
    return [r for r in rutas if r and not Path(r).anchor and ".." not in Path(r).parts and Path(r).parts[0] not in DEL_USO]


# ---------------------------------------------------------------- cerrar
def cerrar(carpeta, espera=40):
    """True si el Nidus de esa carpeta ya no está en marcha. Si hay otro, de otra carpeta, no se toca."""
    datos, fin, pid = Path(carpeta) / "datos", time.monotonic() + espera, 0
    abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while datos.is_dir():      # sin ella, nunca se ha usado
        try:
            llave = "" if pid else str(json.loads((datos / "config.json").read_text(encoding="utf-8"))["panel"])
        except (OSError, ValueError, KeyError, TypeError):
            llave = ""
        try:
            if llave:
                with abridor.open(urllib.request.Request(PANEL + "salir", b"{}", {"X-Nidus": llave}), timeout=20) as r:
                    pid = int(json.load(r).get("pid") or 0)
        except urllib.error.HTTPError as e:
            if e.code != 403:      # 403: contesta otro Nidus; 404: es este, de una versión que no sabía cerrarse así
                return False
        except (urllib.error.URLError, OSError) as e:
            if not isinstance(getattr(e, "reason", e), ConnectionRefusedError):
                return False
        except ValueError:
            return False
        # Nadie contesta, pero puede estar abriéndose, o recién caído y a punto de reabrirse: el candado lo dice
        libre = sistema.candado(datos / sistema.EN_MARCHA)
        if libre:
            libre.close()
            if not (pid and _vivo(pid)):
                return True
        if time.monotonic() > fin:
            return False
        if not libre and not pid:
            (datos / sistema.CERRARSE).touch()
        time.sleep(0.3)
    return True


def _contesta():
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex(("127.0.0.1", 8766)) == 0


def _vivo(pid):
    if sistema.WIN:
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x100000, False, pid)         # SYNCHRONIZE
        if not h:
            return False
        h = ctypes.c_void_p(h)
        r = k.WaitForSingleObject(h, 0)
        k.CloseHandle(h)
        return r == 0x102                               # WAIT_TIMEOUT: sigue
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


NO_SE_CIERRA = ("Nidus sigue abierto y no se pudo cerrar. Ciérralo desde su icono («Salir de Nidus») y repite la orden. No se ha cambiado nada.",
                "Nidus is still open and could not be closed. Close it from its tray icon («Salir de Nidus») and run this again. Nothing was changed.")


# ---------------------------------------------------------------- instalar y poner al día
def instalar(destino):
    destino = Path(os.path.expanduser(destino)).resolve()      # sin enlaces, como APP_DIR: así, al quitarlo, reconoce lo suyo
    nuevos = lista(APP_DIR)
    if not nuevos:
        decir("Esta carpeta no es una copia de Nidus lista para instalar.", "This folder is not a Nidus package.")
        return 1
    if destino == APP_DIR or destino in APP_DIR.parents or (destino / ".git").exists():
        decir("Elige otra carpeta para instalar Nidus.", "Choose another folder to install Nidus.")
        return 1
    if destino.exists() and not destino.is_dir() or destino.is_dir() and any(destino.iterdir()) and not lista(destino):
        decir(f"{destino} ya existe y no es Nidus: no se toca.", f"{destino} already exists and is not Nidus: left alone.")
        return 1
    viejos = lista(destino)
    if not cerrar(destino):
        decir(*NO_SE_CIERRA)
        return 1
    # La lista, primero y con lo viejo y lo nuevo: si algo se corta a medias, desinstalar o repetir sabe qué hay
    _escribir(destino / LISTA, "\n".join(dict.fromkeys(nuevos + viejos)).encode() + b"\n")
    for rel in nuevos:
        if rel != LISTA:
            origen = APP_DIR / rel
            _escribir(destino / rel, origen.read_bytes(), origen.stat().st_mode & 0o777)
    for rel in set(viejos) - set(nuevos):
        _borrar(destino / rel)
    _vaciar_carpetas(destino, viejos)
    _escribir(destino / LISTA, (APP_DIR / LISTA).read_bytes())
    if (APP_DIR / MARCA_PYTHON).exists():
        _escribir(destino / MARCA_PYTHON, (APP_DIR / MARCA_PYTHON).read_bytes())
    try:
        if sistema.WIN:
            _accesos_windows(destino)
        elif sistema.MAC:
            _app_mac(destino)
    except (OSError, subprocess.SubprocessError) as e:
        decir(f"Aviso: Nidus quedó instalado, pero sin su acceso directo ({e}).", f"Note: Nidus is installed, but without its shortcut ({e}).")
    decir(f"Nidus {(destino / 'VERSION').read_text(encoding='utf-8').strip()} está en {destino}",
          f"Nidus {(destino / 'VERSION').read_text(encoding='utf-8').strip()} is in {destino}")
    return 0


def _escribir(ruta, datos, modo=0o644):
    """De golpe, y solo si cambia: un corte no deja un archivo a medias."""
    if ruta.is_file() and not ruta.is_symlink() and ruta.read_bytes() == datos:
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo = ruta.with_name(ruta.name + ".nuevo")
    nuevo.write_bytes(datos)
    nuevo.chmod(modo)
    os.replace(nuevo, ruta)


def _menu_inicio():
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Nidus.lnk"


def _accesos_windows(destino):
    """Nidus en el menú Inicio y en «Aplicaciones instaladas», desde donde también se desinstala."""
    import winreg
    icono = destino / "web" / "icono.ico"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _CLAVE_APPS + r"\Nidus") as k:
        for nombre, valor in (("DisplayName", "Nidus"), ("DisplayVersion", (destino / "VERSION").read_text(encoding="utf-8").strip()),
                              ("Publisher", "Qhero"), ("URLInfoAbout", "https://qhero.net"), ("DisplayIcon", str(icono)),
                              ("InstallLocation", str(destino)), ("UninstallString", f'cmd.exe /c ""{destino / "Nidus.bat"}" --desinstalar"')):
            winreg.SetValueEx(k, nombre, 0, winreg.REG_SZ, valor)
        for nombre in ("NoModify", "NoRepair"):
            winreg.SetValueEx(k, nombre, 0, winreg.REG_DWORD, 1)
    # Las rutas van en variables de entorno, nunca dentro de la orden
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:NIDUS_LNK);$s.TargetPath=$env:NIDUS_EXE;"
          "$s.Arguments=$env:NIDUS_ARGS;$s.WorkingDirectory=$env:NIDUS_DIR;$s.IconLocation=$env:NIDUS_ICO;$s.Save()")
    env = dict(os.environ, NIDUS_LNK=str(_menu_inicio()), NIDUS_EXE=sistema.python_sin_consola(),
               NIDUS_ARGS=f'"{destino / "nidus.py"}"', NIDUS_DIR=str(destino), NIDUS_ICO=str(icono))
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True, timeout=60, creationflags=sistema.FLAGS_HIJO)


def _app():
    return Path.home() / "Applications" / "Nidus.app"


def _app_mac(destino):
    """Nidus en el Launchpad y en Spotlight: una app mínima que abre el lanzador."""
    dentro = _app() / "Contents"
    _escribir(dentro / "Info.plist", (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict>'
        "<key>CFBundleName</key><string>Nidus</string><key>CFBundleIdentifier</key><string>net.qhero.nidus</string>"
        "<key>CFBundleExecutable</key><string>nidus</string><key>CFBundlePackageType</key><string>APPL</string>"
        f"<key>CFBundleShortVersionString</key><string>{html.escape((destino / 'VERSION').read_text(encoding='utf-8').strip())}</string>"
        "<key>CFBundleIconFile</key><string>icono</string></dict></plist>\n").encode())
    _escribir(dentro / "MacOS" / "nidus", f"#!/bin/sh\nexec /bin/bash {shlex.quote(str(destino / 'Nidus.command'))}\n".encode(), 0o755)
    if (destino / "web" / "icono.icns").exists():
        _escribir(dentro / "Resources" / "icono.icns", (destino / "web" / "icono.icns").read_bytes())


# ---------------------------------------------------------------- desinstalar
def _apunta_aqui(archivo):
    """¿Esa entrada (menú, arranque) abre el Nidus de esta carpeta? Si es de otro Nidus, no se toca."""
    try:
        datos = Path(archivo).read_bytes()
    except OSError:
        return False
    aqui = str(APP_DIR / "nidus.py")
    return any(a in datos for a in (os.fsencode(aqui), html.escape(aqui).encode("utf-8", "surrogateescape"), aqui.encode("utf-16-le", "surrogatepass")))


def _menu_linux():
    return Path.home() / ".local" / "share" / "applications" / "nidus.desktop"


def _valor(clave, nombre):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, clave) as k:
            return str(winreg.QueryValueEx(k, nombre)[0])
    except OSError:
        return ""


def _python_de_nidus():
    """(versión, orden que lo desinstala) si lo instaló Nidus y sigue ahí; si no, None."""
    if not sistema.WIN:
        return None
    import winreg
    try:
        version = (APP_DIR / MARCA_PYTHON).read_text(encoding="utf-8-sig").strip()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CLAVE_APPS) as raiz:
            for i in range(winreg.QueryInfoKey(raiz)[0]):
                clave = _CLAVE_APPS + "\\" + winreg.EnumKey(raiz, i)
                orden = _valor(clave, "QuietUninstallString")
                if re.fullmatch(r"\d+\.\d+\.\d+", version) and orden and _valor(clave, "DisplayName").startswith(f"Python {version} ("):
                    return version, orden
    except OSError:
        pass
    return None


def _guardar_claves_cifradas():
    """Sin su clave, una copia cifrada no la abre nadie: si solo la tiene esta carpeta, se deja una copia fuera."""
    origen = APP_DIR / "datos" / "rclone.conf"
    if not origen.exists():
        return None
    texto = origen.read_text(encoding="utf-8", errors="surrogateescape")
    conf, solo = (configparser.RawConfigParser(strict=False, interpolation=None) for _ in "ab")
    conf.optionxform = solo.optionxform = str
    try:
        conf.read_string(texto)
        cifradas = [s for s in conf.sections() if conf.get(s, "type", fallback="") == "crypt"]
        if not cifradas:
            return None
        for s in cifradas:
            solo[s] = dict(conf[s])
    except configparser.Error:
        solo = None              # rclone.conf con contraseña propia: se guarda tal cual
    destino, n = Path.home() / "nidus-claves-de-la-nube-cifrada.conf", 1
    while destino.exists():
        n += 1
        destino = destino.with_name(f"nidus-claves-de-la-nube-cifrada-{n}.conf")
    with os.fdopen(os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", errors="surrogateescape") as f:
        solo.write(f) if solo else f.write(texto)
    return destino


def _quitar_python(version, orden):
    """Desinstala el Python que puso Nidus cuando este mismo haya terminado, y borra lo que su desinstalador deja: el registro
    de lo que hizo (se le dice dónde), sus carpetas, ya vacías (`rmdir` a secas: si hay algo dentro, no se borran), y sus claves
    del registro (solo si ese Python ya no está, y las de arriba solo si no tienen nada)."""
    corta = ".".join(version.split(".")[:2])
    suya, clave = "Python" + corta.replace(".", ""), r"HKCU\Software\Python"
    vacias = " ".join(rf'"%NIDUS_PYTHON%\{suya}{cual}{r}"' for cual in ("", "-32", "-arm64") for r in (r"\Lib\site-packages", r"\Lib", ""))
    temporal = Path(tempfile.gettempdir()) / f"nidus-python-{os.getpid()}"
    subprocess.Popen(f'cmd.exe /d /c "ping -n 6 127.0.0.1 >nul & mkdir "%NIDUS_TMP%" & start "" /wait {orden} /log "%NIDUS_TMP%\\log.txt" & '
                     f'rmdir /s /q "%NIDUS_TMP%" & (for %d in ({vacias} "%NIDUS_PYTHON%") do @rmdir %d 2>nul) & '
                     rf'(for %v in ({corta} {corta}-32 {corta}-arm64) do @reg query {clave}\PythonCore\%v\InstallPath >nul 2>nul || '
                     rf'reg delete {clave}\PythonCore\%v /f >nul 2>nul) & '
                     rf'(for %k in ({clave}\PythonCore {clave}) do @reg query %k 2>nul | findstr HKEY >nul || reg delete %k /f >nul 2>nul)"',
                     cwd=str(Path.home()),
                     env={**os.environ, "NIDUS_TMP": str(temporal), "NIDUS_PYTHON": str(sistema.CUENTA.parent / "Programs" / "Python")},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=sistema.FLAGS_HIJO | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def _olvidar_en_windows():
    """Windows apunta por su cuenta los accesos directos y lo que arranca con el PC, y no lo borra al quitarlos."""
    import winreg
    aqui, otro = str(APP_DIR / "nidus.py").lower(), _valor(sistema._RUN_KEY, "Nidus")
    for clave in (r"UFH\SHC", "RunNotification", r"Explorer\StartupApproved\Run"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\{clave}", 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                for nombre, valor in [winreg.EnumValue(k, i)[:2] for i in range(winreg.QueryInfoKey(k)[1])]:
                    if (nombre in ("Nidus", "StartupTNotiNidus") and not otro) or (isinstance(valor, list) and aqui in "\n".join(valor).lower()):
                        winreg.DeleteValue(k, nombre)
        except OSError:
            pass


def _borrar(ruta):
    """True si ya no está. En Windows un programa que acaba de cerrarse aún retiene sus archivos unos segundos."""
    for intento in range(20 if sistema.WIN else 2):
        try:
            if ruta.is_dir() and not ruta.is_symlink():
                shutil.rmtree(ruta)
            else:
                ruta.unlink(missing_ok=True)      # de un enlace, solo el enlace
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.5)
    return False


def _borrar_vacia(carpeta):
    """Como `_borrar`, pero nunca se lleva nada que esté dentro."""
    for intento in range(4 if sistema.WIN else 2):
        try:
            carpeta.rmdir()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.5)
    return False


def _borrar_luego(carpeta):
    """Windows: `Nidus.bat` sigue «ahí», ya borrado, hasta que se cierra la ventana que lo ejecuta. Otra orden espera a que
    acabe y quita la carpeta (`rmdir` a secas: solo si está vacía). La ruta va en el entorno, no dentro de la orden."""
    if not sistema.WIN:
        return False
    try:
        subprocess.Popen('cmd.exe /d /c "for /l %i in (1,1,150) do @if exist "%NIDUS_QUITAR%" (ping -n 3 127.0.0.1 >nul & '
                         'rmdir "%NIDUS_QUITAR%" 2>nul)"', env={**os.environ, "NIDUS_QUITAR": str(carpeta)}, cwd=Path.home(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return False
    decir("Su carpeta, ya vacía, se borra sola al cerrar esta ventana.", "Its folder, now empty, goes away when you close this window.")
    return True


def _vaciar_carpetas(base, rutas):
    """Quita las carpetas de esos archivos que se hayan quedado vacías."""
    carpetas = {base.joinpath(*Path(r).parts[:n]) for r in rutas for n in range(1, len(Path(r).parts))}
    for c in sorted(carpetas, key=lambda c: -len(c.parts)):
        try:
            c.rmdir()
        except OSError:
            pass


def _preguntar(es, en):
    try:
        return input(T(es + " [s/N] ", en + " [y/N] ")).strip().lower() in ("s", "si", "sí", "y", "yes")
    except EOFError:
        print()
        return False


def desinstalar(sin_preguntar=False):
    if getattr(os, "geteuid", lambda: 1)() == 0:
        decir("Ejecútalo con tu usuario, no como administrador (root).", "Run this as your own user, not as root.")
        return 1
    codigo = (APP_DIR / ".git").exists() or not lista(APP_DIR)
    decir(f"Se va a quitar Nidus de {APP_DIR}, con sus ajustes, las nubes conectadas, los contactos y el historial del chat.\n"
          "Se queda: todo lo que ya subiste a la nube, tus archivos y lo que recibiste de otros equipos.",
          f"This removes Nidus from {APP_DIR}, with its settings, connected clouds, contacts and chat history.\n"
          "It keeps: everything already in your cloud, your files, and whatever you received from other computers.")
    if not sin_preguntar and not _preguntar("¿Quitar Nidus?", "Remove Nidus?"):
        decir("No se ha cambiado nada.", "Nothing was changed.")
        return 1
    python = _python_de_nidus()
    if python and not sin_preguntar and not _preguntar(
            f"Nidus instaló Python {python[0]} en este PC. ¿Quitarlo también? (No, si lo usa otro programa)",
            f"Nidus installed Python {python[0]} on this PC. Remove it too? (No, if another program uses it)"):
        python = None
    if not cerrar(APP_DIR):
        decir(*NO_SE_CIERRA)
        return 1
    if sistema.SO == "Linux" and not _contesta():      # la ventana es otro proceso; si contesta otro Nidus, es la suya
        try:
            subprocess.run([sys.executable, "-B", str(APP_DIR / "nidus.py"), "--ventana", "cerrar"], timeout=20,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass      # se queda abierta, diciendo que Nidus no responde
    claves = None if codigo else _guardar_claves_cifradas()      # si no se puede guardar, se para aquí: aún está todo
    quedan = [str(r) for r in _quitar_de_fuera() if r]
    if codigo:
        decir(f"Nidus ya no arranca solo ni está en el menú. Esta carpeta es de código, así que se queda: bórrala tú si ya no la quieres ({APP_DIR}).",
              f"Nidus no longer starts by itself and is out of your menu. This is a source folder, so it stays: delete it yourself if you want ({APP_DIR}).")
    else:
        quedan += _quitar_carpeta()
    if python:
        _quitar_python(*python)
    if claves:
        decir(f"IMPORTANTE: tu nube cifrada solo se abre con su clave. Queda guardada en {claves}: consérvala en un lugar seguro.",
              f"IMPORTANT: your encrypted cloud can only be opened with its key. It was saved to {claves}: keep it somewhere safe.")
    if quedan:
        decir("Esto no se pudo quitar; bórralo a mano:", "These could not be removed; delete them yourself:")
        print("\n".join("  " + q for q in quedan))
        return 1
    if not codigo:
        decir("Listo: Nidus ya no está en este PC.", "Done: Nidus is gone from this computer.")
    return 0


def _quitar_de_fuera():
    """Lo que Nidus puso fuera de su carpeta. Devuelve lo que no se pudo quitar."""
    if sistema.WIN:
        import winreg
        aqui = str(APP_DIR).lower()
        if str(APP_DIR / "nidus.py").lower() in _valor(sistema._RUN_KEY, "Nidus").lower():
            sistema.fijar_autoarranque(False)
        if _valor(_CLAVE_APPS + r"\Nidus", "InstallLocation").lower() == aqui:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _CLAVE_APPS + r"\Nidus")
        if _apunta_aqui(_menu_inicio()) and not _borrar(_menu_inicio()):
            yield _menu_inicio()
        _olvidar_en_windows()
        if not (_valor(_CLAVE_APPS + r"\Nidus", "InstallLocation") or _valor(sistema._RUN_KEY, "Nidus")):
            yield from _quitar_de_la_cuenta()
        return
    entradas = [sistema._PLIST] if sistema.MAC else [sistema._DESKTOP, _menu_linux()]
    ajenas = [e for e in entradas if e.exists() and not _apunta_aqui(e)]
    for e in entradas:
        if _apunta_aqui(e):
            if not _borrar(e):
                yield e
            elif sistema.MAC:
                subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/com.nidus.app"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
            try:
                e.parent.rmdir()      # si la creó Nidus, estará vacía
            except OSError:
                pass
    if sistema.MAC:
        try:
            suya = str(APP_DIR / "Nidus.command") in (_app() / "Contents" / "MacOS" / "nidus").read_text(encoding="utf-8")
        except (OSError, ValueError):
            suya = False
        if suya and not _borrar(_app()):
            yield _app()
    if ajenas or sistema.MAC and _app().exists():      # hay otro Nidus en este PC: lo que comparten es suyo
        return
    yield from _quitar_de_la_cuenta()
    if sistema.MAC:
        return
    for carpeta in (sistema.CUENTA, Path.home() / ".cache" / "nidus"):
        for nombre in _DE_LA_VENTANA:
            _borrar(carpeta / nombre)
        try:
            carpeta.rmdir()
        except FileNotFoundError:
            pass
        except OSError:
            yield carpeta
    if SYSCTL.exists():               # «Ampliar» la vigilancia: lo puso el administrador, lo quita el administrador
        decir("Linux te pedirá la contraseña para quitar el ajuste de carpetas vigiladas.",
              "Linux will ask for your password to remove the watched-folders setting.")
        try:
            subprocess.run(["pkexec", "rm", "-f", "--", str(SYSCTL)], timeout=600)
        except (OSError, subprocess.SubprocessError):
            pass
        if SYSCTL.exists():
            yield f"{SYSCTL}  (sudo rm {SYSCTL})"


def _quitar_de_la_cuenta():
    """Los programas que no se podían ejecutar desde la carpeta de Nidus (sistema.carpetas_propias)."""
    for cual in ("bin", "lib"):
        if not _borrar(sistema.CUENTA / cual):
            yield sistema.CUENTA / cual
    try:
        sistema.CUENTA.rmdir()        # si queda algo dentro, no es de Nidus
    except OSError:
        pass


def _quitar_carpeta():
    """El programa y lo que creó al usarlo. Lo que alguien haya metido en la carpeta por su cuenta se queda."""
    rutas = lista(APP_DIR)
    os.chdir(Path.home())             # Windows no borra la carpeta en la que se está
    quedan = [str(APP_DIR / r) for r in (*DEL_USO, "__pycache__") if not _borrar(APP_DIR / r)]
    # la lista, al final: si algo se resiste, repetir la orden sigue sabiendo qué es de Nidus
    quedan += [str(APP_DIR / r) for r in rutas if r != LISTA and not _borrar(APP_DIR / r)]
    _vaciar_carpetas(APP_DIR, rutas)
    if not quedan:
        _borrar(APP_DIR / LISTA)
        suyos = {Path(r).parts[0] for r in (*rutas, LISTA)}
        if any(p.name not in suyos for p in APP_DIR.iterdir()):
            quedan.append(f"{APP_DIR}  ({T('hay archivos que no son de Nidus', 'it has files that are not from Nidus')})")
        elif not _borrar_vacia(APP_DIR) and not _borrar_luego(APP_DIR):
            quedan.append(f"{APP_DIR}  ({T('está vacía, pero otro programa la tiene abierta', 'it is empty, but another program has it open')})")
    return quedan


def main(args):
    """Lo que piden los lanzadores y los instaladores. None si no es cosa de este módulo."""
    if "--instalar" in args:
        resto = args[args.index("--instalar") + 1:]
        return instalar(resto[0]) if resto else 1
    if "--cerrar" in args:
        if cerrar(APP_DIR):
            return 0
        decir(*NO_SE_CIERRA)
        return 1
    if "--desinstalar" in args or "--uninstall" in args:
        return desinstalar("--si" in args or "--yes" in args)
    return None


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
