"""Tests de Nidus (solo biblioteca estándar).

    python3 -m unittest discover -s tests          todos (incluye integración real con rclone, ~40 s)
    NIDUS_RAPIDO=1 python3 -m unittest discover -s tests   sin la integración
Todo se crea en una carpeta temporal (en Linux, en RAM si TMPDIR=/dev/shm/...).
"""
import base64
import configparser
import contextlib
import errno
import hashlib
import http.client
import http.server
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
import warnings
import zlib
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bluetooth  # noqa: E402
import canal  # noqa: E402
import chat  # noqa: E402
import directorio  # noqa: E402
import escritorio  # noqa: E402
import localsend  # noqa: E402
import idiomas  # noqa: E402
import motor  # noqa: E402
import movil  # noqa: E402
import nidus  # noqa: E402
import p2p  # noqa: E402
import servidor  # noqa: E402
import sistema  # noqa: E402

motor.Motor._ruta_conf = lambda self: self.datos / "rclone.conf"      # ninguna prueba puede tocar las nubes de verdad de este equipo

NOTIFICAR_REAL = sistema.notificar
sistema.notificar = lambda *a, **k: None          # sin notificaciones durante los tests
localsend.sistema.notificar = sistema.notificar
RAPIDO = os.environ.get("NIDUS_RAPIDO") == "1"
if sistema.MAC:      # de un disco a sí mismo, rclone clona al instante y sin límite de velocidad; a una nube de verdad, nunca
    os.environ["RCLONE_LOCAL_NO_CLONE"] = "true"


def cerrar_base(c):
    """Con su candado: cerrar SQLite mientras otro hilo la usa tira el proceso entero (visto en Windows y en Linux)."""
    with c.lock:
        c.db.close()


def libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def esperar(cond, segundos=30, paso=0.25):
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            if cond():
                return True
        except FileNotFoundError:   # en Windows, un archivo que se está sustituyendo falta un instante
            pass
        time.sleep(paso)
    return False


def puerto_libre():
    """Un puerto que el sistema no reparte a las conexiones que salen: en uno de esos podría colarse otra entre elegirlo y usarlo."""
    while True:
        p = 20000 + secrets.randbelow(10000)
        with contextlib.suppress(OSError), socket.create_server(("0.0.0.0", p)):
            return p


class Puras(unittest.TestCase):
    def test_superiores_y_comun(self):
        self.assertEqual(motor.superiores(["a/b", "a", "c/d", "c/d/e"]), ["a", "c/d"])
        self.assertEqual(motor.superiores(["", "a"]), [""])
        self.assertEqual(motor.comun(["a/b/c", "a/b/d"]), "a/b")
        self.assertEqual(motor.comun(["a", ""]), "")

    def test_excluir(self):
        pat = ["node_modules", "*.tmp", "~$*"]
        self.assertTrue(motor.excluido("proy/node_modules/x/y.js", pat))
        self.assertTrue(motor.excluido("doc/~$informe.docx", pat))
        self.assertTrue(motor.excluido("a.tmp", pat))
        self.assertFalse(motor.excluido("proy/src/modulo.py", pat))
        self.assertEqual(motor.reglas_filtro(["*.tmp"], ["datos"]), ["- *.tmp", "- *.tmp/**", "- /datos", "- /datos/**"])
        self.assertEqual(motor.reglas_filtro([], [], ["Fotos", "a[1].txt"]),
                         ["+ /Fotos", "+ /Fotos/**", r"+ /a\[1\].txt", r"+ /a\[1\].txt/**", "- **"])

    def test_choque(self):
        self.assertTrue(motor.choque("D", [], "D/Proyectos", []))
        self.assertFalse(motor.choque("D", ["Escritorio"], "D/Proyectos", []))   # el disco solo con Escritorio
        self.assertTrue(motor.choque("D", ["Proyectos"], "D/Proyectos/x", []))
        self.assertTrue(motor.choque("D", ["a", "b"], "D", ["b"]))
        self.assertFalse(motor.choque("D", ["a"], "D", ["b"]))
        self.assertTrue(motor.choque("", [], "/media/x", []))                   # la raíz «/» lo cubre todo
        self.assertFalse(motor.choque("Mi PC/Datos PC", [], "Mi PC/Respaldo PC", []))

    def test_clase_archivo(self):
        self.assertEqual(motor.clase_archivo("open /a: permission denied"), "permiso")
        self.assertEqual(motor.clase_archivo("read /a: input/output error"), "lectura")
        self.assertEqual(motor.clase_archivo("can't copy - source file is being updated (size changed from 1 to 2)"), "cambiando")
        self.assertEqual(motor.clase_archivo("The process cannot access the file because it is being used by another process."), "bloqueado")

    def test_rescate_salta_lo_ilegible(self):
        tam = 3 * motor.RESCATE_TROZO + 10
        malos = range(motor.RESCATE_TROZO + 5 * motor.RESCATE_FINO, motor.RESCATE_TROZO + 6 * motor.RESCATE_FINO)
        lecturas = []

        def leer(fd, pos, n):
            lecturas.append((pos, n))
            if any(pos <= b < pos + n for b in (malos.start,)):
                raise OSError(5, "Input/output error")
            return b"x" * n
        original = motor.leer_en
        motor.leer_en = leer
        try:
            salida = bytearray()
            perdido = motor.rescatar_flujo(0, tam, salida.extend)
        finally:
            motor.leer_en = original
        self.assertEqual(len(salida), tam)
        self.assertEqual(perdido, motor.RESCATE_FINO)                      # solo se pierde la pieza dañada
        self.assertEqual(salida[malos.start:malos.stop], b"\0" * len(malos))
        self.assertLess(len(lecturas), 25)                                 # nunca relee en bucle

    def test_planificar(self):
        existe = lambda r: r not in ("borrada", "borrada/sub", "x/perdida")
        ops = motor.planificar(sucias={"", "docs", "borrada/sub", "x/perdida"}, arboles={"nueva"}, borradas={"borrada"},
                               movidas=[("a.txt", "b.txt", False)], existe=existe)
        self.assertEqual(ops[0], ("mover", "a.txt", "b.txt", False))
        self.assertIn(("archivar", "borrada"), ops)
        self.assertIn(("archivar", "x/perdida"), ops)          # carpeta desaparecida sin evento propio
        self.assertNotIn(("carpeta", "borrada/sub"), ops)
        self.assertIn(("arbol", "nueva"), ops)
        self.assertIn(("carpeta", "docs"), ops)
        self.assertLess(ops.index(("archivar", "borrada")), ops.index(("carpeta", "docs")))

    def test_planificar_avalancha(self):
        """Muchas carpetas a la vez se comparan de una sola vez solo si la carpeta común es pequeña. Con 41 cambiadas en un disco de
        34.000 se comparaba el disco entero (más de una hora) y lo recién cambiado esperaba detrás."""
        for raiz, junta in (("p/", "p"), ("", "")):
            sucias, n = {f"{raiz}d{i}/s" for i in range(motor.MAX_CARPETAS + 5)}, motor.MAX_CARPETAS + 5
            plan = lambda hay, s=sucias: motor.planificar(s, set(), set(), [], lambda r: True, lambda rel, tope: hay <= tope)  # noqa: E731
            self.assertEqual(plan(n * motor.POR_CADA_UNA), [("arbol", junta)])
            self.assertEqual(plan(n * motor.POR_CADA_UNA + 1), [("carpeta", r) for r in sorted(sucias)])
            pocas = set(sorted(sucias)[:motor.MAX_CARPETAS])
            self.assertEqual(len(plan(1, pocas)), len(pocas))

    def test_contar_carpetas_deja_de_leer_en_cuanto_se_pasa(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(6):
                os.makedirs(os.path.join(d, "a", f"s{i}", "dentro"))
            os.makedirs(os.path.join(d, "a", "node_modules", "x", "y"))   # lo que no se copia no cuenta
            t = motor.Trabajo({"id": "x", "origen": d})
            t.excl = lambda rel: motor.excluido(rel, ["node_modules"])
            self.assertTrue(t.caben("a", 12))
            self.assertFalse(t.caben("a", 11))
            self.assertTrue(t.caben("", 13))
            leidas, de_verdad = [], os.scandir
            with mock.patch.object(motor.os, "scandir", lambda r: leidas.append(r) or de_verdad(r)):
                self.assertFalse(t.caben("a", 5))
            self.assertEqual(len(leidas), 1)
            self.assertTrue(t.caben("no-esta", 0))
            t.c["solo"] = ["otra"]                                       # del origen, solo cuenta lo elegido
            self.assertTrue(t.caben("", 0))

    def test_lo_editado_antes_de_mover_no_se_pierde(self):
        esta = lambda *r: lambda x: x in r  # noqa: E731
        self.assertEqual(motor.planificar({"a/sub"}, {"a/nueva"}, set(), [("a", "b", True), ("b", "c", True)], esta("c", "c/sub", "c/nueva")),
                         [("mover", "a", "b", True), ("mover", "b", "c", True), ("arbol", "c/nueva"), ("carpeta", "c/sub")])
        self.assertEqual(motor.planificar({"x"}, set(), set(), [("x/uno", "y/dos", False)], esta("x", "y")),
                         [("mover", "x/uno", "y/dos", False), ("carpeta", "x"), ("carpeta", "y")])
        # se movió y se volvió a crear otra con el mismo nombre: valen las dos
        self.assertIn(("carpeta", "a/sub"), motor.planificar({"a/sub"}, set(), set(), [("a", "b", True)], esta("a", "a/sub", "b", "b/sub")))

    def test_nombres_que_no_son_utf8(self):
        raro = "docs/ma\udcf1ana"                              # así llega un nombre que no es UTF-8
        self.assertEqual(motor.enviable(raro + "/x"), "docs")
        for args in (({raro}, set(), set(), []), (set(), {raro}, set(), []), (set(), set(), {raro}, []), (set(), set(), set(), [(raro, "docs/b", True)])):
            ops = motor.planificar(*args, lambda r: True)
            self.assertIn(("arbol", "docs"), ops)
            json.dumps(ops, ensure_ascii=False).encode()   # nada que rclone no pueda recibir

    def test_lo_que_queda_sin_hacer_vuelve_a_la_cola(self):
        lote = {"a"}, {"b"}, {"c"}, [("d", "e", True)]
        self.assertEqual(motor.lote_de(motor.planificar(*lote, lambda r: r != "c")), lote)

    def test_patrones_de_no_copiar(self):
        for malo in ("*", "/", "**", "*/*", "a**b"):
            self.assertRaises(ValueError, motor.patron_limpio, malo)
        for p, espera in ((" *.tmp ", "*.tmp"), ("Videos/", "Videos"), ("Videos/**", "Videos"), ("**/x/y/*", "x/y"), ("/a//b", "/a/b")):
            self.assertEqual(motor.patron_limpio(p), espera)
        pat = ["*.tmp", "Videos/Oculto", "/raiz/uno", "a/b/c"]
        for rel, sale in (("x/Videos/Oculto/v.mp4", True), ("Videos/Otro", False), ("raiz/uno/z", True), ("x/raiz/uno", False),
                          ("a/b", False), ("z/a/b/c", True), ("Videos", False)):
            self.assertEqual(motor.excluido(rel, pat), sale, rel)

    @unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
    def test_rclone_aparta_lo_mismo_que_la_vigilancia(self):
        """Si no coinciden, lo que uno aparta el otro lo sube (o, peor, lo da por borrado y lo manda al historial)."""
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        rutas = ["Videos/Oculto/v.mp4", "Videos/ver.mp4", "x/Videos/Oculto/v2.mp4", "raiz/uno/z", "x/raiz/uno/z", "a/b/c/d", "a/b/e", "q/a/b/c/d",
                 "foto1.raw", "fotoa.raw", "x/{llave}/f", "x/llave/f", "x/ab[/f", "a/b/c.tmp"]
        for r in rutas:
            (d / r).parent.mkdir(parents=True, exist_ok=True)
            (d / r).write_text("x")
        pat = ["*.tmp", "Videos/Oculto", "/raiz/uno", "a/b/c", "foto[!0-9].raw", "{llave}", "ab["]
        for rel in ("", "Videos", "x", "x/Videos", "raiz", "a", "a/b", "q/a", "x/raiz"):
            reglas = motor.reglas_filtro(motor.patrones_en(pat, rel))
            s = subprocess.run(["rclone", "lsf", "-R", "--files-only", "--config", "", str(d / rel), *(x for r in reglas for x in ("--filter", r))],
                               capture_output=True, text=True, check=True)
            pre = rel + "/" if rel else ""
            self.assertEqual({pre + x for x in s.stdout.split("\n") if x}, {r for r in rutas if r.startswith(pre) and not motor.excluido(r, pat)}, rel)

    def test_borrada_y_recreada_se_sube_entera(self):
        ops = motor.planificar(set(), set(), {"x"}, [], lambda r: True)
        self.assertEqual(ops, [("arbol", "x")])

    def test_clasificar(self):
        self.assertEqual(motor.clasificar("googleapi: Error 401: Invalid Credentials"), "reconectar")
        self.assertEqual(motor.clasificar("read /a/b: input/output error"), "lectura")
        self.assertEqual(motor.clasificar("dial tcp: lookup www.googleapis.com: no such host"), "sin_conexion")
        self.assertEqual(motor.clasificar("motor no disponible: refused"), "motor")
        self.assertEqual(motor.clasificar('Get "https://x/": dial tcp 1.2.3.4:443: i/o timeout'), "sin_conexion")
        self.assertEqual(motor.clasificar('couldn\'t fetch token: invalid_grant: maybe token expired? - try refreshing with '
                                          '"rclone config reconnect gdrive:"'), "reconectar")
        self.assertEqual(motor.clasificar("googleapi: Error 403: User rate limit exceeded., userRateLimitExceeded"), "ritmo")
        self.assertEqual(motor.clasificar("googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded"), "llena")

    def test_el_nombre_del_archivo_no_decide_la_clase(self):
        for nombre in ("IMG_401.jpg", "videofiesta.mp4", "timeout.txt", "unauthorized reconnect.doc"):
            self.assertEqual(motor.clasificar(f"open /d/{nombre}: permission denied"), "error", nombre)

    def test_lo_que_no_tiene_remedio_se_omite(self):
        """P27: lo que no se puede copiar de ninguna manera no pide atención; lo que el usuario puede arreglar, sí."""
        for error, clase in (("open /d/x: file name too long", "nombre"), ("googleapi: Error 400: Invalid characters in name", "nombre"),
                             ("413 Request Entity Too Large", "grande"), ("Failed to copy: file is too large for this remote", "grande"),
                             ("open /d/path too long, file too large.txt: permission denied", "permiso"), ("upload failed: internal error", "otro")):
            self.assertEqual(motor.clase_archivo(error), clase, error)
        ahora = time.time()

        def p(clase, **k):
            return {"ruta": "/x", "clase": clase, "estado": "", "intentos": 0, "hora": ahora, **k}
        for x in (p("danada"), p("nombre"), p("grande"), p("otro", agotado=True), p("permiso", omitido=True), p("bloqueado", desde=ahora - 90000)):
            self.assertTrue(motor.omitido(x), x)
        for x in (p("permiso"), p("lectura"), p("otro", intentos=4), p("bloqueado", desde=ahora - 3600), p("danada", estado="copiando"),
                  p("rescatado", omitido=True)):
            self.assertFalse(motor.omitido(x), x)

    def test_igual_en_la_nube(self):
        ns = 1_600_000_000_123_456_789
        for fecha, tam, igual in (("2020-09-13T12:26:40.123Z", 5, True), ("2020-09-13T12:26:40.123456789Z", 5, True), ("2020-09-13T12:26:40Z", 5, True),
                                  ("2020-09-13T14:26:40.123456789+02:00", 5, True), ("2020-09-13T12:26:40.123Z", 6, False),
                                  ("2020-09-13T12:26:40.523Z", 5, False), ("2020-09-13T12:26:41Z", 5, False), ("", 5, False)):
            self.assertEqual(motor.igual_en_la_nube({"ModTime": fecha, "Size": tam}, (ns, 5)), igual, fecha)
        self.assertFalse(motor.igual_en_la_nube({"ModTime": "2020-09-13T12:26:40Z", "Size": 5}, None), "si el disco no dice ni la fecha, no se sabe")

    def test_entrada_danada(self):
        for linea, ruta in (
                ('2026/12/22 08:23:18 ERROR : a: failed to get info about directory entry "/d/a/x: y.md": lstat /d/a/x: y.md: invalid argument', "/d/a/x: y.md"),
                ('2026/12/22 08:23:18 ERROR : b: failed to open directory "b": open /d/b: permission denied', "/d/b"),
                (r'2026/12/22 08:23:18 ERROR : c: failed to get info about directory entry "\\\\?\\C:\\c\\z.md": CreateFile \\?\C:\c\z.md: The file or directory is corrupted and unreadable.', r"\\?\C:\c\z.md")):
            m = motor.ENTRADA_MALA.search(linea)
            self.assertTrue(m, linea)
            self.assertEqual(m.group(1), ruta)
        self.assertEqual(motor.clase_archivo("entrada dañada: invalid argument"), "danada")
        self.assertEqual(motor.clase_archivo("entrada dañada: input/output error"), "danada")
        self.assertEqual(motor.clase_archivo("entrada dañada: permission denied"), "permiso")

    def test_errores_de_windows_en_el_idioma_del_pc(self):
        """rclone los da como los tenga Windows: en español, un sector dañado pasaba por un error cualquiera y se releía sin parar."""
        es = {5: "Acceso denegado.", 23: "Error de datos (comprobación de redundancia cíclica).", 2: "El sistema no puede encontrar el archivo especificado.",
              32: "El proceso no tiene acceso al archivo porque está siendo utilizado por otro proceso.", 33: "<no description>",
              1117: "No se pudo realizar la solicitud por un error del dispositivo de E/S."}
        motor.mensajes_windows.cache_clear()
        self.addCleanup(motor.mensajes_windows.cache_clear)
        abre = "Failed to copy: failed to open source object: "
        with mock.patch.object(sistema, "WIN", True), mock.patch("ctypes.FormatError", lambda n: es.get(n, "<no description>"), create=True):
            for n, clase in ((5, "permiso"), (23, "lectura"), (1117, "lectura"), (32, "bloqueado")):
                self.assertEqual(motor.clase_archivo(abre + es[n]), clase)
            self.assertEqual(motor.clasificar(abre + es[23]), "lectura")
            self.assertTrue(motor.no_encontrado(es[2]))
            self.assertEqual(motor.clase_archivo(r"CreateFile C:\Acceso denegado.txt: otra cosa"), "otro")
            self.assertEqual(motor.clase_archivo("entrada dañada: " + es[23]), "danada")
        for ingles in ("Data error (cyclic redundancy check).", "The request could not be performed because of an I/O device error.",
                       "The file or directory is corrupted and unreadable."):
            self.assertEqual((motor.clase_archivo(abre + ingles), motor.clasificar(abre + ingles)), ("lectura", "lectura"))
        self.assertEqual(motor.clasificar("read tcp 1.2.3.4:5->6.7.8.9:443: wsarecv: Se ha forzado la interrupción de una conexión."), "sin_conexion")

    def test_escapar_glob(self):
        self.assertEqual(motor.escapar_glob("a[1]*.txt"), r"a\[1\]\*.txt")


class Eventos(unittest.TestCase):
    def setUp(self):
        self.raiz = tempfile.mkdtemp()
        self.t = motor.Trabajo({"id": "x", "origen": self.raiz})
        self.t.excl = lambda rel: motor.excluido(rel, ["*.tmp"])

    def tearDown(self):
        shutil.rmtree(self.raiz)

    def r(self, *p):
        return os.path.join(self.raiz, *p)

    def test_tipos(self):
        t = self.t
        t.evento("modified", self.r("a", "f.txt"), "", False)
        t.evento("deleted", self.r("b"), "", True)
        t.evento("created", self.r("c"), "", True)
        t.evento("modified", self.r("z.tmp"), "", False)               # excluido
        t.evento("moved", self.r("m1.txt"), self.r("m2.txt"), False)
        t.evento("moved", self.r("fuera.txt"), "/otro/sitio.txt", False)  # sale del árbol = borrado
        t.evento("moved", "/otro/llega.txt", self.r("d", "llega.txt"), False)
        self.assertEqual(t.sucias, {"a", "", "d"})
        self.assertEqual(t.borradas, {"b"})
        self.assertEqual(t.arboles, {"c"})
        self.assertEqual(t.movidas, [("m1.txt", "m2.txt", False)])
        lote = t.tomar()
        self.assertEqual(t.pendientes(), 0)
        t.devolver(lote)
        self.assertEqual(t.pendientes(), 6)

    def test_mover_una_carpeta_enorme_es_un_solo_movimiento(self):
        from watchdog.events import DirCreatedEvent, DirModifiedEvent, DirMovedEvent, FileClosedNoWriteEvent, generate_sub_created_events, generate_sub_moved_events
        for i in range(60):
            os.makedirs(self.r("nueva", "sub", str(i)))
            open(self.r("nueva", "sub", str(i), "f.txt"), "w").close()
        with mock.patch.object(motor, "MAX_EVENTOS", 50):
            for e in (DirMovedEvent(self.r("vieja"), self.r("nueva")), DirModifiedEvent(self.raiz), *generate_sub_moved_events(self.r("vieja"), self.r("nueva")),
                      FileClosedNoWriteEvent(self.r("x"))):
                self.t.aviso_disco(e)
            self.assertEqual((self.t.movidas, self.t.pendientes()), ([("vieja", "nueva", True)], 1))
            self.t.tomar()
            for e in (DirCreatedEvent(self.r("nueva")), *generate_sub_created_events(self.r("nueva"))):      # traída de otro disco
                self.t.aviso_disco(e)
            self.assertEqual((self.t.arboles, self.t.pendientes()), ({"nueva"}, 1))


class Seleccion(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        for x in ("Fotos", "Proyectos/app"):
            (self.d / x).mkdir(parents=True)
        (self.d / "nota.txt").write_text("n")
        self.m = motor.Motor(datos=tempfile.mkdtemp())
        self.m.carpetas_existentes = lambda nube: set()
        self.m._ya_hay = lambda *_a: False

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_dos_pc_en_la_misma_nube_no_se_pisan(self):
        """M4: con el mismo sistema, los dos usaban «Mi PC Linux», y cada uno mandaba al historial lo del otro."""
        del self.m._ya_hay
        llamadas, fotos = [], str(self.d / "Fotos")
        self.m.rc.llamar = lambda op, **k: llamadas.append(k["remote"]) or {"list": [{"Name": "de-otro-pc.jpg"}]}
        g, = self.m.planificar_seleccion([fotos], "gdrive")
        self.assertTrue(g["ya_hay"])
        self.assertEqual(llamadas, [g["espejo"]])
        self.assertFalse(self.m._ya_hay("gdrive", "x", ["otra-cosa"]), "si se eligió algo suelto, solo cuenta eso")
        with mock.patch.object(motor.socket, "gethostname", return_value="PC de <Ana>/.."):
            aparte, = self.m.planificar_seleccion([fotos], "gdrive", aparte=True)
        self.assertNotEqual(aparte["espejo"], g["espejo"])
        self.assertTrue(aparte["espejo"].startswith(f"Mi PC {sistema.NOMBRE_SO} - PC de Ana/Datos PC/"), aparte["espejo"])

        def sin_red(*_a, **_k):
            raise motor.RcError("dial tcp: lookup www.googleapis.com: no such host")
        self.m.rc.llamar = sin_red
        with self.assertRaisesRegex(ValueError, "No se pudo mirar"):       # sin saberlo, no se da por vacía
            self.m.planificar_seleccion([fotos], "gdrive")

    @unittest.skipIf(sistema.WIN, "crear enlaces en Windows pide permisos")
    def test_un_enlace_elegido_se_copia_de_verdad(self):
        """M8: rclone no sigue los enlaces: se elegía uno, no se copiaba nada y ponía «al día»."""
        os.symlink(self.d / "Fotos", self.d / "enlace")
        g, = self.m.planificar_seleccion([str(self.d / "enlace")], "gdrive")
        self.assertEqual(os.path.realpath(g["origen"]), os.path.realpath(self.d / "Fotos"))
        with self.assertRaisesRegex(ValueError, "es un enlace"):
            self.m.crear_trabajo(str(self.d), "gdrive", "PC/D", "PC/R", ["enlace", "nota.txt"])

    def test_grupos(self):
        d = str(self.d)
        j = os.path.join
        uno = self.m.planificar_seleccion([j(d, "Fotos")], "gdrive")
        self.assertEqual((uno[0]["origen"], uno[0]["solo"]), (j(d, "Fotos"), []))
        varios = self.m.planificar_seleccion([j(d, "Fotos"), j(d, "nota.txt"), j(d, "Proyectos", "app"), j(d, "Proyectos")], "gdrive")
        self.assertEqual(len(varios), 1)                                   # «Proyectos/app» ya va dentro de «Proyectos»
        self.assertEqual((varios[0]["origen"], varios[0]["solo"]), (d, ["Fotos", "Proyectos", "nota.txt"]))

    def test_crear_con_seleccion_y_choques(self):
        d = str(self.d)
        c = self.m.crear_trabajo(d, "gdrive", "PC/Datos", "PC/Respaldo", ["Fotos"])
        self.assertEqual(c["solo"], ["Fotos"])
        self.m.crear_trabajo(f"{d}/Proyectos", "gdrive", "PC/Datos/Proyectos", "PC/Respaldo/Proyectos")   # no se pisan
        with self.assertRaises(ValueError):
            self.m.crear_trabajo(f"{d}/Fotos", "gdrive", "PC/Otro", "PC/Otro2")    # Fotos ya está protegida
        archivo = self.m.crear_trabajo(f"{d}/nota.txt", "gdrive", "PC/Datos", "PC/Respaldo")
        self.assertEqual((archivo["origen"], archivo["solo"]), (d, ["nota.txt"]))
        t = self.m.trabajo(c["id"])
        self.assertTrue(t.cubre("Fotos/x.jpg") and not t.cubre("Proyectos/a.py"))

    def test_disco_desconectado_en_un_grupo(self):
        d = str(self.d)
        c = self.m.crear_trabajo(d, "gdrive", "PC/Datos", "PC/Respaldo", ["Fotos", "Proyectos"])
        t = self.m.trabajo(c["id"])
        t.c["montajes"] = ["Proyectos"]          # «Proyectos» era un disco montado y ahora no lo está
        self.assertEqual(t.entradas_vivas(), ["Fotos"])
        self.assertTrue(self.m._origen_ok(t))
        self.assertIn("Proyectos", t.nota)
        reglas = self.m._filtro(t.base_local, t.entradas_vivas(), "")["FilterRule"]
        self.assertNotIn("+ /Proyectos/**", reglas)   # su copia en la nube no se toca
        t.c["montajes"] = ["Fotos", "Proyectos"]
        self.assertFalse(self.m._origen_ok(t))
        self.assertEqual(t.estado, "desconectado")

    def test_nombre_de_respaldo_existente(self):
        self.m.cfg["equipo"] = "Mi PC Linux"
        _, hist = self.m.rutas_sugeridas(str(self.d), "gdrive", [], {"Datos PC", "Respaldo"})
        self.assertTrue(hist.startswith("Mi PC Linux/Respaldo/"))
        _, hist = self.m.rutas_sugeridas(str(self.d), "gdrive", [], {"Datos PC", "Respaldo PC"})
        self.assertTrue(hist.startswith("Mi PC Linux/Respaldo PC/"))


class Directorio(unittest.TestCase):
    def test_ed25519_rfc8032(self):
        sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        self.assertEqual(directorio.publica(sk).hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        firma = directorio.firmar(sk, b"")
        self.assertTrue(firma.hex().startswith("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e0652249015"))
        self.assertTrue(directorio.verificar(directorio.publica(sk), b"", firma))
        self.assertFalse(directorio.verificar(directorio.publica(sk), b"otro", firma))

    def test_numero_y_nombres(self):
        self.assertEqual(directorio.normalizar_numero("4829 1350 7716"), "4829-1350-7716")
        self.assertIsNone(directorio.normalizar_numero("123"))
        self.assertEqual(directorio.normalizar_nombre("  Leo Pérez "), None)
        self.assertEqual(directorio.normalizar_nombre("Leo-Perez"), "leo-perez")
        self.assertRegex(directorio.numero(b"\x01" * 32), r"^\d{4}-\d{4}-\d{4}$")

    def test_usuario(self):
        """@nombre#código: el código es el número de siempre en 8 letras, así que vale lo mismo y sigue sin poder falsificarse."""
        for num in ("0000-0000-0000", "4829-1350-7716", "9999-9999-9999", directorio.numero(b"\x01" * 32)):
            u = directorio.usuario("leo", num)
            self.assertRegex(u, r"^@leo#[a-z0-9]{8}$")
            self.assertEqual(directorio.leer_usuario(u), ("leo", num))
        cod = directorio.usuario("", "4829-1350-7716")
        self.assertRegex(cod, r"^#[a-z0-9]{8}$")
        for igual in (cod, " @Leo " + cod.upper(), "leo" + cod[:5] + "-" + cod[5:], "@leo # " + cod[1:5] + " " + cod[5:]):
            self.assertEqual(directorio.leer_usuario(igual)[1], "4829-1350-7716", igual)
        self.assertEqual(directorio.leer_usuario("ana#0yyyyyyl"), directorio.leer_usuario("ana#oyyyyyy1"))     # las que se confunden al dictarlas
        for sin in ("leo", "@leo", "4829-1350-7716", "", None):
            self.assertIsNone(directorio.leer_usuario(sin))
        for mal in ("leo#", "leo#yyyyyyy", "leo#yyyyyyyyy", "leo#99999999", "leo#yyyy/yyy", "<b>#yyyyyyyy", "../x#yyyyyyyy", "leo#yyyy#yyy", "leo#ñyyyyyyy"):
            self.assertRaisesRegex(ValueError, "mal escrito", directorio.leer_usuario, mal)

    def test_firmar_no_delata_la_clave_por_el_tiempo(self):
        cuantas = set()
        directorio._dobles(directorio._B)
        for s in (0, 1, 8, directorio._L - 1, (1 << 254) + 8, 0x5555 << 200):
            with mock.patch.object(directorio, "_sumar", side_effect=directorio._sumar) as sumas:
                p = directorio._por_secreto(s)
            cuantas.add(sumas.call_count)
            self.assertEqual(directorio._cod(p), directorio._cod(directorio._por(s, directorio._B)))
        self.assertEqual(cuantas, {384})                            # las mismas siempre
        raro = directorio._decod(bytes(32))                         # un punto de orden pequeño: el disfraz tampoco lo cambia
        self.assertEqual(directorio._cod(directorio._por_secreto(3, raro)), directorio._cod(directorio._por(3, raro)))
        self.assertEqual(canal._ec_por(5, canal._G), canal._ec_suma(canal._ec_por(2, canal._G), canal._ec_por(3, canal._G)))

    def test_paquete_firmado(self):
        semilla = directorio.semilla_entrada("n:0000-0000-0000")
        pub, carga = directorio.carga_firmada(semilla, {"v": "1", "t": "endpoint" + "a" * 400, "k": "ab" * 32})
        campos, edad = directorio.leer_carga(pub, carga)
        self.assertEqual(campos["t"], "endpoint" + "a" * 400)
        self.assertLess(edad, 60)
        with self.assertRaises(ValueError):
            directorio.leer_carga(pub, carga[:-1] + b"X")                  # alterado: la firma no vale
        self.assertEqual(len(directorio.z32(pub)), 52)
        self.assertEqual(directorio.de_z32(directorio.z32(pub)), pub)
        _, futuro = directorio.carga_firmada(semilla, {"v": "1"}, ahora=time.time() + 86400 * 365)
        with self.assertRaisesRegex(ValueError, "futura"):
            directorio.leer_carga(pub, futuro)                             # fechado en el futuro para bloquear: se ignora

    def test_comprobar_compara_el_registro_entero(self):
        campos = {"v": "2", "q": "ab" * 32, "k": "cd" * 32, "s": "00" * 8}
        _, carga = directorio.carga_firmada(directorio.semilla_entrada("n:0000-0000-0001"), campos)
        original = directorio._peticion
        directorio._peticion = lambda metodo, url, cuerpo=None, timeout=15: (200, carga)
        try:
            self.assertEqual(directorio.comprobar("n:0000-0000-0001", campos), "propia")
            self.assertEqual(directorio.comprobar("n:0000-0000-0001", {**campos, "q": "ee" * 32}), "ajena")   # copia la clave, no la ficha
        finally:
            directorio._peticion = original

    def test_clave_en_ticket(self):
        k = b"\x07" * 32
        self.assertTrue(directorio.clave_en_ticket(ticket_de(k), k))
        self.assertFalse(directorio.clave_en_ticket(ticket_de(k), b"\x08" * 32))
        self.assertFalse(directorio.clave_en_ticket("endpoint" + "a" * 40, k))


def ticket_de(clave):
    """Un código con la forma de los de iroh: «endpoint» + base32(variante, clave, direcciones)."""
    return "endpoint" + base64.b32encode(b"\x00" + clave + b"\x01relay").decode().rstrip("=").lower()


class Identidad(unittest.TestCase):
    """El otro Nidus debe firmar un reto: así nadie puede hacerse pasar por un número."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.ls = localsend.LocalSend({"alias": "Ana", "huella": "h", "carpeta": d}, lambda: None)
        self.ana = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, self.ls)
        self.srv = localsend.Servidor(("127.0.0.1", 0), localsend.Manejador)
        self.srv.ls, self.srv.conecta = self.ls, self.ana
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.yo = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, self.ls)
        self.yo.tunel = lambda codigo: self.srv.server_address[1]          # el túnel lleva al servidor de Ana

    def tearDown(self):
        self.srv.shutdown()

    def test_reto_y_contacto(self):
        codigo = ticket_de(self.ana.clave)
        clave, numero, alias, ficha = self.yo.verificar(codigo)
        self.assertEqual((clave, numero, alias, ficha), (self.ana.clave.hex(), self.ana.numero, "Ana", self.ana.clave_ficha.hex()))
        with self.assertRaisesRegex(ValueError, "identidad"):
            self.yo.verificar(codigo, clave_esperada="00" * 32)
        with self.assertRaisesRegex(ValueError, "suplantación"):
            self.yo.verificar(ticket_de(b"\x09" * 32))   # alguien reenvía el reto a Ana desde su propio código

    def _directorio(self, puntero, ficha):
        """Sustituye los relés por un directorio en memoria."""
        originales = (directorio.resolver, directorio.resolver_pub)
        directorio.resolver = lambda clave_dir: (puntero, 10) if puntero is not None else None
        directorio.resolver_pub = lambda q: (ficha, 10) if q == self.ana.clave_ficha else None
        self.addCleanup(lambda: setattr(directorio, "resolver", originales[0]) or setattr(directorio, "resolver_pub", originales[1]))

    def test_alta_por_numero_nombre_y_enlace(self):
        codigo = ticket_de(self.ana.clave)
        a = self.ana
        self._directorio({"v": "2", "q": a.clave_ficha.hex(), "k": a.clave.hex(), "s": a.sal.hex()},
                         {"v": "2", "t": codigo, "k": a.clave.hex(), "s": a.sal.hex()})
        r = self.yo.contacto("", a.numero)
        self.assertEqual((r["usuario"], r["codigo"], r["verificado"], r["nombre"]), (directorio.usuario("", a.numero), codigo, True, "Ana"))
        self.assertEqual(self.yo.cfg["contactos"][0]["ficha"], a.clave_ficha.hex())
        self.assertEqual(self.yo.resolver("ana-pc")["clave"], a.clave.hex())             # por nombre
        self.yo.cfg["contactos"] = []
        r = self.yo.contacto("Mi Ana", "ana-pc")            # los nombres los ocupa cualquiera: primero se confirma el número
        self.assertEqual(r, {"confirmar": "ana-pc", "usuario": directorio.usuario("ana-pc", a.numero), "entrada": a.enlace_contacto})
        self.assertEqual(self.yo.contacto("Mi Ana", "@ana-pc"), r)                       # con la @ delante, lo mismo
        self.assertEqual(self.yo.cfg["contactos"], [])
        self.yo.contacto("Mi Ana", r["entrada"])
        self.assertEqual(self.yo.cfg["contactos"][0]["numero"], a.numero)
        self.assertEqual([c["nombre"] for c in self.yo.cfg["contactos"]], ["Mi Ana"])
        self.assertEqual(self.yo.resolver(a.enlace_contacto)["codigo"], codigo)          # por enlace (no se bloquea)
        with self.assertRaisesRegex(ValueError, "falsificado"):
            self.yo.resolver("1111-2222-3333")                                            # el atajo apunta a otra clave

    def test_alta_por_usuario(self):
        """Con el usuario completo no hay nada que confirmar: el código es de su clave. Con otra clave detrás, no se acepta."""
        a, codigo = self.ana, ticket_de(self.ana.clave)
        a.cfg["nombre_publico"] = "ana"
        self._directorio({"v": "2", "q": a.clave_ficha.hex(), "k": a.clave.hex(), "s": a.sal.hex()},
                         {"v": "2", "t": codigo, "k": a.clave.hex(), "s": a.sal.hex()})
        pedidas, resolver = [], directorio.resolver
        with mock.patch.object(directorio, "resolver", side_effect=lambda e: pedidas.append(e) or resolver(e)):
            r = self.yo.contacto("", a.usuario)
        self.assertEqual(pedidas, ["n:" + a.numero])                                     # nunca se busca por el nombre, que es de cualquiera
        self.assertEqual((r["nombre"], r["verificado"]), ("ana", True))
        self.assertEqual(self.yo.contacto("Mi Ana", a.usuario.upper())["nombre"], "Mi Ana")
        self.assertEqual(len(self.yo.cfg["contactos"]), 1)
        self.assertEqual(self.yo.contacto("", a.usuario.replace("@ana", ""))["nombre"], "Ana")     # solo el código: el nombre lo dice su equipo
        otro = directorio.usuario("ana", "1111-2222-3333")
        with self.assertRaisesRegex(ValueError, "no coincide con su dueño.*falsificado"):
            self.yo.contacto("", otro)
        with self.assertRaisesRegex(ValueError, "mal escrito"):
            self.yo.contacto("", "@ana#corto")
        self.assertRaisesRegex(ValueError, "eres tú", a.contacto, "", a.usuario)

    def test_un_nombre_repetido_no_se_quita_a_su_dueno(self):
        a, publicadas = self.ana, []
        a.ticket = ticket_de(a.clave)
        ajena = {"v": "2", "k": self.yo.clave.hex()}
        with mock.patch.multiple(directorio, publicar=lambda e, p: publicadas.append(e), publicar_semilla=lambda *x: True, comprobar=lambda *x: "propia",
                                 resolver=lambda e: (ajena, 10)), mock.patch.object(threading.Thread, "start"):
            r = a.nombre_publico(" @Leo ")
            self.assertEqual(r, {"usuario": directorio.usuario("leo", a.numero), "ocupado": True})
            a._publicar()
            self.assertEqual((publicadas, a.bloqueado["nombre"]), (["n:" + a.numero], True))
            publicadas.clear()
            with mock.patch.object(directorio, "resolver", lambda e: (ajena, directorio.CADUCA + 1)):      # su dueño lo dejó: ya se puede usar
                a._publicar()
            self.assertEqual((publicadas, a.bloqueado["nombre"]), (["n:" + a.numero, "a:leo"], False))
            self.assertFalse(a.cfg.get("nombre_ajeno"))
            self.assertEqual(a.nombre_publico("")["usuario"], directorio.usuario("", a.numero))
            for malo in ("leo pérez", "a", "<b>", "leo#yyyyyyyy", "x" * 41):
                self.assertRaises(ValueError, a.nombre_publico, malo)
        self.assertEqual(a.estado_ui()["usuario"], a.usuario)

    def test_un_numero_no_se_imita_repartiendo_los_datos_de_otra_forma(self):
        """clave + sal de Ana metidas enteras en la sal, con la clave vacía: daban su mismo número y apuntaban a otro equipo."""
        a, malo = self.ana, self.yo
        codigo = ticket_de(malo.clave)
        self._directorio({"v": "2", "q": a.clave_ficha.hex(), "k": "", "s": (a.clave + a.sal).hex()},
                         {"v": "2", "t": codigo, "k": "", "s": (a.clave + a.sal).hex()})
        with self.assertRaisesRegex(ValueError, "suplantación"):
            p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, self.ls).contacto("", a.numero)
        self._directorio({"v": "1", "t": codigo, "k": ""}, None)
        with self.assertRaises(ValueError):
            self.yo.resolver("ana-pc")
        for k, s in ((b"", b""), (a.clave[:31], b""), (a.clave + a.sal[:1], a.sal[1:]), (a.clave, a.sal[:7])):
            self.assertRaises(ValueError, directorio.numero, k, s)
            self.assertFalse(len(k) != 32 and directorio.clave_en_ticket(ticket_de(a.clave), k))

    def test_numero_bloqueado(self):
        self._directorio({"v": "2", "basura": "x"}, None)                                  # alguien ocupó la entrada
        with self.assertRaisesRegex(ValueError, "enlace de contacto"):
            self.yo.resolver(self.ana.numero)
        self._directorio(None, None)
        with self.assertRaisesRegex(ValueError, "enlace de contacto"):
            self.yo.resolver(self.ana.numero)

    def test_contacto_se_recupera_por_su_ficha(self):
        a = self.ana
        nuevo = ticket_de(a.clave)
        viejo = nuevo + "aa"                                                               # su código cambió (otro relé)
        self._directorio(None, {"v": "2", "t": nuevo, "k": a.clave.hex(), "s": a.sal.hex()})
        self.yo.cfg["contactos"] = [{"nombre": "Ana", "codigo": viejo, "numero": a.numero, "clave": a.clave.hex(),
                                     "ficha": a.clave_ficha.hex(), "huella": "x", "verificado": True}]
        puerto = self.srv.server_address[1]

        def tunel(codigo):
            if codigo == viejo:
                raise ConnectionRefusedError("sin respuesta")
            return puerto
        self.yo.tunel = tunel
        eq = self.yo.destino(viejo)
        self.assertEqual(eq["puerto"], puerto)
        self.assertEqual(self.yo.cfg["contactos"][0]["codigo"], nuevo)

    def test_quien_ya_tenia_numero_lo_conserva(self):
        semilla = os.urandom(32).hex()
        viejo = p2p.Conecta({"activo": False, "secreto": semilla, "contactos": [], "compartidos": {}}, lambda: None, self.ls)
        self.assertEqual(viejo.sal, b"")
        self.assertEqual(viejo.numero, directorio.numero(viejo.clave))

    def test_la_identidad_nace_una_sola_vez(self):
        """La piden varios hilos a la vez (ventana, túnel, chat): dos claves distintas dejarían un número que no es de nadie."""
        c = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: time.sleep(0.05), self.ls)
        vistas, juntos = set(), threading.Barrier(6)

        def pide():
            juntos.wait()
            vistas.add((c.semilla, c.sal))
        with mock.patch.object(secrets, "token_hex", side_effect=lambda n: time.sleep(0.01) or os.urandom(n).hex()):
            hilos = [threading.Thread(target=pide) for _ in range(6)]
            [h.start() for h in hilos]
            [h.join(10) for h in hilos]
        self.assertEqual(len(vistas), 1)

    def test_firmar_retos_tiene_tope(self):
        """Firmar cuesta CPU y lo puede pedir cualquiera que llegue al túnel."""
        reloj = [100.0]   # el de verdad no vale: con el PC ocupado, las 30 tardan más de un segundo
        with mock.patch.object(directorio, "firmar", return_value=b"x" * 64), \
                mock.patch.object(p2p, "time", mock.Mock(wraps=time, monotonic=lambda: reloj[0])):
            r = [self.ana.identidad("ab" * 32)[0] for _ in range(30)]
            reloj[0] += 1
            self.assertEqual(self.ana.identidad("ab" * 32)[0], 200)
        self.assertEqual((r[:20], set(r[20:])), ([200] * 20, {429}))

    def test_aviso_y_numero_nuevo(self):
        a = self.ana
        a.ticket = ticket_de(a.clave)
        originales = (directorio.publicar, directorio.publicar_semilla, directorio.comprobar)
        directorio.publicar = directorio.publicar_semilla = lambda *x: True
        directorio.comprobar = lambda entrada, k: "ajena"                                  # otro pisó nuestro número
        try:
            a._publicar()
            self.assertTrue(a.bloqueado["numero"])
            antes, clave = a.numero, a.clave
            directorio.comprobar = lambda entrada, k: "propia"
            despues = a.cambiar_numero()
            self.assertNotEqual(antes, despues)
            self.assertEqual(a.clave, clave)                                               # misma identidad
            self.assertFalse(a.bloqueado.get("numero"))
        finally:
            directorio.publicar, directorio.publicar_semilla, directorio.comprobar = originales


class ContactosEnLaRed(unittest.TestCase):
    """Seguridad, punto 4: en la misma wifi, un contacto tiene que demostrar que es él, y él sabe quién le envía."""

    def setUp(self):
        self.viejo, self.dir = localsend.PUERTO, Path(tempfile.mkdtemp())
        self.equipos = []
        self.ana, self.beto, self.malo = (self.equipo(n) for n in ("Ana", "Beto", "Ana"))
        self.yo = self.beto[1]
        self.yo.tunel = lambda codigo: (_ for _ in ()).throw(ValueError("sin internet"))
        self.yo.cfg["contactos"] = [{"nombre": "Ana G.", "codigo": ticket_de(self.ana[1].clave), "numero": "", "clave": self.ana[1].clave.hex(),
                                     "ficha": "", "huella": self.ana[0].cfg["huella"], "verificado": True}]

    def equipo(self, nombre):
        localsend.PUERTO = libre()
        ls = localsend.LocalSend({"alias": nombre, "carpeta": str(self.dir)}, lambda: None)
        c = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, ls)
        with mock.patch.object(ls, "anunciar"), mock.patch.object(ls, "_mantener"):
            ls.iniciar()
        ls.puerto = localsend.PUERTO
        self.equipos.append(ls)
        return ls, c

    def tearDown(self):
        for ls in self.equipos:
            ls.detener()
        localsend.PUERTO = self.viejo
        shutil.rmtree(self.dir)

    def anuncia(self, ls, huella, **mas):
        self.beto[0].registrar({"alias": "Ana", "fingerprint": huella, "port": ls.puerto, "protocol": "https", **mas}, "127.0.0.1")

    def test_el_impostor_no_recibe_nada(self):
        codigo = self.yo.cfg["contactos"][0]["codigo"]
        self.anuncia(self.malo[0], self.ana[0].cfg["huella"])            # dice ser Ana: la huella la ve cualquiera de la red
        with self.assertRaisesRegex(canal.Suplantacion, "no es Ana"):
            self.yo.destino(codigo)
        self.assertEqual((self.malo[0].sesiones, list(self.malo[0].recibidos)), ({}, []))
        del self.beto[0].dispositivos[self.ana[0].cfg["huella"]]
        self.anuncia(self.malo[0], self.ana[0].cfg["huella"], protocol="http")   # sin cifrar no lo puede demostrar: ni se intenta
        with self.assertRaisesRegex(ValueError, "Ana G."):
            self.yo.destino(codigo)

    def test_el_de_verdad_recibe_y_sabe_quien_envia(self):
        ana = self.ana[0]
        self.ana[1].cfg["contactos"] = [{"nombre": "Beto (trabajo)", "codigo": "x", "clave": self.yo.clave.hex()}]
        self.anuncia(ana, ana.cfg["huella"])
        d = self.yo.destino(self.yo.cfg["contactos"][0]["codigo"])
        self.assertEqual((d["protocolo"], d["puerto"]), ("https", ana.puerto))
        self.beto[0].enviar_texto(d, "hola")
        self.assertEqual((ana.recibidos[0]["de"], ana.recibidos[0]["contacto"]), ("Beto (trabajo)", True))
        self.malo[0].enviar_texto({**d, "contacto": ""}, "soy Beto")     # sin firma: el nombre que diga no cuenta
        self.assertEqual((ana.recibidos[0]["de"], ana.recibidos[0]["contacto"]), ("Ana", False))
        # la firma solo vale para ese equipo y esos archivos
        archivos = {"1": {"fileName": "a"}}
        firma = self.yo.credencial(self.ana[1].clave.hex(), archivos)
        self.assertEqual(self.ana[1].reconocer(firma, archivos), "Beto (trabajo)")
        self.assertEqual(self.ana[1].reconocer(firma, {"1": {"fileName": "b"}}), "")
        self.assertEqual(self.ana[1].reconocer(self.yo.credencial(self.malo[1].clave.hex(), archivos), archivos), "")
        self.malo[1].cfg["contactos"] = self.ana[1].cfg["contactos"]
        self.malo[0].cfg["huella"] = ana.cfg["huella"]                   # ni aunque otro anuncie la huella de Ana le sirve reenviarla
        self.assertEqual(self.malo[1].reconocer(firma, archivos), "")
        for mala in (None, [], {"clave": self.yo.clave.hex()}, {"clave": self.yo.clave.hex(), "firma": 5}, {"clave": {}, "firma": "zz"}):
            self.assertEqual(self.ana[1].reconocer(mala, archivos), "")


class CambiosAlArrancar(unittest.TestCase):
    """Tras apagar el PC o reconectar el disco: solo se mira lo cambiado desde la última vez."""

    def test_recorrido_rapido(self):
        raiz = Path(tempfile.mkdtemp())
        for d in ("a/viejo", "b"):
            (raiz / d).mkdir(parents=True)
        (raiz / "a" / "viejo" / "x.txt").write_text("x")
        (raiz / "b" / "y.txt").write_text("y")
        (raiz / "node_modules").mkdir()
        hace_un_dia = time.time() - 86400
        for f in [raiz] + list(raiz.rglob("*")):
            os.utime(f, (hace_un_dia, hace_un_dia))
        m = motor.Motor(datos=tempfile.mkdtemp())
        t = motor.Trabajo({"id": "1", "origen": str(raiz)})
        t.excl = lambda rel: motor.excluido(rel, ["node_modules"])
        desde = time.time() - 3600
        self.assertEqual(m._escanear(t, desde), set())                      # nada cambiado: no hay nada que hacer
        (raiz / "b" / "y.txt").write_text("cambiado")                      # editado con Nidus cerrado
        (raiz / "a" / "nueva").mkdir()                                      # carpeta nueva
        (raiz / "node_modules" / "z.js").write_text("z")                    # excluido: se ignora
        sucias = m._escanear(t, desde)
        self.assertIn("b", sucias)
        self.assertIn("a", sucias)
        self.assertNotIn("node_modules", sucias)
        self.assertNotIn("a/viejo", sucias)
        shutil.rmtree(raiz)

    def test_existe_dir(self):
        d = tempfile.mkdtemp()
        self.assertTrue(motor.existe_dir(d))
        self.assertFalse(motor.existe_dir(os.path.join(d, "no-existe")))
        os.rmdir(d)


class Rutas(unittest.TestCase):
    def test_sugerencias_sin_chocar(self):
        m = motor.Motor(datos=tempfile.mkdtemp())
        m.cfg["equipo"] = "Mi PC Linux"
        origen = tempfile.mkdtemp()
        esp, hist = m.rutas_sugeridas(origen, "gdrive")
        self.assertEqual((esp, hist), (f"Mi PC Linux/Datos PC/{Path(origen).name}", f"Mi PC Linux/Respaldo PC/{Path(origen).name}"))
        m.trabajos.append(motor.Trabajo({"id": "1", "origen": "/x", "nube": "gdrive", "espejo": "Mi PC Linux/Datos PC",
                                         "historial": "Mi PC Linux/Respaldo PC"}))
        esp2, _ = m.rutas_sugeridas(origen, "gdrive")
        self.assertFalse(motor.dentro(esp2, ["Mi PC Linux/Datos PC"]))   # no se mete dentro del espejo de otro
        with self.assertRaises(ValueError):
            m.crear_trabajo(origen, "gdrive", "Mi PC Linux/Datos PC/otra", "h")


class LocalSendProtocolo(unittest.TestCase):
    def test_apagar_no_deja_hilos_escuchando(self):
        viejo, localsend.PUERTO = localsend.PUERTO, libre()
        base = Path(tempfile.mkdtemp())
        try:
            m = motor.Motor(datos=base)
            ls = localsend.LocalSend(m.cfg["localsend"], m.guardar)
            quienes = lambda: [t for t in threading.enumerate() if t.name.endswith("(_escuchar)")]     # noqa: E731
            antes = len(quienes())
            for _ in range(3):
                ls.iniciar()
                ls.detener()
            self.assertTrue(esperar(lambda: len(quienes()) <= antes, 5, 0.05))
        finally:
            localsend.PUERTO = viejo
            shutil.rmtree(base, ignore_errors=True)

    def setUp(self):
        self.puerto_viejo = localsend.PUERTO
        localsend.PUERTO = libre()
        self.dir = Path(tempfile.mkdtemp())
        self.cfg = {"activo": True, "alias": "Receptor", "auto": False, "carpeta": str(self.dir)}
        self.a = localsend.LocalSend(self.cfg, lambda: None)
        self.a.iniciar()
        self.b = localsend.LocalSend({"alias": "Emisor", "carpeta": str(self.dir)}, lambda: None)
        self.disp = {"ip": "127.0.0.1", "puerto": localsend.PUERTO, "protocolo": "https", "alias": "Receptor", "huella": self.cfg["huella"]}

    def tearDown(self):
        self.a.detener()
        localsend.PUERTO = self.puerto_viejo
        shutil.rmtree(self.dir)

    def _responder(self, aceptar):
        def f():
            esperar(lambda: self.a.estado()["solicitudes"], 10, 0.05)
            self.a.responder(self.a.estado()["solicitudes"][0]["sesion"], aceptar)
        threading.Thread(target=f, daemon=True).start()

    def test_enviar_aceptado_y_nombre_seguro(self):
        self._responder(True)
        r = self.b.preparar_envio(self.disp, [{"nombre": "../../malo/hola.txt", "tam": 5}])
        self.b.enviar_archivo(r["sesion"], r["ids"][0], [b"hola!"], 5)
        f = self.dir / "malo" / "hola.txt"
        self.assertEqual(f.read_bytes(), b"hola!")
        self.assertEqual(self.a.recibidos[0]["nombre"], "hola.txt")

    def test_rechazado(self):
        self._responder(False)
        with self.assertRaisesRegex(ValueError, "rechazado"):
            self.b.preparar_envio(self.disp, [{"nombre": "x.bin", "tam": 3}])

    def test_mensaje_de_texto(self):
        self.b.enviar_texto(self.disp, "hola desde el test")
        self.assertEqual(self.a.recibidos[0]["texto"], "hola desde el test")

    def test_un_texto_largo_llega_entero(self):
        """Se recortaba a 5000 letras sin decirlo. Lo que no cabe en un mensaje entra como archivo."""
        self._responder(True)
        largo = "ñ" * 5001
        self.b.enviar_texto(self.disp, largo)
        self.assertEqual(Path(self.a.recibidos[0]["ruta"]).read_text(encoding="utf-8"), largo)

    def test_mensajes_con_tope(self):
        """Llegan sin preguntar: nadie de la red puede llenarte la pantalla de avisos."""
        for _ in range(localsend.MENSAJES):
            self.b.enviar_texto(self.disp, "hola")
        with self.assertRaisesRegex(ValueError, "demasiadas"):
            self.b.enviar_texto(self.disp, "uno más")
        self.assertEqual(len(self.a.recibidos), localsend.MENSAJES)

    def test_el_certificado_es_la_huella(self):
        cert = ssl.PEM_cert_to_DER_cert(self.cfg["cert"])
        self.assertEqual(self.cfg["huella"], hashlib.sha256(cert).hexdigest().upper())          # como en la app LocalSend
        self.assertEqual(localsend.LocalSend(dict(self.cfg), self.fail).cfg["huella"], self.cfg["huella"])   # no cambia al reabrir
        rota = {**self.cfg, "llave": "x"}
        guardado = []
        self.assertNotEqual(localsend.LocalSend(rota, lambda: guardado.append(1)).cfg["huella"], self.cfg["huella"])
        self.assertTrue(guardado)
        # quien no es ese equipo no recibe ni el nombre de los archivos
        with self.assertRaises(canal.Suplantacion):
            self.b.preparar_envio({**self.disp, "huella": "AB" * 32}, [{"nombre": "secreto.txt", "tam": 3}])
        self.assertEqual(self.a.sesiones, {})
        # y Nidus enseña su certificado a quien se lo pide (la app LocalSend lo exige)
        ctx = canal.contexto_con(self.cfg["cert"], self.cfg["llave"])
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cadata=self.b.cfg["cert"])
        s, visto = socket.create_server(("127.0.0.1", 0)), []

        def atiende():
            with ctx.wrap_socket(s.accept()[0], server_side=True) as x:
                leido = b""
                while b"{}" not in leido:       # cerrar con el cuerpo a medio leer cortaría la respuesta
                    leido += x.recv(4096)
                visto.append(localsend.huella_de(x.getpeercert(True)))
                x.sendall(b"HTTP/1.0 200 OK\r\n\r\n")
        h = threading.Thread(target=atiende, daemon=True)
        h.start()
        self.assertEqual(self.b._peticion({**self.disp, "puerto": s.getsockname()[1]}, "POST", "/", b"{}", 5)[0], 200)
        h.join(5)
        s.close()
        self.assertEqual(visto, [self.b.cfg["huella"]])

    def test_nadie_le_quita_el_cifrado_a_otro(self):
        yo = {"alias": "Ana", "fingerprint": "CD" * 32, "port": 53317, "protocol": "https"}
        self.assertTrue(self.b.registrar(yo, "10.0.0.5"))
        self.assertFalse(self.b.registrar({**yo, "protocol": "http"}, "10.0.0.66"))
        self.assertEqual(self.b.dispositivos["CD" * 32]["ip"], "10.0.0.5")

    def test_sin_https_tambien_y_con_topes(self):
        self.assertEqual(self.b._peticion({**self.disp, "protocolo": "http"}, "GET", localsend.API + "/info", None, 5)[0], 200)
        srv, pets = self.a.servidor, [object() for _ in range(60)]
        self.assertFalse(srv.verify_request(object(), ("8.8.8.8", 1)))                              # nadie desde internet
        self.assertEqual([srv.verify_request(p, ("10.0.0.7", 1)) for p in pets].count(True), srv.topes[1])
        for p in pets:
            srv.conexiones.pop(p, None)
        mudas = [socket.create_connection(("127.0.0.1", localsend.PUERTO)) for _ in range(3)]       # conectan y callan
        self.assertEqual(self.b._peticion(self.disp, "GET", localsend.API + "/info", None, 5)[0], 200)
        for m in mudas:
            m.close()
        self.assertTrue(esperar(lambda: not srv.conexiones, 5, 0.05))

    def test_los_enlaces_caducan(self):
        co = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, self.a)
        f = self.dir / "foto.jpg"
        f.write_bytes(b"foto")
        t = co.compartir(str(f))
        pedir = lambda x: self.b._peticion(self.disp, "GET", "/nidus/compartido/" + x, None, 5)
        self.assertEqual(pedir(t)[0], 404)                          # por la red local no: solo por el túnel
        h = mock.Mock()
        co.servir_compartido(h, t)
        h.send_response.assert_called_once_with(200)
        self.assertGreater(co.estado_ui()["compartidos"][0]["caduca"], time.time() + 6 * 86400)
        co.cfg["compartidos"][t]["creado"] -= p2p.DURA_ENLACE + 1
        co.servir_compartido(h, t)
        self.assertEqual(h._json.call_args[0][0], 404)
        self.assertEqual(co.estado_ui()["compartidos"], [])

    def _pedir(self, ip, sigue=lambda: True, alias="X", **mas):
        r = []
        threading.Thread(target=lambda: r.append(self.a.preparar_recepcion(
            {"info": {"alias": alias, **mas}, "files": {"1": {"fileName": "a", "size": 1}}}, ip, sigue=sigue)), daemon=True).start()
        return r

    def test_un_desconocido_no_ocupa_la_puerta(self):
        self.a.conecta = mock.Mock(reconocer=lambda cred, archivos: "Ana" if cred else "")
        malo = self._pedir("10.0.0.66")
        self.assertTrue(esperar(lambda: self.a.estado()["solicitudes"], 5, 0.05))
        otro = self._pedir("10.0.0.67")                                    # entre desconocidos, de uno en uno
        self.assertTrue(esperar(lambda: otro, 5, 0.05))
        self.assertEqual(otro[0][0], 409)
        ana = self._pedir("10.0.0.5", nidus={"clave": "aa"})                # tu contacto pasa por delante
        self.assertTrue(esperar(lambda: len(self.a.estado()["solicitudes"]) == 2, 5, 0.05))
        self.a.responder(next(s["sesion"] for s in self.a.estado()["solicitudes"] if s["contacto"]), True)
        self.assertTrue(esperar(lambda: ana, 5, 0.05))
        self.assertEqual((ana[0][0], malo), (200, []))
        self.a.responder(self.a.estado()["solicitudes"][0]["sesion"], False)
        # con «aceptar siempre», pedir y no mandar nada tampoco deja a los demás fuera
        self.a.sesiones.clear()
        self.cfg["auto"] = True
        self.assertTrue(esperar(lambda: malo, 5, 0.05))
        pide = lambda ip: self.a.preparar_recepcion({"info": {}, "files": {"1": {"fileName": "a", "size": 1}}}, ip)     # noqa: E731
        self.assertEqual((pide("10.0.0.70")[0], pide("10.0.0.71")[0]), (200, 409))
        ses = next(iter(self.a.sesiones.values()))
        ses["ultimo"] -= localsend.ABANDONO + 1
        ses["archivos"]["1"]["en_curso"] = True                             # un archivo grande que sigue llegando no se abandona
        self.assertEqual(pide("10.0.0.72")[0], 409)
        ses["archivos"]["1"]["en_curso"] = False
        self.assertEqual(pide("10.0.0.73")[0], 200)
        # y quien insiste, espera
        self.assertIn(429, [pide("10.0.0.80")[0] for _ in range(localsend.MENSAJES + 1)])

    def test_quien_pide_y_cuelga_no_deja_nada(self):
        for d in (self.disp, {**self.disp, "protocolo": "http"}):
            c = self.b._conexion(d, 5)
            c.request("POST", localsend.API + "/prepare-upload", json.dumps({"info": {}, "files": {"1": {"fileName": "a", "size": 1}}}))
            self.assertTrue(esperar(lambda: self.a.estado()["solicitudes"], 5, 0.05))
            time.sleep(1.2)
            self.assertTrue(self.a.estado()["solicitudes"], d["protocolo"])        # mientras espera, sigue
            c.close()
            self.assertTrue(esperar(lambda: not self.a.estado()["solicitudes"], 5, 0.05), d["protocolo"])

    def test_descargar_un_enlace_con_topes(self):
        co = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, self.a)
        paso, manda = threading.Event(), {}

        class Otro(http.server.BaseHTTPRequestHandler):
            log_message = lambda *a: None       # noqa: E731

            def do_GET(self):
                self.send_response(200)
                for k, v in manda["cabeceras"].items():
                    self.send_header(k, v)
                self.end_headers()
                try:
                    for t in manda["trozos"]:
                        self.wfile.write(t)
                        self.wfile.flush()
                        paso.wait(10) if manda.get("lento") else None
                except OSError:
                    pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Otro)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        co.tunel = lambda t: srv.server_address[1]
        enlace = f"{p2p.PREFIJO}{ticket_de(co.clave)}/{'ab' * 16}"

        def baja(**que):
            manda.clear()
            manda.update(que)
            return co.descargas[co.descargar_enlace(enlace)]
        fin = lambda st: self.assertTrue(esperar(lambda: st["estado"] not in ("conectando", "descargando"), 10, 0.02)) or st       # noqa: E731
        st = fin(baja(cabeceras={"Content-Length": "4", "X-Nombre": "..%2Ffoto%E2%80%AEgpj.exe"}, trozos=[b"foto"]))
        self.assertEqual((st["estado"], Path(st["ruta"]).name), ("ok", "fotogpj.exe"))      # el nombre se ve como es
        self.assertIn("cuánto ocupa", fin(baja(cabeceras={}, trozos=[b"x" * 100]))["error"])
        self.assertIn("sitio", fin(baja(cabeceras={"Content-Length": str(10 ** 15)}, trozos=[]))["error"])
        st = baja(cabeceras={"Content-Length": "1000000"}, trozos=[b"x" * 70000] * 3, lento=True)
        self.assertTrue(esperar(lambda: st["bytes"], 5, 0.02))
        co.cancelar_descarga(st["id"])
        paso.set()
        time.sleep(0.5)
        self.assertEqual((st["estado"], sorted(f.name for f in self.dir.iterdir())), ("cancelada", ["fotogpj.exe"]))

    def test_por_internet_siempre_pregunta(self):
        self.cfg["auto"] = True
        res = {}
        threading.Thread(target=lambda: res.update(r=self.a.preparar_recepcion(
            {"info": {"alias": "X"}, "files": {"1": {"fileName": "a", "size": 1}}}, "127.0.0.1", internet=True)), daemon=True).start()
        self.assertTrue(esperar(lambda: self.a.estado()["solicitudes"], 5, 0.05))
        self.a.responder(self.a.estado()["solicitudes"][0]["sesion"], False)
        self.assertTrue(esperar(lambda: "r" in res, 5, 0.05))
        self.assertEqual(res["r"][0], 403)

    def test_un_texto_roto_no_deja_la_ventana_sin_datos(self):
        """Medio carácter («\\ud800») en un nombre no se puede escribir en UTF-8: antes, la ventana se quedaba en blanco una hora."""
        roto = "Ana\ud800"
        with mock.patch.object(sistema, "notificar") as avisos:
            fp = self.a.registrar({"alias": roto, "fingerprint": "EF" * 32, "deviceType": roto, "deviceModel": roto}, "10.0.0.7")
            self.a.preparar_recepcion({"info": {"alias": roto}, "files": {"1": {"fileName": "m", "fileType": "text/plain", "preview": "hola " + roto}}}, "10.0.0.7")
        self.assertEqual(fp, "EF" * 32)
        json.dumps(self.a.estado(), ensure_ascii=False).encode()
        str(avisos.call_args_list).encode()
        h = mock.Mock(wfile=io.BytesIO())
        servidor.Panel._json(h, {"nombre": roto})           # y si algo se escapa, se enseña con «?»
        self.assertEqual(json.loads(h.wfile.getvalue()), {"nombre": "Ana?"})
        self.assertEqual(localsend.partes_seguras(roto + ".txt"), ["Ana?.txt".replace("?", "_")])

    def test_peticiones_absurdas_no_rompen_nada(self):
        for malo in ({"files": {"1": {"size": "x"}}}, {"files": {"1": {"size": float("inf")}}}, {"files": {"1": 5}}, {"files": [1]}, {"info": 5, "files": {"1": {}}},
                     {"files": {}}, {}):
            self.assertEqual(self.a.preparar_recepcion(malo, "10.0.0.7")[0], 400, malo)
        self.assertFalse(self.a.registrar({"port": float("inf"), "fingerprint": "x"}, "10.0.0.7"))
        for cuerpo in (b"[" * 100000, b"{", b"5"):
            self.assertEqual(self.b._peticion(self.disp, "POST", localsend.API + "/prepare-upload", cuerpo, 5)[0], 400)
        self.assertEqual(self.a.sesiones, {})

    def test_el_permiso_vale_para_un_solo_envio(self):
        self._responder(True)
        r = self.b.preparar_envio(self.disp, [{"nombre": "uno.txt", "tam": 3}])
        ses = next(iter(self.a.sesiones))
        k, a = next(iter(self.a.sesiones[ses]["archivos"].items()))
        q = {"sessionId": ses, "fileId": k, "token": a["token"]}
        self.assertEqual(self.a.recibir_archivo({**q, "token": "ñ"}, [b"no"], 2), 403)

        def otro_a_la_vez():
            self.assertEqual(self.a.recibir_archivo(q, [b"no"], 2), 409)
            yield b"uno"
        self.assertEqual(self.a.recibir_archivo(q, otro_a_la_vez(), 3), 200)
        self.assertIn(self.a.recibir_archivo(q, [b"otra vez"], 8), (403, 409))
        self.assertEqual([f.name for f in self.dir.iterdir()], ["uno.txt"])
        self.b.envios.clear()
        self.assertTrue(r)

    def test_dos_con_el_mismo_nombre_a_la_vez(self):
        juntos = threading.Barrier(6)

        def trozos(n):
            juntos.wait(10)
            yield b"%d" % n
        hilos = [threading.Thread(target=lambda n=n: localsend.guardar_flujo(self.dir / "foto.jpg", trozos(n))) for n in range(6)]
        [h.start() for h in hilos]
        [h.join(20) for h in hilos]
        self.assertEqual(sorted(f.read_bytes() for f in self.dir.iterdir()), [b"%d" % n for n in range(6)])      # ninguno pisa a otro

    def test_una_pagina_web_no_pide_nada(self):
        """Ni con el origen que pone el navegador ni con un nombre que apunte a este equipo (DNS rebinding)."""
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE

        def pide(metodo="GET", ruta="/api/localsend/v2/info", **cabeceras):
            c = http.client.HTTPSConnection("127.0.0.1", localsend.PUERTO, context=ctx, timeout=10)
            with contextlib.closing(c):
                c.request(metodo, ruta, b"{}" if metodo == "POST" else None, {k.replace("_", "-"): v for k, v in cabeceras.items()})
                return c.getresponse().status
        for h in ("127.0.0.1", "192.168.1.5:53317", "[fe80::1]:53317"):
            self.assertEqual(pide(Host=h), 200, h)
        for h in ("malo.example", "malo.example:53317", "nidus", "localhost:53317", "[mal"):
            self.assertEqual(pide(Host=h), 403, h)
        self.assertEqual(pide(Origin="https://malo.example"), 403)
        self.assertEqual(pide(Sec_Fetch_Site="cross-site"), 403)
        self.assertEqual(pide("POST", "/api/localsend/v2/prepare-upload", Origin="null"), 403)
        self.assertEqual(self.a.estado()["solicitudes"], [])

    def test_nombres_imposibles(self):
        p = localsend.partes_seguras
        self.assertEqual(p("CON"), ["_CON"])
        self.assertEqual(p("carpeta/nul.txt/Com1"), ["carpeta", "_nul.txt", "_Com1"])
        self.assertEqual(p("consola.txt"), ["consola.txt"])
        self.assertEqual([p(x) for x in ("COM¹.txt", "lpt²", "CONIN$", "conout$.log")], [["_COM¹.txt"], ["_lpt²"], ["_CONIN$"], ["_conout$.log"]])
        largo = p("ñ" * 400 + ".jpeg")[0]
        self.assertLessEqual(len(largo.encode()), 200)
        self.assertTrue(largo.endswith("ñ.jpeg"))
        (self.dir / largo).write_text("cabe")

    def test_lo_que_se_oye_en_la_red_no_mata_la_escucha(self):
        oido = []
        class Red:                                          # noqa: E306 — un multicast de mentira
            paquetes = [(b"[" * 60000, ("10.0.0.7", 1)), (b"\xff\xfe", ("10.0.0.7", 1)), (b'{"port": Infinity}', ("10.0.0.7", 1)), (b"5", ("10.0.0.7", 1)),
                        (json.dumps({"alias": "De fuera", "fingerprint": "A1" * 32}).encode(), ("8.8.8.8", 1)),
                        (json.dumps({"alias": "Buena", "fingerprint": "B2" * 32}).encode(), ("10.0.0.7", 1))]
            def recvfrom(_, n):                             # noqa: E301
                if Red.paquetes:
                    return Red.paquetes.pop(0)
                self.b.udp = None
                raise OSError
        self.b.udp = Red()
        h = threading.Thread(target=lambda: oido.append(self.b._escuchar(*([self.b.udp] if self.b._escuchar.__code__.co_argcount > 1 else []))), daemon=True)
        h.start()
        h.join(10)
        self.assertFalse(h.is_alive())
        self.assertEqual([d["alias"] for d in self.b.dispositivos.values()], ["Buena"])

    def test_cuerpo_cortado_no_vale(self):
        """Un envío por trozos que se corta no puede pasar por completo."""
        entero = b"3\r\nabc\r\n0\r\n\r\n"
        for corte in range(len(entero) - 4):
            h = types.SimpleNamespace(headers={"Transfer-Encoding": "chunked"}, rfile=io.BytesIO(entero[:corte]))
            with self.assertRaises((ValueError, OSError), msg=corte):
                b"".join(localsend.leer_cuerpo(h))

    def test_cuerpo_troceado_con_limite(self):
        """Con «Transfer-Encoding: chunked» también hay tope (antes, cualquiera en la red podía llenar la RAM)."""
        trozo = b"x" * 1000
        datos = b"".join(b"%x\r\n%s\r\n" % (len(trozo), trozo) for _ in range(5)) + b"0\r\n\r\n"
        h = types.SimpleNamespace(headers={"Transfer-Encoding": "chunked"}, rfile=io.BytesIO(datos))
        self.assertEqual(len(b"".join(localsend.leer_cuerpo(h, 5000))), 5000)
        for maximo, cuerpo in ((4999, datos), (None, b"-10\r\n" + datos)):
            h.rfile = io.BytesIO(cuerpo)
            with self.assertRaises(ValueError):
                b"".join(localsend.leer_cuerpo(h, maximo))


class NuncaSeDetiene(unittest.TestCase):
    """P1 (2026-12-22): Nidus se cerraba o dejaba de copiar sin dejar rastro."""

    def test_hasta_manana_es_hasta_manana(self):
        """«Hasta mañana» eran 12 horas: pausado a las 9 de la mañana, volvía a las 9 de la noche."""
        for ahora, horas in (((9, 0), 23), ((23, 30), 8.5), ((2, 0), 6), ((5, 0), 27)):
            self.assertEqual(nidus.hasta_manana(datetime(2026, 12, 31, *ahora)), horas * 60)

    def _supervisar(self, codigos):
        lanzados, esperas = [], []

        class Hijo:
            def __init__(self, orden, **_):
                lanzados.append(orden[3:])

            def wait(self):
                return codigos[len(lanzados) - 1]

            def poll(self):
                return 0
        antes = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
        try:
            nidus.supervisar(["--x"], lanzar=Hijo, dormir=esperas.append)
        finally:
            for s, h in antes.items():
                signal.signal(s, h)
        return lanzados, esperas

    def test_se_vuelve_a_abrir_si_se_cae(self):
        lanzados, esperas = self._supervisar([-11, 1, 0])
        self.assertEqual(lanzados, [["--x"], ["--segundo-plano"], ["--segundo-plano"]])
        self.assertEqual(esperas, [1] * (5 + 15))      # de segundo en segundo: si piden cerrarlo, no lo reabre

    def test_con_otro_nidus_abierto_no_se_toca_su_rclone(self):
        for libre in (True, False):
            with mock.patch.object(sistema, "cerrar_huerfanos") as cerrar, mock.patch.object(nidus, "puerto_libre", return_value=libre):
                self._supervisar([0])
            self.assertEqual(cerrar.called, libre)

    def test_si_la_carpeta_ya_no_esta_no_insiste(self):
        with mock.patch.object(nidus, "APP_DIR", Path(tempfile.gettempdir()) / "ya-no-existe"):
            self.assertEqual(self._supervisar([1, 1, 0]), ([["--x"]], []))

    def _abrir(self, *args, **cambios):
        avisos = []
        with mock.patch.multiple(nidus, avisar=lambda *t: avisos.append(t), **cambios), \
                mock.patch.multiple(sistema, REGISTRO=None, MOTORES=None), \
                mock.patch.object(sys, "argv", ["nidus.py", *args]), mock.patch.object(nidus.time, "sleep"):
            return nidus.main(), avisos

    def test_en_una_carpeta_de_solo_lectura_lo_dice(self):
        """M12: no podía guardar nada, se caía, y el proceso padre lo reabría sin fin y sin decir nada."""
        app = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, app, True)
        with mock.patch.object(nidus, "APP_DIR", app):
            self.assertTrue(nidus.se_puede_escribir())
            self.assertEqual(list((app / "datos").iterdir()), [])
            for error, puede in ((errno.EROFS, False), (errno.EACCES, False), (errno.ENOSPC, True)):
                with mock.patch.object(nidus.os, "open", side_effect=OSError(error, "x")):
                    self.assertEqual(nidus.se_puede_escribir(), puede)
            codigo, avisos = self._abrir(nidus_en_marcha=lambda: False, se_puede_escribir=lambda: False,
                                         supervisar=lambda *_: self.fail("no hay que insistir"))
        self.assertEqual((codigo, avisos[0][0]), (1, "Nidus no puede abrirse"))

    def test_otro_programa_en_su_puerto(self):
        """M10 y M11: si no hablaba HTTP, Nidus se caía; si era otro programa, se cerraba callado."""
        with socket.create_server(("127.0.0.1", 0)) as s:
            def raro():
                c, _ = s.accept()
                with c:
                    c.recv(1000)
                    c.sendall(b"SSH-2.0-otra cosa\r\n")
            threading.Thread(target=raro, daemon=True).start()
            with mock.patch.object(nidus, "URL", f"http://127.0.0.1:{s.getsockname()[1]}/"):
                self.assertFalse(nidus.nidus_en_marcha())
        falso = {n: types.SimpleNamespace(**{c: mock.MagicMock()}) for n, c in (("localsend", "LocalSend"), ("motor", "Motor"), ("p2p", "Conecta"))}
        falso["servidor"] = types.SimpleNamespace(App=mock.MagicMock(), crear=mock.Mock(side_effect=OSError(98, "ocupado")))
        ganchos = sys.excepthook, threading.excepthook
        try:
            with mock.patch.dict(sys.modules, falso), mock.patch.object(sistema, "bajar_prioridad"), \
                    mock.patch.object(nidus.os, "open", side_effect=OSError):
                codigo, avisos = self._abrir("--hijo", nidus_en_marcha=lambda: False)
        finally:
            sys.excepthook, threading.excepthook = ganchos
        self.assertFalse(codigo, "con 0, el proceso padre no lo reabre")
        self.assertIn("Otro programa", avisos[0][1])

    def test_lo_de_este_pc_no_pasa_por_el_proxy(self):
        """M5: con un proxy en el sistema, las llaves de Nidus y de rclone le llegaban a él (o no se conectaba)."""
        with socket.create_server(("127.0.0.1", 0)) as s:
            def contestar():
                c, _ = s.accept()
                with c:
                    c.recv(1000)
                    c.sendall(b"HTTP/1.0 200 OK\r\n\r\nnidus")
            threading.Thread(target=contestar, daemon=True).start()
            sistema._sin_proxy.cache_clear()
            with mock.patch.dict(os.environ, http_proxy="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9", no_proxy="", NO_PROXY=""):
                with sistema.abrir_local(f"http://127.0.0.1:{s.getsockname()[1]}/", 5) as r:
                    self.assertEqual(r.read(), b"nidus")
        raiz = Path(__file__).resolve().parent.parent
        for py in raiz.glob("*.py"):       # quien hable con internet o con este PC, por las dos funciones de sistema.py
            if py.name != "sistema.py":
                self.assertNotIn("urlopen(", py.read_text(encoding="utf-8"), py.name)

    def test_si_lo_cierras_no_vuelve(self):
        self.assertEqual(self._supervisar([0]), ([["--x"]], []))

    @unittest.skipIf(sistema.WIN, "usa un enlace simbólico como rclone de mentira")
    def test_ningun_rclone_sobrevive_a_nidus(self):
        base = Path(tempfile.mkdtemp())
        falso = base / "rclone"
        falso.symlink_to(shutil.which("sleep"))
        ajeno = subprocess.Popen(["sleep", "60"])   # como si el sistema hubiera reutilizado el número
        try:
            with mock.patch.multiple(sistema, MOTORES=base / "motores.pid", _motores=[], _motores_cerrados=False):
                uno, dos = (sistema.lanzar_motor([str(falso), "60"]) for _ in range(2))
                time.sleep(0.3)
                self.assertEqual((base / "motores.pid").read_text(), f"{uno.pid} {dos.pid}")
                (base / "motores.pid").write_text(f"{uno.pid} {dos.pid} {ajeno.pid}")
                sistema.cerrar_huerfanos()   # Nidus se cayó: los cierra el proceso padre
                self.assertEqual((uno.wait(5), dos.wait(5)), (-signal.SIGTERM, -signal.SIGTERM))
                self.assertIsNone(ajeno.poll(), "ha cerrado un programa que no era suyo")
                self.assertFalse((base / "motores.pid").exists())
                tres = sistema.lanzar_motor([str(falso), "60"])
                sistema.cerrar_motores()     # salida normal o apagado del PC
                self.assertEqual(tres.wait(5), -signal.SIGTERM)
                with self.assertRaises(OSError):   # un hilo rezagado ya no abre otro
                    sistema.lanzar_motor([str(falso), "60"])
        finally:
            ajeno.kill()
            ajeno.wait()
            shutil.rmtree(base)

    def test_la_bandeja_que_falla_no_cierra_nidus(self):
        class M:
            parar_ev = threading.Event()
        veces, original, espera = [], nidus._icono_bandeja, M.parar_ev.wait
        M.parar_ev.wait = lambda *_: False

        def falla(motor_, salida, app):
            veces.append(1)
            if len(veces) == 1:
                raise RuntimeError("el panel se reinició")
            if len(veces) == 3:
                salida.set()   # el usuario pulsa «Salir»
        nidus._icono_bandeja = falla
        try:
            nidus.bandeja(M, None)
        finally:
            nidus._icono_bandeja, M.parar_ev.wait = original, espera
        self.assertEqual(len(veces), 3)

    def test_un_fallo_inesperado_no_mata_la_copia(self):
        base = Path(tempfile.mkdtemp())
        try:
            m = motor.Motor(datos=base)
            t = motor.Trabajo({"id": "a", "origen": str(base), "nube": "n", "espejo": "e", "historial": "h"})

            def rompe(_t):
                raise KeyError("sorpresa")
            m._protegido(rompe, t, t=t)
            self.assertEqual(t.estado, "error")
            self.assertGreater(t.reintento, time.time() + 60)
        finally:
            shutil.rmtree(base)

    def test_lo_ilegible_se_rescata_solo_una_vez(self):
        base = Path(tempfile.mkdtemp())
        try:
            (base / "datos").mkdir()
            m = motor.Motor(datos=base / "datos")
            t = motor.Trabajo({"id": "a", "origen": str(base), "nube": "n", "espejo": "e", "historial": "h"})
            m.trabajos = [t]
            for n in ("roto.bin", "con-copia.bin"):
                (base / n).write_bytes(b"x")
                m._apuntar(t, str(base / n), "read x: input/output error")
            m.rc.llamar = lambda _c, fs, remote: {"item": {"Size": 1} if remote == "con-copia.bin" else None}
            subidos = []
            m._subir_flujo = lambda p, _leer, _e: subidos.append(os.path.basename(p["ruta"]))
            for _ in range(3):
                m._rescate_solo()
            self.assertEqual(subidos, ["roto.bin"])      # ni se repite ni pisa la copia buena de la nube
            self.assertIn(str(base / "roto.bin"), json.loads((base / "datos" / "config.json").read_text())["rescates"])
        finally:
            shutil.rmtree(base)

    def test_registro_con_tope_y_sin_repetir(self):
        base = Path(tempfile.mkdtemp())
        sistema.REGISTRO = base / "errores.log"
        try:
            for _ in range(3):
                sistema.registrar("x", ValueError("hola"))
            self.assertEqual(sistema.REGISTRO.read_text().count("ValueError: hola"), 1)
            sistema.REGISTRO.write_bytes(b"z" * (sistema.REGISTRO_MAX + 10))
            sistema.registrar("y", "otro")
            self.assertLess(sistema.REGISTRO.stat().st_size, sistema.REGISTRO_MAX)
            self.assertIn("otro", sistema.REGISTRO.read_text())
        finally:
            sistema.REGISTRO = None
            shutil.rmtree(base)


class CopiaVigilada(unittest.TestCase):
    """Ronda 2 del motor: lo que dejaba la copia en vivo a medias sin decirlo. Sin rclone."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        for d in ("datos", "o/A", "o/B"):
            (self.base / d).mkdir(parents=True)
        (self.base / "o" / "A" / "f").write_text("x")
        self.m = motor.Motor(datos=self.base / "datos")
        self.t = motor.Trabajo({"id": "a", "origen": str(self.base / "o"), "nube": "n", "espejo": "e", "historial": "h"})
        self.m.trabajos = [self.t]
        self.m.rc.llamar = lambda *_a, **_k: {}

    def test_una_carpeta_a_la_que_se_llega_por_un_enlace(self):
        """macOS da la ruta de verdad (/private/tmp/x) de lo elegido como /tmp/x: la copia en vivo no veía ningún cambio."""
        real, enlace = str(self.base / "o"), str(self.base / "enlace")
        for ruta, sale in ((real + "/A/f", enlace + "/A/f"), (real, enlace), (real + "tro/f", real + "tro/f"), (enlace + "/A", enlace + "/A"), ("", "")):
            self.assertEqual(motor.sin_enlace(ruta.replace("/", os.sep), enlace, real), sale.replace("/", os.sep))
        self.assertEqual(motor.sin_enlace(os.sep + "Users", os.path.join(enlace, "Disco"), os.sep), os.path.join(enlace, "Disco", "Users"))
        t = motor.Trabajo({"id": "b", "origen": enlace, "nube": "n", "espejo": "e", "historial": "h"})
        e = types.SimpleNamespace(event_type="created", src_path=os.path.join(real, "A", "g"), dest_path="", is_directory=False)
        t.aviso_disco(e, lambda r: motor.sin_enlace(r, enlace, real))
        self.assertEqual(t.sucias, {"A"})

    def test_no_copiar_se_aplica_al_momento(self):
        with mock.patch.object(self.m, "_relanzar"):
            self.m._preparar(self.t)
        self.t.forzar, self.m.cfg["excluir"] = False, []
        self.assertFalse(self.t.excl("A/f"))
        self.m.fijar_excluir([" A/f ", ""])
        self.assertTrue(self.t.excl("A/f"))
        self.assertFalse(self.t.forzar)
        self.m.fijar_excluir([])
        self.assertTrue(self.t.forzar, "lo que se vuelve a copiar aún no está en la nube")
        self.assertRaises(ValueError, self.m.fijar_excluir, ["*"])

    def test_lo_subido_durante_una_revision_se_repasa(self):
        def mientras(t, *_):
            t.evento("moved", t.local("A"), t.local("C"), True)
            t.evento("created", t.local("B/nuevo"), "", False)
            t.tomar()                                   # la copia en vivo lo sube con la revisión a medias
        self.m._sincronizar = mientras
        self.m._revisar(self.t)
        self.assertEqual((self.t.sucias, self.t.arboles, self.t.borradas), ({"B"}, {"C"}, {"A"}))
        self.assertEqual((self.t.estado, self.t.revisando), ("pendiente", False))

    # ---- ronda 3
    @unittest.skipUnless(sistema.SO == "Linux", "inotify")
    def test_sin_cupo_se_mira_el_disco_cada_hora(self):
        """watchdog se calla cuando Linux no le deja vigilar una carpeta nueva: lo que entrara en ella no se copiaba."""
        t, ev = self.t, types.SimpleNamespace
        t.vivo, t.estado, t.c["al_dia_hasta"], self.m._cupo = True, "al_dia", 1.0, time.time()
        with mock.patch.object(motor, "cupo_lleno", return_value=True) as cupo:
            self.m._comprobar_cupo(t, time.time())
            cupo.assert_not_called()                          # sin carpetas nuevas, solo cada 10 minutos
            t.aviso_disco(ev(event_type="created", src_path=t.local("N"), dest_path="", is_directory=True))
            self.m._comprobar_cupo(t, time.time())
            self.assertTrue(t.limite)
            self.m.cerrar_sesion()
            self.assertEqual(t.c["al_dia_hasta"], 1.0, "puede haber cambios que nadie ha visto")
            self.m.rc.estado, self.m.inicio, t.ultimo_escaneo = "listo", 0.0, 0.0
            self.m._discos = self.m._reparado = time.time()
            t.c["ultima_revision"] = time.time()
            with mock.patch.object(self.m, "_buscar_cambios") as buscar:
                self.m._vuelta_revision()
            buscar.assert_called_once_with(t, 1.0)

    def test_un_archivo_danado_no_obliga_a_empezar_de_cero(self):
        """P13: con un solo archivo ilegible, «al día hasta» no avanzaba y cada arranque volvía a mirar todo lo del último día."""
        t, dia = self.t, lambda: self.t.c["al_dia_hasta"]
        malo = os.path.join(t.base_local, "malo.bin")
        self.m.problemas[malo] = {"trabajo": t.c["id"], "ruta": malo, "clase": "lectura", "estado": "", "hora": time.time(), "intentos": 0, "firma": None}
        t.vivo, t.c["al_dia_hasta"], t.montadas = True, 5.0, t.conectadas()
        t.arboles, t.al_dia_pendiente = {"nueva"}, 1000.0                  # lo cambiado con Nidus cerrado, ya en la cola
        with mock.patch.multiple(self.m, _op=mock.DEFAULT, _reiniciar_stats=mock.DEFAULT, _recoger_problemas=mock.DEFAULT, _empezar=mock.DEFAULT):
            self.m._lote(t)
        self.assertEqual((t.estado, dia()), ("problemas", 1000.0), "tras subirlo")
        self.m._vigilar_discos()
        self.assertGreater(dia(), 2000, "con todo subido, mientras vigila")
        t.c["al_dia_hasta"] = 5.0
        self.m.cerrar_sesion()
        self.assertGreater(dia(), 2000, "al cerrar Nidus")
        self.assertIn(malo, self.m.problemas, "y el archivo dañado no se olvida")

    def test_con_cambios_sin_parar_no_se_repite_la_misma_busqueda(self):
        """P13: con otros programas escribiendo siempre queda algo en la cola. «Al día hasta» no avanzaba y, cada vez que Linux perdía
        avisos, se volvían a comparar las mismas 704 carpetas (unos 40 minutos)."""
        t, dia = self.t, lambda: self.t.c["al_dia_hasta"]
        falla = []

        def op(t, *_):   # mientras se sube, cambia otra cosa
            t.sucias.add("otra")
            if falla:
                raise motor.RcError(falla[0])
        t.vivo, t.c["al_dia_hasta"], t.montadas = True, 5.0, t.conectadas()
        with mock.patch.multiple(self.m, _op=op, _reiniciar_stats=mock.DEFAULT, _recoger_problemas=mock.DEFAULT, _empezar=mock.DEFAULT):
            t.arboles, t.al_dia_pendiente = {"nueva"}, 1000.0
            falla.append("algo raro")
            self.m._lote(t)
            self.assertEqual((dia(), t.al_dia_pendiente), (5.0, 1000.0), "si algo falla, no se da por subido")
            falla.clear()
            self.m._lote(t)
            self.assertEqual((t.estado, dia(), t.al_dia_pendiente), ("pendiente", 1000.0, 0.0))
            t.al_dia_pendiente = 0.0
            with mock.patch.object(t, "tomar", side_effect=lambda de=t.tomar: (de(), setattr(t, "al_dia_pendiente", 2000.0))[0]):
                self.m._lote(t)
            self.assertEqual((dia(), t.al_dia_pendiente), (1000.0, 2000.0), "lo encontrado a mitad de un lote espera al siguiente")

    def test_cerrar_a_mitad_de_una_subida_guarda_lo_avanzado(self):
        """P13: «al día hasta» se escribe cada 6 h; al cerrar con algo en la cola se perdía lo avanzado desde la última vez."""
        t = self.t
        t.vivo, t.estado, t.montadas = True, "subiendo", t.conectadas()
        self.m._marcar_al_dia(t, 100000.0)
        self.m._marcar_al_dia(t, 105000.0)
        guardado = lambda: json.loads(self.m.cfg_path.read_text(encoding="utf-8"))["trabajos"][0]["al_dia_hasta"]
        self.assertEqual(guardado(), 100000.0, "en marcha no se escribe cada vez (discos dañados)")
        t.sucias.add("otra")
        self.m.cerrar_sesion()
        self.assertEqual(guardado(), 105000.0)

    @unittest.skipUnless(sistema.SO == "Linux", "inotify")
    def test_avisos_perdidos_se_buscan_en_el_disco(self):
        import struct
        import watchdog.events
        if not hasattr(watchdog.events, "EventsLostEvent"):       # la 7 ya no tiene esa clase
            from watchdog.observers.inotify_c import Inotify
            self.addCleanup(setattr, Inotify, "_parse_event_buffer", Inotify.__dict__["_parse_event_buffer"])
        t = self.t
        t.vivo, t.estado, t.c["al_dia_hasta"], t.montadas = True, "al_dia", 5.0, t.conectadas()
        motor.desbordes(self.m._perdidos)
        motor.desbordes(self.m._perdidos)                     # se llama una vez por respaldo: no se envuelve dos veces
        if hasattr(watchdog.events, "EventsLostEvent"):
            self.m._perdidos()                                # watchdog 7 avisa solo (on_events_lost)
        else:
            self.assertEqual(len(list(Inotify._parse_event_buffer(struct.pack("iIII", 1, 2, 0, 0)))), 1)
            self.assertFalse(t.perdidos)
            list(Inotify._parse_event_buffer(struct.pack("iIII", -1, 0x4000, 0, 0)))
        self.assertTrue(t.perdidos)
        with mock.patch.object(self.m, "_buscar_cambios") as buscar:
            self.m._vigilar_discos()
        buscar.assert_called_once_with(t, 5.0)
        self.assertFalse(t.perdidos)

    def test_en_windows_no_se_toca_inotify(self):
        """Importarlo en Windows da un TypeError (ctypes.CDLL(None)) y dejaba cada copia en «error», sin arrancar."""
        import watchdog.observers  # noqa: F401  (antes de fingir que esto es Windows)
        sin = {k: v for k, v in sys.modules.items() if not k.startswith("watchdog.observers.")}
        with mock.patch.object(sistema, "SO", "Windows"), mock.patch.object(sistema, "WIN", True), mock.patch.dict(sys.modules, sin, clear=True), \
                mock.patch("ctypes.CDLL", side_effect=TypeError("argument of type 'NoneType' is not iterable")):
            sys.modules["watchdog.observers.winapi"] = types.ModuleType("winapi")
            motor.desbordes(self.fail)
            self.assertFalse(motor.cupo_lleno(self.base))

    def test_en_windows_los_avisos_perdidos_no_apagan_la_vigilancia(self):
        """Con el error 1022, watchdog creía que habían borrado la carpeta y dejaba de vigilar."""
        import ctypes
        import watchdog.observers
        avisos, winapi = [], types.ModuleType("winapi")
        respuestas = [5, 0, OSError(22, "x"), OSError(22, "x")]
        respuestas[2].winerror, respuestas[3].winerror = 1022, 995       # 995: se ha pedido parar

        def leer(_h, _buf, _largo, _rec, _filtro, bytes_leidos, *_):
            x = respuestas.pop(0)
            if isinstance(x, OSError):
                raise x
            bytes_leidos._obj.value = x
            return 1
        winapi.ReadDirectoryChangesW = leer
        with mock.patch.object(sistema, "WIN", True), mock.patch.dict(sys.modules, {"watchdog.observers.winapi": winapi}), \
                mock.patch.object(watchdog.observers, "winapi", winapi, create=True):
            motor.desbordes(lambda: avisos.append(1))
            motor.desbordes(lambda: avisos.append(1))                    # una vez por respaldo: no se envuelve dos veces
        n = ctypes.c_uint(9)
        pide = lambda: (winapi.ReadDirectoryChangesW(0, b"", 0, True, 0, ctypes.byref(n), None, None), n.value, len(avisos))  # noqa: E731
        self.assertEqual([pide(), pide(), pide()], [(1, 5, 0), (1, 0, 1), (1, 0, 2)])
        self.assertRaises(OSError, pide)
        self.assertEqual(len(avisos), 2)

    def test_un_disco_sin_montar_no_es_una_carpeta_vacia(self):
        """Con el disco sin montar, su punto de montaje puede existir, vacío: todo parecía borrado."""
        t = self.t
        self.assertTrue(self.m._accesible(t))
        t.c["dispositivo"] = {"punto": str(self.base / "o"), "uuid": "x"}
        self.assertFalse(self.m._accesible(t))
        self.assertFalse(self.m._origen_ok(t))
        self.assertEqual(t.estado, "desconectado")
        self.assertIn("no está montado", t.detalle)
        def montado(cual):
            return mock.patch.multiple(sistema, dispositivo_de=lambda _r: {"punto": "p", "uuid": cual} if cual else {})
        with mock.patch.object(os.path, "ismount", return_value=True):
            with montado("x"):
                self.assertTrue(self.m._accesible(t))
            for otro in ("y", ""):               # M1: dos USB con el mismo nombre se montan en el mismo sitio
                with montado(otro):
                    self.assertFalse(self.m._origen_ok(t))
                    self.assertIn("otro distinto", t.detalle)

    def test_un_disco_de_dentro_cambiado_por_otro(self):
        """M1, con discos montados dentro de lo elegido: el nuevo no ocupa el sitio del de siempre."""
        t, disco = self.t, ["de siempre"]
        with mock.patch.object(sistema, "montajes_en", return_value=["B"]), \
                mock.patch.object(sistema, "dispositivo_de", side_effect=lambda _r: {"uuid": disco[0]}):
            t.mirar_interiores()
            self.assertEqual((t.fuera, t.c["discos"]), ([], {"B": "de siempre"}))
            disco[0] = "otro"
            t.mirar_interiores()
            self.assertEqual(t.fuera, ["B"])
            disco[0] = "de siempre"
            t.mirar_interiores()
            self.assertEqual(t.fuera, [])

    def test_un_disco_que_se_va_a_media_copia(self):
        """M2 y M3: rclone veía la carpeta vacía, no daba error, y la copia se daba por completa."""
        t, m = self.t, self.m
        t.c["dispositivo"], puesto = {"punto": str(self.base / "o"), "uuid": "x"}, [True]
        with mock.patch.object(os.path, "ismount", side_effect=lambda _r: puesto[0]), \
                mock.patch.object(sistema, "dispositivo_de", side_effect=lambda _r: {"uuid": "x"} if puesto[0] else {}), \
                mock.patch.multiple(m, _reiniciar_stats=mock.DEFAULT, _recoger_problemas=mock.DEFAULT, _marcar_al_dia=mock.DEFAULT) as hecho:
            m._sincronizar = lambda *_a: puesto.__setitem__(0, False)      # se desenchufa mientras se copia
            m._revisar(t)
            self.assertNotIn("ultima_revision", t.c)
            self.assertTrue(t.forzar)
            self.assertEqual(t.estado, "desconectado")
            puesto[0], hechas = True, []
            m._op = lambda _t, op, _g: (hechas.append(op), puesto.__setitem__(0, False))
            t.estado, t.sucias, t.al_dia_pendiente = "pendiente", {"A", "B"}, 1.0
            m._lote(t)
            self.assertEqual((len(hechas), t.estado), (1, "desconectado"))
            hecho["_marcar_al_dia"].assert_not_called()
            puesto[0] = True
            m._sincronizar = lambda *_a: None
            m._revisar(t)                                                  # y sin sustos, sí se completa
            self.assertIn("ultima_revision", t.c)
            self.assertFalse(t.forzar)

    def test_sin_nada_elegido_delante_no_se_copia_la_carpeta_entera(self):
        """M6: si el disco elegido se desmontaba justo antes de llamar a rclone, el filtro vacío lo dejaba pasar todo."""
        t, llamadas = self.t, []
        t.c.update(solo=["B"], montajes=["B"])
        self.m.rc.llamar = lambda op, **_k: llamadas.append(op) or {}
        self.m.correr = lambda op, *_a, **_k: llamadas.append(op)
        with self.assertRaisesRegex(motor.RcError, "no está conectado"):
            self.m._sincronizar_tal_cual(t, "", "g", {})
        self.assertEqual(llamadas, [])

    def test_quitar_una_exclusion_sobrevive_a_un_cierre(self):
        """M7: al abrir Nidus solo se miran las fechas desde `al_dia_hasta`, y lo que se excluía puede ser antiguo."""
        self.t.c["al_dia_hasta"] = 5.0
        self.m.fijar_excluir([*self.m.cfg["excluir"], "*.iso"])
        self.assertEqual(self.t.c["al_dia_hasta"], 5.0)
        self.m.fijar_excluir([p for p in self.m.cfg["excluir"] if p != "*.iso"])
        self.assertNotIn("al_dia_hasta", self.t.c)

    def test_reanudar_no_da_por_hecho_lo_que_falta(self):
        """M9: al reanudar con la primera copia a medias ponía «al día»."""
        for forzar, revisada, sale in ((True, 1.0, "preparando"), (False, 0, "preparando"), (False, 1.0, "al_dia")):
            self.t.estado, self.t.forzar, self.t.c["ultima_revision"] = "pausado", forzar, revisada
            self.m.pausar(0)
            self.assertEqual(self.t.estado, sale)

    def test_rutas_muy_largas_en_windows(self):
        """M13: pasadas las 260 letras, Windows dice que el archivo no existe, y se daba por borrado."""
        with mock.patch.object(sistema, "WIN", True):
            self.assertEqual(motor.larga("C:\\corta"), "C:\\corta")
            self.assertEqual(motor.larga("C:\\" + "a" * 260), "\\\\?\\C:\\" + "a" * 260)
            self.assertEqual(motor.larga("\\\\nas\\" + "a" * 260), "\\\\?\\UNC\\nas\\" + "a" * 260)
            self.assertEqual(motor.larga(motor.larga("C:\\" + "a" * 260)), motor.larga("C:\\" + "a" * 260))
        self.assertEqual(motor.larga("/" + "a" * 300) if not sistema.WIN else "/" + "a" * 300, "/" + "a" * 300)

    def test_un_disco_montado_dentro_que_se_va(self):
        t, archivados = self.t, []
        with mock.patch.object(self.m, "_relanzar"):
            self.m._preparar(t)
        with mock.patch.object(sistema, "montajes_en", return_value=["B"]):
            self.assertTrue(t.mirar_interiores())
            self.assertFalse(t.mirar_interiores())
            t.montadas = t.conectadas()
            self.assertEqual((t.montadas, t.excl("B/x")), (["B"], False))
        with mock.patch.object(sistema, "montajes_en", return_value=[]):
            self.assertTrue(self.m._origen_ok(t))
            self.assertIn("no se toca", t.nota)
            self.assertTrue(t.excl("B/x"), "su carpeta vacía no es «se ha borrado todo»")
            self.assertNotEqual(t.conectadas(), t.montadas)
            reglas = self.m._filtro(t.base_local, [], "")["FilterRule"]
            self.assertTrue(any(r.startswith("- /B") for r in reglas), reglas)
            shutil.rmtree(self.base / "o" / "B")              # algunos sistemas quitan también la carpeta
            self.m.correr = lambda cmd, *_a, **k: archivados.append(cmd)
            self.m._op(t, ("archivar", "B"), "v-a")
            self.assertEqual(archivados, [])
        with mock.patch.object(sistema, "montajes_en", return_value=["B"]):
            t.mirar_interiores()                              # y al volver, se copia otra vez
            self.assertEqual((t.fuera, t.excl("B/x")), ([], False))

    def test_montajes_de_linux(self):
        lineas = ("36 25 8:1 / /mnt/a rw - ext4 /dev/sda1 rw\n37 36 8:2 / /mnt/a/Mis\\040fotos rw shared:1 - ntfs3 /dev/sdb1 rw\n"
                  "38 36 7:1 / /mnt/a/snap rw - squashfs /dev/loop3 ro\n39 36 0:5 / /mnt/a/red rw - cifs //nas/x rw\n"
                  "40 36 0:6 / /mnt/a/tmp rw - tmpfs tmpfs rw\n41 25 8:3 / /mnt/ab rw - ext4 /dev/sdc1 rw\n")
        with mock.patch("builtins.open", mock.mock_open(read_data=lineas)), mock.patch.object(sistema, "SO", "Linux"), \
                mock.patch.object(os.path, "realpath", side_effect=lambda r: r):
            self.assertEqual(sistema.montajes_en("/mnt/a"), ["Mis fotos", "red"])

    def test_los_problemas_no_se_olvidan_al_reiniciar(self):
        ruta = str(self.base / "o" / "A" / "f")
        self.m._apuntar(self.t, ruta, "read error: input/output error")
        self.m.problemas["x"] = {**self.m.problemas[ruta], "ruta": "x", "trabajo": "quitado"}
        self.m.problemas["d"] = {**self.m.problemas[ruta], "ruta": "d", "clase": "danada", "error": "malo", "estado": "copiando"}
        self.m._cerrar(self.t)
        otro = motor.Motor(datos=self.base / "datos")
        self.assertEqual(set(otro.problemas), {ruta, "d"})
        self.assertEqual((otro.problemas["d"]["estado"], otro.rc.danadas), ("", {"d": "malo"}))
        self.assertEqual(motor.sigue_mal(otro.problemas[ruta]), motor.sigue_mal(self.m.problemas[ruta]))
        with mock.patch.object(self.m, "guardar") as guardar:
            self.m._cerrar(self.t)
        guardar.assert_not_called()                           # el disco no se escribe si no hay nada nuevo

    def test_un_respaldo_quitado_deja_de_subir(self):
        hecho = []

        def rc(cmd, **_):
            hecho.append(cmd)
            return {"jobid": 1, "finished": "job/stop" in hecho, "success": False}
        self.m.rc.llamar = rc
        self.m.trabajos = []
        self.assertRaises(motor.Cancelado, self.m.correr, "sync/sync", "r-a")
        self.assertIn("job/stop", hecho)

    def test_una_revision_larga_no_para_lo_demas(self):
        seguir, t = threading.Event(), self.t
        self.m.rc.estado, self.m.inicio, self.m._reparado = "listo", 0.0, time.time()
        t.forzar = True
        with mock.patch.object(self.m, "_revisar", side_effect=lambda _t: seguir.wait(10)) as revisar:
            antes = time.time()
            self.m._vuelta_revision()
            self.m._vuelta_revision()
            self.assertLess(time.time() - antes, 5)
            self.assertEqual(revisar.call_count, 1)
            seguir.set()
            self.m._hilos["revisar"].join(5)

    def test_se_avisa_si_la_copia_no_sale(self):
        t = self.t
        aviso = mock.patch.object(sistema, "notificar").start()
        self.addCleanup(mock.patch.stopall)
        self.m._fallo(t, motor.RcError("googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded"))
        self.assertIn("llena", aviso.call_args[0][0])
        t.mal, t.c["ultima_revision"] = ["a", "b", "c"], time.time() - 86400
        aviso.reset_mock()
        self.m._fallo(t, motor.RcError("algo raro"))
        aviso.assert_not_called()                  # un día malo no es para molestar
        t.c["ultima_revision"] = time.time() - 9 * 86400
        self.m._fallo(t, motor.RcError("algo raro"))
        self.m._fallo(t, motor.RcError("algo raro"))
        aviso.assert_called_once()
        self.assertIn("9 días", aviso.call_args[0][1])

    def test_subir_a_mano_ni_pisa_ni_se_lleva_las_claves(self):
        pedido = {}
        self.m.rc.llamar = lambda cmd, **p: pedido.update(cmd=cmd, **p) or {"jobid": 1}
        self.assertRaises(ValueError, self.m.subir, str(self.base / "datos"), "n", "")
        self.assertRaises(ValueError, self.m.subir, str(self.base / "datos" / "config.json"), "n", "")
        self.m.subir(str(self.base), "n", "x")
        self.assertTrue(pedido["_config"]["Suffix"])
        self.assertTrue(any("datos" in r for r in pedido["_filter"]["FilterRule"]), pedido["_filter"])
        self.m.subir(str(self.base / "o" / "A" / "f"), "n", "")
        self.assertEqual((pedido["cmd"], pedido["_config"]["SuffixKeepExtension"]), ("operations/copyfile", True))

    def test_nombres_con_dos_puntos_delante(self):
        self.assertEqual(self.t.rel(self.t.local("..fotos/a")), "..fotos/a")
        self.assertIsNone(self.t.rel(str(self.base / "datos")))
        self.assertIsNone(self.t.rel(str(self.base)))

    def test_borrar_en_windows_mira_tambien_la_nube(self):
        """Windows no dice si lo borrado era una carpeta: su copia se quedaba en la nube hasta la revisión."""
        with mock.patch.object(sistema, "WIN", True):
            self.t.evento("deleted", self.t.local("B/x"), "", False)
        self.assertEqual((self.t.sucias, self.t.escaneadas), ({"B"}, {"B"}))

    def test_una_revision_cortada_se_retoma(self):
        self.t.forzar = True
        self.m._sincronizar = mock.Mock(side_effect=motor.Cancelado())
        self.m._revisar(self.t)
        self.assertTrue(self.t.forzar)
        self.m._sincronizar = mock.Mock(side_effect=motor.RcError("algo raro"))   # no sale: la copia en vivo no espera
        self.m._revisar(self.t)
        self.assertEqual((self.t.forzar, self.t.reintento, self.t.estado), (False, 0.0, "error"))
        self.assertGreater(self.t.pronto, time.time() + 300)
        self.m._sincronizar = lambda *_: None
        self.m._revisar(self.t)
        self.assertEqual((self.t.estado, self.t.mal), ("al_dia", []))

    def test_una_operacion_imposible_no_atasca_las_demas(self):
        hechas = []

        def op(_t, o, _g):
            hechas.append("".join(o[1:]))
            if "A" in o[1:]:
                raise motor.RcError("nombre no admitido")
        self.m._op = op
        self.t.sucias = {"A", "B"}
        for vez in range(3):
            self.t.reintento = 0.0
            self.m._lote(self.t)
            self.assertEqual(self.t.sucias, {"A"} if vez < 2 else set())   # solo vuelve lo que falló
        self.assertEqual(hechas, ["AB", "A", "B", "A", "A"])   # las dos juntas y, como falla, cada una por su lado
        self.assertEqual(self.t.estado, "error")
        self.assertGreater(self.t.pronto, time.time())
        self.t.sucias, self.t.pronto = {"A", "B"}, 0.0
        self.m._op = mock.Mock(side_effect=motor.RcError("no such host"))   # sin red: ni se intenta el resto
        self.m._lote(self.t)
        self.assertEqual((self.m._op.call_count, self.t.sucias, self.t.estado), (1, {"A", "B"}, "sin_conexion"))

    def test_varios_discos_en_un_respaldo(self):
        montados, relanzados = {"A"}, []
        self.t.c.update(solo=["A", "B"], montajes=["A", "B"], al_dia_hasta=1000.0)
        with mock.patch.object(motor.os.path, "ismount", lambda r: os.path.basename(r) in montados):
            self.m._ausencias(self.t)
            self.t.montadas = self.t.entradas_vivas()
            self.assertEqual(self.t.c["ausentes"], {"B": 1000.0})
            self.t.vivo, self.t.estado = True, "al_dia"
            self.m.cerrar_sesion()
            self.assertGreater(self.t.c["al_dia_hasta"], 2000)
            hechas = []                                 # lo que se avisó del disco que ya no está no toca su copia en la nube
            self.m._op = lambda _t, o, _g: hechas.append(o)
            self.t.sucias, self.t.borradas = {"A", "B"}, {"B/x"}
            self.m._lote(self.t)
            self.assertEqual(hechas, [("carpeta", "A")])
            del self.m._op
            self.m.correr = mock.Mock()
            self.m._op(self.t, ("archivar", "B/x"), "g")
            self.m.correr.assert_not_called()
            montados.add("B")
            self.m._relanzar = lambda t, _d: relanzados.append(t)
            self.m._vigilar_discos()
            self.assertEqual(relanzados, [self.t])
            self.m._ausencias(self.t)                   # vuelve: se busca desde cuando él estaba al día
            self.assertEqual((self.t.c["al_dia_hasta"], self.t.c["ausentes"]), (1000.0, {}))

    def test_la_vigilancia_que_muere_se_recupera(self):
        hilo = lambda v: types.SimpleNamespace(is_alive=lambda: v)  # noqa: E731
        obs = lambda *v: types.SimpleNamespace(is_alive=lambda: v[0], emitters=[types.SimpleNamespace(is_alive=lambda: v[1], _inotify=hilo(v[2]))])  # noqa: E731
        self.assertTrue(motor.vigilancia_viva(obs(True, True, True)))
        for muerto in ((False, True, True), (True, False, True), (True, True, False)):
            self.assertFalse(motor.vigilancia_viva(obs(*muerto)))
        relanzados = []
        self.m._relanzar = lambda t, _d: relanzados.append(t)
        for veces in (1, 1):                            # la segunda vez en menos de una hora, ya no: recorrido cada hora
            self.t.observer, self.t.vivo, self.t.estado, self.m._discos = obs(True, True, False), True, "al_dia", 0
            self.m._vigilar_discos()
            self.assertEqual((len(relanzados), self.t.vivo), (veces, False))
        self.assertIn("se revisa cada hora", self.t.nota)

    def test_lo_que_falla_se_aparta_hasta_que_se_pueda(self):
        f = self.base / "o" / "A" / "f"
        self.m._apuntar(self.t, str(f), "algo desconocido")
        self.assertEqual(self.m._apartados(str(self.base / "o"), "A"), {str(f)})
        self.assertIn("- /f", self.m._filtro(str(self.base / "o"), [], "A")["FilterRule"])
        f.write_text("otra cosa")                       # cambia: se vuelve a intentar
        self.assertEqual(self.m._apartados(str(self.base / "o"), "A"), set())
        self.m._apuntar(self.t, str(f), "source file is being updated")
        self.assertEqual(self.m._apartados(str(self.base / "o")), {str(f)})
        os.utime(f, (time.time() - 60,) * 2)            # ya no se está escribiendo
        self.assertEqual(self.m._apartados(str(self.base / "o")), set())
        f.unlink()
        self.m._olvidar_reparadas(self.t)
        self.assertEqual(self.m.problemas, {})

    def test_reconectar_despierta_a_las_que_se_apoyan_en_ella(self):
        self.t.c["nube"], self.t.reintento, self.t.fallos = "junta", time.time() + 900, 2
        self.m.nubes = lambda: [{"nombre": "cifrada", "partes": ["g"]}, {"nombre": "g", "partes": None}, {"nombre": "junta", "partes": ["cifrada", "x"]}]
        self.m.medir_espacio = lambda _n: None
        self.m.nubes_estado.update(junta="reconectar", x="reconectar")
        self.m.rc.bin = "rclone"
        listo = types.SimpleNamespace(stdout=io.StringIO("ok"), wait=lambda: 0, poll=lambda: 0, kill=lambda: None)
        with mock.patch.object(sistema, "lanzar_motor", return_value=listo):
            self.m._oauth("g", "g")
            self.m._oauth_hilo.join(5)
        self.assertEqual((self.t.reintento, self.t.fallos, self.m.nubes_estado), (0.0, 0, {"x": "reconectar"}))


class NubeLlena(unittest.TestCase):
    """P28: con la nube llena se para, se dice una vez y se espera; al haber sitio, sigue sola."""

    def setUp(self):
        CopiaVigilada.setUp(self)
        self.t.vivo, self.t.estado, self.m.rc.estado, self.ahora = True, "al_dia", "listo", time.time()
        self.t.c.update(ultima_revision=self.ahora, al_dia_hasta=self.ahora)
        self.libre = 5_000
        self.m.rc.llamar = lambda cmd, **_k: {"total": 10 ** 10, "used": 1, "free": self.libre} if cmd == "operations/about" and self.libre is not None else {}
        for donde, nombre, valor in ((motor.time, "time", lambda: self.ahora), (self.m, "_aparte", lambda _n, f, *a, **_k: f(*a)), (self.m, "_seguir_trayendo", lambda: None),
                                     (self.m, "_revisar", lambda _t: self.fail("no toca repasar todo el disco"))):
            p = mock.patch.object(donde, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(sistema, "notificar")
        self.avisos = p.start()
        self.addCleanup(p.stop)

    def llenar(self):
        self.m._fallo(self.t, motor.RcError("googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded"))

    def vuelta(self, segundos):
        self.ahora += segundos
        self.m._vuelta_revision()

    def test_las_frases_de_cada_nube(self):
        for m in ("googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded", "insufficientStorage: Insufficient Space Available",
                  "path/insufficient_space/..", "Over quota", "quotaLimitReached: the quota limit reached", "storage_limit_exceeded", "write x: no space left on device",
                  "preallocate: file too big for remaining disk space", "There is not enough space on the disk."):
            self.assertEqual(motor.clasificar(m), "llena", m)
        for m in ("googleapi: Error 403: User Rate Limit Exceeded", "Quota exceeded for quota metric 'Queries'", "too many requests"):
            self.assertEqual(motor.clasificar(m), "ritmo", m)

    def test_para_avisa_una_vez_y_sigue_cuando_crece_de_verdad(self):
        t = self.t
        self.llenar()
        self.assertEqual((t.estado, self.m.estado()["general"], self.m.estado()["trabajos"][0]["viva"][0]), ("llena", "llena", "pausa"))
        self.assertIn("otra nube", t.detalle)
        self.vuelta(1)
        self.assertEqual((t.libre, self.m.espacio["n"]["libre"]), (5_000, 5_000), "se mide ya, y «Nubes» lo enseña")
        self.assertGreater(t.reintento, self.ahora + 5 * 3600, "sabiendo el sitio que hay, no se insiste subiendo")
        self.libre += motor.SITIO_NUEVO - 1
        self.vuelta(300)
        self.assertEqual(t.estado, "llena")
        self.vuelta(600)
        self.assertEqual(t.estado, "llena", "un hueco pequeño no es más espacio")
        self.libre += 1
        self.vuelta(600)
        self.assertNotEqual(t.estado, "llena")
        self.assertEqual(self.avisos.call_count, 1)
        self.llenar()                                          # aún no cabía: no se repite el aviso
        self.assertEqual(self.avisos.call_count, 1)
        self.m.seguir_ya("a")
        self.m._cerrar(t)
        self.assertEqual(self.avisos.call_count, 2)
        self.assertIn("ya hay sitio", self.avisos.call_args[0][0])
        self.m._cerrar(t)
        self.assertEqual(self.avisos.call_count, 2)

    def test_si_la_nube_no_dice_su_espacio_prueba_cada_media_hora(self):
        self.libre = None
        self.llenar()
        self.llenar()
        self.vuelta(1)
        self.assertAlmostEqual(self.t.reintento, self.ahora + 1800, delta=5)

    def test_comprobar_ahora_no_repasa_el_disco(self):
        self.llenar()
        otro = motor.Trabajo({"id": "b", "origen": str(self.base), "nube": "m", "espejo": "e2", "historial": "h2"})
        otro.fijar("al_dia")
        self.m.trabajos.append(otro)
        self.m.seguir_ya()
        self.assertNotEqual(self.t.estado, "llena")
        self.assertEqual((self.t.forzar, self.t.reintento, otro.estado), (False, 0.0, "al_dia"))

    def test_el_icono_y_la_gravedad(self):
        g = motor.GRAVEDAD
        self.assertLess(g.index("desconectado"), g.index("llena"))
        self.assertLess(g.index("llena"), g.index("error"))
        self.assertIn("llena", nidus.TONO)

    def test_sin_sitio_para_los_ajustes_no_se_cae_ni_se_pierden(self):
        self.m.guardar()
        antes, real = self.m.cfg_path.read_text("utf-8"), os.fsync
        self.m.cfg["excluir"] = ["nuevo"]
        with mock.patch.object(motor.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.m.guardar()
            self.m.guardar()
        self.assertEqual((self.m.cfg_path.read_text("utf-8"), self.m.por_guardar, self.avisos.call_count), (antes, True, 1))
        self.assertFalse(self.m.cfg_path.with_suffix(".tmp").exists())
        self.assertIs(os.fsync, real)
        self.vuelta(61)
        self.assertIn("nuevo", self.m.cfg_path.read_text("utf-8"))
        self.assertFalse(self.m.por_guardar)
        with mock.patch.object(motor.os, "fsync", side_effect=OSError(errno.EIO, "Input/output error")):
            self.assertRaises(OSError, self.m.guardar)


@unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
class AmpliarNube(unittest.TestCase):
    """P28, con rclone de verdad: se suma otra nube a la que se llenó, sin subir nada otra vez ni perder nada de vista."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        for d in ("datos", "llena", "otra", "tercera", "pc/a"):
            (self.base / d).mkdir(parents=True)
        for i in range(6):
            (self.base / "pc" / "a" / f"{i}.txt").write_text(f"número {i}")
        (self.base / "datos" / "rclone.conf").write_text("".join(f"[{n}]\ntype = alias\nremote = {self.base / n}\n" for n in ("llena", "otra", "tercera"))
                                                         + "[dentro]\ntype = alias\nremote = llena:dentro\n")
        self.m = motor.Motor(datos=self.base / "datos")
        self.addCleanup(self.m.detener)
        self.m.rc.iniciar(self.m._flags())
        for donde, nombre in ((sistema, "notificar"), (self.m, "_preparar")):
            p = mock.patch.object(donde, nombre)
            p.start()
            self.addCleanup(p.stop)

    def respaldo(self, nube="llena"):
        self.m.crear_trabajo(str(self.base / "pc"), nube, "Mi PC/Datos", "Mi PC/Respaldo")
        t = self.m.trabajos[-1]
        self.m._revisar(t)
        return t

    def archivos(self, n):
        return sorted(str(f.relative_to(self.base / n)).replace(os.sep, "/") for f in (self.base / n).rglob("*") if f.is_file())

    def conf(self):
        return self.m.rc.llamar("config/dump")

    def test_sigue_con_las_dos_y_no_sube_nada_otra_vez(self):
        t = self.respaldo()
        antes = self.archivos("llena")
        self.assertEqual(len(antes), 6)
        t.fijar("llena")
        # las dos están en el mismo disco (mismo espacio libre): «nc» hace de llena, como con una nube que no dice su espacio
        with mock.patch.object(self.m, "_sin_llenar", lambda p: p + ":nc"):
            self.assertEqual(self.m.ampliar("llena", "otra"), {"nube": "llena-ampliada"})
        self.assertEqual((t.c["nube"], t.estado != "llena"), ("llena-ampliada", True))
        self.assertIn("llena-ampliada", (self.base / "datos" / "config.json").read_text("utf-8"))
        self.assertEqual(self.conf()["llena-ampliada"]["upstreams"], "llena::nc otra:")
        self.m._revisar(t)
        self.assertEqual((self.archivos("llena"), self.archivos("otra")), (antes, []), "nada se sube dos veces")
        (self.base / "pc" / "a" / "0.txt").write_text("cambiado y más largo")
        (self.base / "pc" / "a" / "nuevo.txt").write_text("nuevo")
        self.m._revisar(t)
        self.assertEqual(self.archivos("otra"), ["Mi PC/Datos/a/0.txt", "Mi PC/Datos/a/nuevo.txt"])
        self.assertEqual([f.split(" (")[0] for f in self.archivos("llena") if "Respaldo" in f], ["Mi PC/Respaldo/a/0"], "la versión anterior se guarda")
        with mock.patch.object(self.m, "_sin_llenar", lambda p: p):   # se llenó también la segunda: se suma una más a la misma
            self.assertEqual(self.m.ampliar("llena-ampliada", "tercera"), {"nube": "llena-ampliada"})
        self.assertEqual(self.conf()["llena-ampliada"]["upstreams"], "llena::nc otra: tercera:")
        self.assertRaisesRegex(ValueError, "mismo espacio", self.m.ampliar, "llena-ampliada", "otra")

    def test_si_esta_cifrada_lo_nuevo_tambien_va_cifrado(self):
        self.m.cifrar("secreta", "llena")
        t = self.respaldo("secreta")
        clave = self.conf()["secreta"]["password"]
        with mock.patch.object(self.m, "_sin_llenar", lambda p: p + ":nc"):
            self.m.ampliar("secreta", "otra")
        c = self.conf()["secreta"]
        self.assertEqual((t.c["nube"], c["password"], c["remote"]), ("secreta", clave, "llena-ampliada:" + motor.CARPETA_CIFRADA))
        (self.base / "pc" / "a" / "nuevo.txt").write_text("nuevo")
        self.m._revisar(t)
        self.assertEqual(len(self.archivos("otra")), 1)
        self.assertNotIn("nuevo", self.archivos("otra")[0])
        self.assertEqual(len(self.m._nombres("secreta", "Mi PC/Datos/a")), 7)

    def test_lo_que_no_sirve_se_rechaza_sin_cambiar_nada(self):
        t = self.respaldo()
        antes = self.conf()
        (self.base / "otra" / "Mi PC" / "Datos").mkdir(parents=True)
        (self.base / "otra" / "Mi PC" / "Datos" / "x").write_text("de otra copia")
        real = self.m.rc.llamar

        def con(**es):
            return lambda cmd, **p: {"Features": {"Move": True}, "Precision": 1, **es} if cmd == "operations/fsinfo" else real(cmd, **p)
        for otra, llamar, por in (("llena", real, "mismo espacio"), ("noexiste", real, "ya no existe"), ("otra", real, "ya hay una copia"),
                                  ("tercera", con(Precision=motor.SIN_FECHAS), "fecha"), ("tercera", con(Features={}), "mover")):
            with mock.patch.object(self.m.rc, "llamar", llamar):
                self.assertRaisesRegex(ValueError, por, self.m.ampliar, "llena", otra)
        with mock.patch.object(self.m, "_nombres", side_effect=lambda n, _r: {"a"} if n == "llena" else set()):   # al juntarlas falta algo
            self.assertRaisesRegex(ValueError, "No se ha cambiado nada", self.m.ampliar, "llena", "tercera")
        self.assertEqual((self.conf(), t.c["nube"]), (antes, "llena"))

    def test_una_nube_que_no_dice_su_espacio_no_recibe_lo_nuevo(self):
        real = self.m.rc.llamar

        def mudo(cmd, **p):
            if cmd == "operations/about":
                raise motor.RcError(self.dice)
            return real(cmd, **p)
        with mock.patch.object(self.m.rc, "llamar", mudo):
            self.dice = "about not supported"
            self.assertEqual([self.m._sin_llenar(p) for p in ("a:", "a::nc", "a::ro")], ["a::nc", "a::nc", "a::ro"])
            self.dice = "dial tcp: no such host"
            self.assertRaises(motor.RcError, self.m._sin_llenar, "a:")

    def test_dos_respaldos_no_se_pisan_a_traves_de_una_combinada(self):
        self.respaldo()
        self.m.combinar("juntas", ["llena", "otra"])
        self.assertEqual(self.m._comparten("juntas"), {"juntas", "llena", "otra"})
        (self.base / "mas").mkdir()
        self.assertRaisesRegex(ValueError, "ya las usa otro respaldo", self.m.crear_trabajo, str(self.base / "mas"), "juntas", "Mi PC/Datos", "Mi PC/Respaldo 2")

    def test_nombres_con_espacios_en_una_combinada(self):
        for partes in (["a:", "b:"], ["Mi nube:", "b::nc"], ['con "comillas" y espacio:', "c:"]):
            self.assertEqual(motor.trozos(motor.juntar(partes)), partes)
        self.assertEqual(motor.partes_de({"type": "union", "upstreams": '"Mi nube:" b::nc'}), ["Mi nube", "b"])


class NombreDeNube(unittest.TestCase):
    def test_una_sola_letra_seria_un_disco_de_windows(self):
        """rclone lee «d:» como el disco D: la copia «en la nube» se quedaba en el propio PC."""
        for mal in ("d", "", None, "-x", "mi nube", "a:b", "ñandú", "x" * 41):
            with self.assertRaises(ValueError, msg=mal):
                motor.nombre_de_nube(mal)
        for bien in ("gd", "gdrive", "Mi_nube-2", "x" * 40):
            motor.nombre_de_nube(bien)


class CarpetasJuntas(unittest.TestCase):
    """P29: las carpetas sueltas de un lote se comparan juntas (de una en una, cada una costaba unas 30 peticiones a la nube) sin perder
    ninguna garantía. Con rclone de verdad."""

    def setUp(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        self.pc, self.esp, self.hist = base / "pc", base / "nube" / "PC" / "Datos", base / "nube" / "PC" / "Respaldo"
        for d in (base / "datos", self.pc, base / "nube"):
            d.mkdir()
        (base / "datos" / "rclone.conf").write_text(f"[nube]\ntype = alias\nremote = {base / 'nube'}\n")
        self.m = m = motor.Motor(datos=base / "datos")
        self.addCleanup(m.detener)
        m.rc.iniciar(m._flags())
        for quien, que in ((sistema, "notificar"), (m, "_preparar")):
            p = mock.patch.object(quien, que)
            p.start()
            self.addCleanup(p.stop)

    def empezar(self, carpetas):
        """Cada carpeta, con lo que se edita, lo que se borra, lo que no cambia, algo que no se copia y una subcarpeta. Todo ya en la nube."""
        for c in carpetas:
            (self.pc / c / "dentro").mkdir(parents=True)
            for n in ("edita.txt", "borra.txt", "igual.txt", "dentro/honda.txt"):
                (self.pc / c / n).write_text("1 " + c, encoding="utf-8")
        self.m.crear_trabajo(str(self.pc), "nube", "PC/Datos", "PC/Respaldo")
        self.t = self.m.trabajos[-1]
        self.m._revisar(self.t)
        self.assertEqual(self.t.estado, "al_dia", (self.t.detalle, self.m.problemas))
        self.pedidas, llamar = [], self.m.rc.llamar

        def anota(orden, **p):
            if orden == "sync/sync":
                self.pedidas.append(p)
                self.al_pedir(p)
            return llamar(orden, **p)
        self.al_pedir = lambda p: None
        self.m.rc.llamar = anota

    def cambiar(self, c):
        (self.pc / c / "edita.txt").write_text("22 " + c, encoding="utf-8")
        (self.pc / c / "nuevo.txt").write_text("3 " + c, encoding="utf-8")
        (self.pc / c / "no.tmp").write_text("x")
        (self.pc / c / "borra.txt").unlink()
        (self.pc / c / "dentro" / "honda.txt").write_text("sin avisar")     # nadie ha dicho que esta carpeta cambiara

    def lote(self, carpetas):
        self.t.sucias = set(carpetas)
        self.m._lote(self.t)

    def bien(self, c):
        """Lo de esa carpeta está en la nube, lo anterior en el historial, y sus subcarpetas, sin tocar."""
        self.assertEqual({f.name: f.read_text(encoding="utf-8") for f in (self.esp / c).iterdir() if f.is_file()},
                         {"edita.txt": "22 " + c, "igual.txt": "1 " + c, "nuevo.txt": "3 " + c}, c)
        self.assertEqual(sorted((f.name.split(" (2")[0], f.read_text(encoding="utf-8")) for f in (self.hist / c).iterdir() if f.is_file()),
                         [("borra", "1 " + c), ("edita", "1 " + c)], c)
        self.assertEqual((self.esp / c / "dentro" / "honda.txt").read_text(encoding="utf-8"), "1 " + c)

    def sin_tocar(self, c):
        self.assertEqual({f.name: f.read_text(encoding="utf-8") for f in (self.esp / c).iterdir() if f.is_file()},
                         {n: "1 " + c for n in ("edita.txt", "borra.txt", "igual.txt")}, c)
        self.assertFalse((self.hist / c).exists(), c)

    def test_van_juntas_y_cada_una_queda_como_si_fuera_sola(self):
        normales = ["a", "a/b", "A b", "Año nuevo/Álbum (1)", "+ más", "- menos", "# x; y", "1.$^&'!~=%@,", "日本語/😀", ".git/objects/0f", "a.b/a", "aXb/a"]
        solas = ["con [corchetes]", "llaves {x}", "ancho／completo", "Cafe\u0301"]    # rclone las escribe a su manera en un filtro
        self.empezar([*normales, *solas, "vecina", "a.b"])
        for c in [*normales, *solas, "vecina"]:
            self.cambiar(c)
        shutil.rmtree(self.pc / "a.b" / "dentro")                                     # borrada y creada con Nidus cerrado
        (self.pc / "a.b" / "traída").mkdir()
        (self.pc / "a.b" / "traída" / "x.txt").write_text("x")
        self.t.escaneadas = {"a.b"}
        self.lote([*normales, *solas, "a.b"])
        self.assertEqual(self.t.estado, "al_dia", (self.t.detalle, self.m.problemas))
        for c in [*normales, *solas]:
            if c != "a.b":
                self.bien(c)
        self.sin_tocar("vecina")
        self.assertFalse((self.esp / "a.b" / "dentro").exists(), "lo borrado con Nidus cerrado va al historial")
        self.assertTrue((self.esp / "a.b" / "traída" / "x.txt").exists())
        self.assertFalse(self.t.escaneadas)
        raiz = [p for p in self.pedidas if p["dstFs"] == "nube:PC/Datos"]
        self.assertEqual((len(raiz), len(self.pedidas)), (1, 1 + len(solas) + 1), "una para todas, las raras por su cuenta y la traída entera")

    def test_una_que_falla_no_frena_a_las_demas(self):
        carpetas = [f"d{i}" for i in range(9)]
        self.empezar(carpetas)
        for c in carpetas:
            self.cambiar(c)
        op, quien = self.m._op, []

        def falla(t, o, grupo):
            quien.append(o[1:])
            if "d4" in o:
                raise motor.RcError("algo raro")
            return op(t, o, grupo)
        with mock.patch.object(self.m, "_op", falla):
            self.lote(carpetas)
        for c in carpetas:
            (self.sin_tocar if c == "d4" else self.bien)(c)
        self.assertEqual((self.t.sucias, self.t.arboles, self.t.borradas), ({"d4"}, set(), set()), "la que falla vuelve a la cola")
        self.assertLessEqual(len(quien), 9, quien)
        self.lote(["d4"])
        self.bien("d4")

    @unittest.skipIf(sistema.WIN or not hasattr(os, "geteuid") or os.geteuid() == 0, "permisos de Unix")
    def test_un_archivo_que_no_se_puede_leer_se_apunta_en_su_carpeta(self):
        carpetas = ["a", "b", "c", "c/dentro/sub"]
        self.empezar(carpetas)
        for c in carpetas:
            self.cambiar(c)
        malo, cerrada = self.pc / "b" / "nuevo.txt", self.pc / "c" / "dentro"
        malo.chmod(0)                       # hay otro con el mismo nombre en cada carpeta
        cerrada.chmod(0o111)                # no se deja leer, pero a su subcarpeta se llega por la ruta
        self.addCleanup(cerrada.chmod, 0o755)
        self.lote([*carpetas, "c/dentro"])
        self.assertEqual(set(self.m.problemas), {str(malo), str(cerrada)})
        for c in ("a", "c", "c/dentro/sub"):
            self.bien(c)
        self.assertFalse((self.esp / "b" / "nuevo.txt").exists())
        self.assertEqual((self.esp / "b" / "edita.txt").read_text(), "22 b", "lo demás de su carpeta se copia")
        self.assertFalse((self.esp / "b" / "borra.txt").exists(), "y lo borrado va al historial")
        self.assertTrue((self.esp / "c" / "dentro" / "honda.txt").exists(), "lo ilegible no cuenta como borrado")
        malo.chmod(0o644)
        self.lote(["a", "b"])
        self.bien("b")
        self.assertEqual(set(self.m.problemas), {str(cerrada)}, "al subirse deja de ser un problema")

    def test_una_carpeta_que_se_va_a_mitad_no_se_da_por_vaciada(self):
        carpetas = ["a", "b", "c/d"]
        self.empezar(carpetas)
        for c in ("a", "b"):
            self.cambiar(c)
        self.al_pedir = lambda p: os.rename(self.pc / "c", self.pc / "otra") if (self.pc / "c").exists() else None
        self.lote(carpetas)
        self.bien("a")
        self.bien("b")
        self.assertEqual(sorted(f.name for f in (self.esp / "c" / "d").iterdir()), ["borra.txt", "dentro", "edita.txt", "igual.txt"])
        self.t.evento("moved", self.t.local("c"), self.t.local("otra"), True)
        self.m._lote(self.t)                # y su aviso la mueve en la nube, entera
        self.assertEqual(sorted(f.name for f in (self.esp / "otra" / "d").iterdir()), ["borra.txt", "dentro", "edita.txt", "igual.txt"])
        self.assertFalse((self.esp / "c").exists())

    def test_un_corte_devuelve_a_la_cola_todo_lo_que_faltaba(self):
        carpetas = [f"d{i:02}" for i in range(motor.JUNTAS + 5)]
        self.empezar(carpetas[:1])
        van = []

        def corta(t, o, grupo):
            van.append(len(o) - 1)
            if len(van) == 3:
                raise motor.RcError("googleapi: Error 403: The user's Drive storage quota has been exceeded., storageQuotaExceeded")
        for c in carpetas[1:]:
            (self.pc / c).mkdir()
        self.t.movidas = [("x", "y", False)]
        with mock.patch.object(self.m, "_op", corta), mock.patch.object(motor, "MAX_CARPETAS", 1000):
            self.lote(carpetas)
        self.assertEqual(van, [3, motor.JUNTAS, 5], "primero lo movido, y las carpetas por grupos")
        self.assertEqual(self.t.sucias, set(carpetas[-5:]))

    def test_al_empezar_olvida_los_caminos_de_la_nube(self):
        """Si se borra una carpeta en la web de la nube, rclone seguía subiendo dentro de ella, en la papelera."""
        self.empezar(["a"])
        for en_marcha, olvida in ([], 1), ([7], 0):
            with mock.patch.object(self.m.rc, "llamar", return_value={"runningIds": en_marcha}) as llamar:
                self.m._caminos_nuevos()
            self.assertEqual([c.args[0] for c in llamar.call_args_list].count("fscache/clear"), olvida)


class NubeSinFecha(unittest.TestCase):
    """MEGA o un WebDAV corriente no guardan la fecha: un archivo que cambiaba sin cambiar de tamaño no se subía. Con rclone de verdad."""

    def test_lo_cambiado_con_el_mismo_tamano_se_sube_una_vez_y_deja_su_version(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        for d in ("datos", "nube", "pc/a"):
            (base / d).mkdir(parents=True)
        puerto = puerto_libre()
        (base / "datos" / "rclone.conf").write_text(f"[dav]\ntype = webdav\nurl = http://127.0.0.1:{puerto}\nvendor = other\n")
        m = motor.Motor(datos=base / "datos")
        self.addCleanup(m.detener)
        m.rc.iniciar(m._flags())
        nube = subprocess.Popen([m.rc.bin, "serve", "webdav", str(base / "nube"), "--addr", f"127.0.0.1:{puerto}"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=sistema.FLAGS_HIJO)
        self.addCleanup(nube.wait)
        self.addCleanup(nube.kill)
        self.assertTrue(esperar(lambda: not socket.socket().connect_ex(("127.0.0.1", puerto))))
        pc, espejo, hist = base / "pc" / "a", base / "nube" / "Mi PC" / "Datos" / "a", base / "nube" / "Mi PC" / "Respaldo" / "a"
        for n in ("igual", "edita", "futuro", "borra"):
            (pc / f"{n}.txt").write_text("1111")
        with mock.patch.object(sistema, "notificar"), mock.patch.object(m, "_preparar"):
            with mock.patch.object(sistema, "WIN", True), self.assertRaisesRegex(ValueError, "de 2 a 40 letras"):
                m.crear_trabajo(str(base / "pc"), "d", "Mi PC/Datos", "Mi PC/Respaldo")
            m.crear_trabajo(str(base / "pc"), "dav", "Mi PC/Datos", "Mi PC/Respaldo")
            t = m.trabajos[-1]
            m._revisar(t)
            self.assertTrue(espejo.is_dir(), (t.estado, t.detalle, t.nota, m.problemas, t.mal))
            self.assertEqual(sorted(f.name for f in espejo.iterdir()), ["borra.txt", "edita.txt", "futuro.txt", "igual.txt"])
            time.sleep(1.5)   # la nube solo sabe cuándo llegó cada uno, al segundo
            (pc / "edita.txt").write_text("2222")
            (pc / "futuro.txt").write_text("2222")
            os.utime(pc / "futuro.txt", (time.time() + 9e6,) * 2)   # se subiría en cada pasada
            (pc / "borra.txt").unlink()
            for _ in range(2):   # la segunda no sube nada ni ensucia el historial
                m._revisar(t)
                self.assertEqual({f.name: f.read_text() for f in espejo.iterdir()}, {"edita.txt": "2222", "futuro.txt": "1111", "igual.txt": "1111"})
                self.assertEqual([(f.name.split(" (")[0], f.read_text()) for f in sorted(hist.iterdir())], [("borra", "1111"), ("edita", "1111")])


class SinInternet(unittest.TestCase):
    """P21: se dice una sola cosa de la copia en vivo; sin internet se avisa, se pausa y se sigue sola al volver."""

    def setUp(self):
        CopiaVigilada.setUp(self)
        self.t.vivo, self.t.estado, self.m.rc.estado, self.ahora = True, "al_dia", "listo", time.time()
        self.t.c.update(ultima_revision=1.0, al_dia_hasta=1.0)
        self.hay = False
        for objeto, nombre, valor in ((self.m, "_llega", lambda _t: self.hay), (motor.time, "time", lambda: self.ahora)):
            p = mock.patch.object(objeto, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(sistema, "notificar")
        self.avisos = p.start()
        self.addCleanup(p.stop)

    def mirar(self, veces=1, cada=10):
        for _ in range(veces):
            self.ahora += cada
            self.m._mirar_red()

    def test_una_sola_cosa_de_la_copia_en_vivo(self):
        t, ver = self.t, lambda: self.m.estado()["trabajos"][0]
        self.assertEqual(ver()["viva"], ("activa", "Copia en vivo activa"))
        with mock.patch.object(motor, "cupo_ampliable", return_value=True):
            self.assertFalse(ver()["ampliar"], "ya está activa: no se pide activarla")
            t.vivo, t.limite, t.nota = False, True, "Linux no deja"
            self.assertEqual((ver()["viva"][0], ver()["ampliar"]), ("no", True))
            t.vivo = True                                       # el cupo se llenó después
            self.assertEqual((ver()["viva"][0], ver()["ampliar"]), ("parcial", True))
        with mock.patch.object(motor, "cupo_ampliable", return_value=False):
            self.assertFalse(ver()["ampliar"], "el límite ya está al máximo: el botón no serviría")
        t.limite = False
        self.m.cfg["pausa_hasta"] = self.m.pausa_hasta = self.ahora + 60
        self.assertEqual(ver()["viva"][0], "pausa")
        self.m.cfg["pausa_hasta"] = self.m.pausa_hasta = 0
        t.estado = "desconectado"
        self.assertEqual(ver()["viva"], ("", ""))

    def test_mientras_se_activa_no_se_pide_activarla(self):
        """La marca de «falta ampliar» seguía puesta hasta acabar de registrar las carpetas, y salían las dos frases a la vez."""
        t, visto = self.t, []
        t.vivo, t.limite, t.nota = False, True, "Linux no deja vigilar tantas carpetas"

        class Lento:
            def schedule(self, *_a, **_k): pass

            def start(_):
                e = self.m.estado()["trabajos"][0]
                visto.append((e["viva"][0], e["ampliar"], e["nota"]))

            def stop(self): pass

            def join(self, *_a): pass
        with mock.patch("watchdog.observers.Observer", Lento), mock.patch.object(motor, "cupo_ampliable", return_value=True):
            self.m._vigilar(t)
        self.assertEqual(visto, [("activando", False, "")])
        self.assertEqual(self.m.estado()["trabajos"][0]["viva"][0], "activa")

    def test_parada_se_avisa_una_vez_y_vuelve_como_estaba(self):
        t = self.t
        t.fijar("problemas", "dos archivos")
        self.mirar(cada=60)
        self.assertEqual(t.estado, "problemas", "un fallo suelto no es un corte")
        self.mirar(3)
        self.assertEqual((t.estado, t.detalle), ("sin_conexion", motor.SIN_RED))
        self.assertEqual(self.m.estado()["trabajos"][0]["viva"][0], "pausa")
        self.mirar(20)
        self.avisos.assert_called_once()
        self.hay = True
        self.mirar()
        self.assertEqual((t.estado, t.detalle, t.reintento, t.cortar), ("problemas", "dos archivos", 0.0, False))
        self.assertIn("ha vuelto internet", self.avisos.call_args.args[0])
        self.hay = False                                        # una conexión que va y viene no llena de avisos
        self.mirar(1, 60)
        self.mirar(3)
        self.assertEqual((t.estado, self.avisos.call_count), ("sin_conexion", 2))

    def test_lo_que_cambia_sin_internet_se_sube_al_volver(self):
        t = self.t
        self.mirar(1, 60)
        self.mirar(3)
        t.evento("modified", t.local("A/f"), "", False)
        self.assertFalse(t.listo_para_lote(self.ahora + 100), "sin internet no se insiste")
        self.hay = True
        self.mirar()
        self.assertEqual(t.estado, "pendiente")
        self.assertTrue(t.listo_para_lote(self.ahora + 100))

    def test_con_la_copia_en_marcha_se_corta_y_se_retoma(self):
        """rclone puede tardar horas en rendirse, archivo a archivo."""
        t, grupo = self.t, "r-a"
        self.m.rc.llamar = lambda *_a, **_k: {"bytes": 5}

        def subiendo(*_):
            self.mirar()                                        # avanza: no se mira nada
            self.assertFalse(self.m._sin_red(grupo))
            self.mirar(3)
            self.assertTrue(self.m._sin_red(grupo))
            self.assertFalse(self.m._sin_red("r-otro"))
            self.assertFalse(self.m._sin_red("restaurar-a"))
            raise motor.Cancelado("cortado")
        with mock.patch.object(self.m, "_sincronizar", subiendo), mock.patch.object(self.m, "_olvidar_reparadas"):
            self.m._revisar(t)
        self.assertEqual((t.estado, t.forzar, t.revisando), ("sin_conexion", True, False))
        self.assertLess(self.ahora, t.reintento)
        self.hay = True
        self.mirar()
        self.assertEqual((t.estado, t.reintento, t.cortar), ("preparando", 0.0, False))
        self.assertTrue(t.forzar, "la revisión cortada se retoma")

    def test_si_vuelve_mientras_se_corta_no_queda_en_pausa(self):
        self.t.forzar = True
        self.m._parado(self.t)
        self.assertEqual(self.t.estado, "preparando")
        self.t.cortar = True
        self.m._parado(self.t)
        self.assertEqual(self.t.estado, "sin_conexion")

    def test_si_rclone_avanza_manda_rclone(self):
        """La comprobación puede no valer en un PC (un cortafuegos, por ejemplo): nunca frena una copia que funciona."""
        t, hecho = self.t, iter(range(1, 999))
        t.ocupado, t.estado, t.sin_red = True, "subiendo", self.ahora
        self.m.rc.llamar = lambda *_a, **_k: {"checks": next(hecho)}
        self.mirar(5)
        self.assertLess(self.m.sonda, self.ahora)
        self.mirar(1)
        self.assertGreater(self.m.sonda, self.ahora, "se deja de usar una hora, no para siempre")
        self.assertEqual((t.estado, t.cortar, t.sin_red), ("subiendo", False, 0.0))
        # unos pocos bytes que rclone ya tenía en la memoria no bastan para eso
        self.m.sonda, t.sin_sonda = 0.0, 0
        self.m.rc.llamar = lambda *_a, **_k: {"checks": 5000}
        self.mirar(4)
        self.assertEqual((self.m.sonda, t.estado, t.cortar), (0.0, "sin_conexion", True))


class InternetHastaLaNube(unittest.TestCase):
    def test_solo_se_comprueban_las_nubes_conocidas(self):
        with tempfile.TemporaryDirectory() as d:
            m = motor.Motor(datos=d)
            conf = {"g": {"type": "drive"}, "c": {"type": "crypt", "remote": "g:x"}, "o": {"type": "onedrive"},
                    "u": {"type": "union", "upstreams": "c: o:y"}, "s": {"type": "sftp", "host": "equipo.lan"}}
            m.rc.llamar = lambda *_a, **_k: conf
            self.assertEqual(m._servidores("c"), ["www.googleapis.com"])
            self.assertEqual(m._servidores("u"), ["graph.microsoft.com", "www.googleapis.com"])
            self.assertEqual(m._servidores("s"), [])
            t = lambda n: types.SimpleNamespace(c={"nube": n})  # noqa: E731
            with mock.patch.object(sistema, "se_llega", return_value=False) as llega, mock.patch.object(sistema, "con_proxy", return_value=False) as proxy:
                self.assertIs(m._llega(t("g")), False)
                self.assertIsNone(m._llega(t("s")), "no la conocemos: lo dirá rclone")
                proxy.return_value = True
                self.assertIsNone(m._llega(t("g")), "con un proxy, una conexión directa no dice nada")
                llega.assert_called_once_with(["www.googleapis.com"])

    def test_se_llega(self):
        s = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(s.close)
        real = socket.create_connection
        with mock.patch.object(socket, "create_connection", lambda d, e: real(("127.0.0.1", s.getsockname()[1] if d == ("bien", 443) else 1), e)):
            self.assertTrue(sistema.se_llega(["mal", "bien"]))
            self.assertFalse(sistema.se_llega(["mal"]))


class InicioAutomatico(unittest.TestCase):
    @unittest.skipIf(sistema.WIN, "en Windows va en el registro del sistema")
    def test_si_la_carpeta_se_movio_se_renueva(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        for mac in (False, True):
            with mock.patch.multiple(sistema, MAC=mac, _DESKTOP=d / "e", _PLIST=d / "e", APP_DIR=d / "Nidus & yo"):
                sistema.renovar_autoarranque()
                self.assertFalse((d / "e").exists(), "si el dueño lo quitó, no vuelve")
                (d / "e").write_text("/otra/carpeta/Nidus/nidus.py")
                sistema.renovar_autoarranque()
                puesto = (d / "e").read_text(encoding="utf-8")
                self.assertIn(str(d / "Nidus & yo" / "nidus.py").replace("&", "&amp;" if mac else "&"), puesto)
                with mock.patch.object(sistema, "fijar_autoarranque") as f:
                    sistema.renovar_autoarranque()
                    f.assert_not_called()
                (d / "e").unlink()


class Notificaciones(unittest.TestCase):
    def test_texto_ajeno_no_entra_en_la_orden(self):
        """El alias o el mensaje de otro equipo no pueden ejecutar nada (PowerShell cierra comillas con ’)."""
        malo = "x’);Start-Process calc;(‘ -i"
        llamadas = []
        viejo = sistema.WIN, sistema.MAC, sistema.subprocess, sistema.shutil
        try:
            sistema.subprocess = types.SimpleNamespace(Popen=lambda *a, **k: llamadas.append((a[0], k)))
            sistema.shutil = types.SimpleNamespace(which=lambda n: "/usr/bin/" + n)
            sistema.WIN, sistema.MAC = True, False
            NOTIFICAR_REAL("Mensaje de " + malo, malo)
            sistema.WIN = False
            NOTIFICAR_REAL("Nidus", "-" + malo)
        finally:
            sistema.WIN, sistema.MAC, sistema.subprocess, sistema.shutil = viejo
        (orden, kw), (orden_linux, _) = llamadas
        self.assertNotIn(malo, " ".join(orden))
        self.assertEqual(kw["env"]["NIDUS_MENSAJE"], malo)
        self.assertEqual(orden_linux[orden_linux.index("--") + 1:], ["Nidus", "-" + malo])


class Enlaces(unittest.TestCase):
    def test_parsear(self):
        t, k = p2p.parsear_enlace("nidus:endpointabc234def567ghi890jkl/" + "a" * 32)
        self.assertEqual(k, "a" * 32)
        for malo in ("http://x", "nidus:corto/" + "a" * 32, "nidus:" + "b" * 30 + "/../../etc"):
            with self.assertRaises(ValueError):
                p2p.parsear_enlace(malo)

    def test_servir_compartido_solo_por_el_tunel(self):
        d = Path(tempfile.mkdtemp())
        (d / "foto.jpg").write_bytes(b"datos" * 100)
        ls = localsend.LocalSend({"alias": "A", "huella": "h", "carpeta": str(d)}, lambda: None)
        co = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, ls)
        token = co.compartir(str(d / "foto.jpg"))
        tunel = localsend.Servidor(("127.0.0.1", 0), localsend.Manejador)
        tunel.ls, tunel.conecta = ls, co
        lan = localsend.Servidor(("127.0.0.1", 0), localsend.Manejador)
        lan.ls = ls
        for s in (tunel, lan):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", tunel.server_address[1], timeout=5)
            c.request("GET", f"/nidus/compartido/{token}")
            r = c.getresponse()
            self.assertEqual((r.status, r.read()), (200, b"datos" * 100))
            c.request("GET", "/nidus/compartido/" + "0" * 32)
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 404)
            c2 = http.client.HTTPConnection("127.0.0.1", lan.server_address[1], timeout=5)
            c2.request("GET", f"/nidus/compartido/{token}")
            r = c2.getresponse()
            r.read()
            self.assertEqual(r.status, 404)   # en la red local no se sirven enlaces
        finally:
            tunel.shutdown()
            lan.shutdown()
            shutil.rmtree(d)


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datos = tempfile.mkdtemp()
        m = motor.Motor(datos=cls.datos)
        m.cfg["localsend"]["carpeta"] = cls.datos
        ls = localsend.LocalSend(m.cfg["localsend"], m.guardar)
        cls.srv = servidor.crear(servidor.App(m, ls, p2p.Conecta(m.cfg["internet"], m.guardar, ls)), libre())
        cls.puerto = cls.srv.server_address[1]
        cls.llave = m.cfg["panel"]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.srv.app.chat.detener()
        cerrar_base(cls.srv.app.chat)       # en Windows, un archivo abierto no se puede borrar
        shutil.rmtree(cls.datos)

    def pedir(self, metodo, ruta, cabeceras=None, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)
        c.request(metodo, ruta, body=cuerpo, headers=cabeceras or {})
        r = c.getresponse()
        return r.status, r.read()

    def test_un_nombre_de_equipo_vacio_se_dice(self):
        """Salía «Guardado» y no se guardaba nada."""
        antes = self.srv.app.motor.cfg["equipo"]
        for nombre in ("", "  ", " / "):
            self.assertEqual(self.pedir("POST", "/api/ajustes", {"X-Nidus": self.llave}, json.dumps({"equipo": nombre}).encode())[0], 400)
        self.assertEqual(self.srv.app.motor.cfg["equipo"], antes)

    def test_solo_la_ventana_maneja_nidus(self):
        """Otro usuario de este PC también llega a 127.0.0.1: sin la llave no puede ni mirar."""
        for ficha in ("", "1", self.llave[:-1], "ñ"):
            self.assertEqual(self.pedir("GET", "/api/estado", {"X-Nidus": ficha.encode("latin-1")})[0], 403)
            self.assertEqual(self.pedir("POST", "/api/pase", {"X-Nidus": ficha.encode("latin-1")}, b"{}")[0], 403)
        self.assertEqual(self.pedir("GET", "/api/ping", {"X-Nidus": "1"})[0], 200)
        pase = json.loads(self.pedir("POST", "/api/pase", {"X-Nidus": self.llave}, b"{}")[1])["pase"]
        entrar = lambda p: self.pedir("POST", "/api/entrar", {"X-Nidus": "1"}, json.dumps({"pase": p}).encode())
        self.assertEqual(self.pedir("POST", "/api/entrar", None, json.dumps({"pase": pase}).encode())[0], 403)     # otra web
        self.assertEqual(json.loads(entrar(pase)[1]), {"llave": self.llave})
        for malo in (pase, "", None, "x", {}):                                                                     # usado o inventado
            self.assertEqual(entrar(malo)[0], 400)
        viejo = self.srv.app.pase()["pase"]
        self.srv.app.pases[viejo] = time.time() - 1
        self.assertEqual(entrar(viejo)[0], 400)
        self.assertNotIn(self.llave, self.pedir("GET", "/api/estado", {"X-Nidus": self.llave})[1].decode())
        with mock.patch.object(nidus, "URL", f"http://127.0.0.1:{self.puerto}/"), mock.patch.object(nidus, "APP_DIR", Path(self.datos) / "x"):
            self.assertEqual(nidus.pase(), "")                       # sin poder leer la configuración, no hay pase
            (Path(self.datos) / "x").mkdir()
            (Path(self.datos) / "x" / "datos").symlink_to(self.datos) if not sistema.WIN else shutil.copytree(
                self.datos, Path(self.datos) / "x" / "datos", ignore=lambda *_: ["x"])
            self.assertEqual(entrar(nidus.pase())[0], 200)

    def test_seguridad(self):
        self.assertEqual(self.pedir("GET", "/api/estado")[0], 403)                                   # sin cabecera
        self.assertEqual(self.pedir("GET", "/api/estado", {"X-Nidus": self.llave, "Host": "malo.com"})[0], 403)  # DNS rebinding
        self.assertEqual(self.pedir("GET", "/../motor.py")[0], 404)
        self.assertEqual(self.pedir("GET", "/%2e%2e/motor.py")[0], 404)
        st, cuerpo = self.pedir("POST", "/api/abrir", {"X-Nidus": self.llave, "Content-Type": "application/json"},
                                json.dumps({"ruta": "/no/existe/nada"}))
        self.assertEqual(st, 400)
        c = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=10)   # ninguna web la mete en un marco
        c.request("GET", "/")
        r = c.getresponse()
        r.read()
        self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy", ""))
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
        c.close()

    def test_donacion_vuelve_cada_mes_y_el_boton_siempre_esta(self):
        toca, dia = servidor.toca_donacion, servidor.DIA
        ahora = 1_800_000_000
        self.assertFalse(toca({}, ahora, False))                                      # sin copias hechas: nunca
        self.assertTrue(toca({"visto": 0, "callada": False}, ahora, True))
        self.assertFalse(toca({"visto": ahora - dia / 2, "callada": False}, ahora, True))   # como mucho una al día
        self.assertTrue(toca({"visto": ahora - dia, "callada": False}, ahora, True))
        self.assertFalse(toca({"visto": ahora - 29 * dia, "callada": True}, ahora, True))   # «No mostrar más»…
        self.assertTrue(toca({"visto": ahora - 30 * dia, "callada": True}, ahora, True))    # …vuelve al mes
        cab = {"X-Nidus": self.llave, "Content-Type": "application/json"}
        self.assertEqual(self.pedir("POST", "/api/donacion", cab, '{"callar": true}')[0], 200)
        e = json.loads(self.pedir("GET", "/api/estado", cab)[1])
        self.assertEqual(e["donacion"], {"toca": False, "callada": True})
        self.assertIn(b'data-accion="apoyar"', self.pedir("GET", "/")[1])             # el botón, siempre
        js = self.pedir("GET", "/app.js")[1].decode()
        for dato in ("hosted_button_id=JKCLBWLEKAQ88", "352090370", "13Umy2A2GhnmQUPDZnHzjof5SxhGTRgyot",
                     "0x8222f011dff418454908674a58ecc9e53d447187", "6ingErDkFdGAcr9nJgCXSQSEMdm2nnqqVWdUAGgZ57Va",
                     "TNdAQhbHEwZWthxHDEyefYPLzMJKXkZrvN"):
            self.assertIn(dato, js)
        self.assertEqual(self.pedir("GET", "/qr-binance.jpg")[0], 200)

    def test_estado_y_ventana(self):
        st, cuerpo = self.pedir("GET", "/api/estado", {"X-Nidus": self.llave})
        self.assertEqual(st, 200)
        e = json.loads(cuerpo)
        for k in ("general", "trabajos", "enviar", "conecta", "destinos", "ftp", "tareas"):
            self.assertIn(k, e)
        self.assertEqual(self.pedir("GET", "/")[0], 200)
        self.assertEqual(self.pedir("GET", "/app.js")[0], 200)


@unittest.skipIf(RAPIDO or not shutil.which("rclone"), "integración desactivada o sin rclone")
def vigilancia_con_hueco():
    """VS Code y el Nidus de verdad pueden agotar el cupo de carpetas vigiladas de Linux: entonces, la misma prueba por sondeo."""
    import watchdog.events
    import watchdog.observers
    d, de_verdad = Path(tempfile.mkdtemp()), watchdog.observers.Observer
    try:
        for i in range(60):
            (d / str(i)).mkdir()
        o = de_verdad()
        o.schedule(watchdog.events.FileSystemEventHandler(), str(d), recursive=True)
        o.start()
        o.stop()
        o.join()
    except OSError:
        from watchdog.observers.polling import PollingEmitter

        class Sondeo(PollingEmitter):           # como inotify: al mover una carpeta, solo cuenta la carpeta
            def queue_event(self, e):
                if e.event_type != "moved" or os.path.isdir(os.path.dirname(e.src_path)):
                    super().queue_event(e)
        print("(sin hueco para vigilar carpetas en este equipo: la prueba usa sondeo)", file=sys.stderr)
        return mock.patch.object(watchdog.observers, "Observer", lambda: watchdog.observers.api.BaseObserver(Sondeo, timeout=0.3))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return mock.patch.object(watchdog.observers, "Observer", de_verdad)


class IntegracionRclone(unittest.TestCase):
    """Copia real con rclone, de local a local: espejo, historial, renombrados y disco desconectado."""

    def test_ciclo_completo(self):
        v = vigilancia_con_hueco()
        v.start()
        self.addCleanup(v.stop)
        base = Path(tempfile.mkdtemp())
        datos, origen, nube = base / "datos", base / "origen", base / "nube"
        for d in (datos, origen / "docs" / "viejos", nube):
            d.mkdir(parents=True)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {nube}\n")
        (origen / "a.txt").write_text("a")
        (origen / "docs" / "b.txt").write_text("b")
        (origen / "docs" / "viejos" / "c.txt").write_text("c")
        (origen / "basura.tmp").write_text("x")
        (origen / "fotos").mkdir()
        (origen / "fotos" / "playa.jpg").write_text("foto")
        viejo = (motor.ESPERA_CALMA, motor.ESPERA_MAX)
        motor.ESPERA_CALMA, motor.ESPERA_MAX = 1, 3
        m = motor.Motor(datos=datos)
        try:
            m.iniciar(espera_arranque=0)
            self.assertTrue(esperar(lambda: m.rc.estado == "listo", 90), m.rc.detalle)
            c = m.crear_trabajo(str(origen), "prueba", "PC/Datos", "PC/Respaldo")
            t = m.trabajo(c["id"])
            esp, hist = nube / "PC" / "Datos", nube / "PC" / "Respaldo"
            self.assertTrue(esperar(lambda: t.c.get("ultima_revision"), 40), t.detalle)
            self.assertTrue((esp / "docs" / "viejos" / "c.txt").exists())
            self.assertFalse((esp / "basura.tmp").exists(), "las exclusiones no se suben")
            self.assertTrue(esperar(lambda: t.vivo, 10), t.nota)
            revision_inicial = t.c["ultima_revision"]

            (origen / "nuevo.txt").write_text("nuevo")                      # crear
            (origen / "docs" / "b.txt").write_text("b modificado")          # modificar → versión anterior al historial
            (origen / "a.txt").unlink()                                     # borrar → historial
            self.assertTrue(esperar(lambda: (esp / "nuevo.txt").exists() and not (esp / "a.txt").exists(), 30), t.detalle)
            self.assertTrue(esperar(lambda: (esp / "docs" / "b.txt").read_text() == "b modificado", 20))
            self.assertTrue(any(p.name.startswith("a (") for p in hist.iterdir()), "lo borrado va al historial con fecha")
            self.assertTrue(any(p.name.startswith("b (") for p in (hist / "docs").iterdir()), "la versión anterior se guarda")

            os.rename(origen / "docs" / "viejos", origen / "docs" / "antiguos")   # renombrar carpeta: se mueve en la nube
            self.assertTrue(esperar(lambda: (esp / "docs" / "antiguos" / "c.txt").exists() and not (esp / "docs" / "viejos").exists(), 30))
            shutil.rmtree(origen / "docs" / "antiguos")                     # borrar carpeta → al historial entera
            self.assertTrue(esperar(lambda: not (esp / "docs" / "antiguos").exists(), 30))
            self.assertTrue(esperar(lambda: any(p.name.startswith("antiguos (") for p in (hist / "docs").iterdir()), 10))

            # disco desconectado: el origen desaparece y en la nube no se toca nada
            os.rename(origen, base / "desenchufado")
            antes = sorted(p.name for p in esp.iterdir())
            self.assertTrue(esperar(lambda: t.estado == "desconectado", 25))   # lo detecta solo, sin pedírselo
            time.sleep(2)
            self.assertEqual(sorted(p.name for p in esp.iterdir()), antes)
            # con el disco fuera (o el PC apagado) cambian cosas: al volver, Nidus las encuentra y sigue solo
            (base / "desenchufado" / "durante.txt").write_text("hecho sin Nidus")
            shutil.rmtree(base / "desenchufado" / "docs")
            os.rename(base / "desenchufado" / "fotos", base / "desenchufado" / "imagenes")   # conserva su fecha antigua
            os.rename(base / "desenchufado", origen)
            self.assertTrue(esperar(lambda: (esp / "durante.txt").exists() and not (esp / "docs").exists(), 60),
                            f"{t.estado} {t.detalle!r} sucias={t.sucias} esc={t.escaneadas} nube={sorted(x.name for x in esp.iterdir())} "
                            f"historial={sorted(x.name for x in hist.iterdir())} disco={sorted(x.name for x in origen.iterdir())}")
            self.assertTrue(esperar(lambda: (esp / "imagenes" / "playa.jpg").exists() and not (esp / "fotos").exists(), 30),
                            "la carpeta renombrada con Nidus cerrado se sube entera")
            self.assertEqual(t.c.get("ultima_revision"), revision_inicial, "sin revisión completa: solo el recorrido rápido")
            # lo borrado con el disco fuera está a salvo en el historial (como carpeta entera o archivo a archivo)
            self.assertTrue(esperar(lambda: any(f.is_file() and f.read_text() == "b modificado" for f in hist.rglob("b*.txt")), 30),
                            "la última versión de lo borrado está en el historial")
            self.assertTrue(esperar(lambda: t.estado == "al_dia", 30), t.estado)
        finally:
            m.detener()
            motor.ESPERA_CALMA, motor.ESPERA_MAX = viejo
            shutil.rmtree(base)


@unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
class PcNuevo(unittest.TestCase):
    """P24, con rclone de verdad: en un PC nuevo se trae la copia del otro y se sigue con ella sin volver a subirla."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        datos, self.nube, self.destino = self.base / "datos", self.base / "nube", self.base / "pc" / "Mis archivos"
        datos.mkdir()
        (self.nube / "Mi PC Linux" / "Datos PC" / "fotos").mkdir(parents=True)
        (self.nube / "Mi PC Linux" / "Respaldo PC").mkdir()
        (self.nube / "Mi PC Windows" / "Datos PC - Fotos").mkdir(parents=True)
        (self.nube / "Mi PC Windows" / "Respaldo - Fotos").mkdir()
        (self.nube / "Otra cosa").mkdir()
        self.espejo = self.nube / "Mi PC Linux" / "Datos PC"
        for i in range(12):
            f = self.espejo / "fotos" / f"{i}.jpg"
            f.write_text(f"foto {i}")
            os.utime(f, (1_600_000_000 + i,) * 2)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {self.nube}\n")
        self.m = motor.Motor(datos=datos)
        self.addCleanup(self.m.detener)
        self.m.rc.iniciar(self.m._flags())
        p = mock.patch.object(sistema, "notificar")
        self.avisos = p.start()
        self.addCleanup(p.stop)

    def traer(self):
        c = self.m.copias("prueba")[0]
        self.m.traer(c["nube"], c["espejo"], c["historial"], str(self.destino))

    def sin_copiar(self, error):
        """La copia acaba enseguida con ese error y sin tocar la carpeta: de verdad, las de cada intento se pisarían unas a otras."""
        real, n = self.m.rc.llamar, iter(range(9000, 9999))

        def llamar(cmd, **p):
            if cmd == "job/status":
                return {"finished": True, "success": False, "error": error}
            return {"jobid": next(n)} if cmd == "sync/copy" else real(cmd, **p)
        return mock.patch.object(self.m.rc, "llamar", llamar)

    def vueltas(self, listo):
        def una():
            self.m._traer_luego = 0
            self.m._vuelta_revision()
            return listo()
        self.assertTrue(esperar(una, 30, 0.1), self.m.cfg.get("traer"))

    def test_trae_todo_y_sigue_con_la_misma_copia(self):
        self.assertEqual([(c["espejo"], c["historial"]) for c in self.m.copias("prueba")],
                         [("Mi PC Linux/Datos PC", "Mi PC Linux/Respaldo PC"), ("Mi PC Windows/Datos PC - Fotos", "Mi PC Windows/Respaldo - Fotos")])
        self.traer()
        with self.assertRaises(ValueError):
            self.traer()                                       # una cada vez
        with self.assertRaises(ValueError):                    # a medias, lo que falta contaría como borrado
            self.m.crear_trabajo(str(self.destino), "prueba", "Mi PC Linux/Datos PC", "Mi PC Linux/Respaldo PC")
        self.vueltas(lambda: self.m.estado()["traer"]["estado"] == "listo")
        self.assertEqual(self.avisos.call_count, 1)
        self.assertEqual(len(list((self.destino / "fotos").iterdir())), 12)
        antes = {f.name: f.stat().st_ino for f in (self.espejo / "fotos").iterdir()}
        tr = self.m.cfg["traer"]
        c = self.m.crear_trabajo(str(self.destino), tr["nube"], tr["espejo"], tr["historial"])
        self.assertIsNone(self.m.estado()["traer"], "ya no hay nada que ofrecer")
        t = self.m.trabajo(c["id"])
        self.assertTrue(esperar(lambda: not t.arrancando, 20))
        self.m._revisar(t)
        self.assertEqual((t.estado, {f.name: f.stat().st_ino for f in (self.espejo / "fotos").iterdir()}), ("al_dia", antes), "no se vuelve a subir")
        self.assertEqual(list((self.nube / "Mi PC Linux" / "Respaldo PC").iterdir()), [], "y nada pasa a eliminados")

    def test_cancelar_desde_actividad_no_se_relanza(self):
        self.traer()
        self.m.cancelar_tarea(str(self.m._trayendo))
        self.assertNotIn("traer", self.m.cfg)
        with mock.patch.object(self.m, "restaurar") as otra:
            self.m._vuelta_revision()
        otra.assert_not_called()

    def test_sigue_solo_tras_un_corte_y_tras_reiniciar(self):
        with self.sin_copiar("dial tcp: no such host"):
            self.traer()
            for _ in range(motor.INTENTOS_TRAER * 2 + 2):
                self.m._traer_luego = 0
                self.m._vuelta_revision()
        self.assertEqual(self.m.cfg["traer"]["estado"], "trayendo", "sin internet no se rinde nunca")
        self.m.detener()                                       # se apagó el PC: al abrir Nidus sigue solo
        otro = motor.Motor(datos=self.m.datos)
        self.addCleanup(otro.detener)
        otro.rc.iniciar(otro._flags())
        self.m = otro
        self.vueltas(lambda: otro.estado()["traer"]["estado"] == "listo")
        self.assertEqual(len(list((self.destino / "fotos").iterdir())), 12)

    def test_con_el_disco_del_pc_lleno_se_espera_y_se_sigue(self):
        """P28: sin sitio en el PC no se rinde ni insiste; avisa una vez y sigue por donde iba cuando lo hay."""
        libre, tr = [10 ** 6], lambda: self.m.cfg["traer"]
        uso = lambda _r: types.SimpleNamespace(total=10 ** 9, used=0, free=libre[0])  # noqa: E731
        with mock.patch.object(motor.shutil, "disk_usage", uso):
            with self.sin_copiar("x.jpg: preallocate: file too big for remaining disk space"):
                self.traer()
                self.vueltas(lambda: "No queda sitio" in tr()["error"])
                self.assertIn("El disco de este PC está lleno", next(iter(self.m.tareas.values()))["error"])
            antes = len(self.m.tareas)
            for _ in range(2 * motor.INTENTOS_TRAER):
                self.m._traer_luego = 0
                self.m._vuelta_revision()
            self.assertEqual((tr()["estado"], tr()["fallos"], len(self.m.tareas)), ("trayendo", 0, antes), "sin sitio no se lanza nada")
            self.assertEqual([a[0][0] for a in self.avisos.call_args_list], ["Nidus · el disco de este PC está lleno"])
            libre[0] += 2 * motor.SITIO_NUEVO
            self.vueltas(lambda: tr()["estado"] == "listo")
        self.assertEqual(len(list((self.destino / "fotos").iterdir())), 12)

    def test_un_fallo_que_no_se_va_se_cuenta_y_el_disco_ausente_se_espera(self):
        real = self.m.rc.llamar
        with self.sin_copiar("x.jpg: algo raro"):
            self.traer()
            self.vueltas(lambda: self.m.cfg["traer"]["estado"] == "incompleto")
        self.assertIn("algo raro", self.m.cfg["traer"]["error"])
        self.traer()                                           # «Volver a intentarlo»
        self.vueltas(lambda: self.m.cfg["traer"]["estado"] == "listo")
        self.traer()
        self.m.dejar_de_traer()
        self.assertIsNone(self.m.estado()["traer"])
        self.assertTrue(self.destino.exists(), "lo que ya bajó se queda")
        self.traer()
        self.m._trayendo = None
        parado = lambda j: j >= 9000 or real("job/status", jobid=j)["finished"]  # noqa: E731
        self.assertTrue(esperar(lambda: all(map(parado, self.m.tareas)), 30, 0.1), "si rclone aún escribe, la carpeta no se deja borrar")
        shutil.rmtree(self.destino.parent)
        self.m._seguir_trayendo()
        self.assertIn("No encuentro el disco", self.m.cfg["traer"]["error"])
        self.assertFalse(self.destino.exists(), "sin el disco no se escribe en su sitio")

    def test_una_tarea_larga_no_desaparece_al_acabar(self):
        """Una restauración de más de seis horas se quitaba de «Actividad» nada más terminar."""
        self.m.tareas[7] = {"id": 7, "etiqueta": "x", "inicio": time.time() - 9 * 3600, "estado": "ok", "error": "", "progreso": None}
        self.assertEqual([t["id"] for t in self.m.estado_tareas()], [7])
        self.m.tareas[7]["fin"] -= 7 * 3600
        self.m.estado_tareas()
        self.assertEqual(self.m.estado_tareas(), [])


@unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
class Omitidos(unittest.TestCase):
    """P27, con rclone de verdad: lo que ya está en la nube sin cambios sale de la lista; lo que no tiene remedio se omite con su razón."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        datos, self.origen, self.esp = self.base / "datos", self.base / "origen", self.base / "nube" / "Datos"
        for d in (datos, self.origen / "f", self.esp / "f"):
            d.mkdir(parents=True)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {self.base / 'nube'}\n")
        self.m = motor.Motor(datos=datos)
        self.addCleanup(self.m.detener)
        self.m.rc.iniciar(self.m._flags())
        self.t = motor.Trabajo({"id": "t", "origen": str(self.origen), "nube": "prueba", "espejo": "Datos", "historial": "Respaldo", "solo": [],
                                "excluir": [], "dispositivo": None})
        self.m.trabajos.append(self.t)
        p = mock.patch.object(sistema, "notificar")
        self.avisos = p.start()
        self.addCleanup(p.stop)

    def falla(self, nombre, error, local="x", nube=None, fecha=0):
        f = self.origen / "f" / nombre
        if local is not None:
            f.write_text(local)
        if nube is not None:
            (self.esp / "f" / nombre).write_text(nube)
            os.utime(self.esp / "f" / nombre, ns=((f.stat().st_mtime_ns if local is not None else 10 ** 18) + fecha,) * 2)
        self.m._apuntar(self.t, str(f), error)
        return str(f)

    def test_que_se_omite_y_que_no(self):
        igual = self.falla("igual.txt", "input/output error", nube="x")
        cambiado = self.falla("cambiado.txt", "input/output error", nube="y", fecha=-9 * 10 ** 9)
        con = self.falla("con.txt", "entrada dañada: invalid argument", None, "la última copia")
        sin = self.falla("sin.txt", "entrada dañada: invalid argument", None)
        permiso = self.falla("permiso.txt", "open /x: permission denied")
        self.m._mirar_en_la_nube()
        self.assertEqual(set(self.m.problemas), {cambiado, con, sin, permiso}, "el que ya está en la nube sin cambios no es un problema")
        e = self.m.estado()
        self.assertEqual(e["omitidos"], [{"clase": "danada", "n": 2, "en_nube": 1, "sin_copia": 1}])
        self.assertEqual({p["ruta"] for p in e["problemas"]}, {cambiado, permiso})
        self.assertEqual((e["trabajos"][0]["problemas"], e["trabajos"][0]["omitidos"]), (2, 2))
        self.assertEqual({(p["ruta"], p["en_nube"], p["error"]) for p in self.m.omitidos()}, {(con, True, "invalid argument"), (sin, False, "invalid argument")})
        self.m._mirar_en_la_nube()
        self.assertEqual(self.avisos.call_count, 1, "un solo aviso, y solo por lo que no tiene ninguna copia")

        self.m._rescate_solo()                             # cambió, pero no se puede leer: se conserva la copia buena de la nube
        self.m.descartar_problema(permiso)                 # «Omitir»
        e = self.m.estado()
        self.assertEqual((e["problemas"], e["trabajos"][0]["problemas"], sum(g["n"] for g in e["omitidos"])), ([], 0, 4))
        self.t.estado = "al_dia"
        self.assertEqual(self.m.estado()["general"], "al_dia", "sin nada que pueda hacer el usuario, no se le pide atención")
        self.assertEqual((self.esp / "f" / "cambiado.txt").read_text(), "y")

    def test_deja_de_insistir_y_si_cambia_vuelve_a_intentarlo(self):
        ruta = self.falla("a.txt", "upload failed: internal error")
        p, real = self.m.problemas[ruta], self.m.correr
        for error, intentos in (("dial tcp: no such host", 0), ("upload failed: internal error", motor.REINTENTOS)):
            with mock.patch.object(self.m, "correr", side_effect=motor.RcError(error)):
                for _ in range(motor.REINTENTOS):
                    self.m._copiar_uno(ruta, p)
            self.assertEqual(p["intentos"], intentos, "sin internet no falla el archivo")
        self.assertTrue(motor.omitido(p))
        self.m._olvidar_reparadas(self.t)
        self.assertTrue(motor.omitido(p), "cada revisión le da más intentos, pero no vuelve a pedir atención")
        Path(ruta).write_text("otra versión")
        self.m._apuntar(self.t, ruta, "upload failed: internal error")
        self.assertFalse(motor.omitido(p), "es otro archivo: se intenta todo otra vez")
        p["agotado"] = True
        with mock.patch.object(self.m, "_copiar_uno") as copiar:
            self.m._reintentar_problemas(False)            # «Reintentar todos» son los que piden atención
            self.assertEqual(copiar.call_count, 0)
            self.m._reintentar_problemas(False, clase="danada")
            self.assertEqual(copiar.call_count, 0)
            self.m._reintentar_problemas(False, clase="otro")
            self.assertEqual(copiar.call_count, 1)
        self.m.correr = real
        self.m._copiar_uno(ruta, p)
        self.assertEqual((self.m.problemas, (self.esp / "f" / "a.txt").read_text()), ({}, "otra versión"))


@unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
class CorteDeInternet(unittest.TestCase):
    """P21, con rclone de verdad: se corta una subida a medias y, al volver internet, llega todo sin que nadie toque nada."""

    def test_se_pausa_y_sigue_sola(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        datos, origen, nube = base / "datos", base / "origen", base / "nube"
        for d in (datos, origen, nube):
            d.mkdir()
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {nube}\n")
        for i in range(40):
            (origen / f"{i}.bin").write_bytes(secrets.token_bytes(200_000))
        m, hay = motor.Motor(datos=datos), [True]
        self.addCleanup(m.detener)
        with mock.patch.object(m, "_llega", lambda _t: hay[0]), mock.patch.object(sistema, "notificar") as avisos:
            m.iniciar(espera_arranque=0)
            self.assertTrue(esperar(lambda: m.rc.estado == "listo", 90), m.rc.detalle)
            m.rc.llamar("core/bwlimit", rate="700k")
            t = m.trabajo(m.crear_trabajo(str(origen), "prueba", "PC/Datos", "PC/Respaldo")["id"])
            llegados = lambda: len(list(nube.rglob("*.bin")))  # noqa: E731
            self.assertTrue(esperar(lambda: t.revisando and llegados() > 1, 30), t.detalle)
            hay[0] = False
            with mock.patch.object(m, "_avance", return_value=0):   # sin internet de verdad, rclone no avanza
                m._mirar_red()
                t.sin_red = time.time() - 30
                m._mirar_red()
                self.assertEqual(t.estado, "sin_conexion")
                self.assertTrue(esperar(lambda: not t.revisando, 15), "la subida se corta de verdad")
            quedan = llegados()
            self.assertLess(quedan, 40)
            time.sleep(2)
            self.assertEqual((llegados(), t.estado), (quedan, "sin_conexion"))
            m.rc.llamar("core/bwlimit", rate="off")
            hay[0] = True
            m._mirar_red()
            self.assertTrue(esperar(lambda: t.estado == "al_dia" and t.c.get("ultima_revision"), 40), f"{t.estado} {t.detalle}")
            self.assertEqual(llegados(), 40)
            self.assertEqual([c.args[0] for c in avisos.call_args_list if "internet" in c.args[0]], ["Nidus · sin internet", "Nidus · ha vuelto internet"])


@unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
class AutorizarNubes(unittest.TestCase):
    """rclone de verdad guardando nubes; el navegador es de mentira (nadie llama a Google)."""
    CID, SECRETO = "123456-abc9.apps.googleusercontent.com", "GOCSPX-" + "abc_DEF-1234567"
    NAVEGADOR = """
import configparser, os, sys, time
print("NOTICE: ve a http://127.0.0.1:53682/auth?state=x", flush=True)
f = os.environ["RCLONE_CONFIG"]
for _ in range(200):
    if os.path.exists(f + ".si"):
        c = configparser.RawConfigParser(); c.read(f)
        c[sys.argv[1]]["token"] = '{"access_token":"nuevo"}'
        c.write(open(f, "w")); sys.exit(0)
    if os.path.exists(f + ".no"):
        print("access_denied"); sys.exit(1)
    time.sleep(0.05)
"""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.conf = self.base / "rclone.conf"
        self.conf.write_text("[mia]\ntype = drive\nscope = drive.file\nteam_drive = T1\ntoken = {\"access_token\":\"viejo\"}\n"
                             "[ftp]\ntype = ftp\nhost = x\n")
        self.m = motor.Motor(datos=self.base)
        self.m.medir_espacio = lambda n: None
        self.ordenes, self.entornos, lanzar = [], [], sistema.lanzar_motor

        def lanza(cmd, **k):
            self.ordenes.append(cmd)
            self.entornos.append(k.get("env") or {})
            if "reconnect" in cmd:
                cmd = [sys.executable, "-c", self.NAVEGADOR, cmd[cmd.index("reconnect") + 1].rstrip(":")]
            return lanzar(cmd, **k)
        p = mock.patch.object(sistema, "lanzar_motor", lanza)
        p.start()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.addCleanup(self.m.rc.parar)
        self.addCleanup(p.stop)
        self.m._arrancar_rclone()
        self.assertEqual(self.m.rc.estado, "listo", self.m.rc.detalle)

    def guardado(self, nombre):
        c = configparser.RawConfigParser()
        c.read(self.conf)
        return dict(c[nombre]) if nombre in c else None

    def responder(self, nombre, que):
        st = self.m.oauth[nombre]
        self.assertTrue(esperar(lambda: st["url"], 10))
        self.assertNotIn(motor.AUTORIZANDO, [n["nombre"] for n in self.m.nubes()], "la provisional no se enseña")
        (self.base / f"rclone.conf.{que}").touch()
        self.assertTrue(esperar(lambda: st["estado"] != "esperando", 15))
        (self.base / f"rclone.conf.{que}").unlink()
        self.assertIsNone(self.guardado(motor.AUTORIZANDO))
        return st["estado"]

    def test_nube_nueva_con_clave_propia(self):
        self.m.conectar("nueva", "drive", {"scope": "drive", "client_id": f" {self.CID} ", "client_secret": self.SECRETO}, True)
        self.assertEqual(self.responder("nueva", "si"), "ok")
        g = self.guardado("nueva")
        self.assertEqual((g["type"], g["scope"], g["client_id"], g["client_secret"], g["token"]),
                         ("drive", "drive", self.CID, self.SECRETO, '{"access_token":"nuevo"}'))
        self.assertNotIn(self.SECRETO, str(self.ordenes), "el secreto no puede verse en la lista de procesos")
        pagina = self.entornos[-1][f"RCLONE_CONFIG_{motor.AUTORIZANDO.upper()}_CONFIG_TEMPLATE"]     # P28: lo que se ve al volver de la nube
        self.assertEqual(pagina, (sistema.APP_DIR / "web" / "nube.html").read_text("utf-8"))
        self.assertNotIn("config_template", g, "es solo para esa vez")
        self.assertEqual({n["nombre"]: n["clave"] for n in self.m.nubes()}, {"ftp": "", "mia": "compartida", "nueva": "propia"})

    def test_cancelar_no_deja_nada_a_medias(self):
        self.m.conectar("nueva", "drive", {}, True)
        self.assertTrue(esperar(lambda: self.guardado(motor.AUTORIZANDO), 5))
        self.m.cancelar_autorizacion()
        self.assertEqual((self.m.oauth["nueva"]["estado"], self.m.oauth["nueva"]["error"]), ("error", "La autorización se canceló."))
        self.assertIsNone(self.guardado("nueva"))
        self.assertIsNone(self.guardado(motor.AUTORIZANDO))
        viejo = self.m.oauth["nueva"]["inicio"]
        nuevo = self.m.conectar("nueva", "drive", {}, True)   # y se puede repetir con el mismo nombre
        self.assertGreater(nuevo["inicio"], viejo, "la ventana distingue los intentos por su hora")
        self.assertEqual(self.responder("nueva", "no"), "error")
        self.assertEqual(self.m.oauth["nueva"]["error"], "No se dio permiso en el navegador.")
        self.assertIsNone(self.guardado("nueva"))

    def test_cambiar_la_clave_no_estropea_la_nube(self):
        antes = self.guardado("mia")
        self.m.cambiar_clave("mia", self.CID, self.SECRETO)
        self.assertEqual(self.guardado("mia"), antes, "mientras se autoriza, la copia sigue con la clave de antes")
        self.assertEqual(self.guardado(motor.AUTORIZANDO)["scope"], "drive.file")
        self.assertEqual(self.responder("mia", "no"), "error")
        self.assertEqual(self.guardado("mia"), antes)
        self.m.cambiar_clave("mia", self.CID, self.SECRETO)
        self.assertEqual(self.responder("mia", "si"), "ok")
        self.assertEqual(self.guardado("mia"), dict(antes, client_id=self.CID, client_secret=self.SECRETO,
                                                    token='{"access_token":"nuevo"}'))

    def test_la_pagina_del_navegador_se_basta_sola(self):
        """La sirve rclone, sin Nidus detrás: bien y mal en el mismo archivo, sin pedir nada de fuera y con el error escapado por Go."""
        h = (sistema.APP_DIR / "web" / "nube.html").read_text("utf-8")
        bien, mal = h.split("{{if .OK}}")[-1].split("{{else}}")[:2]
        self.assertIn("Permiso recibido", bien)
        self.assertIn("Intentar de nuevo", mal)
        self.assertIn("{{.Description}}", mal)
        self.assertNotRegex(h, r"(?:src|href)=|https?://(?!www\.w3\.org)|<script|safeHTML|url\(")

    def test_el_motivo_se_entiende(self):
        f = motor.Motor._motivo_oauth
        self.assertIn("puerto 53682", f(['Use "rclone help flags" for to see the global flags.', "2026/12/22 11:36:40 NOTICE: Fatal error: config "
                                         "failed to refresh token: failed to start auth webserver: listen tcp 127.0.0.1:53682: bind: address already in use"]))
        self.assertEqual(f(["ruido", "2026/12/22 11:36:40 ERROR : sin conexión", ""]), "sin conexión")
        self.assertTrue(f([]))

    def test_claves_que_no_valen(self):
        for cid, secreto in (("", self.SECRETO), (self.CID, ""), ("yo@gmail.com", self.SECRETO), (self.CID, "mi secreto"),
                             (self.CID + "\ntoken = x", self.SECRETO)):
            with self.assertRaises(ValueError, msg=(cid, secreto)):
                self.m.cambiar_clave("mia", cid, secreto)
            with self.assertRaises(ValueError, msg=(cid, secreto)):
                self.m.conectar("nueva", "drive", {"client_id": cid, "client_secret": secreto}, True)
        with self.assertRaises(ValueError):
            self.m.cambiar_clave("ftp", self.CID, self.SECRETO)
        self.assertEqual([o for o in self.ordenes if "reconnect" in o], [])
        self.assertEqual(motor.clasificar('oauth2: "deleted_client" "The OAuth client was deleted."'), "reconectar")


class NubeCifrada(unittest.TestCase):
    """Seguridad, punto 2: con rclone de verdad, lo que llega a la nube no se puede leer sin la clave."""

    def test_se_cifra_y_se_vuelve_a_abrir(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        (base / "datos").mkdir()
        (base / "nube").mkdir()
        (base / "origen").mkdir()
        (base / "origen" / "declaracion.txt").write_text("muy privado " * 50)
        (base / "datos" / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {base / 'nube'}\n")
        m = motor.Motor(datos=base / "datos")
        self.addCleanup(m.detener)
        m.iniciar(espera_arranque=0)
        self.assertTrue(esperar(lambda: m.rc.estado == "listo", 90), m.rc.detalle)
        with self.assertRaisesRegex(ValueError, "no hay ninguna"):
            m.cifrar("privada", "prueba", "una-clave")
        clave = m.cifrar("privada", "prueba")["clave"]
        self.assertRegex(clave, r"^([a-z2-9]{4}-){7}[a-z2-9]{4}$")
        self.assertEqual(m.clave_de("privada"), clave)
        self.assertNotIn(clave, json.dumps(m.nubes()))
        m.rc.llamar("sync/copy", srcFs=str(base / "origen"), dstFs="privada:Docs")
        dentro = [p for p in (base / "nube").rglob("*")]
        self.assertTrue(any(p.is_file() for p in dentro))
        self.assertFalse([p for p in dentro if "declaracion" in p.name or "Docs" in p.name or p.is_file() and b"privado" in p.read_bytes()])
        for otra in ("", "clave-equivocada"):                # ni se pisa la que hay ni se abre con otra clave
            with self.assertRaises(ValueError):
                m.cifrar("otra", "prueba", otra)
        real = m.rc.llamar                                   # 1 de cada 256 nombres se «descifra» por azar con otra clave
        azar = {"list": [{"Name": "\x0e\ufffd\ufffd9\x7f", "IsDir": True}]}
        m.rc.llamar = lambda o, **k: azar if (o, k.get("fs")) == ("operations/list", "otra:") else real(o, **k)
        try:
            with self.assertRaisesRegex(ValueError, "no es la clave"):
                m.cifrar("otra", "prueba", "clave-equivocada")
        finally:
            m.rc.llamar = real
        self.assertEqual([n["nombre"] for n in m.nubes()], ["privada", "prueba"])
        with self.assertRaisesRegex(ValueError, "se apoya"):
            m.quitar_nube("prueba")
        with self.assertRaisesRegex(ValueError, "Reconecta «prueba»"):
            m.reconectar("privada")
        with self.assertRaisesRegex(ValueError, "guarda antes su clave"):
            m.quitar_nube("privada")
        for nombre, partes in (("prueba", ["privada", "prueba"]), ("junta", ["prueba", "prueba"]), ("junta", ["prueba", "no-esta"])):
            self.assertRaises(ValueError, m.combinar, nombre, partes)      # ni pisa una nube ni se apoya en lo que no hay
        self.assertEqual([n["tipo"] for n in m.nubes()], ["crypt", "alias"])
        m.quitar_nube("privada", sin_clave=True)
        self.assertRaises(ValueError, m.clave_de, "privada")
        m.cifrar("otro-pc", "prueba", f" {clave} ")            # como en un PC nuevo
        self.assertEqual([x["nombre"] for x in m.listar_nube("otro-pc", "Docs")], ["declaracion.txt"])


class ClavesEnCasa(unittest.TestCase):
    """Las claves de Nidus y de las nubes ni se suben ni se comparten; la carpeta compartida va cifrada y sin sorpresas."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        for r in ("fotos/a.txt", "fotos/rclone.conf", "Nidus/datos/config.json", "rclone.conf", "rclone.confuso.txt"):
            (self.base / "disco" / r).parent.mkdir(parents=True, exist_ok=True)
            (self.base / "disco" / r).write_text("x")
        self.m = motor.Motor(datos=self.base / "disco" / "Nidus" / "datos")
        self.addCleanup(self.m.detener)

    def test_nunca_se_suben(self):
        self.m.cfg["excluir"] = []   # aunque el usuario vacíe la lista
        t = motor.Trabajo({"id": "x", "origen": str(self.base / "disco"), "solo": [], "nube": "n", "espejo": "E", "historial": "H", "activo": False})
        self.m._preparar(t)
        self.assertEqual([r for r in ("fotos/a.txt", "fotos/rclone.conf", "Nidus/datos/config.json", "rclone.conf", "rclone.conf123",
                                      "rclone.confuso.txt") if t.excl(r)],
                         ["fotos/rclone.conf", "Nidus/datos/config.json", "rclone.conf", "rclone.conf123"])
        reglas = self.m._filtro(str(self.base / "disco"), [], "")["FilterRule"]
        self.assertIn("- /Nidus/datos/**", reglas)
        self.assertIn("- rclone.conf", reglas)
        if sistema.SO == "Linux":   # llegar por un enlace simbólico no la destapa
            (self.base / "atajo").symlink_to(self.base / "disco")
            self.assertEqual(self.m._anclados(str(self.base / "atajo")), ["Nidus/datos"])
        for c in ("Nidus/datos", "Nidus/datos/dentro"):
            (self.base / "disco" / c).mkdir(exist_ok=True)
            with self.assertRaisesRegex(ValueError, "claves de Nidus"):
                self.m.crear_trabajo(str(self.base / "disco" / c), "n", "E", "H")
            with self.assertRaisesRegex(ValueError, "claves de Nidus"):
                self.m.rc.bin = "rclone"
                self.m.ftp(True, str(self.base / "disco" / c), 2121, True, True)

    def test_compartir_viene_cerrado(self):
        f = self.m.cfg["ftp"]
        self.assertEqual((f["carpeta"], f["solo_lectura"], f["cifrado"]), ("", True, True))
        self.assertGreaterEqual(len(f["clave"]), 16)
        with self.assertRaisesRegex(ValueError, "Elige antes"):
            self.m.ftp(True)
        casa = str(Path.home())
        for guardado, espera in (({"carpeta": casa, "puerto": 2121, "solo_lectura": False, "clave": "c"}, ("", True, True, "c")),
                                 ({"carpeta": "/x", "puerto": 2121, "solo_lectura": False, "clave": "c"}, ("/x", False, True, "c")),
                                 ({"carpeta": casa, "solo_lectura": False, "cifrado": False, "clave": "c"}, (casa, False, False, "c"))):
            self.m.cfg_path.write_text(json.dumps({"ftp": guardado}), encoding="utf-8")
            f = self.m._cargar()["ftp"]
            self.assertEqual((f["carpeta"], f["solo_lectura"], f["cifrado"], f["clave"]), espera)
        self.m.cfg_path.write_text("null", encoding="utf-8")
        self.assertEqual(self.m._cargar()["trabajos"], [], "una configuración rota se aparta; Nidus arranca igual")
        self.assertTrue(self.m.cfg_path.with_suffix(".json.danado").exists())

    def test_la_configuracion_nunca_se_pierde(self):
        self.m.cfg["equipo"] = "uno"
        self.m.guardar()
        self.m.cfg["equipo"] = "dos"
        self.m.guardar()
        self.assertEqual(json.loads(self.m.cfg_anterior.read_text(encoding="utf-8"))["equipo"], "uno")
        if not sistema.WIN:   # las dos llevan claves
            self.assertEqual({f.stat().st_mode & 0o777 for f in (self.m.cfg_path, self.m.cfg_anterior)}, {0o600})
        self.m.cfg_path.write_text('{"equipo": "do', encoding="utf-8")       # el PC se apagó a mitad
        self.assertEqual(self.m._cargar()["equipo"], "uno")
        self.m.cfg_path.unlink(missing_ok=True)                              # …o justo entre los dos cambios de nombre
        self.assertEqual(self.m._cargar()["equipo"], "uno")
        self.m.guardar()
        self.m.cfg_anterior.unlink()
        leer, veces = Path.read_text, []

        def falla(f, *a, **k):
            veces.append(f.name)
            if len(veces) < 3:
                raise PermissionError(13, "ocupado")
            return leer(f, *a, **k)
        with mock.patch.object(Path, "read_text", falla), mock.patch.object(motor.time, "sleep"):
            self.assertEqual(self.m._cargar()["equipo"], "dos")              # el antivirus la tenía abierta
        with mock.patch.object(Path, "read_text", side_effect=OSError(5, "Input/output error")), mock.patch.object(motor.time, "sleep"):
            self.assertRaises(OSError, self.m._cargar)                       # ilegible y sin otra: no se empieza de cero encima
        self.assertTrue(self.m.cfg_path.exists())

    @unittest.skipUnless(shutil.which("rclone"), "necesita rclone")
    def test_compartir_de_verdad(self):
        self.m.rc.bin = shutil.which("rclone")
        entorno = dict(os.environ, RCLONE_CONFIG=str(self.base / "vacio.conf"), XDG_CACHE_HOME=str(self.base / "cache"))
        (self.base / "vacio.conf").touch()
        oscura = lambda c: subprocess.run(["rclone", "obscure", "--", c], capture_output=True, text=True, env=entorno).stdout.strip()

        def rclone(orden, tipo, puerto, clave, ruta="", *mas):
            extra = ",shell_type=none" if tipo == "sftp" else ""
            return subprocess.run(["rclone", *orden, *mas, f":{tipo},host=127.0.0.1,port={puerto},user=nidus,pass={oscura(clave)}{extra}:{ruta}",
                                   "--retries=1", "--low-level-retries=1", "--contimeout=5s"], capture_output=True, text=True, env=entorno, timeout=40)
        clave = self.m.cfg["ftp"]["clave"] = "-" + self.m.cfg["ftp"]["clave"]      # 1 de cada 64 empieza por guion: no es una opción
        with mock.patch.object(self.m.rc, "env", lambda: entorno):
            for tipo in ("sftp", "ftp"):
                puerto = puerto_libre()
                self.m.ftp(True, str(self.base / "disco"), puerto, True, tipo == "sftp")
                self.assertTrue(self.m.estado_ftp()["direccion"].startswith(tipo + "://"))
                r = rclone(["lsf", "-R", "--files-only"], tipo, puerto, clave)
                self.assertEqual(sorted(r.stdout.split()), ["fotos/a.txt", "rclone.confuso.txt"], r.stderr)
                self.assertNotEqual(rclone(["cat"], tipo, puerto, clave, "Nidus/datos/config.json").returncode, 0)
                self.assertNotEqual(rclone(["lsf"], tipo, puerto, "otra").returncode, 0, "sin la clave no se entra")
                rclone(["copy"], tipo, puerto, clave, "fotos", str(self.base / "vacio.conf"))
                self.assertFalse((self.base / "disco" / "fotos" / "vacio.conf").exists(), "solo lectura")
                self.m.ftp(False)
                self.assertFalse(self.m.estado_ftp()["activo"])
                with socket.create_server(("0.0.0.0", puerto)), self.assertRaisesRegex(ValueError, "otro programa"):
                    self.m.ftp(True, str(self.base / "disco"), puerto, True, tipo == "sftp")


class DescargasComprobadas(unittest.TestCase):
    """Nada que venga de internet se ejecuta si no es, byte a byte, lo que el código espera."""
    def setUp(self):
        self.app = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.app, True)
        self.cuenta, self.no_arranca = self.app / "la-cuenta", []
        for p in (mock.patch.object(sistema, "APP_DIR", self.app), mock.patch.object(nidus, "APP_DIR", self.app),
                  mock.patch.object(sistema, "CUENTA", self.cuenta),
                  mock.patch.object(sistema, "arranca", lambda r: Path(r).exists() and Path(r).parent not in self.no_arranca)):
            p.start()
            self.addCleanup(p.stop)
        self.exe = ".exe" if sistema.WIN else ""

    def test_mac_sin_certificados_usa_los_del_sistema(self):
        """El Python de python.org para Mac viene sin certificados raíz: no se podía bajar nada."""
        for cuantos, veces in ((0, 1), (120, 0)):
            ctx = mock.Mock(**{"cert_store_stats.return_value": {"x509_ca": cuantos}})
            with mock.patch.object(sistema, "MAC", True), mock.patch("ssl.create_default_context", return_value=ctx), \
                    mock.patch("os.path.exists", return_value=True), mock.patch("urllib.request.urlopen") as abrir:
                sistema.abrir_url("https://ejemplo.org/", 5)
            self.assertEqual(ctx.load_verify_locations.call_args_list, [mock.call("/etc/ssl/cert.pem")] * veces)
            self.assertIs(abrir.call_args.kwargs["context"], ctx)        # y siempre comprobando de quién es

    def test_lo_que_no_arranca_no_se_da_por_bueno(self):
        """2026-12-23: desde un NTFS comprimido (o un USB «noexec») rclone se cae, y Nidus se quedaba sin hacer copias."""
        datos = self.paquete("motorcito", b"bueno")
        url, suma = "https://ejemplo.org/x.zip", hashlib.sha256(datos).hexdigest()
        self.no_arranca.append(self.app / "bin")
        with self.servir(datos):
            ruta = sistema.instalar_binario("motorcito", "v9", url, suma)
        self.assertEqual(Path(ruta).parent, self.cuenta / "bin")
        self.assertFalse((self.app / "bin").exists(), "no se deja lo que no sirve")
        self.assertEqual(sistema.binario_propio("motorcito"), (ruta, "v9"))
        self.assertEqual(sistema.carpetas_propias("bin")[0], self.cuenta / "bin", "la próxima versión, ahí directamente")
        self.no_arranca.append(self.cuenta / "bin")
        self.assertEqual(sistema.binario_propio("motorcito"), (None, ""))
        with self.servir(datos), self.assertRaisesRegex(RuntimeError, "no se ejecuta"):
            sistema.instalar_binario("motorcito", "v9", url, suma)

    def test_en_windows_la_configuracion_vacia_va_en_mayusculas(self):
        """2026-12-23, Windows de verdad: con «nul», rclone sale con error y Nidus (2.0.6 a 2.0.9) decía que no se ejecutaba."""
        for win, conf in ((True, "NUL"), (False, os.devnull)):
            with mock.patch.object(sistema, "WIN", win):
                self.assertEqual(sistema.sin_config()["RCLONE_CONFIG"], conf)
        if rclone := shutil.which("rclone"):
            self.assertEqual(subprocess.run([rclone, "--version"], env=sistema.sin_config(), capture_output=True).returncode, 0)

    @unittest.skipIf(sistema.WIN, "usa un guion de sh como programa")
    def test_arranca(self):
        mock.patch.stopall()
        for texto, bien in (("exit 0", True), ("kill -SEGV $$", False), ("exit 3", False)):
            p = self.app / f"p{len(texto)}"
            p.write_text("#!/bin/sh\n" + texto)
            self.assertFalse(sistema.arranca(p), "sin permiso de ejecución")
            p.chmod(0o755)
            self.assertEqual(sistema.arranca(p), bien, texto)
        self.assertFalse(sistema.arranca(self.app / "no-existe"))

    @unittest.skipIf(sistema.WIN or not shutil.which("rclone"), "sin rclone")
    def test_preguntar_la_version_no_deja_nada_en_la_cuenta(self):
        casa = Path(tempfile.mkdtemp(dir=self.app))      # rclone crea ~/.config/rclone solo por decir su versión (P16)
        with mock.patch.dict(os.environ, {"HOME": str(casa)}):
            os.environ.pop("XDG_CONFIG_HOME", None)
            sistema._ARRANCAN.clear()
            self.assertTrue(sistema.arranca(shutil.which("rclone")))
            self.assertGreater(motor.Rclone.version_de(shutil.which("rclone")), (1,))
        self.assertEqual(list(casa.rglob("*")), [])

    def paquete(self, nombre, contenido, tar=False):
        import tarfile
        import zipfile
        b = io.BytesIO()
        if tar:
            with tarfile.open(fileobj=b, mode="w:gz") as z:
                info = tarfile.TarInfo(nombre + self.exe)
                info.size = len(contenido)
                z.addfile(info, io.BytesIO(contenido))
        else:
            with zipfile.ZipFile(b, "w") as z:
                z.writestr(f"{nombre}-v9/LEEME", "x")
                z.writestr(f"{nombre}-v9/{nombre}{self.exe}", contenido)
        return b.getvalue()

    def servir(self, datos):
        falla = isinstance(datos, Exception)
        return mock.patch("urllib.request.urlopen", side_effect=datos if falla else lambda *a, **k: io.BytesIO(datos))

    def test_la_suma_manda(self):
        for tar in (False, True):
            datos = self.paquete("motorcito", b"bueno", tar)
            url, suma = "https://ejemplo.org/x" + (".tar.gz" if tar else ".zip"), hashlib.sha256(datos).hexdigest()
            shutil.rmtree(self.app / "bin", ignore_errors=True)
            with self.servir(datos + b"!"), self.assertRaisesRegex(RuntimeError, "no es el archivo oficial"):
                sistema.instalar_binario("motorcito", "v9", url, suma)
            self.assertFalse((self.app / "bin").exists())          # no se escribió nada
            with self.servir(datos), self.assertRaisesRegex(RuntimeError, "no hay una versión comprobada"):
                sistema.instalar_binario("motorcito", "v9", url, None)   # equipo sin paquete: se dice, no se adivina
            with self.servir(datos):
                ruta = sistema.instalar_binario("motorcito", "v9", url, suma)
            self.assertEqual(Path(ruta).read_bytes(), b"bueno")
            self.assertEqual(sistema.binario_propio("motorcito"), (ruta, "v9"))
            self.assertEqual(sorted(f.name for f in (self.app / "bin").iterdir()), sorted(["motorcito" + self.exe, "versiones.json"]))

    def test_que_rclone_se_usa(self):
        rc, datos = motor.Rclone(self.app / "rclone.conf"), self.paquete("rclone", b"nuevo")
        suma = hashlib.sha256(datos).hexdigest()
        propio = self.app / "bin" / ("rclone" + self.exe)
        with mock.patch.dict(motor.SUMAS_RCLONE, {k: suma for k in motor.SUMAS_RCLONE}), \
                mock.patch.object(motor.shutil, "which", return_value="/del/sistema/rclone"):
            with mock.patch.object(rc, "version_de", return_value=motor.RCLONE_MINIMO):
                self.assertEqual(rc.encontrar(), "/del/sistema/rclone")
            with mock.patch.object(rc, "version_de", return_value=(1, 60, 1)):   # el de Ubuntu: antiguo
                with self.servir(OSError("sin internet")):
                    self.assertEqual(rc.encontrar(), "/del/sistema/rclone")      # mejor ese que quedarse sin copia
                with self.servir(datos):
                    self.assertEqual(rc.encontrar(), str(propio))
                with self.servir(AssertionError("no hay que bajar nada")):
                    self.assertEqual(rc.encontrar(), str(propio))                # ya está al día
                (self.app / "bin" / "versiones.json").write_text('{"rclone": "v1.0.0"}')
                propio.write_bytes(b"viejo")
                with self.servir(datos):
                    rc.encontrar()
                self.assertEqual(propio.read_bytes(), b"nuevo")
        with mock.patch.object(motor.shutil, "which", return_value=None), self.servir(OSError("sin internet")):
            shutil.rmtree(self.app / "bin")
            self.assertRaises(OSError, rc.encontrar)

    @unittest.skipUnless(shutil.which("rclone"), "sin rclone")
    def test_version_de_rclone(self):
        self.assertGreaterEqual(motor.Rclone.version_de(shutil.which("rclone")), (1, 50))
        self.assertEqual(motor.Rclone.version_de(str(self.app / "no-existe")), (0,))

    def test_dumbpipe_viejo_se_cambia(self):
        c = p2p.Conecta({}, lambda: None, types.SimpleNamespace(cfg={"alias": "x"}))
        datos = self.paquete("dumbpipe", b"nuevo", tar=not sistema.WIN)
        suma = hashlib.sha256(datos).hexdigest()
        propio = self.app / "bin" / ("dumbpipe" + self.exe)
        propio.parent.mkdir()
        propio.write_bytes(b"viejo")
        with mock.patch.dict(p2p.SUMAS_DUMBPIPE, {k: suma for k in p2p.SUMAS_DUMBPIPE}):
            with self.servir(OSError("sin internet")):
                c.preparar_binario()
                self.assertEqual(propio.read_bytes(), b"viejo")
            with self.servir(datos):
                c.preparar_binario()
            self.assertEqual(propio.read_bytes(), b"nuevo")
            with self.servir(AssertionError("no hay que bajar nada")):
                c.preparar_binario()

    def test_sumas_completas(self):
        for sumas in (motor.SUMAS_RCLONE, p2p.SUMAS_DUMBPIPE):
            self.assertTrue(all(len(s) == 64 and int(s, 16) for s in sumas.values()))
            self.assertEqual(len(set(sumas.values())), len(sumas))
        raiz = Path(__file__).resolve().parent.parent
        bloques = (raiz / "requirements.txt").read_text(encoding="utf-8").split("\n")
        for i, linea in enumerate(bloques):
            if linea and linea[0] not in "# ":
                self.assertRegex(linea, r"^[\w-]+==[\d.]+ ")
                self.assertIn("--hash=sha256:", bloques[i + 1])
        instalador = (raiz / "herramientas_windows" / "instalar_python.ps1").read_text()
        self.assertLess(instalador.index("Get-FileHash"), instalador.index("Start-Process"))

    def test_dependencias_se_renuevan_sin_perder_las_que_hay(self):
        lib = self.app / "lib" / "este"
        (self.app / "requirements.txt").write_text("a==1 --hash=sha256:00")
        ordenes = []

        def pip(codigo):
            def f(orden, **_):
                ordenes.append(orden)
                Path(orden[orden.index("--target") + 1]).mkdir(parents=True)
                return types.SimpleNamespace(returncode=codigo)
            return mock.patch.object(nidus.subprocess, "run", side_effect=f)
        with mock.patch.object(nidus, "LIB", lib), mock.patch.object(nidus, "nidus_en_marcha", return_value=False), \
                mock.patch.object(nidus, "se_cargan", side_effect=[True, False]), mock.patch("builtins.print"):
            lib.mkdir(parents=True)
            (lib / "antigua.py").write_text("")
            with pip(1):
                nidus.preparar()
            self.assertEqual([f.name for f in lib.parent.rglob("*")], ["este", "antigua.py"])
            with pip(0):
                nidus.preparar()
                self.assertFalse((lib / "antigua.py").exists())
                nidus.preparar()   # ya están al día: no se llama a pip otra vez
                self.assertEqual(len(ordenes), 2)
                shutil.rmtree(lib)
                with mock.patch.object(nidus.importlib.util, "find_spec", side_effect=lambda m: m == "pip"):
                    nidus.preparar()   # desde esta carpeta no se cargan: a la cuenta del usuario
                self.assertFalse(lib.exists())
                self.assertTrue((self.cuenta / "lib" / nidus.ESTE / "requisitos.sha256").exists())
        self.assertIn("--require-hashes", ordenes[0])
        self.assertIn("--only-binary=:all:", ordenes[0])


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


class MotorQueFalta(unittest.TestCase):
    """Mientras se prepara rclone (o si no se pudo bajar), la ventana lo dice claro y deja volver a intentarlo."""
    def setUp(self):
        self.datos = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.datos)
        self.m = motor.Motor(datos=self.datos)

    def test_se_dice_que_falta_el_motor(self):
        with self.assertRaisesRegex(motor.RcError, "todavía se está preparando"):      # salía «unknown url type: 'config/dump'»
            self.m.rc.llamar("config/dump")

    def test_reintentar(self):
        hecho = threading.Event()
        with mock.patch.object(self.m, "_arrancar_rclone", side_effect=hecho.set) as arrancar:
            for estado in ("listo", "iniciando", "caido"):
                self.m.rc.estado = estado
                self.m.reintentar_motor()
            arrancar.assert_not_called()
            self.m.rc.estado = "error"
            self.m.reintentar_motor()
            self.m.reintentar_motor()       # dos pulsaciones, un solo arranque
            self.assertTrue(hecho.wait(5))
            arrancar.assert_called_once_with()

    def test_abrir_la_carpeta_de_recibidos_antes_de_recibir_nada(self):
        carpeta = os.path.join(self.datos, "casa", "Nidus")
        app = types.SimpleNamespace(ls=types.SimpleNamespace(cfg={"carpeta": carpeta}))
        with mock.patch.object(sistema, "abrir") as abrir:
            servidor._abrir(app, {"ruta": carpeta})
            abrir.assert_called_once_with(carpeta)
            for otra in (carpeta + "2", "", "javascript:alert(1)"):
                self.assertRaises(ValueError, servidor._abrir, app, {"ruta": otra})
        self.assertTrue(os.path.isdir(carpeta))
        self.assertFalse(os.path.exists(carpeta + "2"))


@unittest.skipUnless(sync_playwright and sys.platform.startswith("linux"), "hace falta Playwright (solo para desarrollar)")
class VentanaConNombresLargos(unittest.TestCase):
    """Con un nombre largo y sin espacios, «Aceptar», las etiquetas y los textos se salían de su tarjeta."""
    FUERA = """() => [...document.querySelectorAll('.seccion.activa .tarjeta *, #esc-barra *, .modal *')].filter(e => {
        const r = e.getBoundingClientRect(), c = e.closest('.tarjeta, #esc-barra, .modal').getBoundingClientRect();
        if (r.width < 2 || e.closest('svg') || !e.matches('button, .boton, .pill, h2, .t-detalle, .titulo-lista > div')) return false;
        return r.right > c.right + 1 || r.right > innerWidth + 1 || e.scrollWidth > e.clientWidth + 2;
    }).map(e => e.className + ' «' + e.innerText.slice(0, 40) + '»')"""

    def test_nada_se_sale_de_su_sitio(self):
        largo, ahora = "video_de_las_vacaciones_" * 5, time.time()
        trabajo = {"id": "t", "progreso": None, "solo": [], "origen": "/media/" + largo, "nube": "mia", "espejo": "Mi PC/Datos PC/" + largo, "historial": "Mi PC/Respaldo PC", "detalle": "No se pudo: " + largo,
                   "problemas": 1, "vivo": True, "ultimo_ok": ahora, "ultima_revision": ahora, "nota": "", "viva": ["activa", "Copia en vivo activa"], "ampliar": False, "dispositivo": None, "excluir": [], "estado": "error"}

        def estado(ruta):
            try:
                d = ruta.fetch().json()
            except Exception:       # la página ya se cerró
                return
            d.update(general="error", trabajos=[trabajo], problemas=[{"ruta": "/media/" + largo, "clase": c, "detalle": "", "estado": ""} for c in ("lectura", "permiso", "danada")],
                     tareas=[{"id": "a", "etiqueta": "Descargar " + largo, "estado": "error", "progreso": None, "error": "Sin espacio: " + largo}],
                     omitidos=[{"clase": c, "n": 105, "en_nube": 60, "sin_copia": 40} for c in ("danada", "nombre", "grande", "lectura", "bloqueado")])
            d["donacion"]["toca"] = False
            d["enviar"]["solicitudes"] = [{"sesion": "s", "de": largo, "contacto": False, "via": "red", "archivos": [{"nombre": largo + ".mp4", "tam": 5}]}]
            d["escritorio"]["sesion"] = {"nombre": largo, "control": True, "desde": ahora}
            ruta.fulfill(json=d)
        with sync_playwright() as pw:
            nav = self.navegador(pw)
            for ancho in (360, 1120):
                pag = self.pagina(nav, estado, ancho)
                if ancho == 360:       # el texto se quedaba en 15 px, al lado de los botones
                    self.assertGreater(pag.evaluate("document.querySelector('#trabajos .t-detalle').getBoundingClientRect().width"), 180)
                self.assertEqual(pag.locator("#omitidos .item").count(), 5, "lo omitido dice su razón")
                for sec, espera in (("inicio", "#problemas .item"), ("enviar", ".solicitud"), ("actividad", "#lista-tareas .pill")):
                    pag.evaluate("s => { location.hash = s }", sec)
                    pag.wait_for_selector(f".seccion.activa {espera}")
                    self.assertEqual(pag.evaluate(self.FUERA), [], f"{sec} a {ancho} px")
                pag.close()
            nav.close()

    def test_menu_motor_carpetas_y_respuestas_tardias(self):
        trabajo = {"id": "t", "progreso": None, "solo": [], "origen": "/media/x", "nube": "mia", "espejo": "a", "historial": "b", "detalle": "", "problemas": 0, "vivo": True,
                   "ultimo_ok": 1, "ultima_revision": 1, "nota": "", "viva": ["activa", "Copia en vivo activa"], "ampliar": False, "dispositivo": None, "excluir": [], "estado": "al_dia"}

        def estado(ruta):
            with contextlib.suppress(Exception):       # la página ya se cerró
                d = ruta.fetch().json()
                d.update(general="error", trabajos=[trabajo], motor={"estado": "error", "detalle": "sin internet"})
                d["donacion"]["toca"] = False
                ruta.fulfill(json=d)
        with sync_playwright() as pw:
            nav = self.navegador(pw)
            pag = self.pagina(nav, estado)
            # el menú se cierra al salir de él con el tabulador
            pag.click("[data-accion=menu-trabajo]")
            pag.wait_for_selector(".menu a")
            for _ in range(12):
                pag.keyboard.press("Tab")
            self.assertEqual(pag.locator(".menu").count(), 0)
            # la copia en vivo se dice una sola vez, y activarla solo se ofrece cuando sirve de algo
            for viva, ampliar, botones in (("activa", False, 0), ("activando", False, 0), ("no", True, 1), ("parcial", True, 1)):
                trabajo.update(viva=[viva, "Así va la copia en vivo"], ampliar=ampliar, nota="Linux no deja más" if ampliar else "")
                pag.wait_for_selector(f"#trabajos .v-{viva}")
                self.assertEqual((pag.locator("#trabajos [data-accion=ampliar]").count(), pag.locator("#trabajos .viva").count()), (botones, 1), viva)
            # el botón que vuelve a preparar el motor
            with mock.patch.object(self.m, "reintentar_motor") as otra:
                pag.click("[data-accion=motor-reintentar]")
                pag.wait_for_timeout(300)
            otra.assert_called_once_with()
            # una carpeta soltada llega con todo lo de dentro, no como un archivo que no se puede leer
            self.assertEqual(pag.evaluate("""() => {
                const f = n => ({ isFile: true, name: n, file: si => si(new File(['x'], n)) });
                const d = (n, l) => ({ isDirectory: true, name: n, createReader() { const q = [l, []]; return { readEntries: si => si(q.shift()) }; } });
                const r = d('Playa', [f('a.jpg'), d('Sur', [f('b.jpg')])]);
                return soltados({ files: [new File([''], 'Playa')], items: [{ kind: 'file', webkitGetAsEntry: () => r }] }).then(l => l.map(x => x.ruta));
            }"""), ["Playa/a.jpg", "Playa/Sur/b.jpg"])
            # al elegir, la respuesta lenta de una carpeta no pisa a la que se pidió después
            for n in ("lenta", "rapida"):
                Path(self.datos, n, "dentro-de-" + n).mkdir(parents=True)
            self.assertEqual(pag.evaluate("""async base => {
                const de_verdad = api, pausa = ms => new Promise(s => setTimeout(s, ms));
                api = async (u, d) => { const r = await de_verdad(u, d); if (u.endsWith('lenta')) await pausa(700); return r; };
                elegirVarios(); await pausa(300);
                const v = $$('.velo').pop();
                const ir = r => { const a = document.createElement('a'); a.dataset.m = 'ir'; a.dataset.ruta = r; $('.modal', v).append(a); a.click(); };
                ir(base + '/lenta'); ir(base + '/rapida'); await pausa(1200);
                api = de_verdad;
                return $$('[data-r=lista] .clic', v).map(x => x.dataset.ruta.split('/').pop());
            }""", self.datos), ["dentro-de-rapida"])
            nav.close()

    def test_la_app_de_la_tienda_y_la_directa(self):
        """P17: la de las tiendas lleva anuncios (y dice cómo cambiar lo elegido), se actualiza allí y no se anuncia encima de algo a medias."""
        extra, llave = {}, self.m.cfg["panel"]

        def estado(ruta):
            with contextlib.suppress(Exception):       # la página ya se cerró
                d = ruta.fetch(headers={**ruta.request.headers, "x-nidus": llave}).json()
                d.update(movil={"nombre": "Mi móvil", "pc": "pc-de-ana", "ofertas": [], "app": 9}, donacion={"toca": False})
                d["enviar"]["solicitudes"], d["escritorio"]["sesion"] = extra.get("solicitudes", []), extra.get("sesion")
                ruta.fulfill(json=d)
        with sync_playwright() as pw:
            nav = self.navegador(pw)
            for agente, tienda in (("NidusApp/3 tienda", True), ("NidusApp/3", False)):
                extra.clear()
                pag = nav.new_page(viewport={"width": 390, "height": 800}, user_agent="Mozilla/5.0 (Linux; Android 16) " + agente)
                pag.route("**/api/**", lambda r: r.continue_(headers={**r.request.headers, "x-nidus": llave}))
                pag.route("**/api/estado", estado)
                pag.route(re.compile(r"/$"), lambda r: r.fulfill(body=r.fetch().text().replace('<html lang="es"', '<html lang="es" class="movil"', 1), content_type="text/html"))
                pag.goto(f"http://127.0.0.1:{self.srv.server_address[1]}/#ajustes")
                pag.wait_for_selector("#este-movil .ajuste")
                texto = pag.inner_text("#este-movil")
                self.assertEqual("Esta app lleva anuncios de Google" in texto, tienda)
                self.assertEqual(pag.locator("#este-movil a[href='nidus://privacidad']").count(), int(tienda))
                self.assertEqual("Hay una versión nueva de la app" in texto, not tienda)
                self.assertTrue(pag.evaluate("libre()"))
                pag.evaluate("apoyar()")
                self.assertEqual("no tiene publicidad" in pag.inner_text(".modal"), not tienda)
                self.assertFalse(pag.evaluate("libre()"))
                pag.evaluate("$$('.velo').forEach(v => v.remove())")
                self.assertTrue(pag.evaluate("libre()"))
                pag.evaluate("$('#ch-texto').value = 'a medio escribir'")
                self.assertFalse(pag.evaluate("libre()"))
                pag.evaluate("$('#ch-texto').value = ''")
                for algo in ({"solicitudes": [{"sesion": "s", "de": "Leo", "contacto": False, "via": "red", "archivos": [{"nombre": "a.mp4", "tam": 5}]}]},
                             {"sesion": {"nombre": "Leo", "control": True, "desde": time.time()}}):
                    extra.clear()
                    pag.wait_for_function("libre()")
                    extra.update(algo)
                    pag.wait_for_function("!libre()")
                pag.close()
            nav.close()

    def setUp(self):
        self.datos = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.datos)
        self.m = motor.Motor(datos=self.datos)
        ls = localsend.LocalSend(self.m.cfg["localsend"], self.m.guardar)
        self.app = servidor.App(self.m, ls, p2p.Conecta(self.m.cfg["internet"], self.m.guardar, ls))
        self.srv = servidor.crear(self.app, libre())
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.app.chat.detener()
        cerrar_base(self.app.chat)

    def navegador(self, pw):
        try:
            return pw.chromium.launch()
        except Exception as e:
            self.skipTest(f"sin navegador de pruebas: {str(e)[:80]}")

    def pagina(self, nav, estado, ancho=1120):
        pag = nav.new_page(viewport={"width": ancho, "height": 800})
        pag.route("**/api/estado", estado)
        pag.goto(f"http://127.0.0.1:{self.srv.server_address[1]}/#pase={self.app.pase()['pase']}&inicio")
        pag.wait_for_selector("#trabajos .pill")
        return pag


class Empaquetado(unittest.TestCase):
    def test_las_capturas_publicas_son_oscuras(self):
        """El dueño las quiere en modo oscuro: el primer píxel de cada PNG (el fondo de la ventana) sale tal cual tras el byte de filtro."""
        fotos = sorted((Path(__file__).resolve().parent.parent / "docs" / "img").glob("*.png"))
        self.assertGreaterEqual(len(fotos), 4)
        for f in fotos:
            b, i, datos = f.read_bytes(), 8, b""
            while i < len(b):
                n, tipo = int.from_bytes(b[i:i + 4], "big"), b[i + 4:i + 8]
                if tipo == b"IHDR":
                    self.assertEqual((b[i + 16], b[i + 17] in (2, 6)), (8, True), f.name)   # 8 bits, RGB o RGBA
                datos += b[i + 8:i + 8 + n] if tipo == b"IDAT" else b""
                i += n + 12
            self.assertLess(max(zlib.decompressobj().decompress(datos, 4)[1:4]), 60, f.name)

    def test_sin_avisos_de_sintaxis(self):
        """Un «\\l» suelto solo avisa hoy, pero un Python más nuevo lo dará por error y Nidus no abriría."""
        raiz = Path(__file__).resolve().parent.parent
        for f in (*raiz.glob("*.py"), *(raiz / "herramientas").glob("*.py"), *(raiz / "tests").glob("*.py")):
            with self.subTest(f.name), warnings.catch_warnings():
                warnings.simplefilter("error")
                compile(f.read_bytes(), str(f), "exec", dont_inherit=True)

    def test_autor_y_aviso_legal_en_la_ventana(self):
        """P12: «que esta app es de Qhero de qhero.net y todo lo legal»."""
        web = Path(__file__).resolve().parent.parent / "web"
        pagina, js = (web / "index.html").read_text(encoding="utf-8"), (web / "app.js").read_text(encoding="utf-8")
        self.assertIn('class="autor"', pagina)
        self.assertIn("https://qhero.net", pagina)
        self.assertIn('data-accion="legal"', pagina)
        self.assertIn("Creado por Qhero", js)
        legal = (web / "legal.txt").read_text(encoding="utf-8")
        self.assertIn("GPL-3.0-or-later", legal)      # P14
        self.assertNotIn("Todos los derechos reservados", legal + js + pagina)      # contradice a la GPL
        self.assertIn("--desinstalar", pagina)      # P16: cómo quitarlo, en la Ayuda
        for apartado in ("Sin garantía", "Escritorio remoto", "Tu privacidad", "Donaciones", "Marcas"):
            self.assertIn("## " + apartado, legal)
        licencias = (web / "licencias.txt").read_text(encoding="utf-8")
        for tercero in ("rclone", "dumbpipe", "pystray", "Pillow", "watchdog"):
            self.assertIn("## " + tercero, licencias)

    def test_reportar_un_error(self):
        """P23: «agregar un botón de reportar errores que lleve a https://qhero.net/contactanos/»."""
        raiz, u = Path(__file__).resolve().parent.parent, "https://qhero.net/contactanos/"
        for f, veces in {"web/index.html": 2, "web/app.js": 1, "android/src/net/qhero/nidus/Principal.java": 1, "ios/Nidus/Pantallas.swift": 1}.items():
            s = (raiz / f).read_text(encoding="utf-8")
            with self.subTest(f):
                self.assertGreaterEqual(s.count("Reportar un error"), veces)
                self.assertEqual(s.count(u), veces)      # la dirección, tal cual: sin añadirle nada de quien lo usa
        for f in ("web/index.html", "web/app.js"):
            for enlace in re.findall(r'<a [^>]*href="%s"[^>]*>' % re.escape(u), (raiz / f).read_text(encoding="utf-8")):
                self.assertIn('target="_blank" rel="noopener noreferrer"', enlace)

    def test_carpetas_para_enviar(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "herramientas"))
        import empaquetar
        original = empaquetar.DIST
        empaquetar.DIST = Path(tempfile.mkdtemp())
        try:
            for so in empaquetar.LEEME:
                zip_, escritos = empaquetar.construir(so, "2.0.test")
                self.assertGreater(escritos, 0)
                self.assertEqual(empaquetar.construir(so, "2.0.test")[1], 0)   # sin cambios no se escribe nada
                usada = empaquetar.DIST / f"Nidus-{so}" / "datos" / "config.json"   # alguien la abrió desde dist/
                usada.parent.mkdir()
                usada.write_text("{}")
                (empaquetar.DIST / f"Nidus-{so}" / "viejo.py").write_text("")
                self.assertEqual(empaquetar.construir(so, "2.0.test")[1], 1)
                self.assertTrue(usada.exists())
                self.assertFalse((empaquetar.DIST / f"Nidus-{so}" / "viejo.py").exists())
                import zipfile
                with zipfile.ZipFile(zip_) as z:
                    nombres = z.namelist()
                    self.assertFalse(any("/datos/" in n or "/tests/" in n for n in nombres))
                    lanzador = empaquetar.LEEME[so][0]
                    self.assertEqual(z.getinfo(f"Nidus-{so}/{lanzador}").external_attr >> 16, 0o100644 if so == "Windows" else 0o100755)
                    self.assertEqual(z.read(f"Nidus-{so}/VERSION"), b"2.0.test\n")
                    self.assertEqual(sorted(z.read(f"Nidus-{so}/{empaquetar.LISTA}").decode().split("\n")[:-1]),
                                     sorted(n.split("/", 1)[1] for n in nombres))   # lo que se borra al desinstalar: ni más ni menos
                    self.assertIn("GNU GENERAL PUBLIC LICENSE", z.read(f"Nidus-{so}/LICENSE").decode())
                    self.assertIn("--desinstalar" if so == "Linux" else "Desinstalar.", z.read(f"Nidus-{so}/LEEME.txt").decode())
                    for n in ("LICENCIA.txt", "LEEME.txt"):   # P12: el autor y lo legal, en cada carpeta
                        self.assertIn("https://qhero.net", z.read(f"Nidus-{so}/{n}").decode())
                    self.assertIn("Nick Craig-Wood", z.read(f"Nidus-{so}/LICENCIAS-DE-TERCEROS.txt").decode())
                    # todos los módulos propios que importa Nidus van dentro: si falta uno, no arranca en el otro PC
                    raiz = empaquetar.RAIZ
                    for py in raiz.glob("*.py"):
                        self.assertIn(f"Nidus-{so}/{py.name}", nombres)
                    self.assertEqual(z.read(f"Nidus-{so}/android/nidus.apk"), (raiz / "android" / "nidus.apk").read_bytes())
        finally:
            shutil.rmtree(empaquetar.DIST)
            empaquetar.DIST = original


@unittest.skipIf(sistema.WIN or getattr(os, "geteuid", lambda: 1)() == 0, "en Windows se prueba con el .bat; como root no se deja")
class ImagenDeLaBandeja(unittest.TestCase):
    """pystray deja la imagen del icono en la carpeta temporal: al cerrar Nidus se va con él."""
    def test_se_va_al_cerrar(self):
        try:
            from pystray._util.gtk import GtkIcon
        except Exception:
            self.skipTest("sin GTK")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(tempfile, "tempdir", t):
            class Icono:      # lo justo de pystray, con sus funciones de verdad y sin pantalla
                visible, icon = True, nidus.icono("ok")
                _update_fs_icon, _remove_fs_icon = GtkIcon._update_fs_icon, GtkIcon._remove_fs_icon
            ic = Icono()
            ic._update_fs_icon()
            self.assertEqual(len(os.listdir(t)), 1)
            nidus.quitar_icono(ic)
            self.assertEqual((ic.visible, os.listdir(t)), (False, []))

    def test_en_los_sistemas_que_no_la_dejan(self):
        ic = types.SimpleNamespace(visible=True)
        nidus.quitar_icono(ic)
        self.assertFalse(ic.visible)


class InstalarYQuitar(unittest.TestCase):
    """P16: instalar con una orden y quitar «como si nunca se hubiera instalado»."""
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "herramientas"))
        import empaquetar
        self.empaquetar = empaquetar
        self.casa = Path(tempfile.mkdtemp()).resolve()      # en Windows puede llegar como «RUNNER~1»
        self.addCleanup(shutil.rmtree, self.casa, True)
        (self.casa / "tmp").mkdir()
        (self.casa / "Documentos").mkdir()
        (self.casa / "Documentos" / "mio.txt").write_text("mío")
        self.so = "Mac" if sistema.MAC else "Windows" if sistema.WIN else "Linux"
        self.destino = self.casa / ("Library/Application Support/Nidus" if sistema.MAC else ".local/share/nidus-app")
        self.env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "LC_ALL", "LC_MESSAGES")}
        self.env.update(HOME=str(self.casa), TMPDIR=str(self.casa / "tmp"), LANG="es_ES.UTF-8", PYTHONDONTWRITEBYTECODE="1")
        if sistema.WIN:       # ni el menú Inicio ni el registro de quien pasa las pruebas: una casa y una clave de mentira
            (self.casa / "tmp" / "Microsoft/Windows/Start Menu/Programs").mkdir(parents=True)
            self.env.update(USERPROFILE=str(self.casa), APPDATA=str(self.casa / "tmp"), LOCALAPPDATA=str(self.casa / "tmp"),
                            TEMP=str(self.casa / "tmp"), TMP=str(self.casa / "tmp"), PYTHONUTF8="1", NIDUS_CLAVE=rf"Software\Prueba-{self.casa.name}")
            self.addCleanup(subprocess.run, ["reg", "delete", rf"HKCU\{self.env['NIDUS_CLAVE']}", "/f"], capture_output=True)

    def paquete(self, version, quitar=()):
        carpeta = Path(tempfile.mkdtemp(dir=self.casa / "tmp")) / f"Nidus-{self.so}"
        for rel, datos in self.empaquetar.contenido(self.so, version).items():
            if rel not in quitar:
                (carpeta / rel).parent.mkdir(parents=True, exist_ok=True)
                (carpeta / rel).write_bytes(datos)
        return carpeta

    def orden(self, carpeta, *args, entrada=""):
        """instalar.py de esa carpeta, sin pedir contraseñas ni tocar la ventana de quien pasa las pruebas."""
        codigo = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import instalar; instalar.SYSCTL = pathlib.Path('/no/existe'); "
                  "instalar._contesta = lambda: True; import os, sistema; "
                  "instalar._CLAVE_APPS = sistema._RUN_KEY = os.environ.get('NIDUS_CLAVE'); sys.exit(instalar.main(sys.argv[2:]))")
        return subprocess.run([sys.executable, "-B", "-c", codigo, str(carpeta), *args], env=self.env, input=entrada, text=True,
                              capture_output=True, timeout=60, cwd=self.casa)

    def arbol(self):
        return {str(p.relative_to(self.casa)): p.read_bytes() if p.is_file() else None for p in self.casa.rglob("*")
                if "tmp" not in p.relative_to(self.casa).parts[:1]}

    def usarlo(self):
        """Lo que deja Nidus al usarse: dentro y fuera de su carpeta."""
        for rel in ("datos/config.json", "datos/rclone.conf", "lib/linux-py312/PIL/x.so", "bin/rclone", "__pycache__/motor.pyc"):
            (self.destino / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.destino / rel).write_text("[drive]\ntype = drive\n")
        self.cuenta = cuenta = self.casa / ("Library/Application Support/com.nidus.app" if sistema.MAC else "tmp/Nidus" if sistema.WIN else ".local/share/nidus")
        for rel in ("bin/rclone", "lib/linux-py312/x") + (("storage/x", "hsts-storage.sqlite") if sistema.SO == "Linux" else ()):
            (cuenta / rel).parent.mkdir(parents=True, exist_ok=True)
            (cuenta / rel).write_text("x")
        if sistema.SO != "Linux":
            return []
        entradas = [self.casa / ".config/autostart/nidus.desktop", self.casa / ".local/share/applications/nidus.desktop"]
        for e in entradas:
            e.parent.mkdir(parents=True, exist_ok=True)
            e.write_text(f'[Desktop Entry]\nExec=python3 "{self.destino / "nidus.py"}"\n')
        return entradas

    def test_instalar_actualizar_y_quitar_sin_rastro(self):
        antes = self.arbol()
        r = self.orden(self.paquete("2.0.1"), "--instalar", str(self.destino))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2.0.1", r.stdout)
        self.assertTrue(os.access(self.destino / ("Nidus.command" if sistema.MAC else "Nidus.bat" if sistema.WIN else "Nidus.sh"), os.R_OK))
        self.usarlo()
        (self.destino / "web" / "de-antes.js").write_text("x")      # la versión anterior traía un archivo más
        with open(self.destino / "ARCHIVOS.txt", "a") as f:
            f.write("web/de-antes.js\n")
        r = self.orden(self.paquete("2.0.2"), "--instalar", str(self.destino))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.destino / "VERSION").read_text(), "2.0.2\n")
        self.assertFalse((self.destino / "web" / "de-antes.js").exists())
        self.assertTrue((self.destino / "datos" / "rclone.conf").exists())      # sus nubes y sus claves siguen
        r = self.orden(self.destino, "--desinstalar", entrada="n\n")
        self.assertEqual(r.returncode, 1)
        self.assertTrue((self.destino / "datos" / "config.json").exists())
        r = self.orden(self.destino, "--desinstalar", entrada="s\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual({k: v for k, v in self.arbol().items() if v is not None}, {k: v for k, v in antes.items() if v is not None})
        self.assertFalse(self.destino.exists())
        self.assertFalse(self.cuenta.exists())

    @unittest.skipIf(sistema.WIN, "los enlaces piden permiso de administrador")
    def test_por_un_enlace_se_instala_en_la_carpeta_de_verdad(self):
        """Al quitarlo, Nidus busca lo suyo por su ruta de verdad: si el acceso directo llevaba la del enlace, se quedaba."""
        import instalar
        (self.casa / "real").mkdir()
        (self.casa / "enlace").symlink_to(self.casa / "real")
        with mock.patch.object(instalar, "APP_DIR", self.paquete("2.0.1")), mock.patch.object(sistema, "MAC", True), \
                mock.patch.object(instalar, "cerrar", return_value=True), mock.patch.object(instalar, "_app_mac") as app, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(instalar.instalar(str(self.casa / "enlace" / "Nidus")), 0)
        app.assert_called_once_with((self.casa / "real" / "Nidus").resolve())

    def test_quitar_no_toca_lo_ajeno(self):
        self.orden(self.paquete("2.0.1"), "--instalar", str(self.destino))
        entradas = self.usarlo()
        (self.destino / "mis-notas.txt").write_text("mías")
        for e in entradas[:1]:
            e.write_text('Exec=python3 "/otro/sitio/nidus.py"\n')      # el arranque es de otro Nidus
        r = self.orden(self.destino, "--desinstalar", "--si")
        self.assertEqual(r.returncode, 1)
        self.assertIn(str(self.destino), r.stdout)      # dice qué queda
        self.assertEqual((self.destino / "mis-notas.txt").read_text(), "mías")
        self.assertFalse((self.destino / "datos").exists() or (self.destino / "nidus.py").exists())
        if entradas:
            self.assertTrue(entradas[0].exists())
            self.assertFalse(entradas[1].exists())
            self.assertTrue((self.casa / ".local/share/nidus/bin/rclone").exists())      # lo comparte con ese otro Nidus

    def test_la_carpeta_vacia_que_otro_programa_tiene_abierta(self):
        """Windows no deja borrarla mientras tanto: se insiste y, si no hay manera, se dice la verdad (visto con Wine)."""
        import instalar
        carpeta, veces, borrar = self.casa / "Nidus", [], Path.rmdir
        def ocupada(ruta):
            veces.append(ruta)
            if len(veces) <= ocupada.fallos:
                raise PermissionError(13, "en uso")
            borrar(ruta)
        for ocupada.fallos, queda in ((3, 0), (999, 1)):
            carpeta.mkdir()
            (carpeta / instalar.LISTA).write_text("nidus.py\n")
            (carpeta / "nidus.py").write_text("x")
            veces.clear()
            donde = os.getcwd()
            self.addCleanup(os.chdir, donde)
            with mock.patch.object(instalar, "APP_DIR", carpeta), mock.patch.object(sistema, "WIN", True), \
                    mock.patch.object(Path, "rmdir", ocupada), mock.patch.object(instalar.time, "sleep"), \
                    mock.patch.object(instalar.subprocess, "Popen", side_effect=OSError) as luego:
                quedan = instalar._quitar_carpeta()
            self.assertEqual((len(quedan), carpeta.exists(), luego.called), (queda, bool(queda), bool(queda)))
        self.assertIn("está vacía", quedan[0])

    def test_una_carpeta_de_codigo_se_queda(self):
        carpeta = self.paquete("2.0.1")
        (carpeta / ".git").mkdir()
        antes = self.arbol()
        r = self.orden(carpeta, "--desinstalar", "--si")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((carpeta / "nidus.py").exists())
        self.assertEqual(self.arbol(), antes)
        self.assertEqual(self.orden(self.paquete("2.0.1"), "--instalar", str(carpeta)).returncode, 1)

    def test_no_se_instala_encima_de_otra_cosa(self):
        self.assertEqual(self.orden(self.paquete("2.0.1"), "--instalar", str(self.casa / "Documentos")).returncode, 1)
        self.assertEqual([p.name for p in (self.casa / "Documentos").iterdir()], ["mio.txt"])
        self.assertEqual(self.orden(self.paquete("2.0.1", quitar=["ARCHIVOS.txt"]), "--instalar", str(self.destino)).returncode, 1)
        self.assertFalse(self.destino.exists())
        mala = self.paquete("2.0.1")      # una lista manipulada no saca nada de su carpeta
        (mala / "ARCHIVOS.txt").write_text("VERSION\n../../Documentos/mio.txt\n/etc/hostname\ndatos/config.json\n")
        import instalar
        self.assertEqual(instalar.lista(mala), ["VERSION"])

    def test_la_clave_de_la_nube_cifrada_no_se_pierde(self):
        self.orden(self.paquete("2.0.1"), "--instalar", str(self.destino))
        (self.destino / "datos").mkdir()
        (self.destino / "datos" / "rclone.conf").write_text("[drive]\ntype = drive\ntoken = SECRETO\n\n[mia]\ntype = crypt\nremote = drive:x\npassword = CLAVE%s\n")
        r = self.orden(self.destino, "--desinstalar", "--si")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        guardada = self.casa / "nidus-claves-de-la-nube-cifrada.conf"
        self.assertIn(str(guardada), r.stdout)
        self.assertIn("password = CLAVE%s", guardada.read_text())
        self.assertNotIn("SECRETO", guardada.read_text())      # las demás nubes se vuelven a conectar: su permiso no se deja por ahí
        if not sistema.WIN:       # allí no hay esos permisos: la carpeta de cada cuenta ya es solo suya
            self.assertEqual(guardada.stat().st_mode & 0o777, 0o600)

    def test_no_borra_nada_si_nidus_no_se_deja_cerrar(self):
        import instalar
        with mock.patch.object(instalar, "APP_DIR", self.casa), mock.patch.object(instalar, "cerrar", lambda *_: False), \
                mock.patch.object(instalar, "lista", lambda *_: ["nidus.py"]), mock.patch.object(instalar, "_quitar_de_fuera") as fuera, \
                mock.patch.object(instalar, "_quitar_carpeta") as carpeta, contextlib.redirect_stdout(io.StringIO()) as sale:
            self.assertEqual(instalar.desinstalar(True), 1)
        self.assertFalse(fuera.called or carpeta.called)
        self.assertRegex(sale.getvalue(), "No se ha cambiado nada|Nothing was changed")

    def test_cerrar_pide_salir_y_espera(self):
        import instalar
        (self.casa / "datos").mkdir()
        self.assertTrue(instalar.cerrar(self.casa))      # sin configuración: nunca se ha usado
        (self.casa / "datos" / "config.json").write_text('{"panel": "la-llave"}')
        vivo = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(vivo.kill)
        pedidos = []

        class Panel(http.server.BaseHTTPRequestHandler):
            def do_POST(yo):
                pedidos.append((yo.path, yo.headers["X-Nidus"]))
                yo.rfile.read(int(yo.headers["Content-Length"]))
                yo.send_response(200 if yo.headers["X-Nidus"] == "la-llave" else 403)
                yo.end_headers()
                yo.wfile.write(b'{"pid": %d}' % vivo.pid)
                threading.Timer(0.5, lambda: (vivo.kill(), vivo.wait())).start()

            def log_message(yo, *_):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), Panel)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with mock.patch.object(instalar, "PANEL", f"http://127.0.0.1:{srv.server_port}/api/"):
            self.assertTrue(instalar.cerrar(self.casa, espera=10))
            self.assertIsNotNone(vivo.poll())      # no contesta «cerrado» hasta que el proceso ya no está
            self.assertEqual(pedidos, [("/api/salir", "la-llave")])
            (self.casa / "datos" / "config.json").write_text('{"panel": "otra"}')      # el que está en marcha es otro Nidus
            self.assertTrue(instalar.cerrar(self.casa, espera=10))
        with mock.patch.object(instalar, "PANEL", f"http://127.0.0.1:{libre()}/api/"):
            self.assertTrue(instalar.cerrar(self.casa, espera=1))      # nadie contesta: no está en marcha

    def test_cerrar_a_un_nidus_que_se_acaba_de_caer(self):
        """Mientras el proceso padre espera para reabrirlo no contesta nadie: se daba por cerrado y volvía a mitad de quitarlo."""
        import instalar
        (self.casa / "datos").mkdir()
        (self.casa / "datos" / "config.json").write_text('{"panel": "la-llave"}')
        (self.casa / "nidus.py").write_text("import sys; sys.exit(7)")
        codigo = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import nidus, sistema; nidus.APP_DIR = pathlib.Path(sys.argv[2]); "
                  "nidus.puerto_libre = lambda: False; nidus.nidus_en_marcha = lambda: False; sistema.cerrar_huerfanos = lambda: None; "
                  "nidus.ESPERAS = (50,); sys.argv = ['nidus.py']; sys.exit(nidus.main())")
        padre = subprocess.Popen([sys.executable, "-B", "-c", codigo, str(Path(nidus.__file__).parent), str(self.casa)], env=self.env)
        self.addCleanup(padre.wait)
        self.addCleanup(padre.kill)
        registro = self.casa / "datos" / "errores.log"
        self.assertTrue(esperar(lambda: registro.exists() and "se vuelve a abrir" in registro.read_text(), 20, 0.1))
        self.assertIsNone(sistema.candado(self.casa / "datos" / sistema.EN_MARCHA))
        with mock.patch.object(instalar, "PANEL", f"http://127.0.0.1:{libre()}/api/"):
            self.assertTrue(instalar.cerrar(self.casa, espera=15))
        self.assertEqual(padre.wait(5), 0)

    @unittest.skipIf(sistema.WIN or not shutil.which("curl"), "en Windows es install.ps1, y se prueba de verdad en tests/instalado.py")
    def test_la_orden_de_instalar_y_quitar(self):
        """install.sh de verdad, por tubería como en el README, con los archivos en este PC en vez de en GitHub."""
        guion = Path(__file__).resolve().parent.parent / "install.sh"
        web = self.casa / "tmp" / "web"
        carpeta = self.paquete("2.0.7")
        web.mkdir()
        shutil.make_archive(str(web / f"Nidus-{self.so}"), "zip", carpeta.parent, carpeta.name)
        datos = (web / f"Nidus-{self.so}.zip").read_bytes()
        (web / "SHA256SUMS").write_text(f"{hashlib.sha256(datos).hexdigest()}  Nidus-{self.so}.zip\n")
        env = dict(self.env, NIDUS_ORIGEN=web.as_uri())
        antes = self.arbol()

        def orden(*args):
            return subprocess.run(["sh", "-s", "--", *args], input=guion.read_text(encoding="utf-8"), text=True, env=env, capture_output=True,
                                  timeout=120, cwd=self.casa, start_new_session=True)      # sin terminal
        if sistema.MAC:
            return self.skipTest("abriría Nidus")
        r = orden()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.destino / "VERSION").read_text(), "2.0.7\n")
        self.assertEqual([p for p in (self.casa / "tmp").glob("tmp.*")], [])      # no deja lo descargado
        self.assertNotEqual(orden("--remove").returncode, 0)      # sin terminal para preguntar, no quita nada
        self.assertTrue((self.destino / "nidus.py").exists())
        r = orden("--remove", "--yes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual({k: v for k, v in self.arbol().items() if v is not None}, {k: v for k, v in antes.items() if v is not None})
        (web / f"Nidus-{self.so}.zip").write_bytes(datos + b"x")      # dañado o cambiado
        r = orden()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.destino.exists())
        self.assertNotEqual(orden("--no-existe").returncode, 0)

    def test_en_windows_se_lleva_su_python_sin_dejar_rastro(self):
        """Su desinstalador deja veinte registros y las carpetas vacías (visto en Windows). Aquí, la orden; hacerlo, `tests/instalado.py`."""
        import instalar
        with mock.patch.object(instalar.subprocess, "Popen") as p:
            instalar._quitar_python("3.14.11", r'"C:\cache\python.exe" /uninstall /quiet')
        orden, env = p.call_args.args[0], p.call_args.kwargs["env"]
        self.assertIn(r'start "" /wait "C:\cache\python.exe" /uninstall /quiet /log "%NIDUS_TMP%\log.txt"', orden)
        self.assertIn(r'"%NIDUS_PYTHON%\Python314\Lib\site-packages"', orden)
        self.assertEqual(orden.count("rmdir /s"), 1)          # entero solo se borra lo temporal; lo demás, si está vacío
        self.assertIn('rmdir /s /q "%NIDUS_TMP%"', orden)
        # del registro, solo un Python que ya no está, y lo de encima solo si se queda sin nada
        self.assertIn(r"for %v in (3.14 3.14-32 3.14-arm64) do @reg query HKCU\Software\Python\PythonCore\%v\InstallPath >nul 2>nul || reg delete", orden)
        self.assertIn(r"for %k in (HKCU\Software\Python\PythonCore HKCU\Software\Python) do @reg query %k 2>nul | findstr HKEY >nul || reg delete", orden)
        self.assertIn(f"nidus-python-{os.getpid()}", env["NIDUS_TMP"])

    def test_en_windows_olvida_solo_lo_suyo(self):
        """Windows apunta los accesos directos y lo que arranca con el PC, y no lo borra (visto en Windows)."""
        import instalar
        mio, ajeno = [r"C:\menu\Nidus.lnk", r"C:\py\pythonw.exe", f'"{instalar.APP_DIR / "nidus.py"}"'.upper()], [r"C:\menu\Otro.lnk", "x"]
        for otro in ("", "otro Nidus"):
            claves = {"SHC": {"64": mio, "65": ajeno}, "RunNotification": {"StartupTNotiNidus": 1, "StartupTNotiOtro": 1}, "Run": {"Nidus": b"\2", "Otro": b"\2"}}
            falso = mock.MagicMock()
            falso.OpenKey.side_effect = lambda raiz, clave, *a: contextlib.nullcontext(claves[clave.rsplit("\\", 1)[1]])
            falso.QueryInfoKey.side_effect = lambda k: (0, len(k))
            falso.EnumValue.side_effect = lambda k, i: (*list(k.items())[i], 0)
            falso.DeleteValue.side_effect = lambda k, n: k.pop(n)
            with mock.patch.dict(sys.modules, winreg=falso), mock.patch.object(instalar, "_valor", return_value=otro):
                instalar._olvidar_en_windows()
            self.assertEqual({k: list(v) for k, v in claves.items()}, {
                "SHC": ["65"], "RunNotification": ["StartupTNotiNidus"] * bool(otro) + ["StartupTNotiOtro"], "Run": ["Nidus"] * bool(otro) + ["Otro"]})

    def test_la_ventana_no_deja_nada_fuera(self):
        with mock.patch.dict(os.environ), mock.patch.dict(sys.modules, {"gi": None}):      # sin GTK: solo prepara el entorno
            self.assertFalse(nidus._ventana_gtk(nidus.URL))
            self.assertEqual([os.environ[k] for k in ("GST_REGISTRY_DISABLE", "MESA_SHADER_CACHE_DISABLE", "__GL_SHADER_DISK_CACHE",
                                                      "CUDA_CACHE_DISABLE")], ["yes", "true", "0", "1"])

    def test_los_instaladores_dicen_lo_mismo(self):
        raiz = Path(__file__).resolve().parent.parent
        sh, ps = (raiz / "install.sh").read_text(encoding="utf-8"), (raiz / "install.ps1").read_bytes()
        ps.decode("ascii")      # PowerShell 5.1 lee mal cualquier otra cosa sin BOM
        self.assertTrue(sh.rstrip().endswith('main "$@"'))      # cortado a medias no ejecuta nada
        for t in (sh, ps.decode()):
            self.assertIn("https://github.com/qhero256/nidus/releases/latest/download", t)
            self.assertIn("SHA256SUMS", t)
        bat = (raiz / "Nidus.bat").read_text()
        for o in ("--desinstalar", "--uninstall", "--cerrar", "--instalar"):
            for t in (bat, (raiz / "Nidus.sh").read_text(encoding="utf-8"), (raiz / "Nidus.command").read_text(encoding="utf-8")):
                self.assertIn(o, t)
        # antes de instalar Python se mira el que Windows tenga apuntado (el instalador oficial se lo llevaría de su carpeta)
        self.assertLess(bat.index("call :registro"), bat.index("instalar_python.ps1"))


class Menu(unittest.TestCase):
    """P19: de más a menos uso, y el mismo orden en los dos sitios que lo dicen."""

    def test_mismo_orden(self):
        html, js = ((Path(sistema.__file__).resolve().parent / "web" / f).read_text("utf-8") for f in ("index.html", "app.js"))
        nav = re.findall(r'data-sec="(\w+)"', html[html.index('<nav id="nav">'):html.index("</nav>")])
        self.assertEqual(nav, re.findall(r"'(\w+)'", re.search(r"const SECCIONES = \[(.*?)\]", js).group(1)))
        self.assertEqual(nav[:4], ["inicio", "enviar", "chat", "recuperar"])
        self.assertEqual(sorted(nav), sorted(re.findall(r'<section id="(\w+)"', html)))


class ChatEstrecho(unittest.TestCase):
    def test_lista_o_conversacion_donde_no_caben_las_dos(self):
        """P22: en un iPad de pie, y en la ventana del PC a su tamaño mínimo (820), el chat quedaba aplastado: la lista (300) y la conversación solo van
        juntas si, con el menú al lado, a la conversación le queda sitio."""
        css = (idiomas.RAIZ / "web/estilo.css").read_text(encoding="utf-8")
        tope = max(int(m[1]) for m in re.finditer(r"^@media \(max-width: (\d+)px\) \{(?: */\*.*?\*/)?\n(.*?)\n\}", css, re.S | re.M) if "#chat.con-persona .ch-personas { display: none; }" in m[2])
        menu = int(re.search(r"body \{[^}]*grid-template-columns: (\d+)px", css)[1])
        self.assertGreaterEqual(tope - menu - 300, 400)


@unittest.skipUnless((idiomas.RAIZ / "tiendas").is_dir(), "las fichas de las tiendas no salen en la copia pública")
class FichasDeTiendas(unittest.TestCase):
    """P22: lo que se pega en Google Play y en App Store, en todos los idiomas y dentro de los límites de cada una."""

    def setUp(self):
        sys.path.insert(0, str(idiomas.RAIZ / "herramientas"))
        self.addCleanup(sys.path.remove, str(idiomas.RAIZ / "herramientas"))
        import tiendas
        self.t = tiendas

    def test_dentro_de_los_limites_y_en_todos_los_idiomas(self):
        self.assertEqual(set(self.t.PLAY), set(idiomas.IDIOMAS))
        self.assertEqual(set(idiomas.IDIOMAS) - set(self.t.APPLE), {"fa", "fil"})   # la App Store no los admite
        self.assertEqual(self.t.fallos(), [])

    def test_los_documentos_son_los_de_estos_textos(self):
        """Si se cambia una ficha: python3 herramientas/tiendas.py"""
        for nombre, texto in self.t.documentos().items():
            self.assertEqual((self.t.TIENDAS / nombre).read_text(encoding="utf-8"), texto, nombre)

    def test_la_lista_de_cambios_va_en_todos_los_idiomas(self):
        import publicar
        for f in (self.t.TIENDAS / "cambios").glob("*.md"):
            partes = re.split(r"^(?:## |<details>)", f.read_text(encoding="utf-8"), flags=re.M)[1:]
            self.assertEqual(len(partes), len(idiomas.IDIOMAS), f.name)
            self.assertEqual(len({p.count("\n- ") for p in partes}), 1, f.name)
        with self.assertRaisesRegex(SystemExit, "lista de cambios"):
            publicar.cambios("0.0.0")

    def test_un_texto_demasiado_largo_se_ve(self):
        with mock.patch.dict(self.t.LIMITES["play"], titulo=5):
            self.assertTrue(any("titulo" in f for f in self.t.fallos()))


class Idiomas(unittest.TestCase):
    """P25: los 14 idiomas de Tremo, al día con el código. Se traduce al salir: ninguna decisión del programa depende del idioma."""

    def setUp(self):
        self.addCleanup(idiomas.poner)
        self.es = idiomas.leer("es")

    def poner(self, c):
        with mock.patch.dict(os.environ, NIDUS_IDIOMA=c):
            idiomas.poner()

    def test_todas_las_frases_del_codigo_estan_en_los_catorce(self):
        sys.path.insert(0, str(idiomas.RAIZ / "herramientas"))
        self.addCleanup(sys.path.remove, str(idiomas.RAIZ / "herramientas"))
        import frases
        self.assertEqual(self.es, frases.todas(), "falta: python3 herramientas/frases.py, y traducir lo que diga")
        self.assertEqual(list(idiomas.IDIOMAS), "es en pt fr it tr el ar fa hi id fil ja zh".split())
        self.assertEqual({p.stem for p in (idiomas.RAIZ / "idiomas").iterdir()}, set(idiomas.IDIOMAS))
        partes = lambda s: (sorted(set(re.findall(r"\{\d+\}", s))), sorted(re.findall(r"</?\w+>", s)))  # noqa: E731
        for c in idiomas.IDIOMAS:
            otro = idiomas.leer(c)
            self.assertEqual(len(otro), len(self.es), c)
            self.assertEqual(otro.index(idiomas.CORTE), self.es.index(idiomas.CORTE), c)
            for e, o in zip(self.es, otro):
                self.assertTrue(o.strip(), f"{c}: sin traducir: {e}")
                self.assertEqual(partes(e), partes(o), f"{c}: {e} → {o}")
                if c != "es":   # acaba dentro de HTML y de JavaScript
                    self.assertNotRegex(re.sub(r"</?\w+>|`rclone config`", "", o), r"[<>&\"\\\\`$]", f"{c}: {o}")
                    self.assertFalse(re.search(r"\b(Datos|Respaldo) PC\b", e) and not re.search(r"(Datos|Respaldo) PC", o), f"{c}: es el nombre de una carpeta: {o}")

    def test_la_ventana_entera_sale_en_cada_idioma(self):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        for c in idiomas.IDIOMAS:
            self.poner(c)
            html = idiomas.pagina("index.html").decode()
            self.assertIn(f'<html lang="{c}"' + (' dir="rtl"' if c in ("ar", "fa") else ""), html)
            for f in ("app.js", "chat.js", "escritorio.js", "vincular.js"):
                js = idiomas.pagina(f).decode()
                self.assertEqual(js.count("esc("), (idiomas.RAIZ / "web" / f).read_text(encoding="utf-8").count("esc("), "lo ajeno sigue escapado")
                (base / f"{c}-{f}").write_text(js, encoding="utf-8")
        if shutil.which("node"):
            r = subprocess.run(["node", "-e", "const f=require('fs'),d=process.argv[1];for(const x of f.readdirSync(d))new(require('vm').Script)(f.readFileSync(d+'/'+x,'utf8'),{filename:x})", str(base)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual((r.returncode, r.stderr[:600]), (0, ""))

    def test_las_fechas_y_los_mensajes_salen_como_los_lee_cada_idioma(self):
        """En árabe, las fechas de la nube salían con otras cifras y los mensajes del chat, de izquierda a derecha."""
        web = idiomas.RAIZ / "web"
        for f in web.glob("*.js"):
            self.assertNotRegex(f.read_text(encoding="utf-8"), r"\.toLocale\w*\((?!LOC\b)", f.name)
        css = (web / "estilo.css").read_text(encoding="utf-8")
        self.assertRegex(css, r"\.burbuja \.cuerpo \{[^}]*unicode-bidi: plaintext")
        self.assertIn(".seleccionable:not(.cuerpo, .nombre)", css)
        self.assertIn("<bdi>${new Date(i.fecha)", (web / "app.js").read_text(encoding="utf-8"))      # si no, el día se mezcla con el tamaño

    @unittest.skipUnless(shutil.which("node"), "hace falta node")
    def test_las_preferencias_regionales_del_navegador_no_rompen_las_fechas(self):
        """Un idioma como «ar-EG-u-nu-latn» o «en-US-u-hc-h23» daba una etiqueta imposible: el chat salía vacío."""
        linea = next(x for x in (idiomas.RAIZ / "web" / "app.js").read_text(encoding="utf-8").splitlines() if x.startswith("const LOC ="))
        for c, suyos in (("ar", ["ar-EG-u-nu-latn"]), ("ar", ["ar-u-ca-islamic-nu-arab"]), ("en", ["fr", "en-US-u-hc-h23"]), ("fa", ["fa-IR"]), ("es", [])):
            r = subprocess.run(["node", "-e", f"const IDIOMA={json.dumps(c)}, navigator={{languages:{json.dumps(suyos)}}};{linea}\n"
                                "console.log(LOC, new Date(0).toLocaleTimeString(LOC), (1234).toLocaleString(LOC))"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr[-300:])
            self.assertTrue(r.stdout.startswith(c) and "nu-latn" in r.stdout and re.search("[0-9]", r.stdout.split(" ", 1)[1]), r.stdout)

    def test_los_mensajes_se_traducen_y_lo_ajeno_no(self):
        self.poner("en")
        self.assertEqual(idiomas.t("Nidus se está cerrando."), "Nidus is closing.")
        self.assertIn("“Fotos”", idiomas.t("Alguien ha descargado «Fotos» con tu enlace."))
        self.assertEqual(idiomas.t("un texto cualquiera"), "un texto cualquiera")
        r = idiomas.salida({"error": "Cancelada.", "nombre": "Cancelada.", "mensajes": [{"texto": "Cancelada."}]})
        self.assertNotEqual(r["error"], "Cancelada.")
        self.assertEqual((r["nombre"], r["mensajes"]), ("Cancelada.", [{"texto": "Cancelada."}]), "ni nombres de archivo ni lo que escriben las personas")
        self.poner("ar")   # de derecha a izquierda: cada dato, aislado, y las cifras con su unidad detrás
        self.assertIn("\u2068Fotos\u2069", idiomas.t("Alguien ha descargado «Fotos» con tu enlace."))
        self.assertIn("\u200e25 MB", idiomas.t("Descargando el motor de copia (rclone, ~25 MB)…"))
        self.poner("es")
        self.assertEqual(idiomas.t("Cancelada."), "Cancelada.")

    def test_el_del_sistema_o_ingles_si_no_esta(self):
        for sistema_, espera in (("pt_BR.UTF-8", "pt"), ("tl_PH", "fil"), ("de_DE.UTF-8", "en"), ("C", "en"), ("zh_TW", "zh")):
            with mock.patch.object(idiomas.os, "name", "posix"), mock.patch.object(idiomas.sys, "platform", "linux"), \
                    mock.patch.dict(os.environ, LC_ALL=sistema_):
                self.assertEqual(idiomas.del_sistema(), espera)


class TiendasDeApps(unittest.TestCase):
    def test_sin_enlace_dicen_muy_pronto_en_todas_partes(self):
        """El dueño dará los enlaces de Android y iPhone más adelante: hasta entonces, «Muy pronto» en la ventana y en los README."""
        raiz = Path(sistema.__file__).resolve().parent
        js = (raiz / "web" / "app.js").read_text(encoding="utf-8")
        tiendas = dict(re.findall(r"(android|iphone): '([^']*)'", re.search(r"const TIENDAS = \{(.*?)\};", js)[1]))
        self.assertEqual(set(tiendas), {"android", "iphone"})
        for nombre, pronto in (("README.es.md", "Muy pronto"), ("README.md", "Coming soon")):
            texto = (raiz / nombre).read_text(encoding="utf-8")
            for sistema_, fila in (("android", "| 🤖 **Android** |"), ("iphone", "| 📱 **iPhone")):
                linea = next(l for l in texto.splitlines() if l.startswith(fila))
                self.assertIn(tiendas[sistema_] or pronto, linea, nombre)
                self.assertEqual(pronto in linea, not tiendas[sistema_], nombre)


class AppAndroid(unittest.TestCase):
    def test_el_apk_es_el_de_estas_fuentes(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "herramientas"))
        import apk
        import zipfile
        ficha = json.loads(apk.FICHA.read_text())
        self.assertEqual(ficha["fuentes"], apk.fuentes(), "Cambió android/: ejecuta python3 herramientas/apk.py")
        self.assertEqual(movil.version_app(), ficha["version"])
        with zipfile.ZipFile(apk.APK) as z:
            self.assertLessEqual({"AndroidManifest.xml", "classes.dex", "resources.arsc"}, set(z.namelist()))
        self.assertIn(b"APK Sig Block 42", apk.APK.read_bytes())      # firmado
        # la clave con la que se firma, nunca dentro del proyecto
        self.assertFalse(apk.LLAVES.resolve().is_relative_to(apk.RAIZ))
        self.assertEqual([f for f in apk.ANDROID.rglob("*") if f.suffix in (".p12", ".jks", ".keystore", ".clave")], [])


    def test_los_textos_de_las_apps_en_todos_los_idiomas(self):
        """P25: cada texto de las apps está en los 14 idiomas, con los mismos datos, y los archivos que leen Android y iPhone están al día."""
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "herramientas"))
        import frases_apps
        self.assertEqual(frases_apps.lista("es"), frases_apps.propias(), "Cambió un texto: ejecuta python3 herramientas/frases_apps.py")
        for c in idiomas.IDIOMAS:
            for es, otro in zip(frases_apps.lista("es"), frases_apps.lista(c), strict=True):
                self.assertTrue(otro.strip(), (c, es))
                self.assertEqual(sorted(re.findall(r"\{\d\}", es)), sorted(re.findall(r"\{\d\}", otro)), (c, es))
        for p, texto in frases_apps.generados().items():
            self.assertEqual(p.read_text(encoding="utf-8"), texto, f"{p}: ejecuta python3 herramientas/frases_apps.py")
        # ningún texto se queda sin traducir en el código: todo lo que parece una frase va dentro de t("…")
        raiz = frases_apps.RAIZ
        for f in [*(raiz / "android").rglob("*.java"), *(raiz / "ios" / "Nidus").glob("*.swift")]:
            for linea in f.read_text(encoding="utf-8").splitlines():
                if not linea.strip().startswith(("//", "*", "/*")):
                    sueltas = [x for x in re.findall(r'(?<!\bt\()"([^"\\]*)"', re.sub(r'\bt\("[^"\\]*"', "t(", linea)) if re.search(r"[áéíóúñ¿¡«]|^[A-ZÁÉÍÓÚ][a-z]+ [a-z]{2,} ", x)]
                    self.assertEqual(sueltas, [], f"{f.name}: falta t()")

    def test_la_app_que_da_el_pc_no_lleva_anuncios(self):
        """P17: los anuncios solo van en las apps de las tiendas. Ni bibliotecas ni códigos ni permisos de publicidad en la otra."""
        import zipfile
        with zipfile.ZipFile(movil.APK) as z:
            dentro = b"".join(z.read(n).replace(b"\0", b"") for n in z.namelist())
        for rastro in (b"google/android", b"android.gms", b"android.libraries", b"android.ump", b"admob", b"ca-app-pub", b"AD_ID"):
            self.assertFalse(rastro in dentro, rastro)
        self.assertTrue(b"NidusApp/" in dentro)

    def test_codigos_de_admob(self):
        """Vacíos (sin anuncios) o con la forma de los de AdMob, los tres a la vez, y nunca los de prueba de Google en los de verdad."""
        d = json.loads((Path(__file__).resolve().parent.parent / "herramientas" / "admob.json").read_text(encoding="utf-8"))
        for donde in (d, d["prueba"]):
            for so in ("android", "iphone"):
                c = donde[so]
                self.assertEqual(set(c), {"app", "banner", "completo"})
                if any(c.values()) or donde is not d:
                    for n, signo in (("app", "~"), ("banner", "/"), ("completo", "/")):
                        self.assertRegex(c[n], rf"^ca-app-pub-\d{{16}}{signo}\d{{10}}$", f"{so}.{n}")
                    self.assertEqual("3940256099942544" in "".join(c.values()), donde is not d, so)

    def test_la_app_de_iphone_abre_sin_codigos(self):
        """Visto en el simulador: con el identificador de AdMob vacío, el SDK de Google cierra la app al abrirla. Sin códigos lleva el de ejemplo, y ningún anuncio."""
        raiz = Path(__file__).resolve().parent.parent
        ejemplo = json.loads((raiz / "herramientas" / "admob.json").read_text(encoding="utf-8"))["prueba"]["iphone"]["app"]
        proyecto = (raiz / "ios/Nidus.xcodeproj/project.pbxproj").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'ADMOB_(\w+) = "(.*)";', proyecto), [("APP", ejemplo), ("BANNER", ""), ("COMPLETO", "")] * 2)
        self.assertIn("for k in ('app','banner','completo') if d[k]", (raiz / ".github/workflows/apps.yml").read_text(encoding="utf-8"))

    def test_en_el_iphone_las_descargas_las_hace_la_app(self):
        """Visto en el simulador: tras tocar «Bajar», el navegador interno (WKDownload) no llegó a pedir el archivo y no avisó de nada.
        Que baja de verdad, y que lo repite si se corta, lo prueba ios/Pruebas/Recorrido.swift contra un Nidus abierto con «pc corta»."""
        raiz = Path(__file__).resolve().parent.parent
        app = (raiz / "ios/Nidus/Principal.swift").read_text(encoding="utf-8")
        self.assertNotIn("WKDownload", app)
        self.assertNotRegex(app, r"decisionHandler\([^)]*\.download")
        self.assertIn("Red.bajar(u, huella: Datos.huella, llave: llave)", app)
        flujo = (raiz / ".github/workflows/apps.yml").read_text(encoding="utf-8")
        self.assertIn("tests/apps.py pc corta", flujo)
        self.assertIn("simctl keychain booted reset", flujo)        # la llave sobrevive a quitar la app: el segundo recorrido entraba ya vinculado

    def test_en_el_iphone_los_anuncios_van_sin_personalizar(self):
        """Es lo que se declara a Apple (sin seguimiento) y lo que dice LEGAL.md."""
        ios = Path(__file__).resolve().parent.parent / "ios/Nidus"
        anuncios = (ios / "Anuncios.swift").read_text(encoding="utf-8")
        self.assertLess(anuncios.index("publisherPrivacyPersonalizationState = .disabled"), anuncios.index("MobileAds.shared.start"))
        self.assertIn("<key>NSPrivacyTracking</key><false/>", (ios / "PrivacyInfo.xcprivacy").read_text(encoding="utf-8"))

    def test_la_clave_de_apple_solo_se_usa_a_mano_y_desde_main(self):
        flujo = (Path(__file__).resolve().parent.parent / ".github/workflows/iphone-tienda.yml").read_text(encoding="utf-8")
        self.assertRegex(flujo, r"\non:\n  workflow_dispatch:\n\npermissions:\n  contents: read\n")     # ni con un envío ni con una petición de otra persona
        self.assertIn("if: github.ref == 'refs/heads/main'", flujo)
        self.assertIn("environment: tienda", flujo)
        self.assertEqual(set(re.findall(r"uses: (\S+?)@", flujo)), {"actions/checkout"})                 # nada de terceros junto a la clave
        self.assertNotIn("set -x", flujo)

    def test_solo_se_firma_la_app_de_verdad(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "herramientas"))
        import apk
        carta = "package: name='net.qhero.nidus' versionCode='7' versionName='1.7' platformBuildVersionName='16'\nsdkVersion:'29'\n"
        self.assertEqual(apk.pegas(carta, 7, b"ca-app-pub-1234567890123456/1234567890"), [])
        for mala, version, dentro in ((carta, 8, b""), (carta.replace("net.qhero", "net.otro"), 7, b""), (carta + "application-debuggable\n", 7, b""),
                                      (carta, 7, b"x ca-app-pub-3940256099942544/9214589741")):
            self.assertEqual(len(apk.pegas(mala, version, dentro)), 1)

    def test_limites_direcciones_y_sello(self):
        """Los mismos casos que pasa la app de iPhone (tests/iphone.swift): cuándo toca un anuncio, a qué direcciones se conecta y la prueba del código."""
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "herramientas"))
        import apk
        android = sorted((apk.SDK / "platforms").glob("android-*/android.jar"))
        if not (android and shutil.which("javac") and shutil.which("java")):
            self.skipTest("hacen falta Java y el SDK de Android")
        casos = json.loads((Path(__file__).resolve().parent / "apps.json").read_text(encoding="utf-8"))
        for codigo, papel, huella, reto, sale in casos["sello"]:
            self.assertEqual(movil._sello(movil._derivada(codigo), papel, huella, reto), sale)
        filas = [["banner", *c] for c in casos["banner"]] + [["completo", *c] for c in casos["completo"]]
        filas += [["direccion", *c] for c in casos["direccion"]] + [["sello", *c] for c in casos["sello"]]
        prueba = """package net.qhero.nidus;
            public class Casos { public static void main(String[] a) throws Exception {
                java.lang.reflect.Method der = Red.class.getDeclaredMethod("derivada", String.class);
                java.lang.reflect.Method sel = Red.class.getDeclaredMethod("sello", byte[].class, String.class, String.class, String.class);
                der.setAccessible(true); sel.setAccessible(true);
                for (String l : new String(System.in.readAllBytes(), "UTF-8").split("\\n")) {
                    String[] c = l.split("\\t", -1); Object r;
                    for (int i = 0; i < c.length; i++) c[i] = java.net.URLDecoder.decode(c[i], "UTF-8");
                    if (c[0].equals("banner")) r = Ritmo.banner(c[1], Boolean.parseBoolean(c[2]), Integer.parseInt(c[3]));
                    else if (c[0].equals("completo")) r = Ritmo.completo(c[1], c[2], Long.parseLong(c[3]) * 1000, Integer.parseInt(c[4]), Long.parseLong(c[5]) * 1000, Integer.parseInt(c[6]));
                    else if (c[0].equals("direccion")) r = Red.direccion(c[1]);
                    else r = sel.invoke(null, der.invoke(null, c[1]), c[2], c[3], c[4]);
                    System.out.println(r);
                } } }"""
        texto = lambda v: str(v).lower() if isinstance(v, bool) else str(v)       # noqa: E731
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "Casos.java").write_text(prueba, encoding="utf-8")
            (Path(t) / "R.java").write_text("package net.qhero.nidus; class R { static class array { static int claves, textos; } }", encoding="utf-8")
            comunes = apk.ANDROID / "src" / "net" / "qhero" / "nidus"
            r = subprocess.run(["javac", "-nowarn", "-encoding", "UTF-8", "-cp", str(android[-1]), "-d", t, str(Path(t) / "Casos.java"), str(Path(t) / "R.java"),
                                str(comunes / "Red.java"), str(comunes / "Textos.java"),
                                str(comunes / "Datos.java"), str(apk.ANDROID / "tienda" / "src" / "net" / "qhero" / "nidus" / "Ritmo.java")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            r = subprocess.run(["java", "-cp", t + os.pathsep + str(android[-1]), "net.qhero.nidus.Casos"], input="\n".join("\t".join(urllib.parse.quote(texto(v)) for v in f) for f in filas),
                               capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        for f, sale in zip(filas, r.stdout.split("\n")):
            self.assertEqual(sale, texto(f[-1]), f)
        self.assertEqual(r.stdout.count("\n"), len(filas))


@unittest.skipIf(RAPIDO or not shutil.which("rclone") or sistema.WIN or getattr(os, "geteuid", lambda: 1)() == 0,
                 "integración desactivada, sin rclone, en Windows (chmod no quita el permiso de lectura) o como root")
class IntegracionProblemas(unittest.TestCase):
    def test_seleccion_problemas_y_analisis(self):
        base = Path(tempfile.mkdtemp())
        datos, origen, nube = base / "datos", base / "origen", base / "nube"
        for d in (datos, origen / "Fotos", origen / "Privado", nube / "PC" / "Datos" / "Fotos"):
            d.mkdir(parents=True)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {nube}\n")
        (origen / "Fotos" / "a.jpg").write_text("a" * 1000)
        (origen / "Fotos" / "b.jpg").write_text("b" * 3000)
        (origen / "Privado" / "no-elegido.txt").write_text("x")
        (nube / "PC" / "Datos" / "Fotos" / "a.jpg").write_text("a" * 1000)      # ya subida en una prueba anterior
        os.utime(nube / "PC" / "Datos" / "Fotos" / "a.jpg", ns=(os.stat(origen / "Fotos" / "a.jpg").st_mtime_ns,) * 2)
        bloqueado = origen / "Fotos" / "secreto.jpg"
        bloqueado.write_text("s")
        if sistema.WIN:   # abierto en exclusiva por otro programa
            import ctypes
            k32 = ctypes.WinDLL("kernel32")
            k32.CreateFileW.restype = ctypes.c_void_p
            abierto = [ctypes.c_void_p(k32.CreateFileW(str(bloqueado), 0x80000000, 0, None, 3, 0, None))]
            suelta, clase = lambda: abierto and k32.CloseHandle(abierto.pop()), "bloqueado"
        else:
            bloqueado.chmod(0)
            suelta, clase = lambda: bloqueado.chmod(0o644), "permiso"
        m = motor.Motor(datos=datos)
        try:
            m.iniciar(espera_arranque=0)
            self.assertTrue(esperar(lambda: m.rc.estado == "listo", 20), m.rc.detalle)
            aid = m.analizar(str(origen), ["Fotos"], "prueba", "PC/Datos")
            self.assertTrue(esperar(lambda: m.analisis[aid]["estado"] != "calculando", 30))
            a = m.analisis[aid]
            self.assertEqual((a["local"]["count"], a["nube"]["count"]), (3, 1))   # solo cuenta lo elegido
            c = m.crear_trabajo(str(origen), "prueba", "PC/Datos", "PC/Respaldo", ["Fotos"])
            t = m.trabajo(c["id"])
            self.assertTrue(esperar(lambda: t.c.get("ultima_revision"), 40), t.detalle)
            esp = nube / "PC" / "Datos"
            self.assertTrue((esp / "Fotos" / "b.jpg").exists())
            self.assertFalse((esp / "Privado").exists(), "lo no elegido no se sube")
            ruta = str(bloqueado)
            self.assertIn(ruta, m.problemas)
            self.assertEqual(m.problemas[ruta]["clase"], clase)
            self.assertEqual(m.estado()["trabajos"][0]["estado"], "problemas")
            suelta()                                                         # el usuario lo arregla y reintenta
            m.reintentar(ruta)
            self.assertTrue(esperar(lambda: ruta not in m.problemas, 20))
            self.assertTrue((esp / "Fotos" / "secreto.jpg").exists())
        finally:
            suelta()
            m.detener()
            shutil.rmtree(base)

    @unittest.skipIf(sistema.WIN or (hasattr(os, "geteuid") and os.geteuid() == 0), "necesita permisos de Unix")
    def test_si_no_sube_la_copia_anterior_vuelve(self):
        """rclone archiva la versión anterior ANTES de subir la nueva: si esta falla, el espejo se quedaba sin el archivo."""
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        datos, origen, esp, hist = base / "datos", base / "origen", base / "nube" / "Datos", base / "nube" / "Respaldo"
        for d in (datos, origen / "A" / "B", esp / "A" / "B", hist):
            d.mkdir(parents=True)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {base / 'nube'}\n")
        malos = ["A/B/copia.tar.gz", "A/sin extensión", "raíz.txt"]
        for n in [*malos, "A/bien.txt"]:
            (esp / n).write_text("versión anterior")
            os.utime(esp / n, (1, 1))
            (origen / n).write_text("versión nueva y más larga")
        (esp / "A" / "borrado.txt").write_text("ya no está en el PC")
        for n in malos:
            (origen / n).chmod(0)
        m = motor.Motor(datos=datos)
        t = motor.Trabajo({"id": "a", "origen": str(origen), "nube": "prueba", "espejo": "Datos", "historial": "Respaldo"})
        m.trabajos = [t]
        self.addCleanup(m.detener)
        m._arrancar_rclone()
        self.assertEqual(m.rc.estado, "listo", m.rc.detalle)
        for _ in range(2):                                   # la segunda, ya sin los que fallan, archiva lo borrado
            m._sincronizar(t, "", "r-a", m._cfg_rc("prueba:Respaldo"))
            for n in malos:
                self.assertEqual((esp / n).read_text(), "versión anterior", n)
        self.assertEqual((esp / "A" / "bien.txt").read_text(), "versión nueva y más larga")
        guardados = sorted(x.name.split(" (")[0] for x in hist.rglob("*") if x.is_file())
        self.assertEqual(guardados, ["bien", "borrado"])
        m._copiar_uno(str(origen / malos[0]), m.problemas[str(origen / malos[0])])        # y también al reintentar uno solo
        self.assertEqual((esp / malos[0]).read_text(), "versión anterior")

        for n in malos:                                                                   # pausa con la subida a medias
            (origen / n).chmod(0o600)
        grandes = [f"g{i}" for i in range(12)]
        for n in grandes:
            (esp / n).write_text("versión anterior")
            (origen / n).write_bytes(b"x" * 3_000_000)
        m.rc.llamar("core/bwlimit", rate="2M")
        threading.Timer(2, m.pausar, (-1,)).start()
        self.assertRaises(motor.Cancelado, m._sincronizar, t, "", "r-a", {**m._cfg_rc("prueba:Respaldo"), "MaxBacklog": 100})
        self.assertEqual([n for n in grandes if not (esp / n).exists()], [])
        self.assertTrue(any((esp / n).read_text() == "versión anterior" for n in grandes))

    @unittest.skipIf(sistema.WIN or (hasattr(os, "geteuid") and os.geteuid() == 0), "necesita permisos de Unix")
    def test_un_fallo_no_deja_lo_borrado_en_la_nube(self):
        """Con un solo archivo fallido, rclone no manda nada al historial: la copia se quedaba así, sin decirlo y revisando cada hora."""
        v = vigilancia_con_hueco()
        v.start()
        self.addCleanup(v.stop)
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        datos, origen, esp, hist = base / "datos", base / "origen", base / "nube" / "Datos", base / "nube" / "Respaldo"
        for d in (datos, origen / "muchos", esp / "muchos"):
            d.mkdir(parents=True)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {base / 'nube'}\n")
        for i in range(130):                                                 # rclone solo recuerda los 100 últimos
            (origen / "muchos" / f"f{i:03}").write_text(str(i))
        (origen / "a.txt").write_text("a")
        (origen / "muchos" / "f000").chmod(0)
        (esp / "muchos" / "sobra.txt").write_text("borrado con Nidus cerrado")
        viejo = (motor.ESPERA_CALMA, motor.ESPERA_MAX)
        motor.ESPERA_CALMA, motor.ESPERA_MAX = 1, 3
        self.addCleanup(lambda: (setattr(motor, "ESPERA_CALMA", viejo[0]), setattr(motor, "ESPERA_MAX", viejo[1])))
        m = motor.Motor(datos=datos)
        self.addCleanup(m.detener)
        m.iniciar(espera_arranque=0)
        self.assertTrue(esperar(lambda: m.rc.estado == "listo", 20), m.rc.detalle)
        t = m.trabajo(m.crear_trabajo(str(origen), "prueba", "Datos", "Respaldo", [])["id"])
        self.assertTrue(esperar(lambda: t.c.get("ultima_revision"), 60), t.detalle)
        cerrado = str(origen / "muchos" / "f000")
        self.assertEqual({r: p["clase"] for r, p in m.problemas.items()}, {cerrado: "permiso"})
        self.assertEqual(len(list((esp / "muchos").glob("f*"))), 129)
        self.assertGreater(t.pronto, time.time() + 3000, "la revisión que no pudo archivar se repite en una hora")
        self.assertTrue(esperar(lambda: t.vivo, 20), t.nota)
        t.pronto = time.time()                                               # …que es ahora: ya va sin él
        self.assertTrue(esperar(lambda: not (esp / "muchos" / "sobra.txt").exists(), 40), t.detalle)
        self.assertTrue(esperar(lambda: not t.revisando, 20))
        self.assertEqual(t.pronto, 0.0, "por el mismo archivo no se revisa cada hora sin fin")

        (origen / "ida").mkdir()                                             # existió un instante: en la nube no hay nada que archivar
        (origen / "ida").rmdir()
        (origen / "a.txt").unlink()
        (origen / "muchos" / "f001").unlink()
        self.assertTrue(esperar(lambda: not (esp / "a.txt").exists() and not (esp / "muchos" / "f001").exists(), 40), t.detalle)
        self.assertTrue(any(hist.rglob("a (*).txt")) and any(hist.rglob("f001 (*)")))
        self.assertTrue(esperar(lambda: t.estado == "problemas", 20), (t.estado, t.detalle))
        self.assertIn("1 archivo necesita", t.detalle)

        if not sistema.MAC:                                                  # macOS no deja crear un nombre así
            raro = os.fsencode(origen) + b"/ma\xf1ana"                           # un nombre antiguo que no es UTF-8
            os.mkdir(raro)
            with open(raro + b"/x", "w") as f:
                f.write("ni se pierde")
            self.assertTrue(esperar(lambda: any(p.is_file() and p.read_bytes() == b"ni se pierde" for p in esp.rglob("*")), 40), t.detalle)

        viva = t.observer
        for e in viva.emitters:                                              # uno de los hilos que vigilan muere en silencio
            e.stop()
        self.assertTrue(esperar(lambda: t.vivo and t.observer is not viva, 40), t.nota)
        (origen / "muchos" / "f000").chmod(0o644)
        (origen / "muchos" / "f002").write_text("cambia")
        self.assertTrue(esperar(lambda: (esp / "muchos" / "f000").exists() and (esp / "muchos" / "f002").read_text() == "cambia", 40), t.detalle)
        self.assertTrue(esperar(lambda: t.estado == "al_dia" and not m.problemas, 40), (t.estado, t.detalle, m.problemas))

    @unittest.skipIf(sistema.WIN or (hasattr(os, "geteuid") and os.geteuid() == 0), "necesita permisos de Unix")
    def test_una_entrada_ilegible_no_frena_el_resto(self):
        """El fallo real del 2026-12-22: una entrada dañada del disco dejaba toda la copia en error y reintentando."""
        v = vigilancia_con_hueco()
        v.start()
        self.addCleanup(v.stop)
        base = Path(tempfile.mkdtemp())
        datos, origen, nube = base / "datos", base / "origen", base / "nube"
        for d in (datos, origen / "mala", origen / "buena", nube / "Datos" / "mala"):
            d.mkdir(parents=True)
        (datos / "rclone.conf").write_text(f"[prueba]\ntype = alias\nremote = {nube}\n")
        (origen / "mala" / "roto.txt").write_text("nuevo")
        (nube / "Datos" / "mala" / "roto.txt").write_text("copia buena")
        (origen / "buena" / "a.txt").write_text("a")
        (origen / "mala").chmod(0o444)      # se ve el nombre, pero no se puede abrir la entrada
        m = motor.Motor(datos=datos)
        try:
            m.iniciar(espera_arranque=0)
            self.assertTrue(esperar(lambda: m.rc.estado == "listo", 20), m.rc.detalle)
            c = m.crear_trabajo(str(origen), "prueba", "Datos", "Respaldo", [])
            t = m.trabajo(c["id"])
            self.assertTrue(esperar(lambda: t.c.get("ultima_revision"), 40), t.detalle)
            ruta, esp = str(origen / "mala" / "roto.txt"), nube / "Datos"
            self.assertIn(ruta, m.problemas)
            self.assertEqual((esp / "mala" / "roto.txt").read_text(), "copia buena")
            self.assertTrue(esperar(lambda: t.vivo, 20))
            (origen / "buena" / "b.txt").write_text("b")                     # la copia en vivo sigue…
            (origen / "buena" / "a.txt").unlink()                            # …y también lo que se borra
            self.assertTrue(esperar(lambda: (esp / "buena" / "b.txt").exists()
                                    and not (esp / "buena" / "a.txt").exists(), 40), t.detalle)
            self.assertNotIn(t.estado, ("error", "sin_conexion"))
            (origen / "mala").chmod(0o755)
            m.reintentar(ruta)
            self.assertTrue(esperar(lambda: ruta not in m.problemas, 20))
            self.assertTrue(esperar(lambda: (esp / "mala" / "roto.txt").read_text() == "nuevo", 20))
        finally:
            (origen / "mala").chmod(0o755)
            m.detener()
            shutil.rmtree(base)


class CanalSeguro(unittest.TestCase):
    """canal.py: el tubo cifrado del chat, el escritorio y el móvil."""

    def setUp(self):
        self.sa, self.sb = os.urandom(32), os.urandom(32)
        self.pa, self.pb = (directorio.publica(s).hex() for s in (self.sa, self.sb))
        self.abiertos = []

    def tearDown(self):
        for c in self.abiertos:
            c.cerrar()

    def par(self, esperada="", admite=lambda c, p: "", para="chat"):
        a, b = socket.socketpair()
        r = {}

        def servidor_():
            try:
                r["s"] = canal.aceptar(b, self.sb, admite, "red")
            except (ValueError, OSError) as e:
                r["s"] = e
        h = threading.Thread(target=servidor_)
        h.start()
        try:
            c = canal.abrir(a, self.sa, para, esperada)
        except (ValueError, OSError) as e:
            c = e
        h.join(30)
        self.abiertos += [x for x in (c, r["s"]) if isinstance(x, canal.Canal)]
        return c, r["s"]

    def test_saludo_cifrado_y_con_las_dos_identidades(self):
        c, s = self.par()
        self.assertEqual((c.clave, s.clave, s.para), (self.pb, self.pa, "chat"))
        self.assertEqual(c._tls.version(), "TLSv1.3")
        c.enviar({"t": "hola", "x": "ñ"})
        self.assertEqual(s.recibir(), {"t": "hola", "x": "ñ"})
        s.enviar(b"\x00\x01bin")
        self.assertEqual(c.recibir(), b"\x00\x01bin")

    def test_antes_de_saber_quien_es_no_ocupa_memoria(self):
        c, s = self.par()
        # en otro hilo: en macOS no cabe entero en el búfer, y enviar espera a que alguien lo lea
        enviar = lambda: threading.Thread(target=c.enviar, args=(b"x" * 100_000,), daemon=True)     # noqa: E731
        enviar().start()                        # ya presentados, lo que haga falta
        self.assertEqual(len(s.recibir()), 100_000)
        with mock.patch.object(threading, "excepthook", lambda _a: None):      # el segundo se queda a medias: es lo que se prueba
            h = enviar()
            h.start()
            s.clave = ""                        # como al saludar
            self.assertRaises(canal.ErrorCanal, s.recibir)
            s.cerrar()
            h.join(10)

    def test_ningun_servidor_da_vales_de_sesion(self):
        """En macOS, si el móvil se iba sin haberlos leído, la conexión se quedaba abierta y lo que enviaba a medias, sin borrar."""
        cert, clave = canal.certificado()
        self.assertEqual(canal.contexto_con(ssl.DER_cert_to_PEM_cert(cert), clave).num_tickets, 0)
        self.assertEqual(canal._servidor()[0].num_tickets, 0)

    def test_cerrar_no_quita_la_conexion_a_quien_esta_dentro(self):
        """En macOS, cerrar la conexión desde otro hilo dejaba dormido a quien leía o escribía: la cierra el último en salir."""
        class Red:
            def __init__(self):
                self.pasos, self.corte, self.dentro = [], threading.Event(), threading.Event()

            def recv(self, _n):
                self.dentro.set()
                self.corte.wait(10)
                time.sleep(0.05)
                self.pasos.append("sale")
                return b""

            def sendall(self, _d):
                self.recv(0)
                raise BrokenPipeError

            def shutdown(self, _como):
                self.pasos.append("corta")
                self.corte.set()

            def close(self):
                self.pasos.append("cierra")

        for dentro in (lambda c: c._leer(1), lambda c: c.enviar({"t": "x"})):
            red = Red()
            c = canal.Canal(red, canal._cliente(), False)
            c._tls = mock.Mock(**{"read.side_effect": ssl.SSLWantReadError, "write.side_effect": len})
            h = threading.Thread(target=lambda c=c, f=dentro: self.assertRaises(OSError, f, c), daemon=True)
            h.start()
            self.assertTrue(red.dentro.wait(5))
            c.cerrar()
            h.join(5)
            self.assertEqual([p for i, p in enumerate(red.pasos) if p not in red.pasos[:i]], ["corta", "sale", "cierra"])
        red = Red()                             # sin nadie dentro, se cierra en el acto
        canal.Canal(red, canal._cliente(), False).cerrar()
        self.assertEqual(red.pasos, ["corta", "cierra"])

    def test_lo_que_venia_en_camino_no_vale_despues_de_cortar(self):
        c, s = self.par()
        for n in range(3):
            c.enviar({"n": n})
        self.assertEqual(s.recibir(), {"n": 0})
        s.cerrar()
        self.assertRaises(ConnectionError, s.recibir)
        c, s = self.par()                       # pero si corta el otro, su último mensaje (el porqué) sí se lee
        s.enviar({"error": "Clave incorrecta."})
        s.cerrar()
        c._meter()
        with contextlib.suppress(OSError):
            for _ in range(3):
                c.enviar({"t": "ok"})
        self.assertFalse(c.abierto)
        self.assertEqual(c.recibir(), {"error": "Clave incorrecta."})
        a, b = canal.tubo("aa", "bb")
        a.enviar({"n": 1})
        b.enviar({"error": "x"})
        b.cerrar()
        self.assertRaises(ConnectionError, b.recibir)
        self.assertEqual(a.recibir(), {"error": "x"})
        self.assertRaises(ConnectionError, a.recibir)

    def test_un_saludo_en_binario_se_rechaza_sin_fallar(self):
        for f in (lambda c: canal.pake_entrar(c, "x", (b"", b"")), lambda c: canal.pake_comprobar(c, canal.pake_registro("x"), (b"", b"")), canal.mensaje):
            a, b = canal.tubo("aa", "bb")
            b.enviar(b"\x00\x01")
            self.assertRaises(canal.ErrorCanal, f, a)

    def test_no_se_habla_con_quien_no_es(self):
        c, _ = self.par(esperada=directorio.publica(os.urandom(32)).hex())
        self.assertIsInstance(c, canal.Suplantacion)
        c, s = self.par(admite=lambda clave, para: "Aquí no.")
        self.assertIsInstance(c, canal.ErrorCanal)
        self.assertIn("Aquí no", str(c))
        self.assertIsInstance(s, Exception)

    def test_un_intermediario_no_puede_reenviar_el_saludo(self):
        """Uno en medio, con su propio TLS a cada lado, pasa todo lo que dicen los dos: las firmas cubren el certificado
        que vio cada uno, así que no le sirven. Ni queriendo hacerse pasar por Beto ni por Ana."""
        a, m1 = socket.socketpair()
        m2, b = socket.socketpair()
        r = {}

        cert, clave = canal.certificado()             # el suyo: el de Beto no lo tiene (aquí «_servidor» es el de todo el proceso)
        suyo = canal.contexto_con(canal.ssl.DER_cert_to_PEM_cert(cert), clave)

        def en_medio():
            con_ana, con_beto = canal.Canal(m1, suyo, True), canal.Canal(m2, canal._cliente(), False)
            self.abiertos += [con_ana, con_beto]
            self._o_error(con_beto._negociar) or self._o_error(con_ana._negociar)
            for de, a_ in ((con_ana, con_beto), (con_beto, con_ana)):
                threading.Thread(target=lambda de=de, a_=a_: self._o_error(lambda: [a_.enviar(de.recibir()) for _ in range(9)]),
                                 daemon=True).start()
        hilos = [threading.Thread(target=en_medio, daemon=True),
                 threading.Thread(target=lambda: r.update(b=self._o_error(lambda: canal.aceptar(b, self.sb, lambda c, p: "", "red"))))]
        [h.start() for h in hilos]
        r["a"] = self._o_error(lambda: canal.abrir(a, self.sa, "chat", self.pb))
        self.assertIsInstance(r["a"], canal.Suplantacion, r)
        self.assertIn("firma", str(r["a"]))          # llegó hasta la firma: el resto del saludo sí pasó
        for c in self.abiertos:
            c.cerrar()
        hilos[1].join(30)
        self.assertNotIsInstance(r["b"], canal.Canal)

    def _o_error(self, f):
        try:
            c = f()
            self.abiertos += [c] if isinstance(c, canal.Canal) else []
            return c
        except (ValueError, OSError) as e:
            return e

    def test_los_dos_sentidos_a_la_vez(self):
        c, s = self.par()
        grande, ok = os.urandom(700_000), []
        hilos = [threading.Thread(target=lambda x=x: ok.extend(x.recibir() == grande for _ in range(5))) for x in (c, s)]
        hilos += [threading.Thread(target=lambda x=x: [x.enviar(grande) for _ in range(5)]) for x in (c, s)]
        [h.start() for h in hilos]
        [h.join(40) for h in hilos]
        self.assertEqual(ok, [True] * 10)

    def test_basura_y_topes(self):
        for basura in (b"GET / HTTP/1.1\r\n\r\n", os.urandom(400), b""):
            a, b = socket.socketpair()
            a.sendall(basura)
            a.shutdown(socket.SHUT_WR)
            with self.assertRaises((ValueError, OSError)):
                canal.aceptar(b, self.sb, lambda c, p: "", "red")
            a.close()
        c, s = self.par()
        with self.assertRaises(ValueError):
            c.enviar(b"x" * (canal.MAX_BIN + 1))
        self.assertFalse(canal.clave_buena("01" + "00" * 31))   # punto de orden pequeño: valdría con cualquier firma
        self.assertFalse(canal.clave_buena("zz"))
        self.assertTrue(canal.clave_buena(self.pa))

    def test_quien_entretiene_no_ocupa_los_turnos(self):
        viejo, canal.SALUDO = canal.SALUDO, 1
        try:
            puerta = canal.Puerta(lambda: self.sb)
            a, b = socket.socketpair()
            h = threading.Thread(target=puerta.atender, args=(b, "red"))
            h.start()
            fin = time.time() + 8
            while h.is_alive() and time.time() < fin:   # un byte de vez en cuando, para que nunca salte la espera de lectura
                try:
                    a.send(b"\x16")
                except OSError:
                    pass
                time.sleep(0.2)
            self.assertFalse(h.is_alive())
            a.close()
        finally:
            canal.SALUDO = viejo

    def test_un_solo_equipo_no_ocupa_la_puerta(self):
        """Tres saludos a medias desde el mismo sitio, y los demás siguen entrando; los tuyos tienen sitio aunque haya desconocidos."""
        puerta, par = canal.Puerta(lambda: self.sb), []

        class De:                                       # el mismo socket, diciendo venir de otra dirección
            def __init__(self, s, ip):
                self.s, self.ip = s, ip

            def getpeername(self):
                return self.ip, 1

            def __getattr__(self, k):
                return getattr(self.s, k)
        dentro = threading.Event()
        puerta.servicios["chat"] = (lambda c: "", lambda c: (dentro.set(), c.recibir()))
        for _ in range(3):
            a, b = socket.socketpair()
            par.append(a)
            threading.Thread(target=puerta.atender, args=(De(b, "10.0.0.66"), "red"), daemon=True).start()
        self.assertTrue(esperar(lambda: len(puerta.saludando) == 3, 5, 0.02))
        a, b = socket.socketpair()
        threading.Thread(target=puerta.atender, args=(De(b, "10.0.0.5"), "red"), daemon=True).start()
        c = canal.abrir(a, self.sa, "chat", self.pb)
        self.assertTrue(dentro.wait(5))
        c.cerrar()
        [x.close() for x in par]
        self.assertTrue(esperar(lambda: not puerta.saludando and not puerta.abiertos, 10, 0.05))
        puerta.abiertos = [(f"{n}", False) for n in range(16)]
        self.assertIn("ocupado", puerta._admite(self.pa, "chat"))
        puerta.conocido = lambda clave: clave == self.pa
        self.assertEqual(puerta._admite(self.pa, "chat"), "")
        puerta.abiertos = [(self.pa, True)] * 4
        self.assertIn("ocupado", puerta._admite(self.pa, "chat"))

    def test_la_clave_del_escritorio_no_viaja(self):
        c, s = self.par(para="escritorio")
        ids = (bytes.fromhex(self.pa), bytes.fromhex(self.pb))
        reg = canal.pake_registro("Abeja-Río-27")
        self.assertNotIn("Abeja", json.dumps(reg, default=str))
        for clave, entra in (("Abeja-Río-27", True), ("abeja-rio-27", False)):
            r = {}

            def anfitrion():
                r["ok"] = canal.pake_comprobar(s, reg, ids)
                if not r["ok"]:
                    s.enviar({"error": "Clave incorrecta."})
            h = threading.Thread(target=anfitrion)
            h.start()
            e = self._intenta(lambda: canal.pake_entrar(c, clave, ids))
            h.join(30)
            self.assertEqual((r["ok"], e is None), (entra, entra), e)
        self.assertEqual(canal.codigo_seguridad(self.pa, self.pb), canal.codigo_seguridad(self.pb, self.pa))

    def _intenta(self, f):
        try:
            f()
        except ValueError as e:
            return e


class BluetoothEncendido(unittest.TestCase):
    def test_apagar_y_encender_no_deja_dos_escuchas(self):
        """Con el adaptador apagado, el hilo viejo dormía un minuto y al volver a encender se quedaban los dos."""
        e = bluetooth.Escucha(None)
        hilos = lambda: [t for t in threading.enumerate() if t.name.endswith("(_bucle)") and t not in antes]      # noqa: E731
        antes = threading.enumerate()
        with mock.patch.object(socket, "socket", side_effect=OSError("sin adaptador")):
            for _ in range(4):
                e.fijar(True)
                self.assertTrue(esperar(lambda: e.error, 5, 0.02))
                e.fijar(False)
            self.assertTrue(esperar(lambda: not hilos(), 5, 0.02))


class DosNidus(unittest.TestCase):
    """Dos Nidus enteros en este equipo, hablando por TCP como en la red de casa."""

    def setUp(self):
        self.puerto_viejo, self.avisos = localsend.PUERTO, []
        self.dir = Path(tempfile.mkdtemp())
        self.viejo = sistema.notificar
        sistema.notificar = lambda *a, **k: self.avisos.append(a)
        self.ana, self.beto = self._nidus("Ana"), self._nidus("Beto")
        self._presentar()

    def tearDown(self):
        for a in (self.ana, self.beto):
            a.chat.detener()
            a.ls.detener()
            cerrar_base(a.chat)
        localsend.PUERTO, sistema.notificar = self.puerto_viejo, self.viejo
        shutil.rmtree(self.dir, ignore_errors=True)

    def _nidus(self, alias, puerto=0):
        m = motor.Motor(datos=self.dir / alias)
        m.cfg["localsend"].update(alias=alias, carpeta=str(self.dir / alias / "recibidos"))
        ls = localsend.LocalSend(m.cfg["localsend"], m.guardar)
        a = servidor.App(m, ls, p2p.Conecta(m.cfg["internet"], m.guardar, ls))
        a.puerto = localsend.PUERTO = puerto or libre()
        ls.iniciar()
        return a

    def _presentar(self):
        for uno, otro in ((self.ana, self.beto), (self.beto, self.ana)):
            uno.ls.dispositivos.clear()
            uno.ls.registrar({"alias": otro.ls.cfg["alias"], "fingerprint": otro.ls.cfg["huella"], "port": otro.puerto,
                              "protocol": "http", "deviceModel": "Nidus"}, "127.0.0.1")

    def _textos(self, app, clave):
        return [(m["texto"], m["estado"]) for m in app.chat.leer(clave)["mensajes"]]

    def _amigos(self):
        """Ana escribe a Beto y Beto acepta. Devuelve la clave de cada uno (como la ve el otro)."""
        b = self.ana.chat.iniciar_con("r:" + self.beto.ls.cfg["huella"])
        self.ana.chat.enviar(b, "Hola, soy Ana")
        a = self.ana.conecta.clave.hex()
        self.assertTrue(esperar(lambda: self.beto.chat.persona(a), 15, 0.05))
        return a, b


class ChatDirecto(DosNidus):
    def test_subir_desde_la_ventana(self):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)
        self.ana.chat.subir(b, "../../malo<b>.txt", iter([b"ho", b"la"]))
        f = [x for x in (self.dir / "Ana").rglob("*") if x.is_file() and x.read_bytes() == b"hola"]
        self.assertEqual([x.parent.name for x in f], ["Enviados"])
        self.assertTrue(esperar(lambda: self.beto.chat.leer(a)["mensajes"][-1]["tipo"] == "archivo", 10, 0.05))

        def rota():
            yield b"medio"
            raise OSError("se cortó")
        with self.assertRaises(OSError):
            self.ana.chat.subir(b, "roto.txt", rota())
        self.assertEqual([x.name for x in (self.dir / "Ana").rglob("*roto*")], [])      # nada a medias

    def test_los_desconocidos_no_cierran_la_puerta_a_un_contacto(self):
        c, contacto = self.beto.chat, "cc" * 32
        self.beto.conecta.cfg["contactos"] = [{"nombre": "Caro", "codigo": "x", "clave": contacto}]
        for n in range(chat.SOLICITUDES):
            c._alta(f"{n:064x}", "solicitud")
        self.assertTrue(c._admite("dd" * 32))
        self.assertEqual(c._admite(contacto), "")
        c.ajustes({"desconocidos": False})
        self.assertEqual(c._admite(contacto), "")
        c.ajustes({"desconocidos": True})
        c._cambia("UPDATE personas SET creada=? WHERE clave<?", time.time() - 8 * 86400, f"{3:064x}")      # tres, de hace más de una semana
        self.assertEqual(c._admite("dd" * 32), "")
        self.assertEqual(c._q("SELECT COUNT(*) FROM personas WHERE estado='solicitud'")[0][0], chat.SOLICITUDES - 3)

    def test_nadie_ve_a_una_persona_a_medio_apuntar(self):
        """Aceptarla justo entonces la dejaba sin nombre (visto en Windows)."""
        libre_, chat_ = [], self.beto.chat
        def mira(*a, **v):
            h = threading.Thread(target=lambda: libre_.append(chat_.lock.acquire(blocking=False)))
            h.start()
            h.join()
        with mock.patch.object(chat_, "_fijar", side_effect=mira):
            chat_._alta("cd" * 32, "solicitud", alias="Eva")
        self.assertEqual(libre_, [False])

    def test_a_quien_aceptas_no_se_cambia_de_nombre(self):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)
        self.assertEqual(self.beto.chat.persona(a)["nombre"], "Ana")
        self.beto.chat._al_perfil(None, self.beto.chat.persona(a), {"alias": "Tu banco"})
        self.assertEqual(self.beto.chat.persona(a)["nombre"], "Ana")
        self.beto.chat.aceptar("ee" * 32, True)              # una solicitud que ya no está
        self.assertIsNone(self.beto.chat.persona("ee" * 32))

    def test_a_quien_no_esta_no_se_le_insiste(self):
        with mock.patch.object(self.ana.chat, "_canal") as canal_:
            self.ana.chat._empujar("ab" * 32)
            time.sleep(0.2)
        canal_.assert_not_called()
        self.assertEqual(self.ana.chat.reintentos, {})

    def test_solicitud_aceptar_entregado_y_leido(self):
        a, b = self._amigos()
        self.assertEqual(b, self.beto.conecta.clave.hex())
        self.assertEqual(self.beto.chat.persona(a)["estado"], "solicitud")
        self.assertTrue(esperar(lambda: self._textos(self.ana, b) == [("Hola, soy Ana", "entregado")], 10, 0.05))
        self.assertNotIn("Hola, soy Ana", str(self.avisos))          # de un desconocido no se enseña el texto
        with self.assertRaises(ValueError):
            self.beto.chat.enviar(a, "sin aceptar")
        self.beto.chat.aceptar(a, True)
        self.beto.chat.enviar(a, "¡Hola!\nTodo bien")
        self.assertTrue(esperar(lambda: len(self._textos(self.ana, b)) == 2, 10, 0.05))
        self.assertEqual(self._textos(self.ana, b)[1][0], "¡Hola!\nTodo bien")
        self.beto.chat.visto(a)
        self.assertTrue(esperar(lambda: self._textos(self.ana, b)[0][1] == "leido", 10, 0.05))
        # si los dos se llamaron a la vez, el canal que sobra se cierra y el otro queda: con el PC cargado puede tardar un instante
        self.assertTrue(esperar(lambda: self.ana.chat.estado()["personas"][0]["en_linea"], 10, 0.05))
        e = self.ana.chat.estado()
        self.assertEqual((e["nuevos"], e["personas"][0]["via"]), (1, "red"))
        llegada = e["llegada"]
        self.ana.chat._cambia("INSERT INTO mensajes(clave,id,mio,tipo,texto,tam,hora,estado) VALUES(?,'tarde',0,'texto','escrito ayer',0,?,'nuevo')",
                              b, time.time() - 86400)
        self.assertGreater(self.ana.chat.estado()["llegada"], llegada)   # llega con retraso, pero es lo último que ha llegado
        self.ana.chat.visto(b)
        self.assertEqual(self.ana.chat.estado()["llegada"], 0)
        self.assertEqual(self.ana.chat.ficha(b)["seguridad"], self.beto.chat.ficha(a)["seguridad"])
        if not sistema.WIN:
            self.assertEqual((self.dir / "Ana" / "chat.db").stat().st_mode & 0o777, 0o600)

    def test_espera_si_no_esta_y_sale_sin_repetirse_cuando_vuelve(self):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)
        self.assertTrue(esperar(lambda: self._textos(self.ana, b)[0][1] == "entregado", 10, 0.05))
        self.beto.ls.detener()
        # todos: si las dos llamadas se cruzaron, puede quedar otro canal abierto después de cerrar el primero
        self.assertTrue(esperar(lambda: not [c.cerrar() for c in list(self.ana.chat.canales.values())], 10, 0.05))
        self.ana.chat.enviar(b, "¿Estás?")
        self.assertTrue(esperar(lambda: self.ana.chat.reintentos[b][1] >= 1, 20, 0.05))
        self.assertEqual(self._textos(self.ana, b)[1], ("¿Estás?", "pendiente"))
        localsend.PUERTO = self.beto.puerto
        self.beto.ls.iniciar()
        self.ana.chat.reintentos[b] = (0, 1)
        self.ana.chat._repaso()
        self.assertTrue(esperar(lambda: self._textos(self.ana, b)[1][1] == "entregado", 15, 0.05))
        # si el «ok» se pierde, se vuelve a mandar y no sale dos veces
        self.ana.chat._cambia("UPDATE mensajes SET estado='pendiente' WHERE clave=?", b)
        self.ana.chat.canales[b].cerrar()
        self.assertTrue(esperar(lambda: b not in self.ana.chat.canales, 10, 0.05))
        self.ana.chat._empujar(b)
        self.assertTrue(esperar(lambda: all(e == "entregado" for _, e in self._textos(self.ana, b)), 15, 0.05))
        self.assertEqual([t for t, _ in self._textos(self.beto, a)], ["Hola, soy Ana", "¿Estás?"])

    def test_archivo_con_reanudacion_y_nombre_hostil(self):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)
        f = self.dir / "foto.png"
        f.write_bytes(os.urandom(900_000))
        mid = self.ana.chat.ofrecer(b, str(f))
        self.assertTrue(esperar(lambda: len(self._textos(self.beto, a)) == 2, 10, 0.05))
        recibidos = self.dir / "Beto" / "recibidos"
        self.assertFalse(recibidos.exists())                          # nada se baja sin pedirlo
        self.beto.chat._cambia("UPDATE mensajes SET texto='../../../fuera.png' WHERE id=?", mid)
        recibidos.mkdir()
        (recibidos / f".nidus-{mid}.parte").write_bytes(f.read_bytes()[:300_000])   # quedó a medias
        self.beto.chat.descargar(a, mid)
        self.assertTrue(esperar(lambda: (recibidos / "fuera.png").exists(), 15, 0.05), self.beto.chat.errores_bajada)
        self.assertEqual((recibidos / "fuera.png").read_bytes(), f.read_bytes())
        self.assertTrue(esperar(lambda: self.beto.chat.leer(a)["mensajes"][1]["ruta"], 5, 0.05))
        self.assertEqual(self.beto.chat.imagen(a, mid), ("image/png", f.read_bytes()))
        self.assertEqual(sorted(x.name for x in recibidos.iterdir()), ["fuera.png"])
        # el archivo cambió después de ofrecerlo: se dice, no se manda otra cosa
        f2 = self.dir / "nota.txt"
        f2.write_text("uno")
        mid = self.ana.chat.ofrecer(b, str(f2))
        self.assertTrue(esperar(lambda: len(self._textos(self.beto, a)) == 3, 10, 0.05))
        f2.write_text("otra cosa")
        self.beto.chat.descargar(a, mid)
        self.assertTrue(esperar(lambda: self.beto.chat.errores_bajada.get(mid), 10, 0.05))

    def _ofrecido(self, tam):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)
        f = self.dir / "grande.bin"
        f.write_bytes(os.urandom(tam))
        mid = self.ana.chat.ofrecer(b, str(f))
        self.assertTrue(esperar(lambda: len(self._textos(self.beto, a)) == 2, 10, 0.05))
        return a, b, f, mid, self.dir / "Beto" / "recibidos"

    def test_lo_que_ya_estaba_danado_se_nota(self):
        a, b, f, mid, recibidos = self._ofrecido(400_000)
        recibidos.mkdir()
        (recibidos / f".nidus-{mid}.parte").write_bytes(b"\0" * 300_000)      # el trozo de la otra vez se estropeó en el disco
        self.beto.chat.descargar(a, mid)
        self.assertTrue(esperar(lambda: "dañado" in self.beto.chat.errores_bajada.get(mid, ""), 15, 0.05))
        self.assertEqual(list(recibidos.iterdir()), [])
        self.beto.chat.descargar(a, mid)                                    # la segunda vez, desde cero
        self.assertTrue(esperar(lambda: (recibidos / "grande.bin").exists(), 15, 0.05))
        self.assertEqual((recibidos / "grande.bin").read_bytes(), f.read_bytes())

    def test_aceptar_justo_cuando_se_corta(self):
        a, b = self._amigos()
        cerrado = mock.Mock(abierto=True, **{"enviar.side_effect": ConnectionError("El canal está cerrado.")})
        with mock.patch.dict(self.beto.chat.canales, {a: cerrado}):
            self.beto.chat.aceptar(a, True)                                 # queda aceptada y la ventana no enseña un error
            self.beto.chat.escribiendo(a)
        self.assertEqual((cerrado.enviar.call_count, self.beto.chat.persona(a)["estado"]), (2, "ok"))

    def test_una_bajada_cortada_sigue_sola(self):
        a, b, f, mid, recibidos = self._ofrecido(6_000_000)
        real, cortes = self.beto.chat._trozo, []

        def trozo(clave, d):
            real(clave, d)
            if len(cortes) < 2:                                             # se corta dos veces, sin que nadie vuelva a pulsar
                cortes.append(self.beto.chat.canales[a].cerrar())
        self.beto.chat._trozo = trozo
        self.beto.chat.descargar(a, mid)
        self.assertTrue(esperar(lambda: (recibidos / "grande.bin").exists(), 25, 0.05), self.beto.chat.errores_bajada)
        self.assertEqual((recibidos / "grande.bin").read_bytes(), f.read_bytes())
        self.assertEqual(len(cortes), 2)

    def test_una_bajada_sin_camino_se_deja_a_medias(self):
        a, b, f, mid, recibidos = self._ofrecido(6_000_000)
        antes, chat.REANUDAR = chat.REANUDAR, (0.01,) * 6      # de sobra: si los dos llamaron a la vez, un corte anterior ya gastó alguno
        self.addCleanup(setattr, chat, "REANUDAR", antes)
        real, llamadas = self.beto.chat._trozo, []

        def sin_camino(clave):
            llamadas.append(self.beto.chat.errores_bajada.get(mid))
            raise canal.ErrorCanal("No contesta.")

        def trozo(clave, d):
            real(clave, d)
            self.beto.chat._canal = sin_camino
            self.beto.chat.canales[a].cerrar()
        self.beto.chat._trozo = trozo
        self.beto.chat.descargar(a, mid)
        self.assertTrue(esperar(lambda: self.beto.chat.errores_bajada.get(mid) == chat.CORTADA, 15, 0.02), self.beto.chat.errores_bajada)
        self.assertGreaterEqual(llamadas.count(chat.SIGUE), 2)
        self.assertLessEqual(llamadas.count(chat.SIGUE), 6)
        self.assertGreater((recibidos / f".nidus-{mid}.parte").stat().st_size, 0)       # lo que ya bajó se queda para la próxima

    def test_parar_y_volver_a_pedir_no_mezcla(self):
        a, b, f, mid, recibidos = self._ofrecido(6_000_000)
        for _ in range(4):
            self.beto.chat.descargar(a, mid)
            time.sleep(0.02)
            self.beto.chat.parar(a, mid)
        self.beto.chat.parar(a, mid)                                        # pararlo dos veces no falla
        [h.join(20) for h in [threading.Thread(target=self.beto.chat.descargar, args=(a, mid)) for _ in range(5)] if not h.start()]
        self.assertTrue(esperar(lambda: (recibidos / "grande.bin").exists(), 20, 0.05), self.beto.chat.errores_bajada)
        self.assertEqual((recibidos / "grande.bin").read_bytes(), f.read_bytes())
        self.assertEqual([x.name for x in recibidos.iterdir()], ["grande.bin"])      # cinco pulsaciones, una bajada
        self.assertTrue(esperar(lambda: not self.ana.chat.subidas, 10, 0.05))

    def test_los_dos_se_llaman_a_la_vez(self):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)

        def colgar():      # una llamada cruzada puede terminar justo después de colgar: se cuelga también
            quedan = [c for x in (self.ana, self.beto) for c in list(x.chat.canales.values())]
            [c.cerrar() for c in quedan]
            return not quedan
        for vez in range(4):
            self.assertTrue(esperar(colgar, 10, 0.02))
            self.ana.chat.enviar(b, f"de Ana {vez}")
            self.beto.chat.enviar(a, f"de Beto {vez}")
            self.assertTrue(esperar(lambda: all(e != "pendiente" for x, k in ((self.ana, b), (self.beto, a)) for _, e in self._textos(x, k)), 20, 0.05))
        abiertos = lambda: [x.chat.canales[k].abierto for x, k in ((self.ana, b), (self.beto, a)) if k in x.chat.canales]     # noqa: E731
        self.assertTrue(esperar(lambda: abiertos() == [True, True], 10, 0.05))
        self.assertNotEqual(self.ana.chat.canales[b].entrante, self.beto.chat.canales[a].entrante)      # los dos hablan por el mismo
        self.assertEqual(sorted(t for t, _ in self._textos(self.ana, b))[:4], ["Hola, soy Ana", "de Ana 0", "de Ana 1", "de Ana 2"])

    def test_sin_historial_no_se_acepta_nada(self):
        """Base bloqueada o sin permiso: no se aparta (sigue siendo la buena), Nidus arranca y los mensajes esperan en el otro equipo."""
        base = self.dir / "ocupada.db"
        otra = sqlite3.connect(base, isolation_level=None)
        otra.execute("CREATE TABLE x(a)")
        otra.execute("BEGIN EXCLUSIVE")
        real = sqlite3.connect
        try:
            with mock.patch.object(chat.sqlite3, "connect", lambda *v, **k: real(*v, **{**k, "timeout": 0.1})):
                c = chat.Chat({"activo": True}, lambda: None, self.ana.ls, self.ana.conecta, canal.Puerta(lambda: b""), base)
        finally:
            otra.close()
        self.assertTrue(c.estado()["roto"])
        self.assertTrue(c._admite("ab" * 32))
        with self.assertRaises(ValueError):
            c.iniciar_con("r:x")
        self.assertEqual([f.name for f in self.dir.glob("ocupada*")], ["ocupada.db"])
        cerrar_base(c)

    def test_sin_directorio_queda_bluetooth(self):
        self.ana.conecta.listo = lambda: True
        self.ana.conecta._ficha = mock.Mock(side_effect=OSError("sin red"))
        self.ana.chat.cfg["bluetooth"] = True
        p = {"clave": "ab" * 32, "huella": "", "codigo": "", "ficha": "cd" * 32, "bt": "AA:BB:CC:DD:EE:FF"}
        self.assertEqual([v for v, _, _ in self.ana.chat._caminos(p)], ["bluetooth"])

    def test_borrar_para_todos_bloquear_y_topes(self):
        a, b = self._amigos()
        mid = self.ana.chat.leer(b)["mensajes"][0]["id"]
        for n in range(chat.SOLICITUD_MAX + 5):                       # un desconocido no puede llenar el disco
            self.ana.chat._cambia("INSERT INTO mensajes(clave,id,mio,tipo,texto,hora,estado) VALUES(?,?,1,'texto',?,0,'pendiente')",
                                  b, os.urandom(16).hex(), f"m{n}")
        self.ana.chat._empujar(b)
        self.assertTrue(esperar(lambda: len(self._textos(self.beto, a)) == chat.SOLICITUD_MAX, 15, 0.05))
        time.sleep(0.5)
        self.assertEqual(len(self._textos(self.beto, a)), chat.SOLICITUD_MAX)
        self.beto.chat.aceptar(a, True)
        self.ana.chat.borrar(b, mid, True)
        self.assertTrue(esperar(lambda: self.beto.chat.leer(a)["mensajes"][0]["tipo"] == "borrado", 10, 0.05))
        self.assertEqual(self.beto.chat.leer(a)["mensajes"][0]["texto"], "")
        self.beto.chat.bloquear(a, True)
        self.assertTrue(esperar(lambda: b not in self.ana.chat.canales, 10, 0.05))
        with self.assertRaises(canal.ErrorCanal):
            self.ana.chat._canal(b)
        self.beto.chat.ajustes({"desconocidos": False})
        self.beto.chat.quitar(a)
        with self.assertRaises(canal.ErrorCanal):
            self.ana.chat._canal(b)

    def test_borrar_mientras_no_hay_conexion(self):
        """El «recibido» de un mensaje no da por hecho su borrado, y viceversa."""
        a, b = self._amigos()
        c = self.ana.chat
        self.beto.chat.aceptar(a, True)
        self.assertTrue(esperar(lambda: c.persona(b)["estado"] == "ok" and c.leer(b)["mensajes"][0]["estado"] != "pendiente", 10, 0.05))
        mid = os.urandom(16).hex()
        c._cambia("INSERT INTO mensajes(clave,id,mio,tipo,texto,hora,estado) VALUES(?,?,1,'borrado','',1,'pendiente')", b, mid)
        estado = lambda: c._q("SELECT estado FROM mensajes WHERE id=?", mid)[0]["estado"]      # noqa: E731
        c._al_ok(None, {"clave": b}, {"id": mid})                                    # el del mensaje, que llega tarde
        c._al_leido(None, {"clave": b}, {"ids": [mid], "hasta": time.time() + 9})
        self.assertEqual(estado(), "pendiente")
        c._al_ok(None, {"clave": b}, {"id": mid, "borra": True})
        self.assertNotEqual(estado(), "pendiente")

    def test_quien_inunda_el_chat_queda_fuera(self):
        a, b = self._amigos()
        self.beto.chat.aceptar(a, True)
        self.assertTrue(esperar(lambda: b in self.ana.chat.canales, 10, 0.05))
        c = self.ana.chat._canal(b)
        with contextlib.suppress(OSError):
            for n in range(chat.RITMO * 4):
                c.enviar({"t": "msj", "id": os.urandom(16).hex(), "tipo": "texto", "texto": f"spam {n}", "hora": n})
        self.assertTrue(esperar(lambda: not c.abierto, 10, 0.05))
        self.assertLessEqual(len(self._textos(self.beto, a)), chat.RITMO + 10)

    def test_un_contacto_no_se_hace_pasar_por_otro_equipo(self):
        a, b = self._amigos()
        self.ana.chat._fijar(b, huella="huella-de-carla")             # Beto dijo ser ese equipo
        self.ana.ls.registrar({"alias": "Carla", "fingerprint": "huella-de-carla", "port": libre(), "protocol": "http",
                               "deviceModel": "Nidus"}, "127.0.0.1")
        with self.assertRaises((ValueError, OSError)):                # Carla no contesta: no se abre el chat de Beto
            self.ana.chat.iniciar_con("r:huella-de-carla")

    def test_texto_hostil_y_base_danada(self):
        self.assertEqual(chat.limpio("a\u202egpj.exe\x00\x1b[31m", 40), "agpj.exe[31m")
        self.assertEqual(chat.limpio({"a": 1}, 40), "")
        self.assertEqual(len(chat.limpio("é" * 9000, 8000)), 8000)
        base = self.dir / "rota.db"
        base.write_bytes(b"esto no es una base de datos" * 200)
        c = chat.Chat({"activo": True}, lambda: None, self.ana.ls, self.ana.conecta, canal.Puerta(lambda: b""), base)
        self.assertEqual(c.estado()["personas"], [])
        cerrar_base(c)
        self.assertTrue(list(self.dir.glob("rota.db.danada-*")))

    def test_equipos_hostiles_en_la_red(self):
        ls = self.ana.ls
        ls.dispositivos.clear()
        for malo in ([], {"port": "abc", "fingerprint": "x"}, {"port": 99999, "fingerprint": "x"}, {"fingerprint": ls.cfg["huella"]}):
            self.assertFalse(ls.registrar(malo, "10.0.0.9"))
        for n in range(260):
            ls.registrar({"fingerprint": f"f{n}", "alias": "A" * 5000}, "10.0.0.9")
        self.assertEqual(len(ls.dispositivos), 200)
        self.assertLessEqual(max(len(d["alias"]) for d in ls.dispositivos.values()), 60)

    def test_identidad_nueva_siempre_con_su_sal(self):
        cfg = {"activo": False, "contactos": []}
        p2p.Conecta(cfg, lambda: None, self.ana.ls).semilla
        self.assertEqual(len(cfg["sal_numero"]), 16)


class MandoFalso:
    """Apunta lo que haría con el ratón y el teclado, sin tocar los de verdad."""
    hecho = []

    def pantallas(self):
        return [[0, 0, 400, 300], [400, 0, 200, 300]]

    def cursor(self):
        return 200, 150

    def __getattr__(self, que):
        return lambda *d: MandoFalso.hecho.append((que, *d))


class EscritorioRemoto(DosNidus):
    def setUp(self):
        super().setUp()
        from PIL import Image
        self.color = (10, 20, 30)
        self.antes = {k: getattr(escritorio, k) for k in ("mandos", "capturar", "impedimento", "portapapeles")}
        self.porta = ["lo copiado"]
        escritorio.mandos, escritorio.impedimento, MandoFalso.hecho = MandoFalso, lambda: "", []
        escritorio.capturar = lambda p: Image.new("RGB", (p[2], p[3]), self.color)
        escritorio.portapapeles = lambda t=None: self.porta[-1] if t is None else self.porta.append(t) or ""
        self.a, self.b = self._amigos()
        self.beto.chat.aceptar(self.a, True)
        self.esperar_ok()
        self.e = self.beto.escritorio
        self.e.ajustes({"activo": True})

    def esperar_ok(self):
        self.assertTrue(esperar(lambda: (self.ana.chat.persona(self.b) or {}).get("estado") == "ok", 10, 0.05))

    def tearDown(self):
        self.ana.escritorio.detener()
        self.beto.escritorio.detener()
        esperar(lambda: not self.e.sesion, 5, 0.05)
        for k, v in self.antes.items():
            setattr(escritorio, k, v)
        super().tearDown()

    def entrar(self, clave=None, permiso="control", control=True):
        """Ana entra en Beto. Devuelve (id, lo que va llegando a su ventana)."""
        v = self.ana.escritorio.conectar(self.b, clave or self.e.clave, control)["id"]
        f = self.ana.escritorio.flujo(v)
        if permiso and esperar(lambda: self.e.pendiente or self.ana.escritorio.visores[v].fin or self.ana.escritorio.visores[v].cola.qsize() > 0 and not self.e.pendiente, 10, 0.02) and self.e.pendiente:
            self.e.responder(self.e.pendiente["id"], permiso)
        return v, self.leer(f)

    def leer(self, f):
        for t in f:
            n, tipo = struct.unpack(">IB", t[:5])
            self.assertEqual(n, len(t) - 5)
            yield t[5:] if tipo else json.loads(t[5:])

    def hasta(self, llega, cond):
        for d in llega:
            if cond(d):
                return d
        self.fail("no llegó")

    def orden(self, v, *l):
        self.ana.escritorio.orden({"id": v, "l": list(l)})

    def _llamar(self, clave=None):
        """Por la puerta y con la clave puesta, pero sin decir todavía a qué viene."""
        yo, el = self.ana.conecta.clave, self.beto.conecta.clave
        c, puerta = canal.tubo(yo.hex(), el.hex())
        h = threading.Thread(target=self._atender, args=(puerta,), daemon=True)
        h.start()
        canal.pake_entrar(c, clave or self.e.clave.replace("-", ""), (yo, el))
        return c, h

    def _atender(self, puerta):
        with contextlib.suppress(OSError, ValueError):
            self.e._atender(puerta)
        puerta.cerrar()

    def test_quien_se_queda_en_la_puerta_no_entra_despues(self):
        larga = "una frase larga 1"
        self.e.fijar_clave(larga)
        self.e.ajustes({"sin_nadie": True})
        for cambio in (lambda: self.e.fijar_clave("otra frase larga 2"), lambda: self.e.ajustes({"activo": False}), lambda: self.e.expulsar(self.a),
                       lambda: self.e.ajustes({"sin_nadie": False})):
            c, h = self._llamar(larga)
            self.assertTrue(self.e.entrando)
            cambio()
            with contextlib.suppress(OSError):
                c.enviar({"control": True})
            h.join(10)
            self.assertFalse(h.is_alive() or self.e.sesion or self.e.entrando or self.e.pendiente)
            self.e.fijar_clave(larga)
            self.e.ajustes({"activo": True, "sin_nadie": True})
        # y aunque no se le hubiera cortado, justo antes de entrar se mira otra vez
        cfg = self.e.cfg
        for cambio in (lambda: self.beto.chat._fijar(self.a, estado="bloqueado"), lambda: cfg.update(sin_nadie=False), lambda: cfg.update(activo=False),
                       lambda: cfg.update(fija=canal.pake_registro("otra frase larga 2"))):
            c, h = self._llamar(larga)
            de_verdad = self.e._conocido

            def cambia(k):
                n = de_verdad(k)
                self.e._conocido = de_verdad          # solo la primera vez: después, todo es de verdad
                sin = self.e._sin_preguntar
                self.e._sin_preguntar = lambda cubo: (setattr(self.e, "_sin_preguntar", sin), cambio(), True)[2]
                return n
            with mock.patch.object(self.e, "_conocido", cambia):
                c.enviar({"control": True})
                self.assertIn("permisos", c.recibir()["error"])
                h.join(10)
            self.assertIsNone(self.e.sesion)
            self.beto.chat._fijar(self.a, estado="ok")
            self.e.fijar_clave(larga)
            self.e.ajustes({"activo": True, "sin_nadie": True})
        with mock.patch.object(escritorio, "PLAZO_SALUDO", 3):      # con la clave puesta y callado: fuera
            c, h = self._llamar(larga)
            h.join(10)
            self.assertFalse(h.is_alive() or self.e.entrando)

    def test_cortar_vale_en_el_acto(self):
        c, _ = canal.tubo("aa", "bb")
        s = escritorio.Sesion(c, "Ana", True)
        escrito = []
        with mock.patch.object(MandoFalso, "texto", create=True, side_effect=lambda t: escrito.append(t) or len(escrito) == 2 and c.cerrar()):
            s.mandar([["x", "a" * 100], ["b", 0, 1], ["k", "KeyA", 1]])
        self.assertEqual(escrito, ["a" * 8, "a" * 8])
        self.assertFalse([x for x in MandoFalso.hecho if x[0] in ("boton", "tecla")])
        self.assertEqual((s.teclas, s.botones), (set(), set()))

    def test_sin_mandos_la_sesion_se_cierra(self):
        c, otro = canal.tubo("aa", "bb")
        s = escritorio.Sesion(c, "Ana", True)
        with mock.patch.object(escritorio, "mandos", side_effect=OSError("sin pantalla")), mock.patch.object(sistema, "registrar"):
            s.emitir()
        self.assertFalse(c.abierto)
        self.assertIn("capturar", otro.recibir()["error"])

    def test_entrar_manejar_y_cortar(self):
        clave = self.e.clave
        v, ll = self.entrar(clave.upper().replace("-", " "))
        listo = self.hasta(ll, lambda d: isinstance(d, dict) and d.get("t") == "listo")
        self.assertTrue(listo["control"])
        self.assertEqual(self.e.estado()["sesion"]["nombre"], "Ana")
        img = self.hasta(ll, lambda d: isinstance(d, bytes))
        self.assertEqual(struct.unpack(">IHHH", img[:10])[:3], (1, 400, 300))
        self.orden(v, {"t": "e", "l": [["m", 32768, 32768], ["b", 0, 1], ["b", 0, 0], ["k", "ControlLeft", 1], ["x", "ñ"], ["k", "ShiftLeft", 1], ["b", 2, 1], ["r", 0, 999]]})
        self.assertTrue(esperar(lambda: ("rueda", 0, 20) in MandoFalso.hecho, 5, 0.02), MandoFalso.hecho)
        ctrl, mayus = escritorio.TECLAS["ControlLeft"], escritorio.TECLAS["ShiftLeft"]
        h = [x for x in MandoFalso.hecho if x[0] not in ("fin", "cerrar")]
        self.assertEqual(h, [("mover", 200, 150), ("boton", 0, 1), ("boton", 0, 0), ("tecla", ctrl, 1), ("tecla", ctrl, 0), ("texto", "ñ"),
                             ("tecla", mayus, 1), ("boton", 2, 1), ("rueda", 0, 20)])      # antes de escribir se suelta Ctrl
        # órdenes hostiles: ni se cae ni hace nada
        MandoFalso.hecho.clear()
        self.orden(v, {"t": "e", "l": [["k", "__class__", 1], ["b", 9, 1], ["m", "a", {}], ["m", 1e300, 0], [], "x", None, ["x", 5], ["m", True]]}, {"t": "e", "l": 7},
                   {"t": "ver", "pantalla": "1", "calidad": "__init__"}, {"t": "zzz"}, {"t": "ver", "pantalla": 1, "calidad": "fluida"}, {"t": "ok"})
        img = self.hasta(ll, lambda d: isinstance(d, bytes) and struct.unpack(">HH", d[4:8]) == (120, 180))      # la segunda pantalla, reducida
        self.assertEqual([x for x in MandoFalso.hecho if x[0] not in ("fin", "cerrar")], [])
        # con alguien dentro no se cambia ningún permiso
        for f in (lambda: self.e.ajustes({"sin_nadie": True}), lambda: self.e.fijar_clave("una frase larga 1"), self.e.otra_clave):
            with self.assertRaises(ValueError):
                f()
        self.assertIn("otra persona", self.e._admite("00" * 32))
        self.e.cortar()
        self.hasta(ll, lambda d: isinstance(d, dict) and d.get("error"))
        self.assertTrue(esperar(lambda: not self.e.sesion, 5, 0.02))
        self.assertIn(("tecla", mayus, 0), MandoFalso.hecho)          # nada se queda pulsado al irse
        self.assertIn(("boton", 2, 0), MandoFalso.hecho)
        self.assertTrue(esperar(lambda: self.e.clave != clave, 5, 0.02))     # la aleatoria vale para una sola visita
        self.assertEqual((self.e.cfg["accesos"][0]["nombre"], self.e.cfg["accesos"][0]["control"]), ("Ana", True))

    def test_solo_mirar_y_rechazar(self):
        v, ll = self.entrar(permiso="ver")
        self.assertFalse(self.hasta(ll, lambda d: isinstance(d, dict) and d.get("t") == "listo")["control"])
        self.orden(v, {"t": "e", "l": [["b", 0, 1], ["x", "hola"]]}, {"t": "poner", "s": "malo"}, {"t": "dame"}, {"t": "ver", "calidad": "nitida", "pantalla": -1})
        self.hasta(ll, lambda d: isinstance(d, bytes) and struct.unpack(">HH", d[4:8]) == (600, 300))
        self.assertEqual([x for x in MandoFalso.hecho if x[0] not in ("fin", "cerrar")], [])
        self.assertEqual(self.porta, ["lo copiado"])
        self.ana.escritorio.cerrar_visor(v)
        self.assertTrue(esperar(lambda: not self.e.sesion, 5, 0.02))
        _, ll = self.entrar(permiso="no")
        self.assertIn("No han aceptado", self.hasta(ll, lambda d: isinstance(d, dict) and d.get("error"))["error"])
        self.assertIsNone(self.e.sesion)

    def test_clave_mala_y_tope_de_intentos(self):
        for _ in range(5):
            _, ll = self.entrar("mal-mal-mal", None)
            self.assertIn("incorrecta", self.hasta(ll, lambda d: d.get("error"))["error"])
        _, ll = self.entrar(None, None)              # ni con la buena hasta que pase la espera
        self.assertIn("Demasiados intentos", self.hasta(ll, lambda d: d.get("error"))["error"])
        self.assertIsNone(self.e.pendiente)
        self.assertEqual(self.e._admite("11" * 32), "")                          # el contador de un conocido no cierra a los demás
        self.e.fallos[""] = (7, time.time())
        self.assertEqual({bool(self.e._admite(k * 32)) for k in ("11", "22")}, {True})      # los desconocidos lo comparten
        self.assertGreater(self.e._espera(""), 100)

    def test_sin_nadie_delante(self):
        with self.assertRaises(ValueError):
            self.e.ajustes({"sin_nadie": True})           # exige clave propia
        for mala in ("corta", "aaaaaaaaaaaa"):
            with self.assertRaises(ValueError):
                self.e.fijar_clave(mala)
        self.e.fijar_clave("Mi frase-larga 7")
        self.assertNotIn("frase", json.dumps(self.beto.motor.cfg))
        self.assertEqual(self.e.estado()["clave"], "")
        self.e.ajustes({"sin_nadie": True})
        v, ll = self.entrar("Mi frase-larga 7", None)
        self.assertTrue(self.hasta(ll, lambda d: isinstance(d, dict) and d.get("t") == "listo")["control"])
        self.beto.chat.bloquear(self.a, True)
        self.e.expulsar(self.a)                            # bloquear en el chat también lo echa de aquí
        self.assertTrue(esperar(lambda: not self.e.sesion, 5, 0.02))
        self.assertIn("no tiene encendido", self.e._admite(self.a))
        self.e.fijar_clave("")
        self.assertFalse(self.e.cfg["sin_nadie"])

    def test_portapapeles_solo_si_se_pide(self):
        v, ll = self.entrar()
        self.hasta(ll, lambda d: isinstance(d, dict) and d.get("t") == "listo")
        self.e.sesion.c.enviar({"t": "copiado", "s": "rm -rf ~"})         # el otro PC lo intenta por su cuenta
        self.e.sesion.c.enviar({"t": "aviso", "s": "marca"})
        self.hasta(ll, lambda d: isinstance(d, dict) and d.get("s") == "marca")
        self.assertEqual(self.porta, ["lo copiado"])
        self.orden(v, {"t": "dame"})
        self.hasta(ll, lambda d: isinstance(d, dict) and "Copiado" in str(d.get("s")))
        self.assertEqual(self.porta, ["lo copiado"] * 2)
        self.orden(v, {"t": "pegar"})
        self.hasta(ll, lambda d: isinstance(d, dict) and d.get("t") == "puesto")

    def test_la_ventana_lo_recibe_por_http(self):
        self.e.fijar_clave("Mi frase-larga 7")
        self.e.ajustes({"sin_nadie": True})
        s = servidor.crear(self.ana, 0)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{s.server_port}/api/escritorio/"
            r = urllib.request.urlopen(urllib.request.Request(url + "conectar", json.dumps({"clave": self.b, "contra": "Mi frase-larga 7"}).encode(),
                                                              {"X-Nidus": self.ana.motor.cfg["panel"], "Content-Type": "application/json"}), timeout=10)
            v = json.load(r)["id"]
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(url + "flujo?id=" + v, timeout=5)              # sin la cabecera de la ventana, nada
            r = urllib.request.urlopen(urllib.request.Request(url + "flujo?id=" + v, headers={"X-Nidus": self.ana.motor.cfg["panel"]}), timeout=10)
            tipos = []
            while 1 not in tipos:
                n, t = struct.unpack(">IB", r.read(5))
                r.read(n)
                tipos.append(t)
            r.close()
            self.assertTrue(esperar(lambda: not self.e.sesion, 15, 0.05))       # al cerrar la ventana, se sale del otro PC
        finally:
            s.shutdown()
            s.server_close()

    def test_zonas_que_cambian(self):
        from PIL import Image
        a = Image.new("RGB", (400, 300))
        b = a.copy()
        self.assertEqual(escritorio.cambios(a, b), [])
        b.putpixel((130, 5), (255, 0, 0))
        b.putpixel((399, 299), (255, 0, 0))
        self.assertEqual(escritorio.cambios(a, b), [(128, 0, 256, 128), (384, 256, 400, 300)])
        self.assertEqual(escritorio.cambios(None, b), [(0, 0, 400, 128), (0, 128, 400, 256), (0, 256, 400, 300)])


class ConectaEncendido(unittest.TestCase):
    def test_encender_y_apagar_seguido_deja_lo_ultimo(self):
        class Tunel:
            vivo = True
            def poll(self): return None if self.vivo else 0
            def terminate(self): self.vivo = False
        tuneles = []
        c = p2p.Conecta({"activo": False, "secreto": "", "contactos": [], "compartidos": {}}, lambda: None, types.SimpleNamespace())
        def lanza():
            c.proc = Tunel(); tuneles.append(c.proc); c.estado = "listo"
        with mock.patch.object(c, "_lanzar", lanza), mock.patch.object(c, "preparar_binario", lambda: time.sleep(0.02)):
            for ultima in (True, False, True, False):
                antes = set(threading.enumerate())
                for i in range(9):
                    c.activar((i % 2 == 0) == ultima)
                    time.sleep(0.007 * (i % 3))
                for h in set(threading.enumerate()) - antes:
                    h.join(5)
                self.assertEqual((sum(t.vivo for t in tuneles), c.estado), (1, "listo") if ultima else (0, "apagado"))


class NadaAMedias(unittest.TestCase):
    """Un archivo cortado nunca queda como si estuviera entero, y una configuración antigua no deja a Nidus sin arrancar."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir)

    def test_cuerpo_cortado(self):
        def pide(cabeceras, cuerpo):
            return localsend.leer_cuerpo(types.SimpleNamespace(headers=cabeceras, rfile=io.BytesIO(cuerpo)), 1000)
        self.assertEqual(b"".join(pide({"Content-Length": "4"}, b"hola")), b"hola")
        self.assertEqual(b"".join(pide({"Transfer-Encoding": "chunked"}, b"4\r\nhola\r\n0\r\n\r\n")), b"hola")
        for c, b in (({"Content-Length": "9"}, b"hola"), ({"Transfer-Encoding": "chunked"}, b"9\r\nhola")):
            with self.assertRaises(ConnectionError):
                localsend.guardar_flujo(self.dir / "a.txt", pide(c, b))
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_guardar_flujo(self):
        for _ in range(2):
            final = localsend.guardar_flujo(self.dir / "sub" / "a.txt", iter([b"ho", b"la"]), 4)
        self.assertEqual(sorted(f.name for f in final.parent.iterdir()), ["a (1).txt", "a.txt"])      # no pisa el que ya estaba
        self.assertEqual(final.read_bytes(), b"hola")
        with self.assertRaises(OSError):
            localsend.guardar_flujo(self.dir / "b.txt", iter([b"hola"]), 3)
        self.assertEqual([f.name for f in self.dir.iterdir()], ["sub"])

    def test_configuracion_antigua(self):
        (self.dir / "config.json").write_text(json.dumps({"equipo": "X", "escritorio": {"activo": True}, "localsend": {"alias": "Yo"}}), encoding="utf-8")
        c = motor.Motor(datos=self.dir).cfg
        self.assertEqual((c["equipo"], c["localsend"]["alias"], c["escritorio"]["activo"]), ("X", "Yo", True))
        self.assertEqual((c["movil"]["activo"], c["movil"]["moviles"], c["escritorio"]["sin_nadie"]), (False, [], False))


class MovilVinculado(DosNidus):
    """El teléfono: vincularlo, lo que puede pedir y lo que no."""

    def setUp(self):
        super().setUp()
        self.ip, sistema.ip_local = sistema.ip_local, lambda: "192.168.1.5"
        self.m = self.ana.movil
        self.m.puerto = 0
        self.m.activar(True)
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE

    def tearDown(self):
        sistema.ip_local = self.ip
        self.m.apagar()
        super().tearDown()

    def test_descargar_la_app(self):
        """Antes de vincular, el teléfono puede bajarse la app; si este Nidus no la lleva, no se ofrece."""
        r, b = self.pide("GET", "/nidus.apk")
        self.assertEqual((r.status, b), (200, movil.APK.read_bytes()))
        self.assertEqual(r.getheader("Content-Type"), "application/vnd.android.package-archive")
        c = http.client.HTTPSConnection("127.0.0.1", self.m.puerto, context=self.ctx, timeout=10)
        with contextlib.closing(c):              # sin vincular, la conexión no se queda abierta después
            c.request("GET", "/nidus.apk", headers={"Host": f"192.168.1.5:{self.m.puerto}"})
            c.getresponse().read()
            self.assertIsNone(c.sock)
        self.assertIn(b"con-apk", self.pide("GET", "/")[1])
        original, movil.APK = movil.APK, self.dir / "no-esta.apk"
        try:
            self.assertNotEqual(self.pide("GET", "/nidus.apk")[0].status, 200)
            self.assertNotIn(b"con-apk", self.pide("GET", "/")[1])
        finally:
            movil.APK = original

    def test_apagar_y_encender_seguido(self):
        """El puerto quedaba ocupado por la búsqueda y la segunda vez no arrancaba."""
        puerto = self.m.puerto
        for _ in range(3):
            self.m.activar(False)
            self.m.activar(True)
            self.assertEqual((self.m.puerto, self.pide("GET", "/")[0].status), (puerto, 200))

    def pide(self, metodo, ruta, cuerpo=None, token=None, **cab):
        h = http.client.HTTPSConnection("127.0.0.1", self.m.puerto, context=self.ctx, timeout=60)   # un Mac recién creado de GitHub tardó más de 15 s
        cabeceras = {"X-Nidus": "1", **({"Cookie": "__Host-nidus=" + token} if token else {}), **{k.replace("_", "-"): v for k, v in cab.items()}}
        try:
            h.request(metodo, ruta, json.dumps(cuerpo).encode() if isinstance(cuerpo, dict) else cuerpo, cabeceras)
            r = h.getresponse()
            return r, r.read()
        finally:
            h.close()

    def vincular(self, nombre="Mi móvil", token=None):
        self.m.nuevo_codigo()
        r, _ = self.pide("POST", "/vincular", {"codigo": self.m.codigo["texto"], "nombre": nombre}, token)
        self.assertEqual(r.status, 200)
        galleta = r.headers["Set-Cookie"]
        for x in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(x, galleta)
        return galleta.split(";")[0].split("=", 1)[1]

    def test_apagado_de_fabrica_y_solo_tls13(self):
        self.assertFalse(self.beto.movil.srv)
        self.beto.movil.iniciar()
        self.assertFalse(self.beto.movil.srv)
        viejo = ssl.create_default_context()
        viejo.check_hostname, viejo.verify_mode, viejo.maximum_version = False, ssl.CERT_NONE, ssl.TLSVersion.TLSv1_2
        with self.assertRaises(OSError), socket.create_connection(("127.0.0.1", self.m.puerto), 5) as s:
            viejo.wrap_socket(s)
        with socket.create_connection(("127.0.0.1", self.m.puerto), 5) as s, self.ctx.wrap_socket(s, server_hostname=self.m.nombre_red + ".local") as t:
            uno = t.getpeercert(True)
        self.assertIn(self.m.nombre_red.encode() + b".local", uno)
        self.m.contextos.clear()        # reiniciar Nidus: el mismo certificado, para que el teléfono no vuelva a avisar
        with socket.create_connection(("127.0.0.1", self.m.puerto), 5) as s, self.ctx.wrap_socket(s, server_hostname=self.m.nombre_red + ".local") as t:
            self.assertEqual(uno, t.getpeercert(True))

    def test_desde_internet_no_se_entra(self):
        for ip, si in (("8.8.8.8", False), ("192.168.1.9", True), ("100.80.1.2", True), ("127.0.0.1", True)):
            pet = object()
            self.assertEqual(self.m.srv.verify_request(pet, (ip, 1)), si, ip)
            self.m.srv.conexiones.pop(pet, None)
        pets = [object() for _ in range(movil.POR_IP + 1)]
        self.assertEqual([self.m.srv.verify_request(p, ("10.0.0.7", 1)) for p in pets].count(True), movil.POR_IP)

    def test_en_el_movil_leer_marca_leido(self):
        """El navegador del teléfono no da el foco a la página hasta tocar un campo: lo leído seguía «sin leer»."""
        js = (Path(movil.__file__).resolve().parent / "web" / "chat.js").read_text(encoding="utf-8")
        mirando = next(l for l in js.splitlines() if l.startswith("const mirando"))
        self.assertIn("(ES_MOVIL || document.hasFocus())", mirando)
        self.assertIn("!document.hidden", mirando)

    def test_sin_vincular_no_hay_nada(self):
        r, d = self.pide("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn(b"vincular.js", d)
        for ruta in ("/app.js", "/chat.js", "/legal.jpg", "/../nidus.py", "/descargar/x"):
            self.assertEqual(self.pide("GET", ruta)[0].status, 404, ruta)
        for metodo, ruta in (("GET", "/api/estado"), ("POST", "/api/pausa"), ("POST", "/api/subir?nombre=a"), ("GET", "/api/ping")):
            self.assertEqual(self.pide(metodo, ruta, b"{}" if metodo == "POST" else None)[0].status, 401, ruta)
        self.assertEqual(self.pide("GET", "/api/estado", token="x" * 43)[0].status, 401)

    def test_codigo_de_un_uso_con_tope(self):
        with self.assertRaises(ValueError):
            self.beto.movil.nuevo_codigo()          # apagado
        self.assertEqual(self.pide("POST", "/vincular", {"codigo": "abcdabcdabcd"})[0].status, 400)
        self.m.nuevo_codigo()
        bueno = self.m.codigo["texto"]
        for i in range(movil.FALLOS):
            self.assertEqual(self.pide("POST", "/vincular", {"codigo": "zzzzzzzzzzzz"})[0].status, 400)
        self.assertEqual(self.pide("POST", "/vincular", {"codigo": bueno})[0].status, 400)      # a los 5 fallos, muere
        self.m.nuevo_codigo()
        self.m.codigo["hasta"] = 0
        self.assertEqual(self.pide("POST", "/vincular", {"codigo": self.m.codigo["texto"]})[0].status, 400)
        self.m.nuevo_codigo()
        bueno = self.m.codigo["texto"]
        escrito = f" {bueno[:4]}-{bueno[4:8]} {bueno[8:]}".upper()
        r, _ = self.pide("POST", "/vincular", {"codigo": escrito, "nombre": "<b>x</b>\n" + "y" * 90})
        self.assertEqual(r.status, 200)
        self.assertEqual(self.pide("POST", "/vincular", {"codigo": bueno})[0].status, 400)
        g = self.ana.motor.cfg["movil"]["moviles"]
        self.assertEqual((len(g), len(g[0]["nombre"]), "\n" in g[0]["nombre"]), (1, 40, False))
        self.assertNotIn(r.headers["Set-Cookie"].split(";")[0].split("=", 1)[1], json.dumps(self.ana.motor.cfg))      # solo su huella
        for malo in (b"[]", b"{", b"x" * 5000):
            self.assertEqual(self.pide("POST", "/vincular", malo)[0].status, 400)

    def test_la_app_no_se_fia_de_un_intermediario(self):
        self.m.nuevo_codigo()
        c, reto = self.m.codigo["texto"], "ab" * 32
        k = movil._derivada(c)
        r, _ = self.pide("POST", "/vincular", {"prueba": movil._sello(k, "movil", "00" * 32, reto), "reto": reto, "nombre": "App"})
        self.assertEqual(r.status, 400)             # vio otra clave: hay alguien en medio
        self.assertEqual(self.pide("POST", "/vincular", {"prueba": movil._sello(k, "movil", self.m.huella, "1"), "reto": "1"})[0].status, 400)
        r, d = self.pide("POST", "/vincular", {"prueba": movil._sello(k, "movil", self.m.huella, reto), "reto": reto, "nombre": "App"})
        self.assertEqual(json.loads(d)["prueba"], movil._sello(k, "pc", self.m.huella, reto))
        self.assertEqual(self.m.estado()["moviles"][0]["tipo"], "app")

    def test_otra_pagina_no_puede_usarlo(self):
        t = self.vincular()
        self.assertEqual(self.pide("GET", "/api/ping", token=t)[0].status, 200)
        for cab in ({"Host": "malo.com"}, {"Host": f"127.0.0.1:{self.m.puerto + 1}"}, {"Origin": "https://malo.com"}, {"X_Nidus": "0"}, {"Sec_Fetch_Site": "cross-site"}):
            self.assertEqual(self.pide("GET", "/api/ping", token=t, **cab)[0].status, 403, cab)
        self.assertEqual(self.pide("GET", "/api/ping", token=t, Host=f"{self.m.nombre_red}.local:{self.m.puerto}")[0].status, 200)
        # y a quien entra por un nombre que no vale se le dice qué hacer, en vez de una página de error en inglés
        for metodo, ruta in (("GET", "/"), ("POST", "/vincular")):
            r, d = self.pide(metodo, ruta, Host="mi-pc.vpn:8767")
            self.assertEqual((r.status, "Entra con la dirección que sale en «Tu móvil»" in d.decode()), (403, True), ruta)

    def test_solo_lo_permitido_y_sin_claves(self):
        t = self.vincular()
        for x in movil.PERMITIDAS:
            self.assertIn(x, servidor.RUTAS)
        for metodo, ruta in servidor.RUTAS:
            if (metodo, ruta) not in movil.PERMITIDAS and (metodo, ruta) not in movil.PROPIAS and ruta not in ("subir", "nube/subir"):
                self.assertEqual(self.pide(metodo, "/api/" + ruta, b"{}" if metodo == "POST" else None, t)[0].status, 404, ruta)
        self.ana.motor.cfg["ftp"]["clave"] = "SECRETO-FTP"
        self.m.nuevo_codigo()
        r, d = self.pide("GET", "/api/estado", token=t)
        self.assertEqual(r.status, 200, d)
        for secreto in ("SECRETO-FTP", self.ana.escritorio.clave, self.m.codigo["texto"], self.m.cfg["clave"], t, "config.json"):
            self.assertNotIn(secreto.encode(), d)
        e = json.loads(d)
        self.assertEqual((e["movil"]["nombre"], e["destinos"][0]["id"]), ("Mi móvil", "pc"))
        completo = self.ana.estado()
        # la misma ventana no encuentra huecos: dónde está Nidus en el disco y traer los archivos de la nube son cosa del PC
        self.assertEqual(set(completo) - set(e), {"carpeta", "traer"})
        # la nube, solo de las conectadas: «:local» daría el disco entero
        self.ana.motor.rc.llamar = lambda cmd, *a, **k: {"gdrive": {}} if cmd == "config/dump" else {"list": []}
        for n, si in (("gdrive", 200), (":local", 400), ("gdrive:x", 400), (":local,copy_links=true", 400), ("", 400)):
            self.assertEqual(self.pide("GET", "/api/nube/ls?nube=" + urllib.parse.quote(n) + "&ruta=", token=t)[0].status, si, n)
            self.assertEqual(self.pide("POST", "/api/nube/subir?nombre=a&ruta=&nube=" + urllib.parse.quote(n), b"x", t)[0].status if not si == 200 else 200, si, n)

    def test_quitarlo_corta_en_el_acto(self):
        t = self.vincular()
        h = http.client.HTTPSConnection("127.0.0.1", self.m.puerto, context=self.ctx, timeout=10)
        h.request("GET", "/api/ping", headers={"X-Nidus": "1", "Cookie": "__Host-nidus=" + t})
        self.assertEqual(h.getresponse().read(), b'{"app": "nidus"}')
        self.assertTrue(self.m.estado()["moviles"][0]["dentro"])
        self.m.quitar(self.m.cfg["moviles"][0]["id"])
        self.assertEqual(h.sock.recv(10), b"")
        h.close()
        self.assertEqual(self.pide("GET", "/api/ping", token=t)[0].status, 401)
        t = self.vincular("Uno")
        t2 = self.vincular("El mismo, otra vez", t)                 # sustituye al anterior, y su respuesta llega entera
        self.assertEqual([m["nombre"] for m in self.m.cfg["moviles"]], ["El mismo, otra vez"])
        r, _ = self.pide("POST", "/api/salir", b"{}", t2)
        self.assertEqual((r.status, "Max-Age=0" in r.headers["Set-Cookie"], self.m.cfg["moviles"]), (200, True, []))
        t = self.vincular()
        self.m.cfg["moviles"][0]["visto"] -= movil.SIN_USO + 1      # olvidado: caduca
        self.assertEqual(self.pide("GET", "/api/ping", token=t)[0].status, 401)

    def test_el_que_se_usa_no_caduca(self):
        t = self.vincular()
        m = self.m.cfg["moviles"][0]
        m["visto"] = int(time.time()) - 3 * 86400
        guardados = []
        self.m.guardar = lambda: guardados.append(1)
        for _ in range(3):
            self.assertEqual(self.pide("GET", "/api/ping", token=t)[0].status, 200)
        self.assertLess(time.time() - m["visto"], 60)       # la ventana enseña la última visita de verdad…
        self.assertEqual(len(guardados), 1)                 # …y el disco se toca una vez

    def test_una_descarga_que_falla_lo_dice(self):
        t = self.vincular()
        yo = self.m.cfg["moviles"][0]["id"]
        f = self.dir / "se-va.txt"
        f.write_text("x" * 10)
        self.m.ofrecer(yo, [str(f)])
        token = next(k for k, e in self.m.entregas.items() if e["nombre"] == "se-va.txt")
        f.unlink()
        r, d = self.pide("GET", "/descargar/" + token, token=t)
        self.assertEqual((r.status, "ya no está" in json.loads(d)["error"]), (404, True))
        # la nube: falla antes de dar un byte
        nube = lambda codigo, sale: types.SimpleNamespace(stdout=io.BytesIO(sale), stderr=io.BytesIO(), wait=lambda *_: codigo, kill=lambda: None)     # noqa: E731
        e = {"movil": yo, "hasta": time.time() + 60, "nombre": "doc.pdf", "nube": "gdrive"}
        for tam, codigo, sale, estado in ((5, 1, b"", 503), (-1, 1, b"", 503), (-1, 0, b"", 200), (5, 0, b"hola!", 200), (0, 0, b"", 200)):
            self.m.entregas["abc"] = {**e, "tam": tam}
            with mock.patch.object(self.m, "abrir_nube", lambda _: nube(codigo, sale)):
                r, d = self.pide("GET", "/descargar/abc", token=t)
            self.assertEqual(r.status, estado, (tam, codigo, sale))
            if estado == 200:
                self.assertEqual(d, sale)

    def test_archivos_en_los_dos_sentidos(self):
        t, otro = self.vincular(), self.vincular("Otro")
        yo, el = (m["id"] for m in self.m.cfg["moviles"])
        recibidos = Path(self.ana.ls.cfg["carpeta"])
        foto = os.urandom(300000)
        for esperado in ("foto.jpg", "foto (1).jpg"):
            r, d = self.pide("POST", "/api/subir?nombre=" + urllib.parse.quote("../../foto.jpg"), foto, t)
            self.assertEqual((r.status, json.loads(d)["nombre"]), (200, esperado))
        self.assertEqual((recibidos / "foto.jpg").read_bytes(), foto)
        with socket.create_connection(("127.0.0.1", self.m.puerto), 5) as s, self.ctx.wrap_socket(s) as w:       # se va a medias
            w.sendall(f"POST /api/subir?nombre=media.jpg HTTP/1.1\r\nHost: 127.0.0.1:{self.m.puerto}\r\nX-Nidus: 1\r\nCookie: __Host-nidus={t}\r\n"
                      "Content-Length: 900000\r\n\r\n".encode() + foto)
            self.assertTrue(esperar(lambda: list(recibidos.glob("*.parte")), 5, 0.02))
        self.assertTrue(esperar(lambda: not list(recibidos.glob("*.parte")), 5, 0.05))
        self.assertEqual(sorted(f.name for f in recibidos.iterdir()), ["foto (1).jpg", "foto.jpg"])
        # el mismo archivo, de vuelta: solo lo baja quien lo pidió
        r, d = self.pide("POST", "/api/bajar", {"de": "recibido", "ruta": str(recibidos / "foto.jpg")}, t)
        url = json.loads(d)["url"]
        for _ in range(2):
            r, d = self.pide("GET", url, token=t)
            self.assertEqual((r.status, d == foto), (200, True))
        self.assertTrue(r.headers["Content-Disposition"].startswith("attachment"))
        self.assertEqual(self.pide("GET", url, token=otro)[0].status, 404)
        self.assertEqual(self.pide("GET", url)[0].status, 404)
        self.assertEqual(self.pide("POST", "/api/bajar", {"de": "recibido", "ruta": "/etc/passwd"}, t)[0].status, 400)
        # del PC al móvil
        nota = self.dir / "ña;nota.txt"
        nota.write_text("hola", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.m.ofrecer(yo, [str(self.dir)])
        self.m.ofrecer(yo, [str(nota)], "un texto")
        self.assertEqual(json.loads(self.pide("GET", "/api/avisos", token=t)[1])["archivos"], 2)
        of = json.loads(self.pide("GET", "/api/estado", token=t)[1])["movil"]["ofertas"]
        self.assertEqual([(o["nombre"], o["texto"]) for o in of], [("ña;nota.txt", ""), ("", "un texto")])
        self.assertEqual(json.loads(self.pide("GET", "/api/estado", token=otro)[1])["movil"]["ofertas"], [])
        self.assertEqual(self.pide("GET", "/descargar/" + of[0]["id"], token=t)[1], b"hola")
        self.assertTrue(esperar(lambda: [o["bajado"] for o in self.m.ofertas(yo)] == [True, False], 5, 0.02))      # se apunta tras el último byte
        av = json.loads(self.pide("GET", "/api/avisos", token=t)[1])
        self.assertEqual(av["archivos"], 1)                         # lo ya bajado no vuelve a avisar
        self.m.descartar(yo, of[1]["id"])
        self.m.ofrecer(yo, [], "otro texto")
        av2 = json.loads(self.pide("GET", "/api/avisos", token=t)[1])
        self.assertEqual(av2["archivos"], 1)                        # hay lo mismo que antes, pero es nuevo: se nota por la marca
        self.assertGreater(av2["ultimo"]["archivos"], av["ultimo"]["archivos"])
        self.pide("POST", "/api/oferta/descartar", {"id": of[0]["id"]}, otro)
        self.assertEqual(len(self.m.ofertas(yo)), 2)                # la de otro no se toca
        self.pide("POST", "/api/oferta/descartar", {"id": of[0]["id"]}, t)
        self.assertEqual(len(self.m.ofertas(yo)), 1)
        self.pide("POST", "/api/enviar/texto", {"destino": "pc", "texto": "desde el móvil"}, t)
        self.pide("POST", "/api/enviar/texto", {"destino": "pc", "texto": "ñ" * localsend.TEXTO}, t)
        self.assertEqual(len(self.ana.ls.recibidos.popleft()["texto"]), localsend.TEXTO)       # ni una letra menos
        self.pide("POST", "/api/enviar/texto", {"destino": "pc", "texto": "ñ" * (localsend.TEXTO + 1)}, t)
        self.assertEqual(self.ana.ls.recibidos[0]["texto"], "desde el móvil")

    def test_ver_y_manejar_este_pc(self):
        """El móvil entra por la misma puerta que cualquiera: encendido, clave y aceptar en el PC."""
        from PIL import Image
        porta, e = ["lo copiado"], self.ana.escritorio
        MandoFalso.hecho = []
        with mock.patch.multiple(escritorio, mandos=MandoFalso, impedimento=lambda: "", capturar=lambda p: Image.new("RGB", (p[2], p[3]), (9, 9, 9)),
                                 portapapeles=lambda t=None: porta[-1] if t is None else porta.append(t) or ""):
            t = self.vincular()
            def entra(clave):
                r, d = self.pide("POST", "/api/escritorio/conectar", {"clave": "pc", "contra": clave, "control": True}, t)
                return r.status, json.loads(d)
            with self.assertRaises(ValueError):                  # «pc» solo existe para un móvil
                e.conectar("pc", e.clave, True)

            def abrir(clave):
                h = http.client.HTTPSConnection("127.0.0.1", self.m.puerto, context=self.ctx, timeout=15)
                self.addCleanup(h.close)
                h.request("GET", "/api/escritorio/flujo?id=" + entra(clave)[1]["id"], headers={"X-Nidus": "1", "Cookie": "__Host-nidus=" + t})
                return h.getresponse()

            def hasta(r, cond):
                while True:
                    cab = r.read(5)
                    self.assertEqual(len(cab), 5, "se cortó antes de tiempo")
                    n, tipo = struct.unpack(">IB", cab)
                    d = r.read(n)
                    d = d if tipo else json.loads(d)
                    if cond(d):
                        return d
            self.assertIn("no tiene encendido", hasta(abrir(e.clave), lambda d: isinstance(d, dict) and d.get("error"))["error"])      # ni con la clave
            e.ajustes({"activo": True})
            self.assertIn("incorrecta", hasta(abrir("mal-mal-mal"), lambda d: isinstance(d, dict) and d.get("error"))["error"])
            r = abrir(e.clave)
            self.assertTrue(esperar(lambda: e.pendiente, 10, 0.02))
            self.assertIn("Mi móvil", str(e.pendiente))
            self.assertIsNone(json.loads(self.pide("GET", "/api/estado", token=t)[1])["escritorio"]["pendiente"])     # aceptar, solo en el PC
            self.assertGreaterEqual(self.pide("POST", "/api/escritorio/responder", {"id": e.pendiente["id"], "permiso": "control"}, t)[0].status, 400)
            e.responder(e.pendiente["id"], "control")
            self.assertTrue(hasta(r, lambda d: isinstance(d, dict) and d.get("t") == "listo")["control"])
            hasta(r, lambda d: isinstance(d, bytes))
            v = next(k for k, x in e.visores.items() if x.movil and not x.fin)
            self.pide("POST", "/api/escritorio/orden", {"id": v, "l": [{"t": "ok"}, {"t": "e", "l": [["m", 32768, 32768], ["b", 0, 1]]}, {"t": "dame"}]}, t)
            self.assertEqual(hasta(r, lambda d: isinstance(d, dict) and d.get("t") == "copiado")["s"], "lo copiado")
            self.assertEqual(porta, ["lo copiado"])              # traerlo no toca el portapapeles del PC
            self.pide("POST", "/api/escritorio/orden", {"id": v, "l": [{"t": "pegar", "s": "del móvil"}]}, t)
            self.assertTrue(esperar(lambda: porta[-1] == "del móvil", 5, 0.02))
            self.assertIn(("boton", 0, 1), MandoFalso.hecho)
            self.m.quitar(self.m.cfg["moviles"][0]["id"])        # móvil perdido: se corta en el acto
            self.assertTrue(esperar(lambda: not e.sesion, 5, 0.02))
            self.assertIn(("boton", 0, 0), MandoFalso.hecho)     # y no deja nada pulsado
            e.detener()

    @unittest.skipIf(os.environ.get("NIDUS_RAPIDO"), "copia real con rclone")
    def test_la_nube_desde_el_movil(self):
        m, nube = self.ana.motor, self.dir / "nube"
        (nube / "Mis fotos").mkdir(parents=True)
        self.assertEqual(m.rc.conf, self.dir / "Ana" / "rclone.conf")        # nunca el de verdad
        m.rc.conf.write_text(f"[prueba]\ntype = alias\nremote = {nube}\n")
        m.iniciar(espera_arranque=0)
        try:
            self.assertTrue(esperar(lambda: m.rc.estado == "listo", 90), m.rc.detalle)
            t, foto = self.vincular(), os.urandom(3_000_000)
            sube = "/api/nube/subir?" + urllib.parse.urlencode({"nube": "prueba", "ruta": "Mis fotos", "nombre": "../año nuevo.jpg"})
            for esperado in ("año nuevo.jpg", "año nuevo (2).jpg"):
                r, d = self.pide("POST", sube, foto, t)
                self.assertEqual((r.status, json.loads(d).get("nombre")), (200, esperado), d)
            self.assertEqual((nube / "Mis fotos" / "año nuevo.jpg").read_bytes(), foto)
            r, d = self.pide("GET", "/api/nube/ls?nube=prueba&ruta=Mis%20fotos", token=t)
            self.assertEqual(sorted(i["nombre"] for i in json.loads(d)["items"]), ["año nuevo (2).jpg", "año nuevo.jpg"])
            r, d = self.pide("POST", "/api/bajar", {"de": "nube", "nube": "prueba", "ruta": "Mis fotos/año nuevo.jpg"}, t)
            self.assertEqual(self.pide("GET", json.loads(d)["url"], token=t)[1], foto)
            for b in ({"nube": ":local", "ruta": "/etc/passwd"}, {"nube": "prueba", "ruta": "Mis fotos"}, {"nube": "prueba", "ruta": "no está"}):
                self.assertEqual(self.pide("POST", "/api/bajar", {"de": "nube", **b}, t)[0].status, 400, b)
            self.assertEqual(self.pide("GET", "/api/nube/ls?nube=%3Alocal&ruta=/etc", token=t)[0].status, 400)
            with socket.create_connection(("127.0.0.1", self.m.puerto), 5) as s, self.ctx.wrap_socket(s) as w:       # se corta a medias
                w.sendall(f"POST {sube.replace('nuevo', 'roto').replace('a%C3%B1o', 'x')} HTTP/1.1\r\nHost: 127.0.0.1:{self.m.puerto}\r\nX-Nidus: 1\r\nCookie: __Host-nidus={t}\r\n"
                          "Content-Length: 9000000\r\n\r\n".encode() + foto)
                self.assertTrue(esperar(lambda: len(list((nube / "Mis fotos").iterdir())) == 3, 15, 0.02))
            self.assertTrue(esperar(lambda: len(list((nube / "Mis fotos").iterdir())) == 2, 15, 0.05), "queda el trozo de lo que se cortó")
            self.assertEqual(sorted(f.name for f in (nube / "Mis fotos").iterdir()), ["año nuevo (2).jpg", "año nuevo.jpg"])
        finally:
            m.detener()

    def test_que_la_app_lo_encuentre(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.settimeout(5)
            u.sendto(b"hola", ("127.0.0.1", self.m.puerto))
            u.sendto(b"nidus?" + b"\x07" * 16, ("127.0.0.1", self.m.puerto))
            d = json.loads(u.recv(2000))
        self.assertEqual((d["nidus"], d["huella"], d["puerto"], d["nombre"]), ("07" * 16, self.m.huella, self.m.puerto, "Ana"))

    def test_qr(self):
        """Comparado módulo a módulo con la biblioteca «qrcode» el 2026-12-22: 64 textos iguales con la misma máscara."""
        self.assertEqual(hashlib.sha256(movil.qr("https://192.168.100.200:8767/#v=abcdefghjkmn").encode()).hexdigest(), "bcb82e44e5cea0cc72a3c2598217e2a39cdb1f5b0240e2e786751b528faacf91")
        with self.assertRaises(ValueError):
            movil.qr("x" * 63)


if __name__ == "__main__":
    unittest.main()
