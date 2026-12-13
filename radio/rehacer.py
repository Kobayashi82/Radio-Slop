"""Cambiar la cola por otra nueva, a petición del oyente (botón en los ajustes).

La web, la emisora y el productor se entienden con archivos: la web deja uno con lo que había en la cola. El productor hace
primero un solo bloque, para que suene cuanto antes: lo pone delante de lo viejo y la emisora salta a él. Luego hace el resto
y, con eso ya en la cola, quita lo viejo, que hasta entonces queda detrás por si hace falta. Las peticiones no se tocan.
El archivo dura hasta el final: si el productor se reinicia o le cortan la GPU, sigue donde iba.
"""
import json
import logging
import shutil
from pathlib import Path

log = logging.getLogger(__name__)


def _archivo(datos: Path) -> Path:
    return Path(datos) / "rehacer.json"


def _propias(alm) -> list[dict]:
    """Lo que hay en la cola, menos lo que ha pedido alguien."""
    return [p for p in alm.cola() if not json.loads(p["info"]).get("peticion")]


def _guardar(datos: Path, x: dict):
    f = _archivo(datos)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(x), encoding="utf-8")
    tmp.replace(f)


def _leer(datos: Path) -> dict:
    try:
        x = json.loads(_archivo(datos).read_text(encoding="utf-8"))
        return {"ids": set(x["ids"]), "fase": x.get("fase", 1)}
    except (OSError, ValueError, KeyError, TypeError):
        return {"ids": set(), "fase": 1}


def pedir(datos: Path, alm) -> bool:
    """False si ya estaba pedido."""
    if pendiente(datos):
        return False
    _guardar(datos, {"ids": [p["id"] for p in _propias(alm)], "fase": 1})
    return True


def pendiente(datos: Path) -> bool:
    return _archivo(datos).exists()


def sobran(datos: Path) -> set[str]:
    """Las piezas que se quitarán cuando haya lote nuevo."""
    return _leer(datos)["ids"]


def primero(datos: Path) -> bool:
    """Falta el primer bloque, el que corre prisa."""
    return pendiente(datos) and _leer(datos)["fase"] == 1


def toca_saltar(datos: Path) -> bool:
    """Para la emisora: hay algo recién hecho al principio de la cola y el oyente lo espera ya. Solo lo dice una vez."""
    try:
        (Path(datos) / "saltar.ya").unlink()
        return True
    except OSError:
        return False


def acabar(datos: Path, alm, bastante: float = 25) -> int:
    """Lote publicado. Con el primer bloque, lo pone delante y hace saltar a él; con el resto (o si ya hay «bastante», en
    minutos), quita lo viejo que no haya sonado. Si no ha salido nada nuevo, se queda como estaba."""
    if not pendiente(datos):
        return 0
    x, cola = _leer(datos), _propias(alm)
    viejas = [p for p in cola if p["id"] in x["ids"]]
    nuevas = [p for p in cola if p["id"] not in x["ids"]]
    if not nuevas:
        log.warning("Cola nueva: no ha salido ningún bloque; se queda la que había")
        _archivo(datos).unlink(missing_ok=True)
        return 0
    corta = sum(p["duracion"] for p in nuevas) < bastante * 60
    if x["fase"] == 1:
        if corta:
            alm.delante([p["id"] for p in nuevas], x["ids"])
            _guardar(datos, {"ids": sorted(x["ids"]), "fase": 2})
            log.info("Cola nueva: el primer bloque va delante; ahora, el resto")
        (Path(datos) / "saltar.ya").touch()
        if corta:
            return 0
    for p in viejas:
        alm.descartar(p["id"])
        shutil.rmtree(Path(datos) / p["carpeta"], ignore_errors=True)
    _archivo(datos).unlink(missing_ok=True)
    log.info("Cola nueva: lista; quitadas %d piezas de la anterior", len(viejas))
    return len(viejas)
