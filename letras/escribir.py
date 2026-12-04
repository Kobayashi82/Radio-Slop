"""Escribe lo que hizo el lote: un .lrc junto a cada canción y el lyrics.json de cada chart de Music Hero.

    uv run python escribir.py [--prueba]

lyrics.json va en el formato de Music Hero (schema 1, generator "3", el mismo método): así lo da por hecho y no lo
rehace. Antes de cambiar uno se guarda el que había en data/letras/antes/. Si el audio de una chart cambió de bytes
pero no de contenido (los mp3 reparados), se pone al día el audio_sha256 de su chart.json, para que Music Hero no
genere otra chart en otra carpeta.
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

import lote

ANTES = lote.letras.DATOS / "antes"
MH_VERSION = "3"  # generator.lyrics.LYRICS_VERSION de Music Hero
MH_SCHEMA = 1
MH_MODELO = "large-v3-turbo"
MARCA = "Radio Slop"  # [by:] de los .lrc que escribimos: los que no la lleven no se tocan


def _t(ms: int) -> str:
    cs = round(ms / 10)
    return f"{cs // 6000:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def lrc(d: dict) -> str:
    cab = [f"[ti:{d['title']}]", f"[ar:{d['artist']}]"] + ([f"[al:{d['album']}]"] if d.get("album") else [])
    cab += [f"[length:{_t(d['duration_ms'])[:5]}]", f"[by:{MARCA}]", ""]
    return "\n".join(cab + [f"[{_t(l['start_ms'])}]{l['text']}" for l in d["lines"]]) + "\n"


def nuestro_lrc(p: Path) -> bool:
    try:
        return f"[by:{MARCA}]" in p.read_text(encoding="utf-8-sig")[:2000]
    except (OSError, UnicodeDecodeError):
        return False


def music_hero(d: dict, sha: str) -> dict:
    out = {"schema_version": MH_SCHEMA, "audio_sha256": sha,
           "generator": {"version": MH_VERSION, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "model": MH_MODELO},
           "source": d["source"]}
    if d.get("language"):
        out["language"] = d["language"]
    if d["source"] in ("lrclib", "whisper"):
        out["confidence"] = round(min(max(statistics.mean(l["score"] for l in d["lines"]), 0.0), 1.0), 3)
    if d["source"] == "lrclib" and d.get("lrclib_id"):
        out["lrclib_id"] = d["lrclib_id"]
    out["lines"] = [{"start_ms": l["start_ms"], "end_ms": l["end_ms"], "text": l["text"],
                     "words": [{k: w[k] for k in ("start_ms", "end_ms", "text")} for w in l["words"] if "start_ms" in w]}
                    for l in d["lines"]]
    out["seconds"] = d.get("segundos", 0)
    return out


def _guarda(p: Path, texto: str, prueba: bool) -> None:
    if prueba:
        return
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(texto, encoding="utf-8")
    tmp.replace(p)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prueba", action="store_true", help="contar lo que haría, sin escribir nada")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    hechas = {}
    for f in lote.HECHAS.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        hechas[d["sha"]] = d
    ind = lote.Indice()
    sha_de: dict[str, str] = {}
    n = {"lrc": 0, "lrc_sin_letra": 0, "lrc_ajeno": 0, "sin_hacer": 0}
    for p in lote.audios([lote.MUSICA]):
        e = ind.de(p)
        sha_de[str(p).casefold()] = e["sha"]
        d = hechas.get(e["sha"])
        if d is None:
            n["sin_hacer"] += 1
            print("sin letra hecha:", p)
            continue
        destino = p.with_suffix(".lrc")
        if destino.exists() and not nuestro_lrc(destino):
            n["lrc_ajeno"] += 1
            continue
        if d["lines"]:
            if not a.prueba:
                destino.write_text(lrc(d), encoding="utf-8-sig")  # con BOM: algunos reproductores si no leen ANSI
            n["lrc"] += 1
        else:
            n["lrc_sin_letra"] += 1
            if destino.exists() and not a.prueba:
                destino.unlink()  # uno nuestro de antes, y ahora resulta que no tiene letra
    if not a.prueba:
        ind.guarda()
    print(f".lrc: {n['lrc']} escritos, {n['lrc_sin_letra']} canciones sin letra, {n['lrc_ajeno']} ya tenían uno "
          f"que no es nuestro (no se toca), {n['sin_hacer']} sin hacer")

    for base in lote.CHARTS:
        m = {"lyrics": 0, "hash": 0, "sin_audio": 0, "sin_letra_hecha": 0}
        for cj in sorted(base.glob("*/chart.json")):
            carpeta = cj.parent
            chart = json.loads(cj.read_text(encoding="utf-8"))
            sha = sha_de.get(str(Path(chart["song"]["audio_file"])).casefold())
            if sha is None:
                m["sin_audio"] += 1
                print(f"  {base.name}/{carpeta.name}: su audio ya no está en la biblioteca")
                continue
            d = hechas.get(sha)
            if d is None:
                m["sin_letra_hecha"] += 1
                continue
            copia = ANTES / base.parent.name / base.name / carpeta.name
            if chart["song"]["audio_sha256"] != sha:
                print(f"  {base.name}/{carpeta.name}: audio reparado, hash de la chart al día")
                m["hash"] += 1
                if not a.prueba:
                    copia.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cj, copia / "chart.json")
                    chart["song"]["audio_sha256"] = sha
                    _guarda(cj, json.dumps(chart, ensure_ascii=False, indent=1), False)
            lj = carpeta / "lyrics.json"
            if lj.exists() and not a.prueba and not (copia / "lyrics.json").exists():
                copia.mkdir(parents=True, exist_ok=True)
                shutil.copy2(lj, copia / "lyrics.json")
            _guarda(lj, json.dumps(music_hero(d, sha), ensure_ascii=False, indent=1), a.prueba)
            m["lyrics"] += 1
        print(f"{base}: {m['lyrics']} lyrics.json, {m['hash']} hashes al día, {m['sin_audio']} sin audio, "
              f"{m['sin_letra_hecha']} sin letra hecha")
    return 0


if __name__ == "__main__":
    sys.exit(main())
