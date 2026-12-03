"""Peticiones de oyentes. Lo que escriben es solo un tema: se limpia, lo modera el modelo y nunca se lee tal cual."""
import hashlib
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from .programador import GENEROS

ESQUEMA = """
CREATE TABLE IF NOT EXISTS peticiones (
  id INTEGER PRIMARY KEY, creada REAL NOT NULL, origen TEXT NOT NULL, tema TEXT NOT NULL, genero TEXT NOT NULL,
  apodo TEXT NOT NULL, estado TEXT NOT NULL DEFAULT 'pendiente', intentos INTEGER NOT NULL DEFAULT 0);
"""
MAX_PENDIENTES = 30  # sin límite por persona: la radio es para casa
ENLACE = re.compile(r"https?:|www\.|\w\.(?:com|es|net|org|io|tv|gg|me)\b|@\w", re.I)
NOMBRES = {g["nombre"] for g in GENEROS}
_sal = secrets.token_bytes(16)  # el origen se guarda troceado y la sal cambia en cada arranque: no se guardan IP


class Rechazo(ValueError):
    """El motivo es una clave; el texto lo pone el idioma."""


def limpiar(t: str, maximo: int) -> str:
    t = re.sub(r"[^\w\s.,;:¿?¡!'’\"«»()+&%/-]", " ", str(t or ""))
    return " ".join(t.split())[:maximo].strip()


class Peticiones:
    def __init__(self, datos: Path):
        self._db = sqlite3.connect(Path(datos) / "radio.db", timeout=15, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._db.executescript(ESQUEMA)

    def cerrar(self):
        self._db.close()

    def _filas(self, sql, *a) -> list[dict]:
        with self._lock:
            return [dict(f) for f in self._db.execute(sql, a)]

    def nueva(self, ip: str, tema: str, genero: str = "", apodo: str = "") -> int:
        if ENLACE.search(str(tema or "")) or ENLACE.search(str(apodo or "")):
            raise Rechazo("enlaces")
        tema, apodo = limpiar(tema, 160), limpiar(apodo, 20)
        if len(tema) < 4:
            raise Rechazo("corto")
        genero = genero if genero in NOMBRES or genero == "@charla" else ""
        origen = hashlib.sha256(_sal + ip.encode()).hexdigest()[:16]
        ahora = time.time()
        with self._lock:
            def cuenta(donde, *a):
                return self._db.execute(f"SELECT COUNT(*) FROM peticiones WHERE {donde}", a).fetchone()[0]
            if cuenta("estado='aprobada'") >= MAX_PENDIENTES:
                raise Rechazo("lleno")
            return self._db.execute("INSERT INTO peticiones(creada,origen,tema,genero,apodo,estado) VALUES (?,?,?,?,?,'aprobada')",
                                    (ahora, origen, tema, genero, apodo)).lastrowid

    def lista(self) -> list[dict]:
        return self._filas("SELECT id,creada,tema,genero,apodo,estado FROM peticiones "
                           "ORDER BY estado='pendiente' DESC, estado='aprobada' DESC, id DESC LIMIT 100")

    def estado(self, pid: int) -> dict | None:
        f = self._filas("SELECT estado, creada, (SELECT COUNT(*) FROM peticiones q WHERE q.estado='aprobada' AND q.id<p.id) delante "
                        "FROM peticiones p WHERE id=?", pid)
        return f[0] if f else None

    def de(self, ip: str, horas: float = 3) -> int | None:
        """La última petición que ha hecho alguien desde esta dirección, si es reciente."""
        origen = hashlib.sha256(_sal + ip.encode()).hexdigest()[:16]
        f = self._filas("SELECT id FROM peticiones WHERE origen=? AND creada>? ORDER BY id DESC LIMIT 1", origen, time.time() - horas * 3600)
        return f[0]["id"] if f else None

    def usadas(self, n: int = 8) -> list[dict]:
        return self._filas("SELECT id, creada FROM peticiones WHERE estado='usada' ORDER BY id DESC LIMIT ?", n)

    def poner(self, pid: int, estado: str) -> bool:
        with self._lock:
            return self._db.execute("UPDATE peticiones SET estado=? WHERE id=?", (estado, pid)).rowcount > 0

    def siguiente(self) -> dict | None:
        f = self._filas("SELECT * FROM peticiones WHERE estado='aprobada' ORDER BY id LIMIT 1")
        return f[0] if f else None

    def fallida(self, pid: int):
        """El bloque no ha salido: se vuelve a intentar una vez."""
        with self._lock:
            self._db.execute("UPDATE peticiones SET intentos=intentos+1, estado=CASE WHEN intentos>=1 THEN 'fallida' "
                             "ELSE 'aprobada' END WHERE id=?", (pid,))
