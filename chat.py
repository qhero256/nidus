"""Nidus · chat directo entre dos Nidus: sin servidor, sin cuenta y sin que nadie en medio pueda leerlo.

Cada persona ES su clave Ed25519 (la misma identidad de Nidus Conecta). Los mensajes van por canal.py y se busca el camino
solo: red local, internet (Nidus Conecta) o Bluetooth. Si el otro no está, el mensaje espera aquí y sale cuando vuelva.
Quien no conoces llega como solicitud: solo texto, con tope, y no sabe nada de ti hasta que lo aceptas.
Todo lo que llega es hostil: se recorta, se comprueba y nunca decide una ruta del disco.
"""
import contextlib
import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import bluetooth
import canal
import idiomas
import sistema
from localsend import dejar, guardar_flujo, limpio, partes_seguras

TEXTO_MAX = 8000
SOLICITUD_MAX, SOLICITUDES = 20, 50       # mensajes por desconocido y desconocidos en espera
RITMO = 60                                # mensajes en 10 s de una misma persona: más es un ataque (los avisos sueltos pesan la décima parte)
INACTIVO = 300                            # s sin mensajes: se cierra la conexión (se vuelve a abrir sola)
ESPERAS = (15, 30, 60, 180, 600)          # s entre intentos con alguien que no está
REANUDAR = (0.5, 1, 2, 4, 8, 16)      # segundos entre intentos de seguir una bajada cortada
CORTADA = "Se cortó. Al volver a pulsar «Descargar» sigue por donde iba."
SIGUE = "Se cortó. Nidus lo vuelve a intentar solo…"
TROZO = 128 * 1024
IMAGENES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}
IMAGEN_MAX = 20 * 1024 * 1024
ID = re.compile(r"[0-9a-f]{32}")

TABLAS = """
CREATE TABLE IF NOT EXISTS personas(
  clave TEXT PRIMARY KEY, nombre TEXT NOT NULL DEFAULT '', alias TEXT NOT NULL DEFAULT '', estado TEXT NOT NULL,
  huella TEXT NOT NULL DEFAULT '', codigo TEXT NOT NULL DEFAULT '', ficha TEXT NOT NULL DEFAULT '', bt TEXT NOT NULL DEFAULT '',
  comprobada INTEGER NOT NULL DEFAULT 0, creada REAL NOT NULL);
CREATE TABLE IF NOT EXISTS mensajes(
  n INTEGER PRIMARY KEY AUTOINCREMENT, clave TEXT NOT NULL, id TEXT NOT NULL, mio INTEGER NOT NULL, tipo TEXT NOT NULL,
  texto TEXT NOT NULL, tam INTEGER NOT NULL DEFAULT 0, ruta TEXT NOT NULL DEFAULT '', hora REAL NOT NULL, estado TEXT NOT NULL,
  UNIQUE(clave, id, mio));
CREATE INDEX IF NOT EXISTS por_persona ON mensajes(clave, n);
CREATE INDEX IF NOT EXISTS por_estado ON mensajes(estado, mio);
"""
# estado de los míos: pendiente → entregado → leido. De los suyos: nuevo → visto (falta decírselo) → leido.


class Chat:
    def __init__(self, cfg, guardar, ls, conecta, puerta, base):
        self.cfg, self.guardar, self.ls, self.conecta, self.puerta = cfg, guardar, ls, conecta, puerta
        self.base = Path(base)
        self.lock = threading.RLock()
        self.roto = ""             # por qué no se puede guardar nada (sin sitio donde guardarlo, no se acepta ni un mensaje)
        self.db = self._abrir_db()
        self.canales = {}          # clave → canal abierto (el último)
        self.llamando = {}         # clave → cerrojo: un solo intento de conexión a la vez
        self.reintentos = {}       # clave → (cuándo, cuántos)
        self.escribe = {}          # clave → hasta cuándo se enseña «escribiendo…»
        self.mirando = ("", 0)     # conversación abierta en la ventana
        self.bajadas, self.subidas, self.errores_bajada = {}, {}, {}
        self.rev, self._resumen, self._bt = 1, (0, None), ""
        self.parado = False
        self.bt = bluetooth.Escucha(puerta)
        puerta.servicios["chat"] = (self._admite, self._atender)
        puerta.conocido = self._conocido

    # ---------- base de datos
    def _abrir_db(self):
        for vez in (1, 2):
            db = None
            try:
                if not self.base.exists():
                    self.base.parent.mkdir(parents=True, exist_ok=True)
                    os.close(os.open(self.base, os.O_CREAT | os.O_WRONLY, 0o600))   # conversaciones: solo su dueño
                db = sqlite3.connect(self.base, check_same_thread=False, isolation_level=None, timeout=20)
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA secure_delete=ON")   # lo borrado se sobrescribe
                db.execute("PRAGMA synchronous=NORMAL")
                db.execute("PRAGMA journal_mode=TRUNCATE")
                db.executescript(TABLAS)
                return db
            except (sqlite3.Error, OSError) as e:
                sistema.registrar("chat", e)
                if db:
                    db.close()
                # solo se aparta si está dañada (el disco) y se empieza otra; bloqueada o sin permiso, sigue siendo la buena
                if vez == 2 or not (type(e) is sqlite3.DatabaseError or "disk I/O" in str(e)):
                    break
                try:
                    for f in (self.base, Path(f"{self.base}-journal")):     # un diario viejo estropearía la base nueva
                        if f.exists():
                            os.replace(f, f.with_name(f"{f.name}.danada-{int(time.time())}"))
                except OSError:
                    break
        self.roto = "No se puede abrir tu historial del chat (¿disco lleno o dañado?). Reinicia Nidus; mientras, no se reciben mensajes."
        sistema.notificar("Nidus · chat", self.roto)
        db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.executescript(TABLAS)
        return db

    def _q(self, sql, *v):
        with self.lock:
            return self.db.execute(sql, v).fetchall()

    def _cambia(self, sql, *v):
        with self.lock:
            n = self.db.execute(sql, v).rowcount
            if n:
                self.rev += 1
            return n

    def persona(self, clave):
        r = self._q("SELECT * FROM personas WHERE clave=?", clave)
        return dict(r[0]) if r else None

    def _fijar(self, clave, **v):
        """Cambia datos de una persona. Las columnas las pone este archivo, nunca el otro equipo."""
        self._cambia(f"UPDATE personas SET {', '.join(k + '=?' for k in v)} WHERE clave=?", *v.values(), clave)

    def _alta(self, clave, estado, **v):
        with self.lock:       # de una vez: nadie ve a una persona a medio apuntar (aceptarla entonces la dejaba sin nombre)
            self._cambia("INSERT OR IGNORE INTO personas(clave, estado, creada) VALUES(?,?,?)", clave, estado, time.time())
            if v:
                self._fijar(clave, **v)

    # ---------- arranque
    def iniciar(self):
        threading.Thread(target=self._bucle, daemon=True).start()
        self._ajustar_bt()

    def _ajustar_bt(self):
        def f():
            si = bool(self.cfg.get("activo") and self.cfg.get("bluetooth"))
            self._bt = bluetooth.propia() if si else ""
            self.bt.fijar(si and bluetooth.disponible())
        threading.Thread(target=f, daemon=True).start()

    def detener(self):
        self.parado = True
        self.bt.fijar(False)
        for c in list(self.canales.values()):
            c.cerrar()

    def _bucle(self):
        while True:
            time.sleep(5)
            try:
                self._repaso()
            except Exception as e:   # un fallo suelto no puede dejar mensajes sin salir para siempre
                sistema.registrar("chat", e)

    def _repaso(self):
        ahora = time.time()
        for clave, c in list(self.canales.items()):
            ocupado = any(k[0] == clave for k in list(self.bajadas) + list(self.subidas))
            if ahora - c.uso > INACTIVO and not ocupado and not (self.mirando[0] == clave and ahora - self.mirando[1] < 30):
                c.cerrar()
        if not self.cfg.get("activo"):
            return
        for r in self._q("SELECT DISTINCT m.clave FROM mensajes m JOIN personas p USING(clave) "
                         "WHERE m.estado='pendiente' AND m.mio=1 AND p.estado='ok'"):
            cuando, veces = self.reintentos.get(r[0], (0, 0))
            p = self.persona(r[0])
            d = self.ls.dispositivos.get(p["huella"] or "-")
            recien = d and d["visto"] > cuando - ESPERAS[min(veces, len(ESPERAS) - 1)] and ahora - d["visto"] < 20   # acaba de aparecer en la red
            if ahora >= cuando or (recien and veces > 1):
                self._empujar(r[0])

    # ---------- conexión
    def _caminos(self, p):
        """Por orden: red local (rápido), internet y Bluetooth. Cada uno devuelve (vía, función que abre el socket, código)."""
        d = self.ls.dispositivos.get(p["huella"] or "-")
        if d and time.time() - d["visto"] < 900 and d["modelo"] == "Nidus":
            yield "red", lambda: canal.marcar(d["ip"], d["puerto"]), ""
        codigo = next((c["codigo"] for c in self.conecta.cfg["contactos"] if c.get("clave") == p["clave"]), "") or p["codigo"]
        if self.conecta.listo():
            if codigo:
                yield "internet", lambda: canal.marcar("127.0.0.1", self.conecta.tunel(codigo), 30), codigo
            if p["ficha"]:   # su código pudo cambiar: lo dice su ficha, que solo esa persona puede escribir
                try:
                    f = self.conecta._ficha(bytes.fromhex(p["ficha"]))
                except (OSError, ValueError, LookupError):
                    f = {"clave": ""}       # sin directorio: aún queda Bluetooth
                if f["clave"] == p["clave"] and f["codigo"] != codigo:
                    self._fijar(p["clave"], codigo=f["codigo"])
                    yield "internet", lambda: canal.marcar("127.0.0.1", self.conecta.tunel(f["codigo"]), 30), f["codigo"]
        if p["bt"] and self.cfg.get("bluetooth"):
            yield "bluetooth", lambda: bluetooth.marcar(p["bt"]), ""

    def conectar(self, p, para="chat"):
        """Abre un canal con esa persona por el primer camino que funcione. Solo vale si demuestra que es ella."""
        error = None
        caminos = self._caminos(p)
        while True:
            try:
                via, abre, codigo = next(caminos)
                c = canal.abrir(abre(), self.puerta.semilla(), para, p["clave"], via)
                if codigo:
                    c.en_uso = lambda: self.conecta.sigue_en_uso(codigo)
                return c
            except StopIteration:
                raise error or canal.ErrorCanal(
                    "Ahora no hay forma de llegar a esa persona: no está en tu red." if self.conecta.listo() else
                    "Ahora no hay forma de llegar a esa persona: no está en tu red y «Por internet» está apagado (Enviar y recibir).") from None
            except canal.ErrorCanal as e:
                error = e
            except (OSError, ValueError, LookupError):
                error = error or canal.ErrorCanal("No contesta. ¿Tiene Nidus abierto?")

    def _canal(self, clave):
        c = self.canales.get(clave)
        if c and c.abierto:
            return c
        with self.lock:
            cerrojo = self.llamando.setdefault(clave, threading.Lock())
        with cerrojo:
            c = self.canales.get(clave)
            if c and c.abierto:
                return c
            c = self.conectar(self.persona(clave))
            threading.Thread(target=self._atender, args=(c,), daemon=True).start()
            for _ in range(100):   # hasta que el lector lo registre
                if self.canales.get(clave) is c or not c.abierto:
                    break
                time.sleep(0.02)
            return self.canales.get(clave) or c      # si se cruzaron dos llamadas, el que quedó

    def _registrar(self, c):
        """Apunta el canal. Si los dos se llaman a la vez quedan dos: ambos lados se quedan con el que abrió la clave menor."""
        with self.lock:
            v = self.canales.get(c.clave)
            if (v and v.abierto and v.entrante != c.entrante and c.desde - v.desde < 10
                    and v.entrante == (self.conecta.clave.hex() > c.clave)):
                return False
            self.canales[c.clave] = c
        if v:
            v.cerrar()
        return True

    def _conocido(self, clave):
        p = self.persona(clave)
        return bool(p and p["estado"] == "ok") or any(k.get("clave") == clave for k in self.conecta.cfg["contactos"])

    def _admite(self, clave):
        p = self.persona(clave)
        if self.roto or not self.cfg.get("activo") or (p and p["estado"] == "bloqueado"):
            return "Ese Nidus no recibe mensajes ahora."
        if not p and not self._conocido(clave) and (not self.cfg.get("desconocidos", True) or not self._hay_sitio()):
            return "Ese Nidus solo recibe mensajes de sus contactos."
        return ""

    def _hay_sitio(self):
        """¿Cabe otra solicitud? Si está lleno, se van las que llevan más de una semana sin respuesta."""
        cuantas = "SELECT COUNT(*) FROM personas WHERE estado='solicitud'"
        if self._q(cuantas)[0][0] < SOLICITUDES:
            return True
        for f in self._q("SELECT clave FROM personas WHERE estado='solicitud' AND creada<?", time.time() - 7 * 86400):
            self.quitar(f["clave"])
        return self._q(cuantas)[0][0] < SOLICITUDES

    def _perfil(self, p):
        d = {"t": "perfil", "alias": self.ls.cfg["alias"]}
        if p and p["estado"] == "ok":   # cómo encontrarte: solo a quien has aceptado
            d.update(huella=self.ls.cfg["huella"], ficha=self.conecta.clave_ficha.hex(), bt=self._bt)
        return d

    def _atender(self, c):
        """Lee un canal hasta que se cierre. Un solo hilo por canal: lo que llega se trata en orden."""
        clave, carga, antes = c.clave, 0, time.time()
        c.desconocidos = {}   # alias dicho antes de que haya persona
        try:
            c.enviar(self._perfil(self.persona(clave)))
            queda = self._registrar(c)
            self.reintentos.pop(clave, None)
            self.rev += 1
            self._empujar(clave)
            while queda:
                d = c.recibir()
                if not self.cfg.get("activo"):      # se apagó justo mientras se conectaba
                    return
                if isinstance(d, bytes):
                    self._trozo(clave, d)
                    continue
                ahora = time.time()
                carga, antes = max(0, carga - (ahora - antes) * RITMO / 10) + (1 if d.get("t") in ("msj", "perfil") else 0.1), ahora
                if carga > RITMO:
                    raise canal.ErrorCanal("Demasiados mensajes seguidos.")
                f = getattr(self, "_al_" + d["t"], None) if d.get("t") in ACCIONES else None
                p = self.persona(clave)
                if p and p["estado"] == "bloqueado":
                    return
                if f and (p and p["estado"] == "ok" or d["t"] in ("perfil", "msj")):
                    f(c, p, d)
        except (OSError, ValueError, KeyError, TypeError):
            pass   # se fue o mandó basura
        except sqlite3.Error as e:
            sistema.registrar("chat", e)
        finally:
            c.cerrar()
            if self.canales.get(clave) is c:
                self.canales.pop(clave, None)
            for k, b in list(self.bajadas.items()):
                if k[0] == clave and b["canal"] is c:
                    self._cortada(k, b)
            self.rev += 1

    # ---------- lo que llega
    def _al_perfil(self, c, p, d):
        v = {"alias": limpio(d.get("alias"), 40)}
        if re.fullmatch(r"[\w-]{1,80}", str(d.get("huella") or "")):
            v["huella"] = d["huella"]
        if re.fullmatch(r"[0-9a-f]{64}", str(d.get("ficha") or "")):
            v["ficha"] = d["ficha"]
        if bluetooth.MAC.fullmatch(str(d.get("bt") or "")):
            v["bt"] = d["bt"]
        if not p:
            c.desconocidos = v
        elif any(p[k] != x for k, x in v.items()):
            self._fijar(p["clave"], **v)

    def _al_msj(self, c, p, d):
        clave, mid = c.clave, str(d.get("id"))
        if not ID.fullmatch(mid):
            return
        if not p:
            k = next((x for x in self.conecta.cfg["contactos"] if x.get("clave") == clave), None)   # ya lo tenías como contacto
            self._alta(clave, "ok" if k else "solicitud", **c.desconocidos, **({"nombre": k["nombre"]} if k else {}))
            if k:
                c.enviar(self._perfil(self.persona(clave)))
            else:
                sistema.notificar("Nidus · chat", "Alguien que no conoces quiere hablar contigo. Míralo en Chat.")
            p = self.persona(clave)
        conocido = p["estado"] == "ok"
        tipo = "archivo" if d.get("tipo") == "archivo" else "texto"
        if not conocido and (tipo != "texto" or self._q("SELECT COUNT(*) FROM mensajes WHERE clave=?", clave)[0][0] >= SOLICITUD_MAX):
            return
        texto = limpio(d.get("texto"), (200 if tipo == "archivo" else TEXTO_MAX) if conocido else 500, tipo == "texto")
        if not texto:
            return c.enviar({"t": "ok", "id": mid})
        tam = d.get("tam") if tipo == "archivo" and isinstance(d.get("tam"), int) and 0 <= d["tam"] < 2 ** 50 else 0
        ahora, hora = time.time(), d.get("hora")
        hora = hora if isinstance(hora, (int, float)) and ahora - 30 * 86400 < hora < ahora else ahora
        nuevo = self._cambia("INSERT OR IGNORE INTO mensajes(clave,id,mio,tipo,texto,tam,hora,estado) VALUES(?,?,0,?,?,?,?,'nuevo')",
                             clave, mid, tipo, texto, tam, hora)
        c.enviar({"t": "ok", "id": mid})   # solo después de guardarlo
        self.escribe.pop(clave, None)
        if nuevo and conocido and not (self.mirando[0] == clave and ahora - self.mirando[1] < 5):
            sistema.notificar(self.nombre(p), texto[:200] if tipo == "texto" else idiomas.t(f"Te ofrece un archivo: {texto[:120]}"), ajeno=True)

    def _al_ok(self, c, p, d):
        # «borra»: contesta a un borrado. Sin mirarlo, el «recibido» del mensaje daría por hecho un borrado que aún no ha salido
        self._cambia("UPDATE mensajes SET estado='entregado' WHERE clave=? AND id=? AND mio=1 AND estado='pendiente' AND (tipo='borrado')=?",
                     p["clave"], str(d.get("id")), d.get("borra") is True)

    def _al_leido(self, c, p, d):
        for i in (d.get("ids") or [])[:500]:
            self._cambia("UPDATE mensajes SET estado='leido' WHERE clave=? AND id=? AND mio=1 AND estado!='leido' AND tipo!='borrado'", p["clave"], str(i))

    def _al_escribiendo(self, c, p, d):
        self.escribe[p["clave"]] = time.time() + 6

    def _al_borra(self, c, p, d):
        self._cambia("UPDATE mensajes SET tipo='borrado', texto='', ruta='', tam=0 WHERE clave=? AND id=? AND mio=0", p["clave"], str(d.get("id")))
        c.enviar({"t": "ok", "id": str(d.get("id"))[:32], "borra": True})

    # ---------- archivos: el que envía solo ofrece; quien recibe decide si lo baja y dónde (su carpeta de descargas)
    def _al_pedir(self, c, p, d):
        # «vez»: número al azar de cada bajada. Si se para y se vuelve a pedir, los trozos de la primera no se mezclan con la segunda
        desde, vez = d.get("desde"), str(d.get("vez"))
        if not ID.fullmatch(vez):
            return
        r = self._q("SELECT * FROM mensajes WHERE clave=? AND id=? AND mio=1 AND tipo='archivo'", p["clave"], str(d.get("id")))
        k = (p["clave"], vez)
        if not r or not isinstance(desde, int) or not 0 <= desde <= r[0]["tam"]:
            return c.enviar({"t": "nohay", "vez": vez})
        if k in self.subidas or len(self.subidas) > 8:
            return c.enviar({"t": "nohay", "vez": vez, "ocupado": True})
        self.subidas[k] = c

        def enviar():
            try:
                suma, falta = hashlib.sha256(), desde
                with open(r[0]["ruta"], "rb") as f:
                    if os.fstat(f.fileno()).st_size != r[0]["tam"]:
                        raise OSError("el archivo cambió")
                    while falta and (b := f.read(min(TROZO, falta))):    # lo que ya tiene también cuenta para la suma final
                        suma.update(b)
                        falta -= len(b)
                    while k in self.subidas and (b := f.read(TROZO)):
                        suma.update(b)
                        c.enviar(bytes.fromhex(vez) + b)
                if k in self.subidas:       # si lo pararon, no hay final que anunciar
                    c.enviar({"t": "fin", "vez": vez, "sha": suma.hexdigest()})
            except (OSError, ValueError):
                try:
                    c.enviar({"t": "nohay", "vez": vez})
                except (OSError, ValueError):
                    pass
            finally:
                self.subidas.pop(k, None)
        threading.Thread(target=enviar, daemon=True).start()

    def _al_parar(self, c, p, d):
        self.subidas.pop((p["clave"], str(d.get("vez"))), None)

    def _bajada(self, clave, vez):
        return next(((k, b) for k, b in list(self.bajadas.items()) if k[0] == clave and b["vez"] == vez), (None, None))

    def _al_nohay(self, c, p, d):
        k, b = self._bajada(p["clave"], str(d.get("vez")))
        if b:
            self._fin_bajada(k, "El otro equipo está enviando muchos archivos a la vez. Prueba en un momento." if d.get("ocupado") is True else
                             "Ya no está disponible en el otro equipo.", b=b)

    def _trozo(self, clave, d):
        k, b = self._bajada(clave, d[:16].hex())
        if not b:
            return
        b["bytes"] += len(d) - 16
        try:
            if b["bytes"] > b["tam"]:
                raise OSError("más de lo anunciado")
            b["f"].write(memoryview(d)[16:])
            b["suma"].update(memoryview(d)[16:])
        except (OSError, ValueError):
            self._fin_bajada(k, "No se pudo guardar (¿disco lleno?).", True, b)

    def _al_fin(self, c, p, d):
        k, b = self._bajada(p["clave"], str(d.get("vez")))
        if not b:
            return
        if b["bytes"] != b["tam"] or b["suma"].hexdigest() != d.get("sha"):
            return self._fin_bajada(k, "Llegó incompleto o dañado. Vuelve a pulsar «Descargar».", True, b)
        try:
            b["f"].close()
            destino = dejar(b["parcial"], Path(b["parcial"]).parent / partes_seguras(b["nombre"])[-1])   # la carpeta pudo cambiar entre medias
        except OSError:
            return self._fin_bajada(k, "No se pudo guardar en la carpeta de descargas.", b=b)
        self._cambia("UPDATE mensajes SET ruta=? WHERE clave=? AND id=? AND mio=0", str(destino), *k)
        with self.lock:
            self.bajadas.pop(k, None)
            self.rev += 1
        sistema.notificar("Nidus · recibido", f"Un archivo de {self.nombre(p)}: {destino.name}")

    def _fin_bajada(self, k, error, borrar=False, b=None):
        """Con `b`, solo si sigue siendo esa bajada: pudo pararse y volver a pedirse."""
        with self.lock:
            actual = self.bajadas.get(k)
            if not actual or b and actual is not b:
                return False
            del self.bajadas[k]
            self.errores_bajada[k[1]] = error
            self.rev += 1
            try:
                actual["f"].close()
            except OSError:
                pass        # lo que faltaba por escribir no cupo
            try:
                if borrar:
                    Path(actual["parcial"]).unlink(missing_ok=True)
            except OSError:
                pass
        return True

    def _cortada(self, k, b):
        """El canal se fue a mitad de una bajada (falló la wifi, o los dos llamaron a la vez y sobraba uno): sigue sola."""
        if not self._fin_bajada(k, SIGUE, b=b):
            return
        clave, mid = k
        primero = 0 if b["bytes"] - b["desde"] > 1024 * 1024 else b["veces"] + 1      # si avanza, se insiste; si no, se deja

        def f():
            for n in range(primero, len(REANUDAR)):
                time.sleep(REANUDAR[n])
                if self.parado or not self.cfg.get("activo") or self.errores_bajada.get(mid) != SIGUE:
                    break
                try:
                    return self.descargar(clave, mid, n)
                except (OSError, ValueError, LookupError):
                    pass        # aún no hay camino
            with self.lock:
                if self.errores_bajada.get(mid) == SIGUE and k not in self.bajadas:
                    self.errores_bajada[mid] = CORTADA
                    self.rev += 1
        threading.Thread(target=f, daemon=True).start()

    def descargar(self, clave, mid, veces=0):
        r = self._q("SELECT * FROM mensajes WHERE clave=? AND id=? AND mio=0 AND tipo='archivo'", clave, mid)
        p = self.persona(clave)
        if not r or not p or p["estado"] != "ok":
            raise ValueError("Ese archivo ya no está en el chat.")
        k = (clave, mid)
        if k in self.bajadas:
            return
        c = self._canal(clave)          # lo primero: puede tardar, y mientras se puede pulsar otra vez
        carpeta = Path(self.ls.cfg["carpeta"])
        carpeta.mkdir(parents=True, exist_ok=True)
        parcial = carpeta / f".nidus-{mid}.parte"
        with self.lock:
            if k in self.bajadas or self._ya_bajado(clave, mid):      # otra pulsación pudo empezarla, y hasta acabarla
                return
            hay = parcial.stat().st_size if parcial.exists() else 0
            if hay > r[0]["tam"]:
                hay = 0
            if shutil.disk_usage(carpeta).free < r[0]["tam"] - hay + 200 * 1024 * 1024:
                raise ValueError("No cabe en el disco de tu carpeta de descargas.")
            b = {"f": open(parcial, "ab" if hay else "wb"), "parcial": str(parcial), "bytes": hay, "tam": r[0]["tam"],
                 "nombre": r[0]["texto"], "canal": c, "vez": secrets.token_hex(16), "suma": hashlib.sha256(),
                 "desde": hay, "veces": veces}
            self.errores_bajada.pop(mid, None)
            self.bajadas[k] = b
            self.rev += 1

        def pedir():
            try:
                with open(parcial, "rb") as f:      # lo que ya estaba también se comprueba al final
                    falta = hay
                    while falta and (t := f.read(min(TROZO, falta))):
                        b["suma"].update(t)
                        falta -= len(t)
                c.enviar({"t": "pedir", "id": mid, "desde": hay, "vez": b["vez"]})
            except (OSError, ValueError):
                self._cortada(k, b)
        threading.Thread(target=pedir, daemon=True).start()

    def _ya_bajado(self, clave, mid):
        r = self._q("SELECT ruta FROM mensajes WHERE clave=? AND id=? AND ruta!=''", clave, mid)
        return bool(r) and os.path.isfile(r[0][0])

    def parar(self, clave, mid):
        b = self.bajadas.get((clave, mid))
        if not b:
            return
        self._fin_bajada((clave, mid), "", True, b)
        try:
            b["canal"].enviar({"t": "parar", "vez": b["vez"]})
        except (OSError, ValueError):
            pass        # ya se había cortado

    def imagen(self, clave, mid):
        """(tipo, bytes) de una foto del chat para verla en la ventana. Solo las rutas que guardó Nidus."""
        r = self._q("SELECT ruta FROM mensajes WHERE clave=? AND id=? AND tipo='archivo' AND ruta!=''", clave, mid)
        ruta = Path(r[0][0]) if r else None
        tipo = ruta and IMAGENES.get(ruta.suffix.lower())
        if not tipo or not ruta.is_file() or ruta.stat().st_size > IMAGEN_MAX:
            raise ValueError("Sin vista previa.")
        return tipo, ruta.read_bytes()

    def archivo(self, clave, mid):
        """Ruta en este PC de un archivo del chat (enviado o ya descargado), para llevarlo al móvil."""
        r = self._q("SELECT ruta FROM mensajes WHERE clave=? AND id=? AND tipo='archivo' AND ruta!=''", clave, mid)
        if not r or not os.path.isfile(r[0][0]):
            raise ValueError("Ese archivo no está en el PC. Descárgalo primero.")
        return r[0][0]

    # ---------- lo que sale
    def _empujar(self, clave):
        """Manda lo pendiente (mensajes, borrados y «leído») en otro hilo. Si no hay camino, queda para luego."""
        def f():
            try:
                c = self._canal(clave)
                with c.__dict__.setdefault("cola", threading.Lock()):
                    mandados = c.__dict__.setdefault("mandados", set())
                    for m in self._q("SELECT * FROM mensajes WHERE clave=? AND mio=1 AND estado='pendiente' ORDER BY n", clave):
                        marca = (m["id"], m["tipo"])
                        if marca in mandados:
                            continue
                        c.enviar({"t": "borra", "id": m["id"]} if m["tipo"] == "borrado" else
                                 {"t": "msj", "id": m["id"], "tipo": m["tipo"], "texto": m["texto"], "tam": m["tam"], "hora": m["hora"]})
                        mandados.add(marca)
                    vistos = [m[0] for m in self._q("SELECT id FROM mensajes WHERE clave=? AND mio=0 AND estado='visto' LIMIT 500", clave)]
                    if vistos and self.cfg.get("leidos", True):
                        c.enviar({"t": "leido", "ids": vistos})
                    for i in vistos:
                        self._cambia("UPDATE mensajes SET estado='leido' WHERE clave=? AND id=? AND mio=0", clave, i)
                self.reintentos[clave] = (time.time() + 30, 0)
            except (OSError, ValueError, TypeError, sqlite3.Error):   # sqlite3: Nidus se está cerrando, o el disco falla
                _, veces = self.reintentos.get(clave, (0, 0))
                self.reintentos[clave] = (time.time() + ESPERAS[min(veces, len(ESPERAS) - 1)], veces + 1)
                self.rev += 1
        if not self.persona(clave):      # un desconocido que solo ha llamado: nada que mandarle ni que recordar
            return
        self.reintentos.setdefault(clave, (0, 0))
        self.reintentos[clave] = (time.time() + 60, self.reintentos[clave][1])   # mientras se intenta, que nadie más lo intente
        threading.Thread(target=f, daemon=True).start()

    def nombre(self, p):
        return p["nombre"] or p["alias"] or "Sin nombre"

    def _mia(self, clave):
        p = self.persona(clave)
        if not p or p["estado"] != "ok":
            raise ValueError("Primero acepta a esa persona.")
        return p

    def enviar(self, clave, texto, tipo="texto", tam=0, ruta=""):
        self._mia(clave)
        texto = str(texto).replace("\0", "").strip()
        if not texto:
            raise ValueError("Escribe algo.")
        if len(texto) > TEXTO_MAX:
            raise ValueError(f"Demasiado largo (máximo {TEXTO_MAX} caracteres): envíalo como archivo.")
        mid = secrets.token_hex(16)
        self._cambia("INSERT INTO mensajes(clave,id,mio,tipo,texto,tam,ruta,hora,estado) VALUES(?,?,1,?,?,?,?,?,'pendiente')",
                     clave, mid, tipo, texto, tam, ruta, time.time())
        self._empujar(clave)
        return mid

    def ofrecer(self, clave, ruta):
        if not os.path.isfile(ruta):
            raise ValueError("Elige un archivo.")
        return self.enviar(clave, os.path.basename(ruta)[:200], "archivo", os.path.getsize(ruta), os.path.abspath(ruta))

    def subir(self, clave, nombre, trozos):
        """Un archivo que llega de la ventana (soltado o pegado) o del móvil: se guarda en «Enviados» y se ofrece."""
        self._mia(clave)
        carpeta = Path(self.ls.cfg["carpeta"]) / "Enviados"
        return self.ofrecer(clave, str(guardar_flujo(carpeta / partes_seguras(nombre)[-1][:200], trozos)))

    def _si_puede(self, clave, d):
        """Manda un aviso que no es un mensaje. Si el canal se cierra justo ahora, no es un error: al volver se saluda otra vez."""
        c = self.canales.get(clave)
        if c and c.abierto:
            with contextlib.suppress(OSError, ValueError):
                c.enviar(d)

    def escribiendo(self, clave):
        self._mia(clave)
        self._si_puede(clave, {"t": "escribiendo"})

    def leer(self, clave, antes=0, desde=0):
        """Los últimos 60 mensajes, los 60 anteriores a `antes` o todo lo que la ventana ya enseña, a partir de `desde`."""
        p = self.persona(clave)
        if not p:
            raise ValueError("Esa conversación ya no existe.")
        rev = self.rev      # antes de leer: lo que cambie entre medias se pedirá otra vez
        tope = 2000 if desde else 60
        filas = self._q("SELECT * FROM mensajes WHERE clave=? AND n<? AND n>=? ORDER BY n DESC LIMIT ?", clave, antes or 2 ** 62, desde, tope)
        mas = len(filas) == tope or desde and self._q("SELECT 1 FROM mensajes WHERE clave=? AND n<? LIMIT 1", clave, desde)
        out = []
        for m in reversed(filas):
            b = self.bajadas.get((clave, m["id"]))
            out.append({"n": m["n"], "id": m["id"], "mio": bool(m["mio"]), "tipo": m["tipo"], "texto": m["texto"], "tam": m["tam"],
                        "hora": m["hora"], "estado": m["estado"], "ruta": m["ruta"] if m["ruta"] and os.path.exists(m["ruta"]) else "",
                        "imagen": bool(m["ruta"]) and Path(m["ruta"]).suffix.lower() in IMAGENES and m["tam"] <= IMAGEN_MAX,
                        "bajando": round(100 * b["bytes"] / max(1, b["tam"])) if b else None, "error": self.errores_bajada.get(m["id"], "")})
        return {"mensajes": out, "mas": bool(mas), "rev": rev}

    def visto(self, clave):
        """La ventana tiene abierta esa conversación."""
        self.mirando = (clave, time.time())
        p = self.persona(clave)
        if p and p["estado"] == "ok" and self._cambia("UPDATE mensajes SET estado='visto' WHERE clave=? AND mio=0 AND estado='nuevo'", clave):
            if self.canales.get(clave):   # si no está conectado, se le dirá cuando vuelva
                self._empujar(clave)

    def borrar(self, clave, mid="", para_todos=False):
        if not mid:
            self._cambia("DELETE FROM mensajes WHERE clave=?", clave)
        elif para_todos:
            if self._cambia("UPDATE mensajes SET tipo='borrado', texto='', ruta='', tam=0, estado='pendiente' WHERE clave=? AND id=? AND mio=1", clave, mid):
                self._empujar(clave)
        else:
            self._cambia("DELETE FROM mensajes WHERE clave=? AND id=?", clave, mid)

    # ---------- personas
    def iniciar_con(self, destino):
        """destino: «r:huella» (tu red), «c:código» (contacto de Conecta) o «b:MAC» (Bluetooth). Devuelve su clave."""
        if self.roto:
            raise ValueError(self.roto)
        tipo, valor = destino[:2], destino[2:]
        datos, c = {}, None
        if tipo == "c:":
            k = next((x for x in self.conecta.cfg["contactos"] if x["codigo"] == valor), None)
            if not k:
                raise ValueError("Ese contacto ya no existe.")
            datos = {"nombre": k["nombre"], "codigo": k["codigo"], "ficha": k.get("ficha", ""), "huella": k.get("huella", "")}
            clave = k.get("clave", "")
            if not clave:
                c = canal.abrir(canal.marcar("127.0.0.1", self.conecta.tunel(valor), 30), self.puerta.semilla(), "chat", "", "internet")
                c.en_uso = lambda: self.conecta.sigue_en_uso(valor)
        elif tipo == "r:":
            d = self.ls.dispositivos.get(valor)
            if not d:
                raise ValueError("Ese equipo ya no está disponible. Pulsa «Buscar».")
            if d["modelo"] != "Nidus":
                raise ValueError(f"{d['alias']} no usa Nidus: puedes enviarle mensajes y archivos desde «Enviar y recibir».")
            # siempre se le pregunta quién es: la huella la anuncia cualquiera, la identidad hay que demostrarla
            c = canal.abrir(canal.marcar(d["ip"], d["puerto"]), self.puerta.semilla(), "chat", "", "red")
            clave, datos = "", {"huella": valor, "alias": limpio(d["alias"], 40)}
        elif tipo == "b:" and bluetooth.MAC.fullmatch(valor):
            c = canal.abrir(bluetooth.marcar(valor), self.puerta.semilla(), "chat", "", "bluetooth")
            clave, datos = "", {"bt": valor}
        else:
            raise ValueError("Destino no válido.")
        if c:
            clave = c.clave
        previo = self.persona(clave)
        if previo and previo["nombre"]:
            datos.pop("nombre", None)
        self._alta(clave, "ok", **datos)
        self._fijar(clave, estado="ok")
        if c:
            threading.Thread(target=self._atender, args=(c,), daemon=True).start()
        return clave

    def aceptar(self, clave, si):
        if not si:
            return self.quitar(clave)
        p = self.persona(clave)
        if not p:
            return
        self._fijar(clave, estado="ok", nombre=p["nombre"] or p["alias"])      # se queda con el nombre que viste al aceptar
        self._si_puede(clave, self._perfil(self.persona(clave)))

    def bloquear(self, clave, si):
        self._fijar(clave, estado="bloqueado" if si else "ok")
        c = self.canales.get(clave)
        if si and c:
            c.cerrar()

    def quitar(self, clave):
        self._cambia("DELETE FROM mensajes WHERE clave=?", clave)
        self._cambia("DELETE FROM personas WHERE clave=?", clave)
        c = self.canales.get(clave)
        if c:
            c.cerrar()

    def ficha(self, clave):
        p = self.persona(clave)
        if not p:
            raise ValueError("Esa persona ya no está.")
        return {"clave": clave, "nombre": self.nombre(p), "alias": p["alias"], "comprobada": bool(p["comprobada"]), "estado": p["estado"],
                "seguridad": canal.codigo_seguridad(clave, self.conecta.clave.hex())}

    def cambiar(self, clave, nombre=None, comprobada=None):
        if nombre is not None:
            self._fijar(clave, nombre=limpio(nombre, 40))
        if comprobada is not None:
            self._fijar(clave, comprobada=int(bool(comprobada)))

    def ajustes(self, b):
        for k in ("activo", "leidos", "desconocidos", "bluetooth"):
            if k in b:
                self.cfg[k] = bool(b[k])
        self.guardar()
        self._ajustar_bt()
        if not self.cfg["activo"]:
            for c in list(self.canales.values()):
                c.cerrar()

    def estado(self):
        ahora = time.time()
        rev, filas = self._resumen
        if rev != self.rev:
            rev = self.rev
            filas = [dict(r) for r in self._q(
                "SELECT p.*, m.texto, m.hora, m.mio, m.estado AS mestado, m.tipo, "
                "(SELECT COUNT(*) FROM mensajes x WHERE x.clave=p.clave AND x.mio=0 AND x.estado='nuevo') AS nuevos, "
                "(SELECT MAX(n) FROM mensajes z WHERE z.clave=p.clave AND z.mio=0 AND z.estado='nuevo') AS llegada "
                "FROM personas p LEFT JOIN mensajes m ON m.n=(SELECT MAX(n) FROM mensajes y WHERE y.clave=p.clave) "
                "ORDER BY COALESCE(m.hora, p.creada) DESC LIMIT 500")]
            self._resumen = (rev, filas)
        personas = []
        for r in filas:
            c = self.canales.get(r["clave"])
            personas.append({"clave": r["clave"], "nombre": self.nombre(r), "estado": r["estado"], "comprobada": bool(r["comprobada"]),
                             "nuevos": r["nuevos"], "en_linea": bool(c and c.abierto), "via": c.via if c and c.abierto else "",
                             "escribiendo": self.escribe.get(r["clave"], 0) > ahora,
                             "ultimo": {"texto": (r["texto"] or "")[:90], "hora": r["hora"], "mio": bool(r["mio"]), "tipo": r["tipo"],
                                        "estado": r["mestado"]} if r["hora"] else None})
        # «llegada»: el orden en que entró el último sin leer. No es su hora, que la pone quien escribe y puede llegar con retraso.
        return {"activo": bool(self.cfg.get("activo")), "rev": rev,
                "llegada": max((r["llegada"] or 0 for r in filas if r["estado"] != "bloqueado"), default=0), "personas": personas, "bajando": len(self.bajadas),
                "nuevos": sum(p["nuevos"] or 0 for p in personas if p["estado"] != "bloqueado"),
                "ajustes": {k: bool(self.cfg.get(k)) for k in ("leidos", "desconocidos", "bluetooth")},
                "bluetooth": {"hay": bluetooth.disponible(), "error": self.bt.error}, "roto": self.roto}


ACCIONES = {k[4:] for k in dir(Chat) if k.startswith("_al_")}
