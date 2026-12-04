"""Página para repasar de oído una muestra del lote: de cada tipo de resultado, unas cuantas canciones.

    uv run python repaso.py [salida.html] [título ...]   (con títulos: solo esas canciones)

Izquierda: la letra que ya tiene Music Hero (si la tiene); derecha: la del lote.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import lote
import pagina


def music_hero() -> dict[str, list]:
    out = {}
    for c in lote.CHARTS:
        for f in c.glob("*/lyrics.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.setdefault(d.get("audio_sha256"), d.get("lines") or [])
    return out


def muestra(hechas: list[dict], rnd: random.Random) -> list[tuple[str, dict]]:
    lr = [d for d in hechas if d["source"] == "lrclib"]
    oido = lambda d: d["lineas_oidas"] / max(d["lineas_texto"], 1)  # noqa: E731
    grupos = [
        ("LRCLIB, casi todo oído", [d for d in lr if oido(d) >= 0.9 and not d["lineas_whisper"]], 3),
        ("LRCLIB, poco oído", sorted(lr, key=oido)[:12], 3),
        ("LRCLIB + Whisper", sorted(lr, key=lambda d: -d["lineas_whisper"])[:15], 3),
        ("Solo Whisper", [d for d in hechas if d["source"] == "whisper"], 4),
        ("En español", [d for d in lr if d.get("language") == "es"], 2),
        ("Instrumental", [d for d in hechas if d["source"] == "instrumental"], 1),
        ("Sin letra", [d for d in hechas if d["source"] == "none" and d["title"]], 1),
        ("Recuperada", [d for d in hechas if d["title"] == "Yo me bajo en Atocha"], 1),  # mp3 dentro de un WAV
    ]
    out, vistas = [], set()
    for nombre, cands, n in grupos:
        clave = lambda d: (d["artist"].casefold(), d["title"].casefold())  # noqa: E731 - hay duplicados en la biblioteca
        cands = list({clave(d): d for d in cands if clave(d) not in vistas}.values())
        for d in rnd.sample(cands, min(n, len(cands))):
            vistas.add(clave(d))
            out.append((nombre, d))
    return out


def main() -> int:
    salida = Path(sys.argv[1]) if len(sys.argv) > 1 else lote.letras.DATOS / "repaso.html"
    hechas = [json.loads(f.read_text(encoding="utf-8")) for f in lote.HECHAS.glob("*.json")]
    mh = music_hero()
    datos = []
    titulos = sys.argv[2:]
    if titulos:
        elegidas = list({(d["artist"], d["title"]): ("Rehecha", d) for d in hechas if d["title"] in titulos}.values())
    else:
        elegidas = muestra(hechas, random.Random(7))
    for grupo, d in elegidas:
        marca = grupo
        if d["source"] == "lrclib":
            marca += f" · {d['lineas_oidas']}/{d['lineas_texto']} oídas, +{d['lineas_whisper']}"
        datos.append({"nombre": f"{d['artist']} – {d['title']}", "marca": marca, "src": Path(d["audio"]).as_uri(),
                      "vieja": mh.get(d["sha"], []), "nueva": d["lines"]})
    html = (pagina.HTML.replace("__DATA__", json.dumps(datos, ensure_ascii=False))
            .replace("Music Hero (izquierda) contra la nueva (derecha)", "repaso del lote (izquierda: la de Music Hero, si la hay)")
            .replace("<h2>Vieja</h2>", "<h2>Music Hero ahora</h2>"))
    salida.write_text(html, encoding="utf-8")
    print(salida, len(datos))
    return 0


if __name__ == "__main__":
    sys.exit(main())
