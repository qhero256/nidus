"""Nidus · Bluetooth como camino de reserva del chat cuando no hay red (RFCOMM, sin dependencias).

Solo entre equipos ya emparejados en el sistema. Lo que pasa por aquí va dentro del mismo canal cifrado (canal.py), así que
no se fía del cifrado de Bluetooth. Linux y Windows; en macOS, Python no trae sockets Bluetooth.
"""
import re
import shutil
import socket
import subprocess
import threading

import sistema

CANAL = 22   # fijo: así no hace falta anunciar el servicio (SDP)
MAC = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")


def disponible():
    return hasattr(socket, "AF_BLUETOOTH") and hasattr(socket, "BTPROTO_RFCOMM") and (sistema.WIN or bool(shutil.which("bluetoothctl")))


def _salida(orden):
    try:
        return subprocess.run(orden, capture_output=True, text=True, errors="replace", timeout=15, stdin=subprocess.DEVNULL,
                              creationflags=sistema.FLAGS_HIJO).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _powershell(guion):
    return _salida(["powershell", "-NoProfile", "-NonInteractive", "-Command", guion])


def _dos_puntos(h):
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)).upper()


def emparejados():
    """[{mac, nombre}] de los equipos emparejados en el sistema."""
    if not disponible():
        return []
    if sistema.WIN:
        texto = _powershell("Get-PnpDevice -Class Bluetooth | Where-Object InstanceId -like 'BTHENUM\\DEV_*' | "
                            "ForEach-Object { $_.InstanceId + '|' + $_.FriendlyName }")
        pares = [(_dos_puntos(m.group(1)), m.group(2).strip()) for m in re.finditer(r"DEV_([0-9A-Fa-f]{12})\S*\|(.*)", texto)]
    else:
        texto = _salida(["bluetoothctl", "devices", "Paired"])
        if "Device " not in texto:   # BlueZ anterior a la 5.65
            texto = _salida(["bluetoothctl", "paired-devices"])
        pares = re.findall(r"Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (.*)", texto)
    return [{"mac": m, "nombre": n[:60]} for m, n in dict(pares).items()]


def propia():
    """La dirección de este equipo: se le da a tus contactos para que te encuentren cuando no haya red."""
    if not disponible():
        return ""
    if sistema.WIN:
        m = re.search(r"((?:[0-9A-F]{2}-){5}[0-9A-F]{2})", _powershell(
            "(Get-NetAdapter -Physical | Where-Object PhysicalMediaType -like '*luetooth*').MacAddress"))
        return m.group(1).replace("-", ":") if m else ""
    m = MAC.search(_salida(["bluetoothctl", "list"]))
    return m.group(0) if m else ""


def marcar(mac, espera=12):
    if not disponible():
        raise OSError("Este equipo no tiene Bluetooth disponible para Nidus.")
    s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    try:
        s.settimeout(espera)
        s.connect((mac, CANAL))
        return s
    except BaseException:
        s.close()
        raise


class Escucha:
    """Atiende llamadas Bluetooth mientras esté activada. Si el adaptador se apaga, lo reintenta."""

    def __init__(self, puerta):
        self.puerta, self.activa, self.error, self._sock = puerta, False, "", None
        self._parar = threading.Event()

    def fijar(self, si):
        if si and not self.activa:
            self.activa, self._parar = True, threading.Event()      # uno por arranque: el hilo anterior no revive
            threading.Thread(target=self._bucle, args=(self._parar,), daemon=True).start()
        elif not si and self.activa:
            self.activa = False
            self._parar.set()
            if self._sock:
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)      # cerrar no despierta a quien espera una llamada
                except OSError:
                    pass
                self._sock.close()

    def _bucle(self, parar):
        while not parar.is_set():
            try:
                with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM) as s:
                    s.bind(("00:00:00:00:00:00", CANAL))   # cualquier adaptador
                    s.listen(2)
                    self._sock, self.error = s, ""
                    while not parar.is_set():
                        c, dir_ = s.accept()
                        if str(dir_[0]).upper() in {e["mac"] for e in emparejados()}:
                            threading.Thread(target=self._uno, args=(c,), daemon=True).start()
                        else:
                            c.close()
            except (OSError, AttributeError) as e:
                if parar.is_set():
                    return
                self.error = f"Bluetooth no responde (¿está encendido?): {e}"
                parar.wait(60)

    def _uno(self, c):
        with c:
            self.puerta.atender(c, "bluetooth")
