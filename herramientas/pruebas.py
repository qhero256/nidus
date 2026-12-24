#!/usr/bin/env python3
"""Pasa TODAS las pruebas de ./tests repartidas en varios procesos a la vez (mismo resultado, en menos tiempo).

Se ejecuta desde la carpeta que se quiere probar. Con nombres de clase, solo esas. Falla si alguna prueba no llega a ejecutarse.
"""
import ast
import concurrent.futures as cf
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# Las que más tardan se parten en trozos: {clase: trozos}
LENTAS = {"MovilVinculado": 6, "EscritorioRemoto": 5, "ChatDirecto": 3, "LocalSendProtocolo": 3, "IntegracionProblemas": 3,
          "IntegracionRclone": 2, "CopiaVigilada": 2, "NuncaSeDetiene": 2}


def trozos(clases):
    """[[pruebas]] independientes, primero lo lento."""
    salen = []
    for f in sorted(Path("tests").glob("test_*.py")):
        for c in ast.parse(f.read_text(encoding="utf-8")).body:
            if isinstance(c, ast.ClassDef) and (not clases or c.name in clases):
                pruebas = [f"{f.stem}.{c.name}.{m.name}" for m in c.body if isinstance(m, ast.FunctionDef) and m.name.startswith("test")]
                n = LENTAS.get(c.name, 1)
                salen += [(n, pruebas[i::n]) for i in range(n) if pruebas[i::n]]
    return [p for _, p in sorted(salen, key=lambda t: -t[0])]


# Se sale como sale Nidus (os._exit): si no, un hilo que siga dentro de OpenSSL cierra Python de golpe al acabar (medido: 2 de 100; así, 0 de 100)
CORRER = ("import os, sys, unittest\n"
          "bien = unittest.main(module=None, argv=['pruebas', *sys.argv[1:]], exit=False).result.wasSuccessful()\n"
          "sys.stdout.flush(); sys.stderr.flush(); os._exit(not bien)")


def una(pruebas):
    with tempfile.TemporaryDirectory(prefix="nidus-pruebas-") as t:
        return subprocess.run([sys.executable, "-X", "faulthandler", "-B", "-c", CORRER, *pruebas], cwd="tests", capture_output=True, text=True,
                              env={**os.environ, "TMPDIR": t, "PYTHONDONTWRITEBYTECODE": "1", "NIDUS_IDIOMA": "es"})


def main(clases):
    todas, hechas, mal = trozos(clases), 0, 0      # casi todo es esperar (red, relojes): caben dos más que núcleos
    with cf.ThreadPoolExecutor((os.cpu_count() or 2) + 2) as ex:
        for grupo, r in zip(todas, ex.map(una, todas)):
            hechas += int((re.search(r"^Ran (\d+)", r.stderr, re.M) or [0, 0])[1])
            if r.returncode:
                mal += 1
                print(r.stderr[-4000:], f"✗ {grupo[0].rsplit('.', 1)[0]}: terminó con código {r.returncode}", sep="\n", file=sys.stderr)
    esperadas = sum(map(len, todas))
    print(f"{hechas} de {esperadas} pruebas" + (f", {mal} grupos con fallos" if mal else ", todas bien"))
    return bool(mal or hechas != esperadas or not hechas)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
