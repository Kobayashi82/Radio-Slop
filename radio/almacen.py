"""Piezas, cola, historial y posición de la emisión (SQLite + carpetas)."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

from . import audio

ESQUEMA = """
CREATE TABLE IF NOT EXISTS piezas (
  id TEXT PRIMARY KEY, tipo TEXT NOT NULL, titulo TEXT NOT NULL, estado TEXT NOT NULL, orden INTEGER NOT NULL,
  carpeta TEXT NOT NULL, audio TEXT NOT NULL, duracion REAL NOT NULL, ganancia REAL NOT NULL DEFAULT 0,
  info TEXT NOT NULL DEFAULT '{}', creada REAL NOT NULL, caduca REAL);
CREATE INDEX IF NOT EXISTS piezas_cola ON piezas(estado, orden);
CREATE TABLE IF NOT EXISTS emisiones (
  id INTEGER PRIMARY KEY, pieza TEXT NOT NULL REFERENCES piezas(id), inicio REAL NOT NULL, fin REAL,
  repeticion INTEGER NOT NULL DEFAULT 0, posicion REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS votos (pieza TEXT PRIMARY KEY REFERENCES piezas(id), valor INTEGER NOT NULL);
"""
TIPOS = ("cancion", "locucion", "cuna")


def slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40] or "sin-titulo"


class Almacen:
    def __init__(self, datos: Path):
        self.datos = Path(datos)
        self.datos.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.datos / "radio.db", check_same_thread=False, timeout=15, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(ESQUEMA)

    def cerrar(self):
        with self._lock:
            self._db.close()

    def _filas(self, sql, *args) -> list[dict]:
        with self._lock:
            return [dict(f) for f in self._db.execute(sql, args)]

    def _una(self, sql, *args) -> dict | None:
        filas = self._filas(sql, *args)
        return filas[0] if filas else None

    # -- Cola
    def anadir(self, audio: Path, tipo: str, titulo: str, duracion: float, ganancia: float = 0.0,
               info: dict | None = None, caduca: float | None = None, pid: str | None = None,
               estado: str = "lista") -> str:
        if tipo not in TIPOS:
            raise ValueError(f"tipo desconocido: {tipo}")
        # Con un id propio se puede repetir la llamada sin duplicar la pieza.
        if pid and self._una("SELECT id FROM piezas WHERE id=?", pid):
            return pid
        pid = pid or uuid.uuid4().hex[:12]
        ahora = time.time()
        carpeta = self.datos / "cola" / f"{datetime.fromtimestamp(ahora):%Y%m%d-%H%M%S}_{tipo}_{slug(titulo)}_{pid}"
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = "audio" + Path(audio).suffix.lower()
        shutil.copy2(audio, carpeta / nombre)
        ficha = {"id": pid, "tipo": tipo, "titulo": titulo, "duracion": duracion,
                 "generada": datetime.fromtimestamp(ahora).isoformat(timespec="seconds"), **(info or {})}
        self._escribir_ficha(carpeta, ficha)
        with self._lock:
            self._db.execute(
                "INSERT INTO piezas VALUES (?,?,?,?,(SELECT COALESCE(MAX(orden),0)+1 FROM piezas),?,?,?,?,?,?,?)",
                (pid, tipo, titulo, estado, self._rel(carpeta), nombre, duracion, ganancia,
                 json.dumps(info or {}, ensure_ascii=False), ahora, caduca))
        return pid

    def reemplazar(self, pid: str, audio: Path, titulo: str, duracion: float, ganancia: float, info: dict) -> bool:
        """Otro audio para una pieza que aún espera en la cola, sin moverla de su sitio (Mix: los locutores han cambiado de
        idioma). Si ya ha empezado a sonar, se queda como estaba. El audio viejo no se borra: puede estar abriéndose ya."""
        with self._lock:
            p = self._una("SELECT * FROM piezas WHERE id=? AND estado='lista'", pid)
            if not p:
                return False
            carpeta = self.datos / p["carpeta"]
            nombre = f"audio-{uuid.uuid4().hex[:6]}{Path(audio).suffix.lower()}"
            shutil.copy2(audio, carpeta / nombre)
            if not self._db.execute("UPDATE piezas SET titulo=?, audio=?, duracion=?, ganancia=?, info=? WHERE id=? AND estado='lista'", (
                    titulo, nombre, duracion, ganancia, json.dumps(info, ensure_ascii=False), pid)).rowcount:
                (carpeta / nombre).unlink(missing_ok=True)
                return False
            try:
                ficha = json.loads((carpeta / "info.json").read_text(encoding="utf-8"))
                self._escribir_ficha(carpeta, {**ficha, **info, "titulo": titulo, "duracion": duracion})
            except (OSError, ValueError):
                pass
            return True

    def claves_recientes(self, n: int = 300) -> set[str]:
        """Claves (sha o yt:id) de las canciones reales emitidas hace poco o en cola."""
        filas = self._filas("SELECT json_extract(p.info,'$.clave') k FROM emisiones e JOIN piezas p ON p.id=e.pieza "
                            "WHERE p.tipo='cancion' ORDER BY e.id DESC LIMIT ?", n)
        filas += self._filas("SELECT json_extract(info,'$.clave') k FROM piezas WHERE estado='lista'")
        return {f["k"] for f in filas if f["k"]}

    def votadas(self) -> tuple[dict[str, str], set[str]]:
        """Canciones reales votadas, por clave: las que gustan (con su artista) y las que no."""
        filas = self._filas("SELECT json_extract(p.info,'$.clave') k, json_extract(p.info,'$.artista') a, v.valor "
                            "FROM votos v JOIN piezas p ON p.id=v.pieza WHERE json_extract(p.info,'$.clave') IS NOT NULL")
        return {f["k"]: f["a"] or "" for f in filas if f["valor"] > 0}, {f["k"] for f in filas if f["valor"] < 0}

    def cola(self) -> list[dict]:
        return self._filas("SELECT * FROM piezas WHERE estado='lista' AND (caduca IS NULL OR caduca>?) ORDER BY orden",
                           time.time())

    def siguiente(self, sin_repetir: int) -> tuple[dict, bool] | None:
        """La primera de la cola o, si está vacía, una canción ya emitida. Devuelve (pieza, es_repetición)."""
        cola = self.cola()
        if cola:
            return cola[0], False
        # Con pocas canciones, se afloja la regla antes que quedarse en silencio.
        vale = ("estado='emitida' AND tipo='cancion' AND COALESCE(json_extract(info,'$.repetible_hasta'),9e12)>"
                f"{time.time():.0f} AND id NOT IN (SELECT pieza FROM votos WHERE valor<0)")
        total = self._una(f"SELECT COUNT(*) n FROM piezas WHERE {vale}")["n"]
        n = min(sin_repetir, max(total - 1, 0))
        p = self._una(
            f"SELECT * FROM piezas WHERE {vale} AND id NOT IN ("
            "  SELECT e.pieza FROM emisiones e JOIN piezas q ON q.id=e.pieza WHERE q.tipo='cancion'"
            "  GROUP BY e.pieza ORDER BY MAX(e.id) DESC LIMIT ?) ORDER BY abs(RANDOM() % 1000) + COALESCE((SELECT 500 FROM votos v WHERE v.pieza=piezas.id AND v.valor>0),0) DESC "
            "LIMIT 1", n)
        return (p, True) if p else None

    def cuna(self, cada: int) -> dict | None:
        """Una coletilla sin estrenar, si ya toca."""
        ultimas = self._filas("SELECT p.tipo FROM emisiones e JOIN piezas p ON p.id=e.pieza ORDER BY e.id DESC LIMIT ?", cada)
        if any(p["tipo"] == "cuna" for p in ultimas):
            return None
        return self._una("SELECT * FROM piezas WHERE tipo='cuna' AND estado='reserva' ORDER BY orden LIMIT 1")

    def en_cola(self, pid: str) -> bool:
        return bool(self._una("SELECT 1 FROM piezas WHERE id=? AND estado='lista'", pid))

    def en_reserva(self) -> list[dict]:
        return self._filas("SELECT * FROM piezas WHERE tipo='cuna' AND estado='reserva' ORDER BY orden")

    def cunas(self, n: int = 150) -> list[dict]:
        """Las últimas hechas, de la más nueva a la más vieja, con su voto, y todas las votadas."""
        return self._filas("SELECT p.estado, p.info, COALESCE(v.valor,0) voto FROM piezas p LEFT JOIN votos v ON v.pieza=p.id WHERE p.tipo='cuna' "
                           "AND (v.valor IS NOT NULL OR p.id IN (SELECT id FROM piezas WHERE tipo='cuna' ORDER BY orden DESC LIMIT ?)) "
                           "ORDER BY p.orden DESC", n)

    def ultima_cancion(self) -> dict | None:
        """La última que sonará: la del final de la cola o, si no hay, la última emitida."""
        cola = [p for p in self.cola() if p["tipo"] == "cancion"]
        return cola[-1] if cola else self._una(
            "SELECT p.* FROM emisiones e JOIN piezas p ON p.id=e.pieza WHERE p.tipo='cancion' ORDER BY e.id DESC LIMIT 1")

    def titulos(self, n: int) -> list[str]:
        return [f["titulo"] for f in self._filas(
            "SELECT titulo FROM piezas WHERE tipo='cancion' ORDER BY orden DESC LIMIT ?", n)]

    def hueco(self, menos: list[str] = ()) -> tuple[int, dict | None]:
        """Cuántas piezas sonarán antes y delante de cuál se puede colar algo: siempre detrás de una canción.

        Detrás de la que suena, si aún no puede estar cargada la siguiente; si no, detrás de la próxima.
        """
        cola = [p for p in self.cola() if p["id"] not in menos]
        ahora = self._una("SELECT p.tipo, p.duracion-e.posicion queda FROM emisiones e JOIN piezas p ON p.id=e.pieza "
                          "WHERE e.fin IS NULL ORDER BY e.id DESC LIMIT 1")
        if cola and ahora and ahora["tipo"] == "cancion" and ahora["queda"] > 45:
            return 0, cola[0]
        return next(((i, b) for i, (a, b) in enumerate(zip(cola, cola[1:]), 1) if a["tipo"] == "cancion"), (len(cola), None))

    def adelantar(self, ids: list[str]) -> bool:
        """Cuela unas piezas lo antes posible."""
        with self._lock:
            i, _ = self.hueco(ids)
            cola = [p for p in self.cola() if p["id"] not in ids]
            # Nunca por delante de las peticiones que ya esperaban.
            i = max([i] + [k for k, p in enumerate(cola, 1) if json.loads(p["info"]).get("peticion")])
            sitio = cola[i] if i < len(cola) else None
            if not sitio:
                return False
            # La charla de detrás ya no puede comentar la canción que tenía delante.
            if sitio["tipo"] != "cancion":
                self._sin_comentario(sitio)
            self._db.execute("BEGIN")
            self._db.execute("UPDATE piezas SET orden=orden+? WHERE orden>=?", (len(ids), sitio["orden"]))
            for k, i in enumerate(ids):
                self._db.execute("UPDATE piezas SET orden=? WHERE id=?", (sitio["orden"] + k, i))
            self._db.execute("COMMIT")
            return True

    def _sin_comentario(self, p: dict):
        """Quita del principio de una charla lo que dice de la canción anterior."""
        info = json.loads(p["info"])
        turnos, lineas = info.get("turnos", []), info.get("subtitulos", [])
        resto = [t for t in turnos if t.get("parte") != "salida"]
        if not resto or len(resto) == len(turnos):
            return

        def letras(t):
            return len(re.sub(r"<[^<>]+>|\s", "", t))
        fuera = sum(letras(t["texto"]) for t in turnos if t.get("parte") == "salida")
        k = 0
        while k < len(lineas) and fuera > 0:
            fuera -= letras(lineas[k][2])
            k += 1
        if fuera or k >= len(lineas):  # no cuadra con los subtítulos: mejor dejarla como está
            return
        corte = max(0.0, lineas[k][0] - 0.1)
        ruta = self.ruta_audio(p)
        corto = ruta.with_name("corto" + ruta.suffix)
        try:
            audio.desde(ruta, corte, corto)
            corto.replace(ruta)
        except (OSError, subprocess.CalledProcessError):
            corto.unlink(missing_ok=True)
            return
        info["turnos"] = resto
        info["subtitulos"] = [[round(x - corte, 2), round(y - corte, 2), *z] for x, y, *z in lineas[k:]]
        self._db.execute("UPDATE piezas SET info=?, duracion=? WHERE id=?",
                         (json.dumps(info, ensure_ascii=False), max(1.0, p["duracion"] - corte), p["id"]))

    def bloque_de_peticion(self, pid: int) -> str | None:
        try:
            f = self._una("SELECT id FROM bloques WHERE json_extract(plan,'$.peticion.id')=? ORDER BY n DESC LIMIT 1", pid)
        except sqlite3.OperationalError:  # aún no se ha producido nada
            return None
        return f["id"] if f else None

    # -- Me gusta / no me gusta
    def votar(self, pid: str, valor: int) -> bool:
        p = self.emitida(pid)
        if not p or p["tipo"] not in ("cancion", "cuna") or valor not in (-1, 0, 1):
            return False
        with self._lock:
            if valor:
                self._db.execute("INSERT OR REPLACE INTO votos VALUES (?,?)", (pid, valor))
            else:
                self._db.execute("DELETE FROM votos WHERE pieza=?", (pid,))
        return True

    def voto(self, pid: str) -> int:
        f = self._una("SELECT valor FROM votos WHERE pieza=?", pid)
        return f["valor"] if f else 0

    def gusto(self) -> dict[str, float]:
        """Por estilo, cuánto más o menos debe salir. Un voto suelto mueve poco; varios, mucho. Nunca llega a cero."""
        return {f["g"]: max(0.15, min(3.0, (f["si"] + 1.5) / (f["no"] + 1.5))) for f in self._filas(
            "SELECT json_extract(p.info,'$.genero') g, SUM(v.valor>0) si, SUM(v.valor<0) no FROM votos v "
            "JOIN piezas p ON p.id=v.pieza GROUP BY g") if f["g"]}

    def descartar(self, pid: str):
        with self._lock:
            self._db.execute("UPDATE piezas SET estado='descartada' WHERE id=?", (pid,))

    # -- Emisión
    def empezar(self, pieza: dict, repeticion: bool) -> int:
        """Apunta que la pieza empieza a sonar y, la primera vez, la pasa de cola/ a emision/<fecha>/<hora>_..."""
        ahora = time.time()
        with self._lock:
            if not repeticion:
                self._archivar(pieza, ahora)
            self._db.execute("UPDATE emisiones SET fin=? WHERE fin IS NULL", (ahora,))
            return self._db.execute("INSERT INTO emisiones(pieza,inicio,repeticion) VALUES (?,?,?)",
                                    (pieza["id"], ahora, int(repeticion))).lastrowid

    def _archivar(self, pieza: dict, ahora: float):
        origen = self.datos / pieza["carpeta"]
        d = datetime.fromtimestamp(ahora)
        destino = self.datos / "emision" / f"{d:%Y-%m-%d}" / f"{d:%H%M%S}_{pieza['tipo']}_{slug(pieza['titulo'])}"
        if destino.exists():
            destino = destino.with_name(f"{destino.name}_{pieza['id']}")
        destino.parent.mkdir(parents=True, exist_ok=True)
        # Si el disco no deja mover (archivo abierto), se queda donde está.
        try:
            origen.rename(destino)
        except OSError:
            destino = origen
        self._db.execute("UPDATE piezas SET estado='emitida', carpeta=? WHERE id=?", (self._rel(destino), pieza["id"]))
        pieza["carpeta"], pieza["estado"] = self._rel(destino), "emitida"
        try:
            ficha = json.loads((destino / "info.json").read_text(encoding="utf-8"))
            self._escribir_ficha(destino, {**ficha, "emitida": d.isoformat(timespec="seconds")})
        except (OSError, ValueError):
            pass

    def posicion(self, emision: int, segundos: float):
        with self._lock:
            self._db.execute("UPDATE emisiones SET posicion=? WHERE id=?", (segundos, emision))

    def terminar(self, emision: int):
        with self._lock:
            self._db.execute("UPDATE emisiones SET fin=? WHERE id=?", (time.time(), emision))

    def pendiente(self) -> tuple[dict, int, float] | None:
        """Lo que quedó a medias al parar: (pieza, emisión, segundo)."""
        e = self._una("SELECT * FROM emisiones WHERE fin IS NULL ORDER BY id DESC LIMIT 1")
        p = e and self._una("SELECT * FROM piezas WHERE id=?", e["pieza"])
        return (p, e["id"], e["posicion"]) if p and p["estado"] != "descartada" else None

    def historial(self, n: int = 30) -> list[dict]:
        return self._filas("SELECT e.inicio, e.repeticion, p.estado, p.id, p.tipo, p.titulo, p.duracion, p.info FROM emisiones e "
                           "JOIN piezas p ON p.id=e.pieza WHERE e.fin IS NOT NULL AND p.tipo<>'cuna' ORDER BY e.id DESC LIMIT ?", n)

    def gustadas(self, desde: float) -> list[dict]:
        """Las canciones con voto a favor que han sonado desde entonces, las más oídas primero."""
        return self._filas("SELECT p.id, p.titulo, p.info, COUNT(e.id) veces FROM votos v JOIN piezas p ON p.id=v.pieza "
                           "JOIN emisiones e ON e.pieza=p.id WHERE v.valor>0 AND p.tipo='cancion' AND e.inicio>? "
                           "GROUP BY p.id ORDER BY veces DESC, MAX(e.inicio) DESC LIMIT 12", desde)

    def pieza(self, pid: str) -> dict | None:
        return self._una("SELECT * FROM piezas WHERE id=?", pid)

    def emitida(self, pid: str) -> dict | None:
        """Lo que ya ha sonado; si está «archivada», queda el texto pero no el audio."""
        return self._una("SELECT * FROM piezas WHERE id=? AND estado IN ('emitida','archivada')", pid)

    # -- Espacio
    def ocupado(self) -> int:
        """Bytes de todo lo generado."""
        return sum(os.path.getsize(os.path.join(r, f)) for c in ("cola", "emision", "taller")
                   for r, _, fs in os.walk(self.datos / c) for f in fs if os.path.exists(os.path.join(r, f)))

    def hay_algo(self) -> bool:
        return self.siguiente(0) is not None

    def limpiar(self, tope: int, dias_malas: float = 7) -> tuple[int, int]:
        """Borra el audio de lo más viejo hasta caber en el tope. Devuelve (piezas, bytes).

        Las canciones con «no me gusta» se van a los pocos días aunque quepan; las de «me gusta», nunca. La ficha y el texto
        se quedan.
        """
        ahora = time.time()
        # Nada que esté sonando o acabe de sonar.
        filas = self._filas(
            "SELECT p.*, COALESCE(v.valor,0) voto, MAX(e.inicio) ultima FROM piezas p JOIN emisiones e ON e.pieza=p.id "
            "LEFT JOIN votos v ON v.pieza=p.id WHERE p.estado='emitida' GROUP BY p.id "
            "HAVING SUM(e.fin IS NULL)=0 AND ultima<? ORDER BY ultima", ahora - 3600)
        malas = [p for p in filas if p["voto"] < 0 and p["ultima"] < ahora - dias_malas * 86400]
        resto = [p for p in filas if p["tipo"] != "cancion"] + [p for p in filas if p["tipo"] == "cancion" and p["voto"] == 0] + [
            p for p in filas if p["voto"] < 0 and p not in malas]
        total, piezas, libres = self.ocupado(), 0, 0
        for p in malas + resto:
            if p not in malas and total - libres <= tope:
                break
            f = self.ruta_audio(p)
            try:
                n = f.stat().st_size if f.exists() else 0
                f.unlink(missing_ok=True)
            except OSError:  # alguien lo está leyendo: otra vez será
                continue
            with self._lock:
                self._db.execute("UPDATE piezas SET estado='archivada' WHERE id=?", (p["id"],))
            piezas, libres = piezas + 1, libres + n
        return piezas, libres

    def ruta_audio(self, pieza: dict) -> Path:
        return self.datos / pieza["carpeta"] / pieza["audio"]

    def _rel(self, p: Path) -> str:
        return p.relative_to(self.datos).as_posix()

    @staticmethod
    def _escribir_ficha(carpeta: Path, ficha: dict):
        (carpeta / "info.json").write_text(json.dumps(ficha, ensure_ascii=False, indent=2), encoding="utf-8")
