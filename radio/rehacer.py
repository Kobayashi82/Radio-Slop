"""Cambiar la cola por un lote nuevo, a petición del oyente (botón en los ajustes).

La web y el productor son procesos distintos: la web deja un archivo con lo que había en la cola y el productor, al verlo,
hace un lote. Lo viejo sigue sonando mientras tanto y se quita cuando lo nuevo ya está en la cola. Las peticiones no se tocan.
El archivo dura hasta entonces: si el productor se reinicia o le cortan la GPU, sigue donde iba.
"""
import json
import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)


def _archivo(datos: Path) -> Path:
    return Path(datos) / "rehacer.json"


def _propias(alm) -> list[dict]:
    """Lo que hay en la cola, menos lo que ha pedido alguien."""
    return [p for p in alm.cola() if not json.loads(p["info"]).get("peticion")]


def pedir(datos: Path, alm) -> bool:
    """False si ya estaba pedido."""
    if pendiente(datos):
        return False
    f = _archivo(datos)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ids": [p["id"] for p in _propias(alm)], "cuando": time.time()}), encoding="utf-8")
    tmp.replace(f)
    return True


def pendiente(datos: Path) -> bool:
    return _archivo(datos).exists()


def sobran(datos: Path) -> set[str]:
    """Las piezas que se quitarán cuando haya lote nuevo."""
    try:
        return set(json.loads(_archivo(datos).read_text(encoding="utf-8"))["ids"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def acabar(datos: Path, alm) -> int:
    """Lote publicado: fuera lo viejo que aún no ha sonado. Si no ha salido nada nuevo, se queda como estaba."""
    if not pendiente(datos):
        return 0
    viejas, cola = sobran(datos), _propias(alm)
    quitar = [p for p in cola if p["id"] in viejas]
    if len(quitar) == len(cola) and cola:
        log.warning("Cola nueva: no ha salido ningún bloque; se queda la que había")
        quitar = []
    for p in quitar:
        alm.descartar(p["id"])
        shutil.rmtree(Path(datos) / p["carpeta"], ignore_errors=True)
    _archivo(datos).unlink(missing_ok=True)
    if quitar:
        log.info("Cola nueva: quitadas %d piezas de la anterior", len(quitar))
    return len(quitar)
