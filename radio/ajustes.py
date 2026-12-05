"""De qué se habla y qué música suena: lo elegido en la web. Se guardan en data/ajustes.json."""
import json
import re

from .config import Config
from .programador import GENEROS, MOVIDOS

def nombre(cfg: Config, estilo: str, web: bool = False) -> str:
    """Cómo se llama un estilo en el idioma de la emisora (o en el de su página, que en Mix puede ser otro)."""
    return (cfg.web if web else cfg.i).NOMBRES.get(estilo, estilo)


def mayuscula(t: str) -> str:
    return t[:1].upper() + t[1:]


def _propios(lineas) -> list[str]:
    """Estilos escritos a mano, uno por línea."""
    limpias = [" ".join(re.sub(r"[^\w\s,&'/-]", " ", str(x)).split())[:160] for x in lineas if isinstance(x, str)]
    return list(dict.fromkeys(x for x in limpias if len(x) > 2))[:12]


def _tope(x) -> int:
    return int(min(500, max(1, x))) if isinstance(x, (int, float)) and x == x else 20


def _lineas(x, maximo: int, largo: int) -> list[str]:
    limpias = [" ".join(str(t).split())[:largo] for t in (x if isinstance(x, list) else []) if isinstance(t, str)]
    return list(dict.fromkeys(t for t in limpias if len(t) > 2))[:maximo]


def _mis_temas(x) -> list[str]:
    return _lineas([re.sub(r"[^\w\s,&'/-]", " ", str(t)) for t in (x if isinstance(x, list) else [])], 12, 80)


def _mis_medios(x) -> list[str]:
    return [u for u in _lineas(x, 12, 300) if re.fullmatch(r"https?://[^\s<>\"]+\.[^\s<>\"]+", u)]


def _carpetas(x) -> list[str]:
    """Carpetas de música que existen (escritas a mano en la web)."""
    from pathlib import Path

    limpias = [str(t).strip().strip('"') for t in (x if isinstance(x, list) else []) if isinstance(t, str)]
    return list(dict.fromkeys(t for t in limpias if t and Path(t).is_dir()))[:20]


def _pct(x, defecto: int) -> int:
    return int(min(100, max(0, x))) if isinstance(x, (int, float)) and x == x else defecto


TONOS = ("normal", "picante", "crudo")  # de qué tono son las charlas, las noticias y las letras (todas las emisoras)
REAL = {"carpetas": [], "pct_ia": 15, "pct_youtube": 40, "voces": "en"}  # solo en las emisoras de música real


def _voces(cfg: Config, x) -> str:
    """El idioma de los locutores, si la emisora deja elegirlo."""
    return x if x in getattr(cfg.web, "VOCES", {}) else REAL["voces"]


def leer(cfg: Config) -> dict:
    try:
        d = json.loads((cfg.datos / "ajustes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    temas = [t for t in d.get("temas", []) if t in cfg.i.ASUNTOS]
    mios = _mis_temas(d.get("mis_temas"))
    return {"temas": temas if temas or mios else [t for t, v in cfg.i.ASUNTOS.items() if v[2]], "mis_temas": mios,
            "sin_medios": [m for m in d.get("sin_medios", []) if isinstance(m, str)], "mis_medios": _mis_medios(d.get("mis_medios")),
            "estilos": [g["nombre"] for g in GENEROS if g["nombre"] in d["estilos"]] if "estilos" in d else [
                g["nombre"] for g in GENEROS if g["activo"]], "propios": _propios(d.get("propios", [])), "tope_gb": _tope(d.get("tope_gb")),
            "carpetas": _carpetas(d.get("carpetas")), "pct_ia": _pct(d.get("pct_ia"), REAL["pct_ia"]),
            "pct_youtube": _pct(d.get("pct_youtube"), REAL["pct_youtube"]), "voces": _voces(cfg, d.get("voces")),
            "tono": d.get("tono") if d.get("tono") in TONOS else "normal"}


def medios(cfg: Config) -> dict[str, str]:
    """Los RSS que tocan: los de los temas encendidos, menos los apagados, y los propios."""
    a = leer(cfg)
    salida = {m: u for m, (u, t) in cfg.i.FUENTES.items() if m not in a["sin_medios"] and set(t.split()) & set(a["temas"])}
    for u in a["mis_medios"]:
        salida[re.sub(r"^https?://(?:www\.|feeds?\.)?([^/]+).*", r"\1", u)] = u
    return salida


def asuntos(cfg: Config) -> dict[str, str]:
    """Temas para el modelo: clave y qué entra."""
    a = leer(cfg)
    return {**{t: cfg.i.ASUNTOS[t][1] for t in a["temas"]}, **{f"own{i}": t for i, t in enumerate(a["mis_temas"], 1)}}


def estilos(cfg: Config) -> list[dict]:
    a = leer(cfg)
    return [g for g in GENEROS if g["nombre"] in a["estilos"]] + [
        {"nombre": p.split(",")[0].lower()[:40], "estilo": p, "peso": 2, "propio": True, "instrumental": "instrumental" in p.lower(), "activo": True}
        for p in a["propios"]]


def guardar(cfg: Config, d: dict) -> dict:
    if not isinstance(d, dict) or not all(isinstance(d.get(k), list) for k in ("temas", "sin_medios", "estilos", "propios")):
        raise ValueError
    # Los medios apagados de otro idioma de los locutores (Mix) se guardan para cuando se vuelva a él.
    otros = [m for m in leer(cfg)["sin_medios"] if m not in cfg.i.FUENTES]
    limpio = {"temas": [t for t in cfg.i.ASUNTOS if t in d["temas"]], "mis_temas": _mis_temas(d.get("mis_temas")),
              "sin_medios": [m for m in cfg.i.FUENTES if m in d["sin_medios"]] + otros, "mis_medios": _mis_medios(d.get("mis_medios")),
              "estilos": [g["nombre"] for g in GENEROS if g["nombre"] in d["estilos"]], "propios": _propios(d["propios"]),
              "tope_gb": _tope(d.get("tope_gb")), "carpetas": _carpetas(d.get("carpetas")),
              "pct_ia": _pct(d.get("pct_ia"), REAL["pct_ia"]), "pct_youtube": _pct(d.get("pct_youtube"), REAL["pct_youtube"]),
              "voces": _voces(cfg, d.get("voces", leer(cfg)["voces"])),
              "tono": d["tono"] if d.get("tono") in TONOS else leer(cfg)["tono"]}
    if not (limpio["temas"] or limpio["mis_temas"]) or not (limpio["estilos"] or limpio["propios"]):
        raise ValueError
    cfg.datos.mkdir(parents=True, exist_ok=True)
    tmp = cfg.datos / "ajustes.tmp"
    tmp.write_text(json.dumps(limpio, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cfg.datos / "ajustes.json")
    return limpio


def poner_comunes(cfg: Config, tope, tono: str):
    """El espacio y el tono son de todas las emisoras: se guardan igual en cada una."""
    a = leer(cfg)
    if a["tope_gb"] != _tope(tope) or a["tono"] != tono:
        guardar(cfg, {**a, "tope_gb": tope, "tono": tono})


def para_web(cfg: Config) -> dict:
    a = leer(cfg)

    def grupo(g):
        return "instrumental" if g["instrumental"] else "lively" if g["nombre"] in MOVIDOS else "calm"
    # Los nombres, en el idioma de la página; los medios, los del idioma en que hablan (Mix puede hablar otro).
    return {"temas": [{"id": t, "nombre": v[0], "activo": t in a["temas"]} for t, v in cfg.web.ASUNTOS.items() if t in cfg.i.ASUNTOS],
            "medios": [{"id": m, "nombre": m, "activo": m not in a["sin_medios"], "temas": t.split()} for m, (_, t) in cfg.i.FUENTES.items()],
            "estilos": sorted(({"id": g["nombre"], "nombre": mayuscula(nombre(cfg, g["nombre"], True)), "activo": g["nombre"] in a["estilos"],
                                "grupo": grupo(g)} for g in GENEROS), key=lambda x: list(cfg.web.GRUPOS).index(x["grupo"])),
            "grupos": cfg.web.GRUPOS,
            **{k: a[k] for k in ("propios", "mis_temas", "mis_medios", "tope_gb", "tono")},
            **({k: a[k] for k in REAL} | {"real": True} if getattr(cfg.i, "MUSICA_REAL", False) else {"real": False})}
