#!/usr/bin/env python3
"""Hace android/nidus.apk con el SDK de Android ya instalado (sin Gradle ni bibliotecas) y lo firma.

    python3 herramientas/apk.py            solo si han cambiado las fuentes de android/
    python3 herramientas/apk.py --prueba   en $TMPDIR, depurable, para el emulador: no toca android/

La clave de firma vive fuera del proyecto, en ~/.config/nidus (0600). Si se pierde, Android no admite la versión nueva encima de la
vieja: hay que desinstalar la app e instalarla otra vez."""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ANDROID, APK, FICHA = RAIZ / "android", RAIZ / "android" / "nidus.apk", RAIZ / "android" / "apk.json"
SDK = Path(os.environ.get("ANDROID_HOME") or Path.home() / "Android" / "Sdk")
LLAVES = Path.home() / ".config" / "nidus"
MINIMO, OBJETIVO = "29", "36"


def fuentes():
    """Resumen de lo que entra en la app: así una prueba nota si el APK se quedó viejo."""
    h = hashlib.sha256()
    for f in sorted([ANDROID / "AndroidManifest.xml", *ANDROID.glob("res/**/*.xml"), *ANDROID.glob("src/**/*.java")]):
        h.update(f"{f.relative_to(ANDROID).as_posix()}\0".encode() + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def firma():
    """(almacén, archivo con su contraseña). Se crean una sola vez."""
    almacen, clave = LLAVES / "android.p12", LLAVES / "android.clave"
    if not almacen.exists():
        LLAVES.mkdir(parents=True, exist_ok=True)
        LLAVES.chmod(0o700)
        if not clave.exists():
            with open(os.open(clave, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(secrets.token_urlsafe(32))
        subprocess.run(["keytool", "-genkeypair", "-keystore", almacen, "-storetype", "PKCS12", "-storepass:file", clave, "-alias", "nidus", "-keyalg", "RSA",
                        "-keysize", "4096", "-validity", "10950", "-dname", "CN=Nidus, O=Qhero"], check=True, capture_output=True)
        almacen.chmod(0o600)
        print(f"Clave de firma nueva en {LLAVES}: guárdala, sin ella no se puede actualizar la app instalada.")
    return almacen, clave


def hacer(destino, version, prueba=False):
    try:
        h = max((SDK / "build-tools").iterdir(), key=lambda d: [int(x) if x.isdigit() else 0 for x in d.name.split(".")])
        base = max((SDK / "platforms").glob("android-*"), key=lambda d: d.name) / "android.jar"
    except (OSError, ValueError):
        sys.exit(f"No encuentro el SDK de Android en {SDK} (pon ANDROID_HOME).")
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)

        def ya(*orden):
            r = subprocess.run([str(x) for x in orden], capture_output=True, text=True)
            if r.returncode:
                sys.exit(f"{Path(str(orden[0])).name}: {(r.stdout + r.stderr)[-6000:]}")
        for d in ("gen", "clases", "dex"):
            (t / d).mkdir()
        ya(h / "aapt2", "compile", "--dir", ANDROID / "res", "-o", t / "res.zip")
        ya(h / "aapt2", "link", "-I", base, "--manifest", ANDROID / "AndroidManifest.xml", "--java", t / "gen", "-o", t / "base.apk", "--min-sdk-version", MINIMO,
           "--target-sdk-version", OBJETIVO, "--version-code", version, "--version-name", f"1.{version}", *(["--debug-mode"] if prueba else []), t / "res.zip")
        ya("javac", "-nowarn", "-encoding", "UTF-8", "-source", "8", "-target", "8", "-Xlint:-options", "-bootclasspath", f"{base}{os.pathsep}{h / 'core-lambda-stubs.jar'}",
           "-d", t / "clases", *sorted(ANDROID.glob("src/**/*.java")), *(t / "gen").rglob("*.java"))
        ya(h / "d8", "--debug" if prueba else "--release", "--min-api", MINIMO, "--lib", base, "--output", t / "dex", *(t / "clases").rglob("*.class"))
        with zipfile.ZipFile(t / "base.apk", "a", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("classes.dex", (2026, 1, 1, 0, 0, 0)), (t / "dex" / "classes.dex").read_bytes(), zipfile.ZIP_DEFLATED)
        ya(h / "zipalign", "-p", "4", t / "base.apk", t / "listo.apk")
        almacen, clave = firma()
        ya(h / "apksigner", "sign", "--ks", almacen, "--ks-pass", f"file:{clave}", "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
           "--v3-signing-enabled", "true", t / "listo.apk")
        ya(h / "apksigner", "verify", "--min-sdk-version", MINIMO, t / "listo.apk")
        shutil.copyfile(t / "listo.apk", destino)


if __name__ == "__main__":
    ficha = json.loads(FICHA.read_text()) if FICHA.exists() else {"version": 0, "fuentes": ""}
    if "--prueba" in sys.argv:
        sale = Path(tempfile.gettempdir()) / "nidus-prueba.apk"
        hacer(sale, ficha["version"] + 1, True)
        print(sale)
    elif ficha["fuentes"] == fuentes() and APK.exists():
        print("La app de Android está al día.")
    else:
        hacer(APK, ficha["version"] + 1)
        FICHA.write_text(json.dumps({"version": ficha["version"] + 1, "fuentes": fuentes()}) + "\n")
        print(f"{APK.relative_to(RAIZ)}: versión 1.{ficha['version'] + 1}, {APK.stat().st_size // 1024} KB")
