"""Cómo reconoce la app a esta radio en la red de casa, sin fiarse de cualquier cosa que conteste en esa dirección."""
import hashlib
import hmac
import secrets
import socket
from pathlib import Path


def secreto(datos: Path) -> str:
    f = Path(datos) / "app.clave"
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="ascii")
    return f.read_text(encoding="ascii").strip()


def prueba(datos: Path, reto: str) -> str:
    return hmac.new(secreto(datos).encode(), reto.encode(), hashlib.sha256).hexdigest()


def direcciones(puerto: int, fijas=()) -> list[str]:
    if fijas:
        return list(fijas)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # no envía nada: solo pregunta por qué interfaz saldría
        ip = s.getsockname()[0]
    except OSError:
        return []
    finally:
        s.close()
    return [f"http://{ip}:{puerto}"]
