"""Escritorio remoto: ver y manejar otro PC con Nidus, directo y cifrado (por el mismo canal del chat).

Reglas de seguridad, en este orden:
- Apagado de fábrica. Quien entra demuestra quién es (canal.py) y que sabe la clave, que nunca viaja (SPAKE2+).
- Alguien delante del PC lo acepta, salvo que el dueño active «sin nadie delante», y eso solo vale para personas ya aceptadas.
- Se ve siempre quién está dentro, se corta con un botón y queda apuntado. Con alguien dentro no se cambia ningún permiso.
"""
import ctypes
import ctypes.util
import hashlib
import io
import json
import os
import queue
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time

import canal
import idiomas
import sistema

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
LETRAS = "abcdefghjkmnpqrstuvwxyz23456789"      # sin las que se confunden al dictarlas
CUADRO = 128                                    # lado de cada zona que se compara
EN_VUELO = 2                                    # cuadros enviados sin confirmar: el retraso no crece aunque la red vaya mal
CALIDADES = {"fluida": (0.6, 45, 2), "normal": (1, 62, 2), "nitida": (1, 88, 0)}   # tamaño, calidad JPEG, submuestreo
ESPERA_ACEPTAR = 60
PLAZO_SALUDO = 20       # s para poner la clave y decir a qué se viene
ACCESOS = 50
ESTE_PC = "pc"      # a quién mira un móvil vinculado que quiere ver el propio PC

# código físico de la tecla (KeyboardEvent.code) → (evdev, código Windows con 0x100 si es extendida, tecla virtual de macOS)
TECLAS = {}


def _filas(txt, evdev, mac):
    for i, (c, m) in enumerate(zip(txt.split(), mac)):
        TECLAS[c] = (evdev + i, evdev + i, m)      # en el bloque principal, evdev y Windows usan los mismos números


_filas("Escape Digit1 Digit2 Digit3 Digit4 Digit5 Digit6 Digit7 Digit8 Digit9 Digit0 Minus Equal Backspace Tab", 1,
       (53, 18, 19, 20, 21, 23, 22, 26, 28, 25, 29, 27, 24, 51, 48))
_filas("KeyQ KeyW KeyE KeyR KeyT KeyY KeyU KeyI KeyO KeyP BracketLeft BracketRight Enter ControlLeft", 16,
       (12, 13, 14, 15, 17, 16, 32, 34, 31, 35, 33, 30, 36, 59))
_filas("KeyA KeyS KeyD KeyF KeyG KeyH KeyJ KeyK KeyL Semicolon Quote Backquote ShiftLeft Backslash", 30,
       (0, 1, 2, 3, 5, 4, 38, 40, 37, 41, 39, 50, 56, 42))
_filas("KeyZ KeyX KeyC KeyV KeyB KeyN KeyM Comma Period Slash ShiftRight NumpadMultiply AltLeft Space CapsLock", 44,
       (6, 7, 8, 9, 11, 45, 46, 43, 47, 44, 60, 67, 58, 49, 57))
_filas("F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 NumLock ScrollLock Numpad7 Numpad8 Numpad9 NumpadSubtract Numpad4 Numpad5 Numpad6 "
       "NumpadAdd Numpad1 Numpad2 Numpad3 Numpad0 NumpadDecimal", 59,
       (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 71, 107, 89, 91, 92, 78, 86, 87, 88, 69, 83, 84, 85, 82, 65))
TECLAS.update({
    "IntlBackslash": (86, 0x56, 10), "F11": (87, 0x57, 103), "F12": (88, 0x58, 111), "NumpadEnter": (96, 0x11C, 76),
    "ControlRight": (97, 0x11D, 62), "NumpadDivide": (98, 0x135, 75), "PrintScreen": (99, 0x137, 105),
    "AltRight": (100, 0x138, 61), "Home": (102, 0x147, 115), "ArrowUp": (103, 0x148, 126), "PageUp": (104, 0x149, 116),
    "ArrowLeft": (105, 0x14B, 123), "ArrowRight": (106, 0x14D, 124), "End": (107, 0x14F, 119),
    "ArrowDown": (108, 0x150, 125), "PageDown": (109, 0x151, 121), "Insert": (110, 0x152, 114),
    "Delete": (111, 0x153, 117), "MetaLeft": (125, 0x15B, 55), "MetaRight": (126, 0x15C, 54), "ContextMenu": (127, 0x15D, 110)})


# ---------------------------------------------------------------- la pantalla y los mandos de este PC
def _lib(nombre, archivo=""):
    return ctypes.CDLL(archivo or ctypes.util.find_library(nombre) or nombre)


class _X11:
    def __init__(self):
        self.x, self.tst = _lib("X11", "libX11.so.6"), _lib("Xtst", "libXtst.so.6")
        L, I, P = ctypes.c_ulong, ctypes.c_int, ctypes.c_void_p
        for f, res, args in ((self.x.XOpenDisplay, P, [ctypes.c_char_p]), (self.x.XDefaultRootWindow, L, [P]),
                             (self.x.XFlush, I, [P]), (self.x.XSync, I, [P, I]), (self.x.XCloseDisplay, I, [P]),
                             (self.x.XKeysymToKeycode, ctypes.c_ubyte, [P, L]),
                             (self.x.XkbKeycodeToKeysym, L, [P, ctypes.c_ubyte, I, I]),
                             (self.x.XDisplayKeycodes, I, [P, P, P]), (self.x.XFree, I, [P]),
                             (self.x.XGetKeyboardMapping, ctypes.POINTER(L), [P, ctypes.c_ubyte, I, P]),
                             (self.x.XChangeKeyboardMapping, I, [P, I, I, P, I]),
                             (self.x.XQueryPointer, I, [P, L] + [P] * 7),
                             (self.x.XDisplayWidth, I, [P, I]), (self.x.XDisplayHeight, I, [P, I]),
                             (self.tst.XTestFakeMotionEvent, I, [P, I, I, I, L]),
                             (self.tst.XTestFakeButtonEvent, I, [P, ctypes.c_uint, I, L]),
                             (self.tst.XTestFakeKeyEvent, I, [P, ctypes.c_uint, I, L])):
            f.restype, f.argtypes = res, args
        self.d = self.x.XOpenDisplay(None)
        if not self.d:
            raise OSError("No hay pantalla en este equipo.")
        self.raiz = self.x.XDefaultRootWindow(self.d)
        self.libre = self.puesta = 0

    def cerrar(self):
        if self.d:
            if self.puesta:
                self._asignar(0)
            self.x.XSync(self.d, 0)
            self.x.XCloseDisplay(self.d)
            self.d = None

    def pantallas(self):
        todo = [0, 0, self.x.XDisplayWidth(self.d, 0), self.x.XDisplayHeight(self.d, 0)]
        try:
            xin = _lib("Xinerama", "libXinerama.so.1")

            class S(ctypes.Structure):
                _fields_ = [("n", ctypes.c_int)] + [(k, ctypes.c_short) for k in "xywh"]
            xin.XineramaQueryScreens.restype, xin.XineramaQueryScreens.argtypes = ctypes.POINTER(S), [ctypes.c_void_p] * 2
            n = ctypes.c_int()
            r = xin.XineramaQueryScreens(self.d, ctypes.byref(n))
            out = [[r[i].x, r[i].y, r[i].w, r[i].h] for i in range(n.value)]
            if r:
                self.x.XFree(r)
        except (OSError, AttributeError):
            out = []
        return out or [todo]

    def cursor(self):
        L, I = ctypes.c_ulong, ctypes.c_int
        a, b, x, y, i, j, m = L(), L(), I(), I(), I(), I(), ctypes.c_uint()
        self.x.XQueryPointer(self.d, self.raiz, *map(ctypes.byref, (a, b, x, y, i, j, m)))
        return x.value, y.value

    def mover(self, x, y):
        self.tst.XTestFakeMotionEvent(self.d, -1, x, y, 0)

    def boton(self, n, abajo):
        self.tst.XTestFakeButtonEvent(self.d, (1, 2, 3, 8, 9)[n], abajo, 0)

    def rueda(self, dx, dy):
        for n, mas, menos in ((dy, 5, 4), (dx, 7, 6)):
            for _ in range(abs(n)):
                for abajo in (1, 0):
                    self.tst.XTestFakeButtonEvent(self.d, mas if n > 0 else menos, abajo, 0)

    def tecla(self, t, abajo):
        self.tst.XTestFakeKeyEvent(self.d, t[0] + 8, abajo, 0)

    def _pulsar(self, k, mayus=False):
        may = self.x.XKeysymToKeycode(self.d, 0xFFE1)
        orden = ([(may, 1)] if mayus else []) + [(k, 1), (k, 0)] + ([(may, 0)] if mayus else [])
        for c, abajo in orden:
            self.tst.XTestFakeKeyEvent(self.d, c, abajo, 0)

    def _asignar(self, sim):
        """Presta a una tecla sin uso un carácter que este teclado no tiene (como xdotool)."""
        if not self.libre:
            a, b, por = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            self.x.XDisplayKeycodes(self.d, ctypes.byref(a), ctypes.byref(b))
            n = b.value - a.value + 1
            m = self.x.XGetKeyboardMapping(self.d, a.value, n, ctypes.byref(por))
            for i in reversed(range(n)):
                if not any(m[i * por.value + j] for j in range(por.value)):
                    self.libre = a.value + i
                    break
            self.x.XFree(m)
            if not self.libre:
                return 0
        self.x.XChangeKeyboardMapping(self.d, self.libre, 2, (ctypes.c_ulong * 2)(sim, sim), 1)
        self.x.XSync(self.d, 0)
        self.puesta = sim
        return self.libre

    def texto(self, s):
        for c in s:
            o = ord(c)
            sim = {10: 0xFF0D, 9: 0xFF09}.get(o) or (o if 0x20 <= o < 0x7F or 0xA0 <= o < 0x100 else 0x01000000 | o)
            if o < 32 and o not in (9, 10):
                continue
            k = self.x.XKeysymToKeycode(self.d, sim)
            nivel = next((n for n in (0, 1) if k and self.x.XkbKeycodeToKeysym(self.d, k, 0, n) == sim), None)
            if nivel is None or k == self.libre:
                if self.puesta != sim:
                    if self.puesta:
                        self.x.XSync(self.d, 0)
                        time.sleep(0.03)          # que la app lea la anterior antes de cambiar el significado de la tecla
                    if not self._asignar(sim):
                        continue
                    time.sleep(0.03)
                k, nivel = self.libre, 0
            self._pulsar(k, nivel == 1)
        self.fin()

    def fin(self):
        self.x.XFlush(self.d)


class _Windows:
    def __init__(self):
        from ctypes import wintypes as w
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self._escala_real()

        class Raton(ctypes.Structure):
            _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("dato", w.DWORD), ("flags", w.DWORD), ("t", w.DWORD), ("x", ctypes.c_size_t)]

        class Tecla(ctypes.Structure):
            _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("t", w.DWORD), ("x", ctypes.c_size_t)]

        class U(ctypes.Union):
            _fields_ = [("m", Raton), ("k", Tecla)]

        class Entrada(ctypes.Structure):
            _fields_ = [("tipo", w.DWORD), ("u", U)]
        self.Raton, self.Tecla, self.U, self.Entrada, self.w = Raton, Tecla, U, Entrada, w
        self.u.SendInput.argtypes = [w.UINT, ctypes.c_void_p, ctypes.c_int]

    def _escala_real(self):
        try:   # píxeles de verdad en este hilo, aunque Windows amplíe la pantalla al 125 o 150 %
            self.u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            self.u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass   # Windows 8 o anterior

    def cerrar(self):
        pass

    def pantallas(self):
        self._escala_real()
        w, out = self.w, []
        tipo = ctypes.WINFUNCTYPE(ctypes.c_int, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)

        def cada(_m, _dc, r, _p):
            r = r.contents
            out.append([r.left, r.top, r.right - r.left, r.bottom - r.top])
            return 1
        self.u.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.c_void_p, tipo, w.LPARAM]
        self.u.EnumDisplayMonitors(None, None, tipo(cada), 0)
        return out or [[0, 0, self.u.GetSystemMetrics(0), self.u.GetSystemMetrics(1)]]

    def cursor(self):
        p = self.w.POINT()
        self.u.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def _manda(self, tipo, **u):
        e = self.Entrada(tipo, self.U(**u))
        self.u.SendInput(1, ctypes.byref(e), ctypes.sizeof(e))

    def mover(self, x, y):
        self._escala_real()
        x0, y0, an, al = (self.u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        self._manda(0, m=self.Raton(((x - x0) * 65536 + 32768) // max(1, an), ((y - y0) * 65536 + 32768) // max(1, al), 0, 0xC001, 0, 0))

    def boton(self, n, abajo):
        baja, sube, dato = ((2, 4, 0), (0x20, 0x40, 0), (8, 0x10, 0), (0x80, 0x100, 1), (0x80, 0x100, 2))[n]
        self._manda(0, m=self.Raton(0, 0, dato, baja if abajo else sube, 0, 0))

    def rueda(self, dx, dy):
        for v, f in ((-dy, 0x800), (dx, 0x1000)):
            if v:
                self._manda(0, m=self.Raton(0, 0, (v * 120) & 0xFFFFFFFF, f, 0, 0))

    def tecla(self, t, abajo):
        self._manda(1, k=self.Tecla(0, t[1] & 0xFF, 8 | (1 if t[1] & 0x100 else 0) | (0 if abajo else 2), 0, 0))

    def texto(self, s):
        for c in s:
            if c in "\n\t":
                for a in (1, 0):
                    self.tecla(TECLAS["Enter" if c == "\n" else "Tab"], a)
                continue
            b = c.encode("utf-16-le")
            for f in (4, 6):
                for i in range(0, len(b), 2):
                    self._manda(1, k=self.Tecla(0, int.from_bytes(b[i:i + 2], "little"), f, 0, 0))

    def fin(self):
        pass


class _Mac:   # [sin probar] en un Mac de verdad. macOS pide dos permisos: Grabación de pantalla y Accesibilidad
    def __init__(self):
        class Punto(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class Marco(ctypes.Structure):
            _fields_ = [("o", Punto), ("t", Punto)]
        self.Punto = Punto
        g = self.g = _lib("ApplicationServices", "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        P, I, U = ctypes.c_void_p, ctypes.c_int32, ctypes.c_uint32
        for f, res, args in ((g.CGMainDisplayID, U, []), (g.CGDisplayBounds, Marco, [U]), (g.CGEventCreate, P, [P]),
                             (g.CGEventGetLocation, Punto, [P]), (g.CGEventPost, None, [U, P]), (g.CFRelease, None, [P]),
                             (g.CGEventCreateMouseEvent, P, [P, U, Punto, U]),
                             (g.CGEventCreateKeyboardEvent, P, [P, ctypes.c_uint16, ctypes.c_bool]),
                             (g.CGEventKeyboardSetUnicodeString, None, [P, ctypes.c_ulong, P]),
                             (g.CGEventSetIntegerValueField, None, [P, U, ctypes.c_int64]),
                             (g.CGEventCreateScrollWheelEvent, P, [P, U, U, I, I])):
            f.restype, f.argtypes = res, args
        self.pos, self.bajo, self.clic = Punto(0, 0), None, (0, 0, 0, 0)

    def cerrar(self):
        pass

    def pantallas(self):
        m = self.g.CGDisplayBounds(self.g.CGMainDisplayID())
        return [[int(m.o.x), int(m.o.y), int(m.t.x), int(m.t.y)]]

    def cursor(self):
        e = self.g.CGEventCreate(None)
        p = self.g.CGEventGetLocation(e)
        self.g.CFRelease(e)
        return int(p.x), int(p.y)

    def _manda(self, e):
        if e:
            self.g.CGEventPost(0, e)
            self.g.CFRelease(e)

    def mover(self, x, y):
        self.pos = self.Punto(x, y)
        self._manda(self.g.CGEventCreateMouseEvent(None, {None: 5, 0: 6, 2: 7}.get(self.bajo, 27), self.pos, self.bajo or 0))

    def boton(self, n, abajo):
        cg = {0: 0, 1: 2, 2: 1}.get(n, n)
        tipo = {0: (2, 1), 2: (4, 3)}.get(n, (26, 25))[abajo]
        if abajo:   # macOS no cuenta solo el doble clic: hay que decírselo
            t, x, y, k = self.clic
            seguido = time.time() - t < 0.45 and abs(self.pos.x - x) < 5 and abs(self.pos.y - y) < 5
            self.clic = (time.time(), self.pos.x, self.pos.y, k + 1 if seguido else 1)
        self.bajo = n if abajo else None
        e = self.g.CGEventCreateMouseEvent(None, tipo, self.pos, cg)
        self.g.CGEventSetIntegerValueField(e, 1, self.clic[3])
        self._manda(e)

    def rueda(self, dx, dy):
        self._manda(self.g.CGEventCreateScrollWheelEvent(None, 1, 2, -dy * 3, -dx * 3))

    def tecla(self, t, abajo):
        self._manda(self.g.CGEventCreateKeyboardEvent(None, t[2], bool(abajo)))

    def texto(self, s):
        for c in s:
            if c in "\n\t":
                for a in (1, 0):
                    self.tecla(TECLAS["Enter" if c == "\n" else "Tab"], a)
                continue
            b = c.encode("utf-16-le")
            for abajo in (True, False):
                e = self.g.CGEventCreateKeyboardEvent(None, 0, abajo)
                self.g.CGEventKeyboardSetUnicodeString(e, len(b) // 2, b)
                self._manda(e)

    def fin(self):
        pass


def mandos():
    return _Windows() if WIN else _Mac() if MAC else _X11()


def impedimento():
    """Por qué no se puede ver la pantalla de este PC desde fuera, o "" si se puede."""
    try:
        from PIL import ImageGrab, features
    except ImportError:
        return "Falta la pieza que captura la pantalla (Pillow). Cierra Nidus y ábrelo con su lanzador: la instala solo."
    if WIN or MAC:
        return ""
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" or (os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY")):
        return "Esta sesión usa Wayland, que no deja que otra app vea la pantalla. Cierra la sesión y, al entrar, elige «Xorg» o «X11»."
    if not os.environ.get("DISPLAY"):
        return "Este equipo no tiene pantalla abierta."
    if not features.check("xcb"):
        return "La pieza que captura la pantalla (Pillow) no sirve para este sistema."
    try:
        _lib("Xtst", "libXtst.so.6")
    except OSError:
        return "Falta la biblioteca libXtst (paquete libxtst6)."
    return ""


def capturar(p):
    from PIL import ImageGrab
    x, y, an, al = p
    if MAC:
        return ImageGrab.grab().convert("RGB")
    if WIN:
        return ImageGrab.grab(bbox=(x, y, x + an, y + al), all_screens=True).convert("RGB")
    return ImageGrab.grab(bbox=(x, y, x + an, y + al), xdisplay="").convert("RGB")


def cambios(antes, ahora):
    """Zonas distintas entre dos capturas, como (x, y, x2, y2), juntando las vecinas de cada fila."""
    out = []
    for y in range(0, ahora.height, CUADRO):
        y2, abierta = min(y + CUADRO, ahora.height), None
        fila = (0, y, ahora.width, y2)
        if antes is not None and antes.crop(fila).tobytes() == ahora.crop(fila).tobytes():
            continue       # lo normal: casi toda la pantalla sigue igual
        for x in range(0, ahora.width, CUADRO):
            c = (x, y, min(x + CUADRO, ahora.width), y2)
            if antes is None or antes.crop(c).tobytes() != ahora.crop(c).tobytes():
                abierta = (abierta[0], y, c[2], y2) if abierta else c
            elif abierta:
                out.append(abierta)
                abierta = None
        if abierta:
            out.append(abierta)
    return out


def empaquetar(n, im, zonas, calidad, sub):
    """Un cuadro: número, tamaño de la imagen y cada zona con su JPEG. Si no cabe en una trama, baja la calidad."""
    while len(b := _empaquetar(n, im, zonas, calidad, sub)) > canal.MAX_BIN and calidad > 20:
        calidad, sub = calidad - 25, 2
    return b


def _empaquetar(n, im, zonas, calidad, sub):
    partes = [struct.pack(">IHHH", n, im.width, im.height, len(zonas))]
    for z in zonas:
        b = io.BytesIO()
        im.crop(z).save(b, "JPEG", quality=calidad, subsampling=sub)
        partes += [struct.pack(">HHHHI", z[0], z[1], z[2] - z[0], z[3] - z[1], b.tell()), b.getvalue()]
    return b"".join(partes)


# ---------------------------------------------------------------- portapapeles (solo texto, y solo cuando se pide con un botón)
def _programa_porta(leer):
    if MAC:
        return ["pbpaste"] if leer else ["pbcopy"]
    for prog, l, e in (("xclip", ["-selection", "clipboard", "-o"], ["-selection", "clipboard"]), ("xsel", ["-b", "-o"], ["-b", "-i"])):
        if shutil.which(prog):
            return [prog] + (l if leer else e)
    return None


def _porta_windows(texto=None):
    from ctypes import wintypes as w
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    P = ctypes.c_void_p
    for f, res, args in ((k.GlobalAlloc, P, [w.UINT, ctypes.c_size_t]), (k.GlobalLock, P, [P]), (k.GlobalUnlock, w.BOOL, [P]),
                         (k.GlobalSize, ctypes.c_size_t, [P]), (u.OpenClipboard, w.BOOL, [w.HWND]),
                         (u.GetClipboardData, P, [w.UINT]), (u.SetClipboardData, P, [w.UINT, P])):
        f.restype, f.argtypes = res, args
    for _ in range(10):
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)       # otra app lo tiene abierto un instante
    else:
        raise OSError("El portapapeles está ocupado.")
    try:
        if texto is None:
            h = u.GetClipboardData(13)
            p = h and k.GlobalLock(h)
            if not p:
                return ""
            try:
                return ctypes.string_at(p, k.GlobalSize(h)).decode("utf-16-le", "replace").split("\0")[0]
            finally:
                k.GlobalUnlock(h)
        b = (texto + "\0").encode("utf-16-le", "replace")
        h = k.GlobalAlloc(2, len(b))
        ctypes.memmove(k.GlobalLock(h), b, len(b))
        k.GlobalUnlock(h)
        u.EmptyClipboard()
        u.SetClipboardData(13, h)
        return ""
    finally:
        u.CloseClipboard()


def portapapeles(texto=None):
    """Lee el texto copiado en este PC o, con `texto`, lo pone."""
    if WIN:
        return _porta_windows(texto)[:60000]
    prog = _programa_porta(texto is None)
    if not prog:
        raise OSError("Para usar el portapapeles instala «xclip» en ese PC.")
    try:
        if texto is None:
            return subprocess.run(prog, capture_output=True, timeout=5).stdout.decode("utf-8", "replace")[:60000]
        subprocess.run(prog, input=texto.encode("utf-8", "replace"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except subprocess.SubprocessError:
        raise OSError("El portapapeles no contesta.") from None
    return ""


# ---------------------------------------------------------------- quien deja entrar
class Sesion:
    """Alguien de fuera viendo este PC."""

    def __init__(self, c, nombre, controla):
        self.c, self.nombre, self.controla, self.desde = c, nombre, controla, time.time()
        self.mando = mandos()
        self.pantallas = self.mando.pantallas()
        self.cual, self.calidad, self.entero = 0, "normal", True
        self.sin_confirmar, self.paso = 0, threading.Condition()
        self.teclas, self.botones = set(), set()

    def marco(self):
        if self.cual < 0 and len(self.pantallas) > 1:      # todas juntas
            x, y = min(p[0] for p in self.pantallas), min(p[1] for p in self.pantallas)
            return [x, y, max(p[0] + p[2] for p in self.pantallas) - x, max(p[1] + p[3] for p in self.pantallas) - y]
        return self.pantallas[max(0, min(self.cual, len(self.pantallas) - 1))]

    def emitir(self):
        """Captura, envía solo lo que cambió y, cuando la imagen se queda quieta, la repasa con calidad alta."""
        ojo, antes, borrosas, n, quieto, raton, ultimo = None, None, set(), 0, 0, None, None
        try:
            ojo = mandos()
            while self.c.abierto:
                with self.paso:
                    if not self.paso.wait_for(lambda: self.sin_confirmar < EN_VUELO or not self.c.abierto, 60):
                        break           # un minuto sin confirmar nada: al otro lado no hay nadie mirando
                    if not self.c.abierto:
                        break
                    entero, self.entero, marco = self.entero, False, self.marco()
                    escala, calidad, sub = CALIDADES[self.calidad]
                t = time.time()
                im = capturar(marco)
                if escala < 1:
                    im = im.resize((max(1, int(im.width * escala)), max(1, int(im.height * escala))), 2)
                if entero or antes is None or antes.size != im.size:
                    antes, borrosas = None, set()
                zonas = cambios(antes, im)
                if zonas:
                    quieto = t
                    if calidad < 80:
                        borrosas |= set(zonas)
                        if len(borrosas) > 60:
                            borrosas = {(0, 0, im.width, im.height)}
                elif borrosas and t - quieto > 0.6:
                    zonas, calidad, sub, borrosas = sorted(borrosas), 90, 0, set()
                if zonas:
                    n += 1
                    with self.paso:
                        self.sin_confirmar += 1
                    self.c.enviar(empaquetar(n, im, zonas, calidad, sub))
                    antes = im
                x, y = ojo.cursor()
                pos = [round((x - marco[0]) * 65535 / marco[2]), round((y - marco[1]) * 65535 / marco[3])]
                if pos != raton:
                    raton = pos
                    self.c.enviar({"t": "raton", "p": pos})
                if (hay := ojo.pantallas()) != self.pantallas and hay != ultimo:     # conectaron o quitaron un monitor
                    ultimo = self.pantallas = hay
                    self.entero = True
                    self.c.enviar({"t": "pantallas", "l": hay})
                time.sleep(max(0.004, (0.033 if t - quieto < 2 else 0.12) - (time.time() - t)))
        except Exception as e:  # noqa: BLE001 — pase lo que pase aquí, la sesión se cierra y los mandos se sueltan
            if self.c.abierto:
                sistema.registrar("escritorio", e)
                try:
                    self.c.enviar({"error": "Ese PC no deja capturar su pantalla ahora mismo."})
                except (OSError, ValueError):
                    pass
        finally:
            self.c.cerrar()
            if ojo:
                ojo.cerrar()

    def mandar(self, lista):
        if not self.controla or not isinstance(lista, list):
            return
        m = self.mando
        for o in lista[:200]:
            if not self.c.abierto:      # «Cortar» vale ya, no cuando se acabe lo que venía en camino
                return
            if not isinstance(o, list) or not o:
                continue
            que, d = o[0], o[1:]
            if que == "x" and len(d) == 1 and isinstance(d[0], str):
                self.soltar()          # nada de Ctrl o Alt pulsados mientras se escribe
                for i in range(0, min(len(d[0]), 4000), 8):
                    if not self.c.abierto:
                        return
                    m.texto(d[0][i:min(i + 8, 4000)])
                continue
            if que == "k" and len(d) == 2 and isinstance(d[0], str) and d[0] in TECLAS:
                m.tecla(TECLAS[d[0]], 1 if d[1] else 0)
                (self.teclas.add if d[1] else self.teclas.discard)(d[0])
                continue
            if len(d) != 2 or not all(isinstance(v, (int, float)) and abs(v) < 1e6 for v in d):
                continue
            a, b = int(d[0]), int(d[1])
            if que == "m":
                x, y, an, al = self.marco()
                m.mover(x + max(0, min(an - 1, a * an // 65536)), y + max(0, min(al - 1, b * al // 65536)))
            elif que == "b" and 0 <= a <= 4:
                m.boton(a, 1 if b else 0)
                (self.botones.add if b else self.botones.discard)(a)
            elif que == "r":
                m.rueda(max(-20, min(20, a)), max(-20, min(20, b)))
        m.fin()

    def soltar(self):
        """Ninguna tecla ni botón se queda pulsado al irse, al perder la ventana o al escribir."""
        for t in list(self.teclas):
            self.mando.tecla(TECLAS[t], 0)
        for b in list(self.botones):
            self.mando.boton(b, 0)
        self.teclas.clear()
        self.botones.clear()
        self.mando.fin()

    def atender(self):
        threading.Thread(target=self.emitir, daemon=True).start()
        try:
            while True:
                d = self.c.recibir()
                if not isinstance(d, dict):
                    continue
                t = d.get("t")
                if t == "e":
                    self.mandar(d.get("l"))
                elif t == "ok":
                    with self.paso:
                        self.sin_confirmar = max(0, self.sin_confirmar - 1)
                        self.paso.notify_all()
                elif t == "soltar":
                    self.soltar()
                elif t == "ver":
                    with self.paso:
                        if d.get("calidad") in CALIDADES:
                            self.calidad = d["calidad"]
                        if type(d.get("pantalla")) is int:
                            self.cual = max(-1, min(len(self.pantallas) - 1, d["pantalla"]))
                        self.entero = True
                elif t in ("poner", "dame") and self.controla:
                    try:
                        if t == "dame":
                            self.c.enviar({"t": "copiado", "s": portapapeles()})
                        else:
                            portapapeles(str(d.get("s", ""))[:60000])
                            self.c.enviar({"t": "puesto"})
                    except OSError as e:
                        self.c.enviar({"t": "aviso", "s": str(e)})
        finally:
            self.c.cerrar()
            with self.paso:
                self.paso.notify_all()
            self.soltar()
            self.mando.cerrar()


def clave_movil(quien):
    """Con qué clave se presenta un móvil vinculado ante el escritorio de este PC."""
    return hashlib.sha256(b"nidus-movil|" + quien.encode()).hexdigest()


class Visor:
    """Este PC mirando a otro (o un móvil mirando a través de él). Lo que llega se reenvía a la ventana por `flujo()`."""

    def __init__(self, nombre, clave, movil=""):
        self.id, self.nombre, self.clave, self.movil = secrets.token_hex(8), nombre, clave, movil
        self.cola, self.c, self.fin = queue.Queue(maxsize=6), None, False
        self.visto, self.leyendo, self.pedido = time.time(), False, False

    def meter(self, d):
        while not self.fin:
            try:
                return self.cola.put(d, timeout=1)
            except queue.Full:                  # la ventana no lee: se frena la red, no se llena la memoria
                if time.time() - self.visto > 20:
                    self.cerrar()

    def cerrar(self):
        self.fin = True
        if self.c:
            self.c.cerrar()

    def flujo(self):
        """Trozos para la ventana: tamaño (4 bytes), tipo (0 = JSON, 1 = imagen) y contenido."""
        self.leyendo = True
        try:
            while True:
                try:
                    d = self.cola.get(timeout=5)
                except queue.Empty:
                    if self.fin:
                        return
                    d = {"t": "."}
                self.visto = time.time()
                cuerpo = json.dumps(d).encode() if isinstance(d, dict) else d
                yield struct.pack(">IB", len(cuerpo), not isinstance(d, dict)) + cuerpo
                if isinstance(d, dict) and (d.get("error") or d.get("t") == "fin"):
                    return
        finally:
            self.cerrar()


class Escritorio:
    def __init__(self, cfg, guardar, chat, puerta, conecta):
        self.cfg, self.guardar, self.chat, self.conecta = cfg, guardar, chat, conecta
        self.lock = threading.RLock()
        self.sesion = self.pendiente = self._reg = None
        self.fallos, self.visores = {}, {}
        self.entrando = set()                   # canales que ya llamaron y aún no han entrado
        self.avisar = lambda: None              # nidus.py: abrir la ventana cuando alguien pide entrar
        self.moviles = lambda clave: ""         # movil.py: nombre del móvil vinculado que se presenta con esa clave
        self._impide = (0, "")
        self.nueva_clave()
        puerta.servicios["escritorio"] = (self._admite, self._atender)

    # ---------- la clave
    def nueva_clave(self):
        c = "".join(secrets.choice(LETRAS) for _ in range(9))
        with self.lock:
            self.clave, self._reg = f"{c[:3]}-{c[3:6]}-{c[6:]}", None
            self._echar_a_quien_entra()

    def otra_clave(self):
        with self.lock:
            self._sin_nadie_dentro()
            self.nueva_clave()

    def _echar_a_quien_entra(self):
        """Cambió la clave o un permiso: quien estaba entrando con lo de antes, que empiece de nuevo."""
        for c in list(self.entrando):
            c.cerrar()

    def _registro(self):
        with self.lock:
            if self.cfg.get("fija"):
                return dict(self.cfg["fija"])
            if not self._reg:
                self._reg = canal.pake_registro(self.clave.replace("-", ""))
            return self._reg

    def fijar_clave(self, clave):
        """La clave propia (o "" para volver a la aleatoria). Se guarda solo lo justo para comprobarla, no la clave."""
        self._sin_nadie_dentro()
        clave = clave.strip()
        if clave and len(clave) < 10:
            raise ValueError("Pon al menos 10 caracteres. Una frase corta es fácil de recordar y difícil de adivinar.")
        if clave and len(set(clave.lower())) < 5:
            raise ValueError("Esa clave se adivina enseguida. Mezcla más letras o números.")
        reg = canal.pake_registro(clave) if clave else {}
        with self.lock:
            self._sin_nadie_dentro()             # otra vez: preparar la clave tarda
            self.cfg["fija"] = reg
            if not reg:
                self.cfg["sin_nadie"] = False    # sin clave propia no hay forma de entrar sin nadie delante
            self._echar_a_quien_entra()
        self.guardar()

    # ---------- intentos
    def _conocido(self, clave):
        """Nombre de esa persona aceptada en el chat o de ese móvil vinculado; "" si no se conoce."""
        p = self.chat.persona(clave)
        return self.chat.nombre(p) if p and p["estado"] == "ok" else self.moviles(clave)

    def _cubo(self, clave):
        """Los desconocidos comparten contador (cambiar de identidad no da más intentos); a los conocidos no les afecta."""
        return clave if self._conocido(clave) else ""

    def _espera(self, cubo):
        n, cuando = self.fallos.get(cubo, (0, 0))
        return max(0, cuando + min(3600, 30 * 2 ** (n - 5)) - time.time()) if n >= 5 else 0

    def _admite(self, clave):
        p = self.chat.persona(clave)
        if not self.cfg.get("activo") or (p and p["estado"] == "bloqueado"):
            return "Ese PC no tiene encendido el escritorio remoto."
        if self.impedimento():
            return "Ese PC no puede compartir su pantalla."
        if self.sesion or self.pendiente:
            return "Ya hay otra persona conectada a ese PC."
        s = self._espera(self._cubo(clave))
        return f"Demasiados intentos. Prueba dentro de {int(s // 60) + 1} min." if s else ""

    def impedimento(self):
        if time.time() - self._impide[0] > 60:
            self._impide = (time.time(), impedimento())
        return self._impide[1]

    # ---------- alguien entra
    def _atender(self, c):
        cubo = self._cubo(c.clave)
        with self.lock:                          # se cuenta antes de comprobar: probar muchas a la vez no da ventaja
            if self._espera(cubo):
                return c.enviar({"error": "Demasiados intentos. Espera un poco."})
            self.fallos[cubo] = (self.fallos.get(cubo, (0, 0))[0] + 1, time.time())
            self.entrando.add(c)
        plazo = threading.Timer(PLAZO_SALUDO, c.cerrar)      # los latidos no cuentan: con la clave puesta no se espera callado
        plazo.daemon = True
        plazo.start()
        try:
            reg = self._registro()
            if not canal.pake_comprobar(c, reg, (bytes.fromhex(c.clave), self.conecta.clave)):
                return c.enviar({"error": "Clave incorrecta."})
            self.fallos.pop(cubo, None)
            d = canal.mensaje(c)
            plazo.cancel()
            quiere = bool(d.get("control")) and bool(self.cfg.get("control", True))
            nombre = self._conocido(c.clave) or ("".join(x for x in str(d.get("nombre", "")) if x.isprintable()).strip()[:40] or "Alguien")
            c.latir()
            solo = self._sin_preguntar(cubo)
            permiso = ("control" if quiere else "ver") if solo else self._preguntar(c, nombre, bool(cubo), quiere)
            if permiso not in ("control", "ver"):
                return c.enviar({"error": "No han aceptado la conexión."})
            no = ""
            with self.lock:                      # desde que puso la clave hasta ahora ha podido cambiar todo: se mira otra vez
                p = self.chat.persona(c.clave)
                if self.sesion:
                    no = "Ya hay otra persona conectada a ese PC."
                elif (not c.abierto or not self.cfg.get("activo") or p and p["estado"] == "bloqueado" or cubo and self._cubo(c.clave) != cubo
                      or self._registro() != reg or solo and not self._sin_preguntar(cubo)):
                    no = "Ese PC ha cambiado sus permisos. Vuelve a conectar."
                else:
                    s = self.sesion = Sesion(c, nombre, quiere and permiso == "control" and bool(self.cfg.get("control", True)))
            if no:
                return c.enviar({"error": no})
        finally:
            plazo.cancel()
            with self.lock:
                self.entrando.discard(c)
        try:
            c.enviar({"t": "listo", "control": s.controla, "pantallas": s.pantallas, "sistema": sys.platform})
            sistema.notificar("Escritorio remoto", f"{nombre} está manejando este PC. Puedes cortarlo en Nidus." if s.controla else
                              f"{nombre} está viendo este PC. Puedes cortarlo en Nidus.")
            s.atender()
        finally:
            with self.lock:
                if not self.cfg.get("fija"):
                    self.nueva_clave()           # la aleatoria vale para una sola visita; se cambia antes de volver a admitir a nadie
                self.sesion = None
                self.cfg["accesos"] = ([{"nombre": nombre, "clave": c.clave, "desde": int(s.desde), "hasta": int(time.time()),
                                         "control": s.controla}] + self.cfg.get("accesos", []))[:ACCESOS]
            self.guardar()
            sistema.notificar("Escritorio remoto", f"{nombre} ya no está conectado a este PC.")

    def _sin_preguntar(self, cubo):
        return bool(cubo and self.cfg.get("sin_nadie") and self.cfg.get("fija"))

    def _preguntar(self, c, nombre, conocido, control):
        p = {"id": secrets.token_hex(8), "nombre": nombre, "conocido": conocido, "control": control, "hasta": time.time() + ESPERA_ACEPTAR,
             "listo": threading.Event(), "permiso": "no"}
        with self.lock:
            if self.pendiente or self.sesion:
                return "no"
            self.pendiente = p
        try:
            c.enviar({"t": "espera"})
            sistema.notificar("Escritorio remoto", f"{nombre} quiere manejar este PC. Ábrelo en Nidus para decidir." if control else
                              f"{nombre} quiere ver este PC. Ábrelo en Nidus para decidir.")
            self.avisar()
            while not p["listo"].wait(0.5) and time.time() < p["hasta"]:
                if not c.abierto:
                    return "no"
            return p["permiso"] if c.abierto else "no"
        finally:
            self.pendiente = None

    def responder(self, quien, permiso):
        p = self.pendiente
        if not p or p["id"] != quien:
            raise ValueError("Esa petición ya no está.")
        p["permiso"] = permiso if permiso in ("control", "ver") else "no"
        p["listo"].set()

    def cortar(self):
        s = self.sesion
        if s:
            s.c.cerrar()

    def expulsar(self, clave):
        """Bloqueado o quitado del chat: fuera también de aquí, en los dos sentidos."""
        with self.lock:
            for c in [self.sesion and self.sesion.c, *self.entrando]:
                if c and c.clave == clave:
                    c.cerrar()
        for v in list(self.visores.values()):
            if v.clave == clave:
                v.cerrar()

    def expulsar_movil(self, quien):
        """Móvil quitado: se corta lo que esté mirando, sea este PC u otro."""
        for v in list(self.visores.values()):
            if v.movil == quien:
                v.cerrar()

    def _sin_nadie_dentro(self):
        if self.sesion:      # quien está dentro maneja el ratón: que no pueda abrirse la puerta para volver
            raise ValueError("Hay alguien conectado a este PC. Corta la conexión antes de cambiar esto.")

    def ajustes(self, b):
        if b.get("activo") and self.impedimento():
            raise ValueError(self.impedimento())
        if b.get("sin_nadie") and not self.cfg.get("fija"):
            raise ValueError("Para entrar sin nadie delante, pon antes una clave propia.")
        with self.lock:
            self._sin_nadie_dentro()
            for k in ("activo", "sin_nadie", "control"):
                if k in b:
                    self.cfg[k] = bool(b[k])
            self._echar_a_quien_entra()
        self.guardar()

    # ---------- entrar en otro
    def conectar(self, clave, contra, control=True, movil=None):
        """`movil`: el móvil vinculado que lo pide (movil.py). Con la clave «pc» mira este mismo PC."""
        p = None if movil and clave == ESTE_PC else self.chat.persona(clave)
        if p is None and not (movil and clave == ESTE_PC) or p and p["estado"] != "ok":
            raise ValueError("Esa persona no está en tu chat.")
        contra = contra.strip()
        if not contra:
            raise ValueError("Escribe la clave que se ve en el otro PC.")
        if sum(not v.fin for v in self.visores.values()) >= 4:
            raise ValueError("Ya tienes cuatro PC abiertos.")
        self.visores = {k: v for k, v in self.visores.items() if not v.fin}
        v = Visor(self.chat.nombre(p) if p else self.chat.ls.cfg["alias"], clave, movil["id"] if movil else "")
        self.visores[v.id] = v
        threading.Thread(target=self._ver, args=(v, p and dict(p), contra, control), daemon=True).start()
        return {"id": v.id, "nombre": v.nombre}

    def _ver(self, v, p, contra, control):
        try:
            v.c = c = self.chat.conectar(p, "escritorio") if p else self._entrar_aqui(clave_movil(v.movil))
            yo, suya = (self.conecta.clave, bytes.fromhex(p["clave"])) if p else (bytes.fromhex(clave_movil(v.movil)), self.conecta.clave)
            if v.fin:
                return c.cerrar()
            # la aleatoria se dicta con guiones o sin ellos; la propia, tal cual
            sin = contra.replace("-", "").replace(" ", "").lower()
            canal.pake_entrar(c, sin if len(sin) == 9 and all(x in LETRAS for x in sin) else contra, (yo, suya))
            c.enviar({"control": bool(control), "nombre": self.chat.ls.cfg["alias"]})
            c.latir()
            while not v.fin:
                d = c.recibir()
                if isinstance(d, dict) and d.get("t") == "copiado":
                    if not v.pedido:         # solo si lo pidió el usuario con «Traer lo copiado»: nadie más toca su portapapeles
                        continue
                    v.pedido = False
                    if v.movil:              # el portapapeles que cuenta es el del móvil: se lo enseña su página
                        v.meter({"t": "copiado", "s": str(d.get("s", ""))[:60000]})
                        continue
                    try:
                        portapapeles(str(d.get("s", ""))[:60000])
                        d = {"t": "aviso", "s": "Copiado: ya puedes pegarlo aquí."}
                    except OSError as e:
                        d = {"t": "aviso", "s": str(e)}
                v.meter(idiomas.salida(d) if d is not None else d)
                if isinstance(d, dict) and d.get("error"):
                    break
        except (OSError, ValueError) as e:
            v.meter({"error": idiomas.t(str(e) if isinstance(e, ValueError) else "Se cortó la conexión.")})
        finally:
            if v.c:
                v.c.cerrar()

    def _entrar_aqui(self, quien):
        """El móvil pasa por la misma puerta que cualquiera: encendido, clave, tope de intentos y aceptar en el PC."""
        no = self._admite(quien)
        if no:
            raise ValueError(no.replace("Ese PC", "Este PC").replace("a ese PC", "a este PC"))
        dentro, puerta = canal.tubo(quien, self.conecta.clave.hex())

        def atender():
            try:
                self._atender(puerta)
            except (OSError, ValueError):
                pass        # se fue
            finally:
                puerta.cerrar()
        threading.Thread(target=atender, daemon=True).start()
        return dentro

    def _visor(self, quien):
        v = self.visores.get(quien)
        if not v or v.fin:
            raise ValueError("Esa conexión ya no está abierta.")
        return v

    def orden(self, b):
        v = self._visor(b.get("id"))
        c = v.c
        if not c:
            return
        for d in b.get("l") or []:
            if d.get("t") == "pegar":
                d = {"t": "poner", "s": str(d.get("s", ""))[:60000] if v.movil else portapapeles()}
            v.pedido = v.pedido or d.get("t") == "dame"
            c.enviar({k: d[k] for k in ("t", "l", "s", "calidad", "pantalla") if k in d})

    def flujo(self, quien):
        v = self._visor(quien)
        if v.leyendo:
            raise ValueError("Esa conexión ya se está viendo.")
        return v.flujo()

    def cerrar_visor(self, quien):
        v = self.visores.pop(quien, None)
        if v:
            v.cerrar()

    def detener(self):
        with self.lock:
            self._echar_a_quien_entra()
        self.cortar()
        for v in list(self.visores.values()):
            v.cerrar()

    def estado(self):
        s, p, c = self.sesion, self.pendiente, self.cfg
        return {"impide": self.impedimento(), "activo": bool(c.get("activo")), "fija": bool(c.get("fija")), "clave": "" if c.get("fija") else self.clave,
                "sin_nadie": bool(c.get("sin_nadie")), "control": bool(c.get("control", True)), "accesos": c.get("accesos", [])[:10],
                "sesion": s and {"nombre": s.nombre, "control": s.controla, "desde": int(s.desde)},
                "pendiente": p and {k: p[k] for k in ("id", "nombre", "conocido", "control")}}
