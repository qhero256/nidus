#!/usr/bin/env python3
"""Genera las carpetas de Nidus para enviar a otras personas, una por sistema, más su .zip:

    dist/Nidus-Linux/    dist/Nidus-Windows/    dist/Nidus-Mac/

Se ejecuta solo después de cada commit (.githooks/post-commit): cada versión nueva las actualiza las tres.
Cada carpeta lleva la app, su lanzador de doble clic, un LÉEME y el número de versión.
Nunca incluye datos/ (tu configuración, tus nubes y tus claves), ni tests, ni documentos internos.
"""
import io
import sys
import time
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import sistema  # noqa: E402

DIST = RAIZ / "dist"
COMUNES = ["nidus.py", "instalar.py", "idiomas.py", "idiomas", "motor.py", "localsend.py", "p2p.py", "directorio.py", "canal.py", "chat.py", "bluetooth.py",
           "escritorio.py", "movil.py", "servidor.py", "sistema.py", "requirements.txt", "LICENSE", "web", "android/nidus.apk", "android/apk.json"]
LEGALES = {"LICENCIA.txt": "web/legal.txt", "LICENCIAS-DE-TERCEROS.txt": "web/licencias.txt"}   # a la vista, junto al lanzador
PROPIO_DEL_USO = {"datos", "lib", "bin"}
EJECUTABLES = (".sh", ".command")
EXTRA = {"Windows": ["Desinstalar.bat", "herramientas_windows"], "Mac": ["Desinstalar.command"]}   # solo en la carpeta de ese sistema
LISTA = "ARCHIVOS.txt"      # qué es de Nidus en su carpeta: con ella, instalar.py pone al día y quita sin tocar lo ajeno
LEEME = {
    "Linux": ("Nidus.sh", """1. Descomprime esta carpeta donde quieras (puede ser un pendrive).
2. Haz doble clic en «Nidus.sh» (si tu escritorio pregunta, elige «Ejecutar»).
   También puedes abrir una terminal en la carpeta y escribir:  ./Nidus.sh
3. La primera vez prepara lo que necesita; después aparece en el menú de aplicaciones.

Necesita Python 3.10 o más nuevo, que viene en casi todos los Linux (si no: sudo apt install python3).""",
              "abre una terminal en esta carpeta y escribe:  ./Nidus.sh --desinstalar"),
    "Windows": ("Nidus.bat", """1. Descomprime la carpeta (no lo abras desde dentro del .zip): clic derecho → «Extraer todo».
2. Haz doble clic en «Nidus.bat».
   Si Windows avisa «Windows protegió su PC», pulsa «Más información» → «Ejecutar de todas formas».
3. Si no tienes Python, Nidus intenta instalarlo solo. Si no puede, descárgalo de python.org
   y luego vuelve a abrir Nidus.bat.""", "haz doble clic en «Desinstalar.bat»."),
    "Mac": ("Nidus.command", """1. Descomprime la carpeta.
2. Haz doble clic en «Nidus.command». La primera vez macOS lo bloquea, porque Nidus no viene de la App Store:
   ve a Ajustes del Sistema → Privacidad y seguridad, baja hasta «Seguridad» y pulsa «Abrir igualmente».
   (En macOS 14 o anterior también vale: clic derecho en «Nidus.command» → «Abrir» → «Abrir».)
3. Necesita Python 3.10 o más nuevo (el que trae macOS es más antiguo): si falta, Nidus te abre
   la página de python.org para instalarlo.""",
            "haz doble clic en «Desinstalar.command» (macOS puede pedir el mismo permiso que la primera vez)."),
}


def contenido(so, version):
    """Todo el paquete en memoria: {ruta relativa: bytes}."""
    lanzador, pasos, quitar = LEEME[so]
    archivos = {}
    for nombre in COMUNES + EXTRA.get(so, []):
        origen = RAIZ / nombre
        for f in ([origen] if origen.is_file() else sorted(origen.rglob("*"))):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                archivos[f.relative_to(RAIZ).as_posix()] = f.read_bytes()
    datos = (RAIZ / lanzador).read_bytes()
    archivos[lanzador] = datos
    for rel in list(archivos):   # cmd.exe y PowerShell, con finales de línea de Windows
        if rel.endswith((".bat", ".ps1")):
            archivos[rel] = archivos[rel].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    for rel, origen in LEGALES.items():
        t = (RAIZ / origen).read_text(encoding="utf-8")
        archivos[rel] = (t.replace("\n", "\r\n") if so == "Windows" else t).encode()
    archivos["VERSION"] = (version + "\n").encode()
    texto = (f"NIDUS {version} · para {so}\n{'=' * 40}\n\nCopia de seguridad en vivo en la nube y envío de archivos de PC a PC.\n\n"
             f"CÓMO EMPEZAR\n{pasos}\n\nTus datos (nubes conectadas, ajustes, claves) se guardan solo en tu PC, en la carpeta «datos»\n"
             f"que se crea al usarlo. Si actualizas Nidus, copia esa carpeta a la versión nueva.\n\n"
             f"PARA QUITARLO DEL TODO\nNo basta con borrar esta carpeta: {quitar}\n"
             f"Tus archivos, lo que recibiste y lo que ya está en la nube se quedan.\n\n"
             f"Nidus es de Qhero · https://qhero.net · © 2026 Qhero · software libre (GPL-3.0).\n"
             f"Aviso legal y privacidad: LICENCIA.txt · Licencia completa: LICENSE\n")
    archivos["LEEME.txt"] = (texto.replace("\n", "\r\n") if so == "Windows" else texto).encode()
    archivos[LISTA] = "".join(f"{r}\n" for r in sorted([*archivos, LISTA])).encode()
    return archivos


def escribir_si_cambia(ruta, datos):
    """Discos dañados: solo se escribe lo que de verdad cambió."""
    if ruta.exists() and ruta.read_bytes() == datos:
        return False
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos)
    return True


def construir(so, version):
    archivos = contenido(so, version)
    carpeta = DIST / f"Nidus-{so}"
    cambios = sum(escribir_si_cambia(carpeta / rel, datos) for rel, datos in archivos.items())
    for rel in archivos:
        if rel.endswith(EJECUTABLES):
            (carpeta / rel).chmod(0o755)
    if carpeta.exists():   # lo que ya no forma parte de Nidus
        for f in sorted(carpeta.rglob("*"), reverse=True):
            rel = f.relative_to(carpeta).as_posix()
            if rel.split("/")[0] in PROPIO_DEL_USO:   # alguien la abrió desde aquí: sus nubes y sus claves no se tocan
                continue
            if f.is_file() and rel not in archivos:
                f.unlink()
                cambios += 1
            elif f.is_dir() and not any(f.iterdir()):
                f.rmdir()
    zip_ = io.BytesIO()   # el .zip se monta en memoria, con fechas fijas: si nada cambió, es idéntico y no se reescribe
    with zipfile.ZipFile(zip_, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(archivos):
            info = zipfile.ZipInfo(f"Nidus-{so}/{rel}", date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = (0o100755 if rel.endswith(EJECUTABLES) else 0o100644) << 16   # conserva el permiso de ejecución
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, archivos[rel])
    cambios += escribir_si_cambia(DIST / f"Nidus-{so}.zip", zip_.getvalue())
    return DIST / f"Nidus-{so}.zip", cambios


def main():
    version = sistema.version()
    inicio = time.time()
    hechos = [construir(so, version) for so in LEEME]
    print(f"Nidus {version}: carpetas para enviar al día en dist/ "
          f"({', '.join(f'{z.name} {z.stat().st_size // 1024} KB' for z, _ in hechos)}; "
          f"{sum(c for _, c in hechos)} archivos escritos) en {time.time() - inicio:.1f} s")


if __name__ == "__main__":
    main()
