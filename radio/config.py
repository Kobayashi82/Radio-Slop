"""Configuración: valores por defecto, que config.toml (si existe) puede cambiar."""
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    host: str = "127.0.0.1"
    puerto: int = 8088
    datos: Path = RAIZ / "data"
    bitrate: int = 192  # kbps, constante: con él se calcula qué está oyendo cada uno
    max_oyentes: int = 50
    # Sin oyentes durante estos segundos, la emisión se queda en pausa donde está.
    pausa_sin_oyentes: float = 30
    # Al repetir piezas por falta de cola, no se repite ninguna de las últimas N.
    sin_repetir: int = 8


def cargar(ruta: Path = RAIZ / "config.toml") -> Config:
    datos = tomllib.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    validos = {f.name for f in fields(Config)}
    if sobran := set(datos) - validos:
        raise ValueError(f"config.toml: claves desconocidas: {', '.join(sorted(sobran))}")
    if "datos" in datos:
        datos["datos"] = Path(datos["datos"])
    return Config(**datos)
