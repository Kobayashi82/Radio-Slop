"""De qué se habla y qué música suena: lo elegido en la web. Se guardan en data/ajustes.json."""
import json
import re
from pathlib import Path

from .noticias import FUENTES
from .programador import GENEROS, MOVIDOS

# clave para el modelo: (nombre en la web, qué entra, activo por defecto)
TEMAS = {
    "games": ("Video games", "video games and their studios", True),
    "ai": ("Artificial intelligence", "artificial intelligence and robots", True),
    "tech": ("Technology", "technology, gadgets and tech companies", True),
    "science": ("Science", "science discoveries", True),
    "space": ("Space", "space and astronomy", True),
    "internet": ("Internet culture", "memes, social media and internet culture", False),
    "security": ("Hacking & security", "hackers, scams, privacy and computer security", False),
    "maker": ("Makers & DIY", "home-made inventions, electronics and hacks", False),
    "nature": ("Nature & animals", "animals, plants, oceans and weather", False),
    "mind": ("Mind & philosophy", "psychology, ideas and philosophy", False),
    "film": ("Film & TV", "films and series", False),
    "music": ("Music", "musicians, bands and instruments", False),
    "books": ("Books", "books and writers", False),
    "art": ("Art & design", "art, design and architecture", False),
    "history": ("History", "history and archaeology", False),
    "photo": ("Photography", "photography and cameras", False),
    "cars": ("Cars & transport", "cars, trains, planes and transport", False),
    "sport": ("Sport", "sport", False),
    "curious": ("Curiosities", "curious places, odd inventions and strange stories", False),
}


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


def leer(datos: Path) -> dict:
    try:
        d = json.loads((Path(datos) / "ajustes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    temas = [t for t in d.get("temas", []) if t in TEMAS]
    mios = _mis_temas(d.get("mis_temas"))
    return {"temas": temas if temas or mios else [t for t, v in TEMAS.items() if v[2]], "mis_temas": mios,
            "sin_medios": [m for m in d.get("sin_medios", []) if m in FUENTES], "mis_medios": _mis_medios(d.get("mis_medios")),
            "estilos": [g["nombre"] for g in GENEROS if g["nombre"] in d["estilos"]] if "estilos" in d else [
                g["nombre"] for g in GENEROS if g["activo"]], "propios": _propios(d.get("propios", [])), "tope_gb": _tope(d.get("tope_gb"))}


def medios(datos: Path) -> dict[str, str]:
    """Los RSS que tocan: los de los temas encendidos, menos los apagados, y los propios."""
    a = leer(datos)
    salida = {m: u for m, (u, t) in FUENTES.items() if m not in a["sin_medios"] and set(t.split()) & set(a["temas"])}
    for u in a["mis_medios"]:
        salida[re.sub(r"^https?://(?:www\.|feeds?\.)?([^/]+).*", r"\1", u)] = u
    return salida


def asuntos(datos: Path) -> dict[str, str]:
    """Temas para el modelo: clave y qué entra."""
    a = leer(datos)
    return {**{t: TEMAS[t][1] for t in a["temas"]}, **{f"own{i}": t for i, t in enumerate(a["mis_temas"], 1)}}


def estilos(datos: Path) -> list[dict]:
    a = leer(datos)
    return [g for g in GENEROS if g["nombre"] in a["estilos"]] + [
        {"nombre": p.split(",")[0].lower()[:40], "estilo": p, "peso": 2, "propio": True, "instrumental": "instrumental" in p.lower(), "activo": True}
        for p in a["propios"]]


def guardar(datos: Path, d: dict) -> dict:
    if not isinstance(d, dict) or not all(isinstance(d.get(k), list) for k in ("temas", "sin_medios", "estilos", "propios")):
        raise ValueError
    limpio = {"temas": [t for t in TEMAS if t in d["temas"]], "mis_temas": _mis_temas(d.get("mis_temas")),
              "sin_medios": [m for m in FUENTES if m in d["sin_medios"]], "mis_medios": _mis_medios(d.get("mis_medios")),
              "estilos": [g["nombre"] for g in GENEROS if g["nombre"] in d["estilos"]], "propios": _propios(d["propios"]),
              "tope_gb": _tope(d.get("tope_gb"))}
    if not (limpio["temas"] or limpio["mis_temas"]) or not (limpio["estilos"] or limpio["propios"]):
        raise ValueError
    tmp = Path(datos) / "ajustes.tmp"
    tmp.write_text(json.dumps(limpio, ensure_ascii=False), encoding="utf-8")
    tmp.replace(Path(datos) / "ajustes.json")
    return limpio


def para_web(datos: Path) -> dict:
    a = leer(datos)

    def grupo(g):
        return "Instrumental" if g["instrumental"] else "Lively" if g["nombre"] in MOVIDOS else "Calm"
    return {"temas": [{"id": t, "nombre": v[0], "activo": t in a["temas"]} for t, v in TEMAS.items()],
            "medios": [{"id": m, "nombre": m, "activo": m not in a["sin_medios"], "temas": t.split()} for m, (_, t) in FUENTES.items()],
            "estilos": sorted(({"id": g["nombre"], "nombre": g["nombre"][0].upper() + g["nombre"][1:], "activo": g["nombre"] in a["estilos"],
                                "grupo": grupo(g)} for g in GENEROS), key=lambda x: ["Calm", "Lively", "Instrumental"].index(x["grupo"])),
            **{k: a[k] for k in ("propios", "mis_temas", "mis_medios", "tope_gb")}}
