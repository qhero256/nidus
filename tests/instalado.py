#!/usr/bin/env python3
"""Instala y quita Nidus en un equipo de verdad (los de GitHub Actions) con las mismas órdenes del README, y mira que no quede nada.

    python3 tests/instalado.py servir          hace los paquetes de esta copia y los ofrece en http://127.0.0.1:8000
    python3 tests/instalado.py antes           apunta lo que hay en la cuenta
    python3 tests/instalado.py abierto         espera a que Nidus esté abierto y con su motor en marcha
    python3 tests/instalado.py despues         falla si ha quedado algo de Nidus: archivos, registro de Windows o procesos
"""
import functools
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

RAIZ, CASA = Path(__file__).resolve().parent.parent, Path.home()
WIN, MAC = os.name == "nt", sys.platform == "darwin"
FICHA = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "cuenta-antes.json"
DESTINO = (Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Nidus" if WIN else CASA / "Library/Application Support/Nidus" if MAC else CASA / ".local/share/nidus-app")
# lo que escriben otros mientras tanto: la propia máquina de GitHub y las cachés del sistema
AJENO = {RAIZ, FICHA.parent, *(CASA / d for d in ("work", "runners", "actions-runner", ".cargo", ".rustup", "Library/Developer"))}


def cuenta():
    """Los archivos de la cuenta, y en Windows también lo suyo del registro."""
    hay = []
    for base in {CASA, Path(tempfile.gettempdir()).resolve()}:
        for d, carpetas, archivos in os.walk(base):
            carpetas[:] = [c for c in carpetas if Path(d) / c not in AJENO]
            hay += [os.path.join(d, x) for x in (*carpetas, *archivos)]
    if WIN:
        r = subprocess.run(["reg", "query", r"HKCU\Software", "/s", "/f", "nidus"], capture_output=True, text=True, errors="replace").stdout
        clave = ""
        for l in r.splitlines():
            clave = l.strip() if l.startswith("HKEY") else clave
            if re.search("nidus", l, re.I) and not re.search("MuiCache|UserAssist|BagMRU|AppCompat", clave, re.I):
                hay.append(f"registro: {clave} · {l.strip()}")
        r = subprocess.run(["reg", "query", r"HKCU\Software\Python", "/s"], capture_output=True, text=True, errors="replace").stdout
        hay += [f"registro: {l.strip()}" for l in r.splitlines() if l.startswith("HKEY")]
    return hay


def procesos():
    orden = ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | % { \"$($_.ProcessId) $($_.CommandLine)\" }"] if WIN else ["ps", "-axo", "pid=,command="]
    r = subprocess.run(orden, capture_output=True, text=True, errors="replace").stdout
    return [l.strip()[:200] for l in r.splitlines() if re.search(r"nidus\.py|[/\\]rclone(\.exe)?\W|dumbpipe", l) and "instalado.py" not in l]


def servir():
    subprocess.run([sys.executable, "-B", "herramientas/empaquetar.py"], cwd=RAIZ, check=True)
    dist = RAIZ / "dist"
    (dist / "SHA256SUMS").write_text("".join(f"{hashlib.sha256(z.read_bytes()).hexdigest()}  {z.name}\n" for z in sorted(dist.glob("*.zip"))), encoding="ascii", newline="\n")
    for f in ("install.sh", "install.ps1"):
        shutil.copyfile(RAIZ / f, dist / f)
    http.server.ThreadingHTTPServer(("127.0.0.1", 8000), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(dist))).serve_forever()


def abierto():
    fin, visto = time.time() + 240, "no responde"
    while time.time() < fin:
        try:
            llave = json.loads((DESTINO / "datos" / "config.json").read_text(encoding="utf-8"))["panel"]
            with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8766/api/estado", headers={"X-Nidus": llave}), timeout=20) as r:
                e = json.load(r)
            visto = f"Nidus {e['version']}, motor {e['motor']['estado']} {e['motor']['version']} {e['motor']['detalle']}"
            if e["motor"]["estado"] == "listo":
                print("Abierto:", visto, "·", *procesos(), sep="\n  ")
                return 0
        except (OSError, ValueError, KeyError) as x:
            visto = f"{type(x).__name__}: {x}"
        time.sleep(2)
    print("No se ha abierto bien:", visto, *procesos(), sep="\n  ")
    with (DESTINO / "datos" / "errores.log").open(encoding="utf-8", errors="replace") as f:
        print(f.read()[-4000:])
    return 1


def despues():
    antes, fin = set(json.loads(FICHA.read_text(encoding="utf-8"))), time.time() + 60
    while True:         # el Python que puso Nidus se quita solo unos segundos después
        nuevo = [x for x in cuenta() if x not in antes]
        suyo = [x for x in nuevo if re.search("nidus|rclone|dumbpipe|localsend|python|webview", x.replace(str(RAIZ), ""), re.I)]
        vivos = procesos()
        if not (suyo or vivos) or time.time() > fin:
            break
        time.sleep(3)
    print(f"{len(nuevo)} archivos nuevos en la cuenta que no son de Nidus:", *nuevo[:40], sep="\n  ")
    print("De Nidus:", *(suyo[:60] or ["nada"]), *vivos, sep="\n  ")
    return int(bool(suyo or vivos or DESTINO.exists()))


if __name__ == "__main__":
    if sys.argv[1] == "antes":
        FICHA.write_text(json.dumps(cuenta()), encoding="utf-8")
    else:
        sys.exit({"servir": servir, "abierto": abierto, "despues": despues}[sys.argv[1]]())
