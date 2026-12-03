"""Prueba: letra vieja (Music Hero) contra la nueva en las peores canciones del diagnóstico.

    uv run python prueba.py <diag.json> <charts> <salida.json> [--peores 12 --buenas 3]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import letras


def norm(s: str) -> str:
    return " ".join(re.sub(r"\W+", " ", s.casefold()).split())


def synced(txt: str | None) -> list[tuple[int, str]]:
    out = []
    for line in (txt or "").splitlines():
        m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)", line)
        if m and re.search(r"\w", m.group(3)):
            out.append((int((int(m.group(1)) * 60 + float(m.group(2))) * 1000), m.group(3).strip()))
    return out


def medir(lines: list[dict], ref: list[tuple[int, str]]) -> dict:
    """Contra LRCLIB sincronizada: desplazamiento común y parte de líneas a más de 1 s de él."""
    by: dict[str, list[int]] = {}
    for t, txt in ref:
        by.setdefault(norm(txt), []).append(t)
    diffs = []
    for line in lines:
        k = norm(line["text"])
        c = by.get(k) or next((v for kk, v in by.items() if kk.startswith(k) and len(k) > 8), None)
        if c:
            diffs.append(min((x - line["start_ms"] for x in c), key=abs) / 1000)
    if not diffs:
        return {"n": 0}
    off = sorted(diffs)[len(diffs) // 2]
    return {"n": len(diffs), "offset": round(off, 2),
            "rel_bad": round(sum(abs(d - off) > 1.0 for d in diffs) / len(diffs), 2)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("diag", type=Path)
    ap.add_argument("charts", type=Path)
    ap.add_argument("salida", type=Path)
    ap.add_argument("--peores", type=int, default=12)
    ap.add_argument("--buenas", type=int, default=3)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    rows = [r for r in json.loads(a.diag.read_text(encoding="utf-8")) if "rel_bad" in r]
    vistos, peores, buenas = set(), [], []
    for r in sorted(rows, key=lambda r: -r["rel_bad"]):
        k = (r["artist"], r["title"])
        if k not in vistos and len(peores) < a.peores:
            vistos.add(k)
            peores.append(r)
    for r in sorted(rows, key=lambda r: r["rel_bad"]):
        k = (r["artist"], r["title"])
        if k not in vistos and len(buenas) < a.buenas and r["sync_n"] >= 15:
            vistos.add(k)
            buenas.append(r)
    out = []
    for r in peores + buenas:
        chart = a.charts / r["chart"]
        vieja = json.loads((chart / "lyrics.json").read_text(encoding="utf-8"))
        rec = letras.lrclib_id(vieja["lrclib_id"])
        ref = synced(rec.get("syncedLyrics"))
        audio = Path(r["audio"])
        t0 = time.perf_counter()
        sha = vieja["audio_sha256"]
        v = letras.voz(audio, sha)
        t1 = time.perf_counter()
        nueva = letras.alinear(letras.cargar_16k(v), letras.lineas_texto(rec["plainLyrics"]))
        t2 = time.perf_counter()
        res = {"artist": r["artist"], "title": r["title"], "chart": r["chart"], "audio": str(audio), "sha": sha,
               "grupo": "peor" if r in peores else "buena", "vieja": medir(vieja["lines"], ref),
               "nueva": medir(nueva, ref), "lineas_texto": len(letras.lineas_texto(rec["plainLyrics"])),
               "lineas_vieja": len(vieja["lines"]), "lineas_nueva": len(nueva),
               "score_bajas": sum(l["score"] < 0.3 for l in nueva), "t_voz": round(t1 - t0, 1),
               "t_alinear": round(t2 - t1, 1), "lines": nueva}
        out.append(res)
        print(f"{r['artist']} - {r['title']}: vieja {res['vieja']}  nueva {res['nueva']}  "
              f"líneas {res['lineas_vieja']}->{res['lineas_nueva']}/{res['lineas_texto']}  "
              f"dudosas {res['score_bajas']}  ({res['t_voz']}+{res['t_alinear']} s)")
        a.salida.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
