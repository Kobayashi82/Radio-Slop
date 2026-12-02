"""De qué se habla y qué música suena: lo elegido en la web. Se guardan en data/ajustes.json."""
import json
import re
from pathlib import Path

from .noticias import FUENTES
from .programador import GENEROS

# clave para el modelo: (nombre en la web, qué entra, activo por defecto)
TEMAS = {
    "games": ("Videojuegos", "video games and their studios", True),
    "ai": ("Inteligencia artificial", "artificial intelligence and robots", True),
    "tech": ("Tecnología", "technology, internet and tech companies", True),
    "science": ("Ciencia", "science and nature discoveries", True),
    "space": ("Espacio", "space and astronomy", True),
    "culture": ("Cultura e historia", "film, books, art, history", False),
    "curious": ("Lugares y rarezas", "curious places, odd inventions and strange stories", False),
}


def _propios(lineas) -> list[str]:
    """Estilos escritos a mano, uno por línea."""
    limpias = [" ".join(re.sub(r"[^\w\s,&'/-]", " ", str(x)).split())[:160] for x in lineas if isinstance(x, str)]
    return list(dict.fromkeys(x for x in limpias if len(x) > 2))[:12]


def _tope(x) -> int:
    return int(min(500, max(1, x))) if isinstance(x, (int, float)) and x == x else 20


def leer(datos: Path) -> dict:
    try:
        d = json.loads((Path(datos) / "ajustes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    temas = [t for t in d.get("temas", []) if t in TEMAS]
    sin = [m for m in d.get("sin_medios", []) if m in FUENTES]
    estilos = [g["nombre"] for g in GENEROS if g["nombre"] in d.get("estilos", [])]
    return {"temas": temas or [t for t, v in TEMAS.items() if v[2]], "sin_medios": sin if len(sin) < len(FUENTES) else [],
            "estilos": estilos if "estilos" in d else [g["nombre"] for g in GENEROS if g["activo"]], "propios": _propios(d.get("propios", [])),
            "tope_gb": _tope(d.get("tope_gb"))}


def estilos(datos: Path) -> list[dict]:
    a = leer(datos)
    return [g for g in GENEROS if g["nombre"] in a["estilos"]] + [
        {"nombre": p.split(",")[0].lower()[:40], "estilo": p, "peso": 4, "instrumental": "instrumental" in p.lower(), "activo": True}
        for p in a["propios"]]


def guardar(datos: Path, d: dict) -> dict:
    if not isinstance(d, dict) or not all(isinstance(d.get(k), list) for k in ("temas", "sin_medios", "estilos", "propios")):
        raise ValueError
    limpio = {"temas": [t for t in TEMAS if t in d["temas"]], "sin_medios": [m for m in FUENTES if m in d["sin_medios"]],
              "estilos": [g["nombre"] for g in GENEROS if g["nombre"] in d["estilos"]], "propios": _propios(d["propios"]),
              "tope_gb": _tope(d.get("tope_gb"))}
    if not limpio["temas"] or not (limpio["estilos"] or limpio["propios"]) or len(limpio["sin_medios"]) == len(FUENTES):
        raise ValueError
    tmp = Path(datos) / "ajustes.tmp"
    tmp.write_text(json.dumps(limpio, ensure_ascii=False), encoding="utf-8")
    tmp.replace(Path(datos) / "ajustes.json")
    return limpio


def para_web(datos: Path) -> dict:
    a = leer(datos)
    return {"temas": [{"id": t, "nombre": v[0], "activo": t in a["temas"]} for t, v in TEMAS.items()],
            "medios": [{"id": m, "nombre": m, "activo": m not in a["sin_medios"]} for m in FUENTES],
            "estilos": [{"id": g["nombre"], "nombre": g["nombre"][0].upper() + g["nombre"][1:], "activo": g["nombre"] in a["estilos"]}
                        for g in GENEROS], "propios": a["propios"], "tope_gb": a["tope_gb"]}
