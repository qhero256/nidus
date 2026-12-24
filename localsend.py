"""Nidus · enviar y recibir archivos en la red local, compatible con LocalSend (protocolo v2).

Descubrimiento: multicast UDP 224.0.0.167:53317 · API HTTPS en el puerto 53317.
Cada equipo tiene un certificado propio y su «huella» es el SHA-256 de ese certificado (como en la app LocalSend): quien
envía la comprueba antes de mandar nada, así que nadie de la red puede hacerse pasar por otro equipo. El mismo puerto
atiende también sin cifrar, para el túnel de internet (que ya cifra), el canal del chat y los equipos que no usan HTTPS.
"""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import socketserver
import ssl
import struct
import sys
import threading
import time
import urllib.parse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import canal
import sistema

GRUPO, PUERTO = "224.0.0.167", 53317
API = "/api/localsend/v2"
ESPERA_RESPUESTA = 120   # s que el otro equipo espera a que aceptes
ABANDONO = 30            # s sin que llegue ningún archivo: la sesión deja su sitio a quien venga
TEXTO = 20000            # letras de un mensaje de un contacto o de tu móvil; de los demás, 5000
MENSAJES, DE_CONTACTO = 10, 60     # mensajes y peticiones por minuto de un mismo equipo, y de un contacto que lo demuestra


def limpio(v, maximo, lineas=False):
    """Texto ajeno: sin caracteres de control ni los que cambian el sentido de la escritura (para disfrazar nombres)."""
    v = v if isinstance(v, str) else ""
    v = v[:maximo * 2].encode("utf-8", "replace").decode("utf-8")
    v = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", v)[:maximo].strip()
    return v if lineas else " ".join(v.split())


RESERVADOS = re.compile(r"(con|prn|aux|nul|(com|lpt)[\d¹²³]|conin\$|conout\$)\s*(\.|$)", re.I)      # en Windows no son archivos, sino aparatos


def _corto(p, maximo=200):
    """Ningún disco admite nombres de más de 255 bytes: se recorta sin perder la extensión."""
    if len(p.encode()) <= maximo:
        return p
    raiz, punto, ext = p.rpartition(".")
    ext = punto + ext if raiz and len(ext) <= 12 else ""
    return p[:len(p) - len(ext)].encode()[:maximo - len(ext.encode())].decode("utf-8", "ignore").rstrip(" .") + ext


def partes_seguras(nombre):
    """Nombre recibido → partes de ruta seguras (sin «..», sin rutas absolutas ni nombres o caracteres prohibidos)."""
    nombre = (nombre or "").encode("utf-8", "replace").decode()
    partes = [p for p in re.split(r"[\\/]+", nombre) if p not in ("", ".", "..")]
    partes = [_corto(re.sub(r'[<>:"|?*\x00-\x1f]', "_", p).strip(" .") or "_") for p in partes]
    return ["_" + p if RESERVADOS.match(p) else p for p in partes] or ["archivo"]


def ruta_libre(destino):
    if not destino.exists():
        return destino
    for n in range(1, 10000):
        cand = destino.with_name(f"{destino.stem} ({n}){destino.suffix}")
        if not cand.exists():
            return cand
    raise OSError("Demasiados archivos con el mismo nombre")


_nombres = threading.Lock()


def dejar(parcial, destino):
    """El archivo ya completo toma su nombre, sin pisar otro: ni siquiera uno que acabe de llegar a la vez con el mismo."""
    with _nombres:
        final = ruta_libre(destino)
        os.replace(parcial, final)
    return final


def guardar_flujo(destino, trozos, tope=None, latido=lambda: None):
    """Lo que va llegando se escribe con otro nombre y solo al acabar toma el suyo; a medias no queda nada. Da la ruta final."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(f"{destino.name[:60]}.{secrets.token_hex(4)}.parte")
    try:
        with open(parcial, "xb") as f:
            for t in trozos:
                f.write(t)
                latido()
                if tope is not None and f.tell() > tope:
                    raise OSError("Recibido más de lo anunciado")
        return dejar(parcial, destino)
    except BaseException:
        parcial.unlink(missing_ok=True)
        raise


def huella_de(cert):
    """Como la calcula LocalSend: SHA-256 del certificado (DER), en mayúsculas."""
    return hashlib.sha256(cert).hexdigest().upper()


class Fijada(http.client.HTTPSConnection):
    """HTTPS que no envía nada si el certificado del otro equipo no es el de su huella."""

    def __init__(self, d, timeout, contexto):
        super().__init__(d["ip"], d["puerto"], timeout=timeout, context=contexto)
        self.equipo = d

    def connect(self):
        super().connect()
        if huella_de(self.sock.getpeercert(True)) != self.equipo["huella"].upper():
            self.close()
            raise canal.Suplantacion(f"Quien contesta en la red no es {self.equipo['alias']}: su certificado no coincide. No se ha enviado nada.")


class LocalSend:
    def __init__(self, cfg, guardar):
        self.cfg = cfg            # diccionario «localsend» de la configuración (compartido)
        self.guardar = guardar
        self.conecta = None       # p2p.Conecta: reconoce a los contactos y firma lo que se les envía
        self._identidad()
        self.mensajes = {}        # quién → horas de sus últimos mensajes y peticiones
        self.dispositivos = {}
        self.sesiones = {}        # entrantes
        self.envios = {}          # salientes
        self.recibidos = deque(maxlen=40)
        self.servidor = self.udp = None
        self.puerta = None        # canal.Puerta: chat y escritorio remoto entran por este mismo servidor
        self.error = ""
        self.lock = threading.Lock()
        self.respondiendo = threading.Semaphore(8)     # respuestas a la vez a quien se anuncia: nadie llena esto de hilos

    def _identidad(self):
        """El certificado de este equipo, guardado: si cambiara, nadie lo reconocería."""
        c = self.cfg
        for nuevo in (False, True):
            if nuevo:
                cert, c["llave"] = canal.certificado()
                c["cert"] = ssl.DER_cert_to_PEM_cert(cert)
            try:
                self.tls = canal.contexto_con(c["cert"], c["llave"])
                self.tls_salida = canal.contexto_con(c["cert"], c["llave"], ssl.PROTOCOL_TLS_CLIENT)   # LocalSend pide certificado también a quien llama
                huella = huella_de(ssl.PEM_cert_to_DER_cert(c["cert"]))
                break
            except (KeyError, ValueError, TypeError, OSError):      # la primera vez, o la configuración se estropeó
                if nuevo:
                    raise
        if nuevo or c.get("huella") != huella:
            c["huella"] = huella
            self.guardar()

    def info(self):
        return {"alias": self.cfg["alias"], "version": "2.1", "deviceModel": "Nidus", "deviceType": "desktop",
                "fingerprint": self.cfg["huella"], "port": PUERTO, "protocol": "https", "download": False}

    # ---------- arranque
    def iniciar(self):
        self.error = ""
        if not self.cfg.get("activo", True) or self.servidor:
            return
        try:
            Servidor.allow_reuse_address = not sistema.WIN
            self.servidor = Servidor(("0.0.0.0", PUERTO), Manejador)
            self.servidor.ls = self
            threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        except OSError:
            self.servidor = None
            self.error = "El puerto 53317 está ocupado (¿tienes la app LocalSend abierta en este equipo?)."
            return
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            u.bind(("", PUERTO))
            mreq = struct.pack("4s4s", socket.inet_aton(GRUPO), socket.inet_aton(sistema.ip_local()))
            u.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            self.udp = u
            threading.Thread(target=self._escuchar, daemon=True).start()
        except OSError as e:
            self.error = f"Sin descubrimiento automático en la red: {e}"
        self.anunciar()
        threading.Thread(target=self._mantener, daemon=True).start()

    def _mantener(self):
        """Cada 5 min: se vuelve a unir al grupo (por si cambió la wifi) y se anuncia."""
        mio = self.servidor
        while True:
            time.sleep(300)
            if self.servidor is not mio:      # se apagó (y quizá se volvió a encender, con su propio hilo)
                return
            if self.udp:
                try:
                    mreq = struct.pack("4s4s", socket.inet_aton(GRUPO), socket.inet_aton(sistema.ip_local()))
                    self.udp.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                except OSError:
                    pass   # ya estaba unido
            self.anunciar()

    def detener(self):
        if self.servidor:
            self.servidor.shutdown()
            self.servidor.server_close()
            self.servidor = None
        u, self.udp = self.udp, None
        if u:
            try:
                u.shutdown(socket.SHUT_RDWR)      # despierta a _escuchar: cerrar no basta
            except OSError:
                pass
            u.close()

    def ajustes(self, alias=None, carpeta=None, auto=None, activo=None):
        if alias is not None:
            self.cfg["alias"] = alias.strip()[:40] or "Nidus"
        if carpeta:
            self.cfg["carpeta"] = carpeta
        if auto is not None:
            self.cfg["auto"] = bool(auto)
        if activo is not None:
            self.cfg["activo"] = bool(activo)
            self.iniciar() if activo else self.detener()
        self.guardar()

    # ---------- descubrimiento
    def anunciar(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(sistema.ip_local()))
            s.sendto(json.dumps({**self.info(), "announce": True}).encode(), (GRUPO, PUERTO))
        except OSError:
            pass
        finally:
            s.close()

    def _escuchar(self):
        u = self.udp
        while self.udp is u:
            try:
                datos, origen = u.recvfrom(65535)
            except OSError:
                if self.udp is u:
                    time.sleep(1)       # red caída: se reintenta sin gastar procesador
                continue
            try:
                if not origen or ipaddress.ip_address(origen[0]).is_global:      # se cerró, o no es de esta red
                    continue
                d = json.loads(datos)
                disp = self.dispositivos.get(self.registrar(d, origen[0]))
                if disp and d.get("announce") and self.respondiendo.acquire(blocking=False):
                    threading.Thread(target=self._responder, args=(disp,), daemon=True).start()
            except Exception:           # nada de lo que llegue puede dejar a este equipo sin ver a los demás
                continue

    def _responder(self, disp):
        try:
            self._peticion(disp, "POST", f"{API}/register", json.dumps(self.info()).encode(), 5)
        except (OSError, ValueError, http.client.HTTPException):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            try:
                s.sendto(json.dumps({**self.info(), "announce": False}).encode(), (GRUPO, PUERTO))
            except OSError:
                pass
            finally:
                s.close()
        finally:
            self.respondiendo.release()

    def registrar(self, d, ip):
        """Apunta un equipo de la red y devuelve su huella. Todo lo que dice de sí mismo es ajeno: con tope y comprobado."""
        if not isinstance(d, dict):
            return False
        try:
            puerto = int(d.get("port") or PUERTO)
        except (TypeError, ValueError, OverflowError):
            return False
        fp = limpio(d.get("fingerprint"), 80) or ip
        if not 0 < puerto < 65536 or fp == self.cfg["huella"]:
            return False
        ahora, protocolo = time.time(), "http" if d.get("protocol") == "http" else "https"
        with self.lock:
            antes = self.dispositivos.get(fp)
            if antes and antes["protocolo"] == "https" and protocolo == "http" and ahora - antes["visto"] < 3600:
                return False      # nadie le quita el cifrado a un equipo anunciándose sin él en su nombre
            if fp not in self.dispositivos and len(self.dispositivos) >= 200:   # alguien inundando la red con equipos falsos
                self.dispositivos.pop(min(self.dispositivos, key=lambda k: self.dispositivos[k]["visto"]))
            self.dispositivos[fp] = {"huella": fp, "alias": limpio(d.get("alias"), 60) or ip, "ip": ip, "puerto": puerto,
                                     "protocolo": protocolo,
                                     "tipo": limpio(d.get("deviceType"), 20) or "desktop", "modelo": limpio(d.get("deviceModel"), 40),
                                     "visto": ahora}
        return fp

    # ---------- recibir
    def preparar_recepcion(self, cuerpo, ip, internet=False, sigue=lambda: True):
        """prepare-upload: devuelve (código HTTP, respuesta). Por internet siempre se pregunta. `sigue()`: ¿aún espera quien pidió?"""
        try:
            info, archivos = cuerpo.get("info") or {}, cuerpo.get("files") or {}
            info.get("alias")
            lista = {str(k): {"id": str(k), "nombre": limpio(a.get("fileName"), 1000, True) or "archivo", "tam": max(0, int(a.get("size") or 0)),
                              "tipo": limpio(a.get("fileType"), 100), "token": secrets.token_hex(12), "hecho": False, "en_curso": False}
                     for k, a in archivos.items()}
        except (AttributeError, TypeError, ValueError, OverflowError):
            return 400, {"message": "Petición no válida"}
        if not lista:
            return 400, {"message": "Sin archivos"}
        if not internet:
            self.registrar(info, ip)
        contacto = self.conecta.reconocer(info.get("nidus"), archivos) if self.conecta else ""
        de = contacto or limpio(info.get("alias"), 60) or ip
        quien, tope = (info["nidus"]["clave"], DE_CONTACTO) if contacto else (ip, MENSAJES)
        largo = TEXTO if contacto else 5000
        textos = [limpio(a["preview"], largo, True) for a in archivos.values()
                  if str(a.get("fileType", "")).startswith("text/") and isinstance(a.get("preview"), str) and 0 < len(a["preview"]) <= largo]
        textos = textos if len(textos) == len(archivos) else []     # solo mensajes de texto: no hace falta subir nada. Uno más largo entra como archivo, entero
        with self.lock:
            ahora = time.time()
            horas = [h for h in self.mensajes.get(quien, []) if ahora - h < 60]
            if len(horas) + max(1, len(textos)) > tope:      # cada petición avisa al usuario u ocupa la puerta: con tope
                return 429, {"message": "Demasiadas peticiones seguidas"}
            self.mensajes = {k: v for k, v in self.mensajes.items() if ahora - v[-1] < 60} | {quien: horas + [ahora] * max(1, len(textos))}
            for s in self.sesiones.values():   # una sesión sin actividad se da por abandonada
                if s["estado"] == "recibiendo" and ahora - s["ultimo"] > ABANDONO and not any(a["en_curso"] for a in s["archivos"].values()):
                    s["estado"] = "cancelado"
            self.sesiones = {k: s for k, s in self.sesiones.items() if s["estado"] in ("pendiente", "recibiendo")}    # lo acabado no se acumula
            if textos:
                for a in textos:
                    self.recibidos.appendleft({"de": de, "contacto": bool(contacto), "texto": a, "hora": time.time()})
                sistema.notificar(f"Mensaje de {de}", textos[0][:200], ajeno=True)
                return 204, None
            if any(s["contacto"] or not contacto for s in self.sesiones.values()):     # a un contacto no lo hace esperar un desconocido
                return 409, {"message": "Ocupado con otro envío"}
            sid = secrets.token_hex(8)
            ses = {"sesion": sid, "de": de, "contacto": bool(contacto), "ip": ip, "via": "internet" if internet else "red local",
                   "estado": "pendiente", "inicio": time.time(), "ultimo": time.time(), "evento": threading.Event(),
                   "archivos": lista}
            self.sesiones[sid] = ses
        if internet or not self.cfg.get("auto"):
            n = len(ses["archivos"])
            sistema.notificar("Nidus · archivos entrantes", (f"{de} quiere enviarte {n} archivos por internet." if internet else f"{de} quiere enviarte {n} archivos.") if n > 1 else
                              f"{de} quiere enviarte un archivo por internet." if internet else f"{de} quiere enviarte un archivo.")
            hasta = time.time() + ESPERA_RESPUESTA
            while not ses["evento"].wait(0.5) and time.time() < hasta and sigue():
                pass
        else:
            ses["estado"] = "recibiendo"
        if ses["estado"] != "recibiendo":
            ses["estado"] = "rechazado"
            return 403, {"message": "Rechazado"}
        return 200, {"sessionId": sid, "files": {k: a["token"] for k, a in ses["archivos"].items()}}

    def responder(self, sid, aceptar):
        ses = self.sesiones.get(sid)
        if not ses or ses["estado"] != "pendiente":
            raise ValueError("Esa solicitud ya no está pendiente.")
        ses["estado"] = "recibiendo" if aceptar else "rechazado"
        ses["evento"].set()

    def recibir_archivo(self, q, flujo, largo):
        ses = self.sesiones.get(q.get("sessionId", ""))
        a = ses and ses["archivos"].get(q.get("fileId", ""))
        if not a or ses["estado"] != "recibiendo" or not secrets.compare_digest(a["token"].encode(), q.get("token", "").encode("utf-8", "replace")):
            return 403
        with self.lock:
            if a["hecho"] or a["en_curso"]:     # el mismo permiso no sirve para mandar el archivo una y otra vez
                return 409
            a["en_curso"] = True
        base = Path(self.cfg["carpeta"])

        def latido():
            if ses["estado"] != "recibiendo":
                raise OSError("Cancelado")
            ses["ultimo"] = time.time()
        try:
            destino = guardar_flujo(base.joinpath(*partes_seguras(a["nombre"])), flujo, a["tam"] + 1024 * 1024, latido)
            a["hecho"] = True
        except (OSError, ValueError):
            return 500
        finally:
            a["en_curso"] = False
        self.recibidos.appendleft({"de": ses["de"], "contacto": ses["contacto"], "nombre": destino.name, "ruta": str(destino), "tam": destino.stat().st_size,
                                   "hora": time.time()})
        if all(x["hecho"] for x in ses["archivos"].values()):
            ses["estado"] = "terminado"
            sistema.notificar("Nidus · recibido", f"Archivos de {ses['de']}: {len(ses['archivos'])}, en {base}")
        return 200

    def cancelar_recepcion(self, sid):
        ses = self.sesiones.get(sid)
        if ses and ses["estado"] in ("pendiente", "recibiendo"):
            ses["estado"] = "cancelado"
            ses["evento"].set()

    # ---------- enviar
    def _conexion(self, d, timeout):
        if d["protocolo"] == "https":
            return Fijada(d, timeout, self.tls_salida)
        return http.client.HTTPConnection(d["ip"], d["puerto"], timeout=timeout)

    def _peticion(self, d, metodo, ruta, cuerpo, timeout):
        c = self._conexion(d, timeout)
        try:
            c.request(metodo, ruta, body=cuerpo, headers={"Content-Type": "application/json"})
            r = c.getresponse()
            return r.status, r.read(1024 * 1024)     # con tope: quien contesta también es ajeno
        finally:
            c.close()

    def preparar_envio(self, huella, archivos, texto=None):
        """huella: de un equipo de la red local, o directamente el diccionario del equipo (túnel por internet)."""
        d = huella if isinstance(huella, dict) else self.dispositivos.get(huella)
        if not d:
            raise ValueError("Ese equipo ya no está disponible. Pulsa «Buscar».")
        ids = [secrets.token_hex(6) for _ in archivos]
        files = {i: {"id": i, "fileName": a["nombre"], "size": int(a["tam"]),
                     "fileType": a.get("tipo") or "application/octet-stream", **({"preview": texto} if texto else {})}
                 for i, a in zip(ids, archivos)}
        info = self.info()
        if d.get("contacto") and self.conecta:
            info["nidus"] = self.conecta.credencial(d["contacto"], files)
        try:
            estado, cuerpo = self._peticion(d, "POST", f"{API}/prepare-upload",
                                            json.dumps({"info": info, "files": files}).encode(), ESPERA_RESPUESTA + 10)
        except (OSError, http.client.HTTPException) as e:
            raise ValueError(f"No se pudo contactar con {d['alias']}: {e}") from None
        if estado == 204:
            return {"terminado": True, "ids": []}
        if estado != 200:
            q = d["alias"]
            raise ValueError({401: f"{q} pide un PIN: que lo desactive en su LocalSend.", 403: f"{q} ha rechazado el envío.",
                              409: f"{q} está ocupado con otro envío.", 429: f"{q} está recibiendo demasiadas peticiones."}.get(estado, f"{q} respondió con error {estado}."))
        r = json.loads(cuerpo)
        self.envios = {k: v for k, v in self.envios.items() if time.time() - v["inicio"] < 86400}
        self.envios[r["sessionId"]] = {"disp": d, "tokens": r.get("files", {}), "inicio": time.time()}
        return {"sesion": r["sessionId"], "ids": [i if i in r.get("files", {}) else None for i in ids]}

    def enviar_archivo(self, sid, fid, flujo, largo):
        e = self.envios.get(sid)
        if not e or fid not in e["tokens"]:
            raise ValueError("Sesión de envío no válida.")
        c = self._conexion(e["disp"], 120)
        try:
            ruta = f"{API}/upload?" + urllib.parse.urlencode({"sessionId": sid, "fileId": fid, "token": e["tokens"][fid]})
            c.putrequest("POST", ruta)
            c.putheader("Content-Type", "application/octet-stream")
            c.putheader("Content-Length", str(largo))
            c.endheaders()
            for trozo in flujo:
                c.send(trozo)
                if self.conecta:
                    self.conecta.sigue_en_uso(e["disp"].get("huella"))      # un envío largo por internet mantiene vivo su túnel
            r = c.getresponse()
            r.read(65536)
            if r.status != 200:
                raise ValueError(f"El otro equipo respondió {r.status}.")
        finally:
            c.close()

    def enviar_texto(self, huella, texto):
        datos = texto.encode("utf-8")
        r = self.preparar_envio(huella, [{"nombre": "mensaje.txt", "tam": len(datos), "tipo": "text/plain"}], texto)
        if not r.get("terminado") and r["ids"][0]:
            self.enviar_archivo(r["sesion"], r["ids"][0], [datos], len(datos))

    def estado(self):
        ahora = time.time()
        sesiones = list(self.sesiones.values())   # copia: otros hilos las cambian mientras tanto
        return {
            "activo": bool(self.servidor), "error": self.error, "alias": self.cfg["alias"], "carpeta": self.cfg["carpeta"],
            "auto": self.cfg.get("auto", False), "ip": sistema.ip_local(),
            "dispositivos": sorted((d for d in list(self.dispositivos.values()) if ahora - d["visto"] < 3600),
                                   key=lambda d: -d["visto"]),
            "solicitudes": [{k: v for k, v in s.items() if k != "evento"} | {"archivos": [
                {"nombre": a["nombre"], "tam": a["tam"]} for a in s["archivos"].values()]}
                for s in sesiones if s["estado"] == "pendiente"],
            "recibiendo": [{"de": s["de"], "total": len(s["archivos"]), "hechos": sum(a["hecho"] for a in s["archivos"].values())}
                           for s in sesiones if s["estado"] == "recibiendo"],
            "recibidos": list(self.recibidos),
        }


# ---------------------------------------------------------------- servidor HTTP en la red local
def vaciar(sock, segundos=5):
    """Cerrar con cuerpo sin leer corta la conexión de golpe, y el otro lado puede perder la respuesta: se avisa de que no hay
    más y se tira lo que llegue, un momento."""
    crudo, fin = socket.socket, time.time() + segundos        # por debajo de TLS, si lo hay
    try:
        crudo.shutdown(sock, socket.SHUT_WR)
        sock.settimeout(1)
        while time.time() < fin and crudo.recv(sock, 65536):
            pass
    except OSError:
        pass


def _linea(h):
    """Una línea del envío por trozos. Si no llega entera, se cortó: que nadie dé el cuerpo por completo."""
    linea = h.rfile.readline(1024)
    if not linea.endswith(b"\n"):
        raise ConnectionError("Se cortó la conexión")
    return linea.strip()


def leer_cuerpo(h, maximo=None):
    """Itera el cuerpo de la petición en trozos (Content-Length o chunked)."""
    if "chunked" in h.headers.get("Transfer-Encoding", "").lower():
        total = 0
        while True:
            tam = int(_linea(h).split(b";")[0], 16)
            total += tam
            if tam < 0 or (maximo is not None and total > maximo):   # el límite vale también troceado
                raise ValueError("Cuerpo demasiado grande")
            if tam == 0:
                h.rfile.readline(1024)
                return
            restante = tam
            while restante:
                trozo = h.rfile.read(min(65536, restante))
                if not trozo:   # cortado a medias: que nadie lo dé por completo
                    raise ConnectionError("Se cortó la conexión")
                restante -= len(trozo)
                yield trozo
            _linea(h)
    restante = int(h.headers.get("Content-Length") or 0)
    if maximo is not None and restante > maximo:
        raise ValueError("Cuerpo demasiado grande")
    while restante > 0:
        trozo = h.rfile.read(min(65536, restante))
        if not trozo:
            raise ConnectionError("Se cortó la conexión")
        restante -= len(trozo)
        yield trozo


class Servidor(ThreadingHTTPServer):
    """Con topes: nadie de la red puede ocupar todos los hilos, y desde una dirección de internet no se entra."""
    daemon_threads = True
    request_queue_size = 32
    topes = 128, 32          # conexiones a la vez: en total y por equipo

    def __init__(self, donde, manejador):
        self.conexiones = {}
        super().__init__(donde, manejador)

    def server_bind(self):      # la de http.server pregunta el nombre al DNS y puede quedarse esperando
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "nidus", self.server_address[1]

    def verify_request(self, request, de):
        ips, ip = list(self.conexiones.values()), ipaddress.ip_address(de[0])
        if ip.is_global or len(ips) >= self.topes[0] or (not ip.is_loopback and ips.count(de[0]) >= self.topes[1]):
            return False
        self.conexiones[request] = de[0]
        return True

    def shutdown_request(self, request):
        self.conexiones.pop(request, None)
        super().shutdown_request(request)

    def handle_error(self, _request, _de):
        e = sys.exc_info()[1]
        if not isinstance(e, (OSError, ValueError)):    # cortes y saludos a medias: normal en una red
            sistema.registrar("red local", e)


class Manejador(BaseHTTPRequestHandler):
    server_version = "Nidus"
    timeout = 120   # s sin que llegue nada: fuera (si no, unas cuantas conexiones mudas agotarían los hilos)

    def setup(self):
        crudo = self.request
        crudo.settimeout(10)
        if crudo.recv(1, socket.MSG_PEEK) == b"\x16":      # empieza un saludo TLS
            self.request = self.server.ls.tls.wrap_socket(crudo, server_side=True)
        super().setup()

    def finish(self):
        try:
            super().finish()
            vaciar(self.request)
        finally:
            if isinstance(self.request, ssl.SSLSocket):     # `socketserver` solo cierra el de debajo, que ya no es nadie
                self.request.close()

    def log_message(self, *a):
        pass

    def _sigue(self):
        """¿Continúa ahí quien espera la respuesta? Pedir y colgar no deja la puerta ocupada."""
        s, antes = self.connection, self.connection.gettimeout()
        s.settimeout(0)
        try:
            if not isinstance(s, ssl.SSLSocket):
                return s.recv(1, socket.MSG_PEEK) != b""
            if not s.recv(1):
                return False
            self.close_connection = True      # mandó algo más sin esperar: se le contesta y se acabó
        except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
            pass
        except OSError:
            return False
        finally:
            s.settimeout(antes)
        return True

    def _json(self, codigo, datos=None):
        cuerpo = b"" if datos is None else json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _ajeno(self, ruta):
        """Aquí solo llaman programas. Una página web abierta en este PC o en otro de la red no pide nada: ni con el origen que
        pone el navegador ni con un nombre que apunte a esta IP (DNS rebinding)."""
        nombre = self.headers.get("Host")
        try:
            if nombre and not (nombre == "nidus" and ruta == "/nidus/canal"):
                ipaddress.ip_address(urllib.parse.urlsplit("//" + nombre).hostname or "")
            if "Origin" not in self.headers and "Sec-Fetch-Site" not in self.headers:
                return False
        except ValueError:
            pass
        self.close_connection = True      # el cuerpo se queda sin leer
        self._json(403, {"message": "No permitido"})
        return True

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        ruta = u.path
        if self._ajeno(ruta):
            return
        if ruta in (f"{API}/info", "/api/localsend/v1/info"):
            return self._json(200, self.server.ls.info())
        conecta = getattr(self.server, "conecta", None)   # solo en el servidor del túnel por internet
        if conecta and ruta.startswith("/nidus/compartido/"):
            return conecta.servir_compartido(self, ruta.rsplit("/", 1)[-1])
        if conecta and ruta == "/nidus/identidad":
            reto = urllib.parse.parse_qs(u.query).get("reto", [""])[0]
            return self._json(*conecta.identidad(reto))
        self._json(404, {"message": "No encontrado"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if self._ajeno(u.path):
            return
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        ls, ip = self.server.ls, self.client_address[0]
        internet = getattr(self.server, "conecta", None) is not None
        if u.path == "/nidus/canal" and ls.puerta and not isinstance(self.request, ssl.SSLSocket):   # el canal trae su propio TLS
            self.close_connection = True
            self.send_response(101)
            self.send_header("Upgrade", "nidus-canal")
            self.send_header("Connection", "Upgrade")
            self.end_headers()
            return ls.puerta.atender(self.connection, "internet" if internet else "red")
        try:
            if u.path == f"{API}/upload":
                return self._json(ls.recibir_archivo(q, leer_cuerpo(self), int(self.headers.get("Content-Length") or 0)))
            cuerpo = json.loads(b"".join(leer_cuerpo(self, 1024 * 1024)) or b"{}")
        except (ValueError, OSError, RecursionError):
            return self._json(400, {"message": "Petición no válida"})
        if u.path == f"{API}/register" and not internet:
            ls.registrar(cuerpo, ip)
            return self._json(200, ls.info())
        if u.path == f"{API}/prepare-upload":
            return self._json(*ls.preparar_recepcion(cuerpo, ip, internet, self._sigue))
        if u.path == f"{API}/cancel":
            ls.cancelar_recepcion(q.get("sessionId", ""))
            return self._json(200)
        self._json(404, {"message": "No encontrado"})
