"""Barre el coste del comodín sobre las canciones de una prueba y mide contra LRCLIB.

    uv run python experimento.py <prueba.json> <salida.json> [costes...]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import letras
from prueba import medir, synced


def main() -> int:
    prueba, salida = Path(sys.argv[1]), Path(sys.argv[2])
    costes = sys.argv[3:] or ["ctc", "0.03", "0.03w"]
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    out = []
    for r in json.loads(prueba.read_text(encoding="utf-8")):
        rec = letras.lrclib_id(_lrclib_id(r))
        texto = letras.lineas_texto(rec["plainLyrics"])
        ref = synced(rec.get("syncedLyrics"))
        vp = letras.voz(None, r["sha"])
        v16 = letras.cargar_16k(vp)
        em = letras.emisiones(v16)
        zonas = None
        texto_w, origen = texto, None
        res = {"artist": r["artist"], "title": r["title"], "chart": r["chart"], "audio": r["audio"],
               "sha": r["sha"], "vieja": r["vieja"], "por_coste": {}}
        linea = f"{r['artist'][:18]:18} {r['title'][:24]:24}"
        for c in costes:
            if c.endswith("w") and zonas is None:
                texto_w, zonas, origen = letras.zonas_whisper(texto, letras.transcribir(vp, r["sha"]))
            pausa = None if c == "ctc" else float(c.rstrip("w"))
            w = c.endswith("w")
            lines = letras.alinear(None, texto_w if w else texto, 0.0, em, pausa=pausa, zonas=zonas if w else None,
                                   origen=origen if w else None)
            if w:
                lines = letras.limpiar(lines, v16)
            m = medir(lines, ref)
            larga = max((l["end_ms"] - l["start_ms"]) / 1000 for l in lines)
            res["por_coste"][str(c)] = {"medida": m, "lines": lines}
            linea += f" | {c:>5}: {m.get('rel_bad')} {len(lines)}/{len(texto)} max{larga:.0f}s"
            if zonas and c.endswith("w"):
                linea += f" zonas {sum(z is not None for z in zonas)}/{len(zonas)} extra {origen.count('whisper')}"
        print(linea)
        out.append(res)
        salida.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return 0


CHARTS = Path.home() / "AppData" / "Local" / "MusicHero" / "charts"


def _lrclib_id(r: dict) -> int:
    return json.loads((CHARTS / r["chart"] / "lyrics.json").read_text(encoding="utf-8"))["lrclib_id"]


if __name__ == "__main__":
    sys.exit(main())
