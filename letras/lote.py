"""Letra sincronizada de toda una biblioteca. Se puede parar y seguir: lo hecho queda en data/letras/hechas.

    uv run python lote.py [carpetas...] [--charts carpeta ...] [--limite N] [--rehacer]

Por canción: texto de LRCLIB (el lrclib_id que ya tenga Music Hero, o búsqueda por etiquetas), voz separada,
transcripción de Whisper, alineado y limpieza. Sin texto en LRCLIB: lo que transcribe Whisper.
No escribe nada junto a las canciones: eso lo hace escribir.py.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

import letras

MUSICA = Path(r"D:\Programas\Multimedia\Musicas")
CHARTS = [Path.home() / "AppData" / "Local" / "MusicHero" / "charts", MUSICA / "charts"]
HECHAS = letras.DATOS / "hechas"
INDICE = letras.DATOS / "indice.json"
EXTENSIONES = {".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".webm"}
VERSION = 1
log = logging.getLogger("letras")


# ---------- biblioteca ----------

def audios(carpetas: list[Path]) -> list[Path]:
    out = []
    for c in carpetas:
        for raiz, dirs, files in os.walk(c):
            dirs[:] = [d for d in dirs if d.casefold() != "charts"]
            out += [Path(raiz) / f for f in files if Path(f).suffix.casefold() in EXTENSIONES]
    return sorted(out)


def etiquetas(p: Path) -> dict:
    import mutagen

    f = mutagen.File(p, easy=True)
    tag = (lambda k: (f.get(k) or [""])[0] if f and f.tags else "")
    titulo, artista = tag("title") or p.stem, tag("artist") or tag("albumartist")
    if re.fullmatch(r"(?i)varios|various( artists)?|va|varios artistas|compilation", artista.strip()):
        artista = ""  # recopilatorio: el artista de verdad va en el título
    if not artista and " - " in titulo:
        artista, titulo = (s.strip() for s in titulo.split(" - ", 1))
    return {"title": titulo, "artist": artista, "album": tag("album"),
            "duration_ms": round((f.info.length if f else 0) * 1000)}


class Indice:
    """sha256 y etiquetas por ruta, para no releer los archivos que no han cambiado."""

    def __init__(self):
        self.d = json.loads(INDICE.read_text(encoding="utf-8")) if INDICE.exists() else {}

    def de(self, p: Path) -> dict:
        st = p.stat()
        clave = str(p)
        e = self.d.get(clave)
        if not e or e["mtime"] != st.st_mtime or e["size"] != st.st_size:
            e = {"mtime": st.st_mtime, "size": st.st_size, "sha": letras.sha_audio(p), **etiquetas(p)}
            self.d[clave] = e
        return e

    def guarda(self):
        INDICE.parent.mkdir(parents=True, exist_ok=True)
        tmp = INDICE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(INDICE)


def ids_music_hero(charts: list[Path]) -> dict[str, int]:
    """lrclib_id que ya encontró Music Hero, por sha del audio."""
    out = {}
    for c in charts:
        for f in c.glob("*/lyrics.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if d.get("lrclib_id"):
                out[d["audio_sha256"]] = d["lrclib_id"]
    return out


# ---------- LRCLIB por etiquetas (como Music Hero) ----------

def _limpia_titulo(t: str) -> str:
    x = re.sub(r"\s*[\(\[].*?[\)\]]\s*", " ", t)
    return re.sub(r"\s+-\s+.*(remaster|version|live|edit|mix).*$", "", x, flags=re.I).strip() or t


def _n(s: str) -> str:
    return re.sub(r"\W+", "", s.casefold())


def buscar_lrclib(e: dict) -> dict | None:
    dur = e["duration_ms"] / 1000
    q = {"track_name": e["title"], "artist_name": e["artist"], "album_name": e["album"], "duration": round(dur)}
    hit = letras._get(f"{letras.LRCLIB}/get?{urllib.parse.urlencode(q)}")
    if isinstance(hit, dict) and (hit.get("plainLyrics") or hit.get("instrumental")):
        return hit
    mismo = []
    for nombre in dict.fromkeys([e["title"], _limpia_titulo(e["title"])]):
        found = letras._get(f"{letras.LRCLIB}/search?{urllib.parse.urlencode({'track_name': nombre, 'artist_name': e['artist']})}") or []
        found = [h for h in found if h.get("plainLyrics") or h.get("instrumental")]
        cerca = [h for h in found if abs((h.get("duration") or 0) - dur) <= 6]
        if cerca:
            return min(cerca, key=lambda h: (not h.get("plainLyrics"), abs(h["duration"] - dur)))
        mismo += [h for h in found if h.get("plainLyrics") and _n(h.get("artistName", "")) == _n(e["artist"])
                  and _n(_limpia_titulo(h.get("trackName", ""))) == _n(_limpia_titulo(e["title"]))]
    # Otra edición (otra duración): solo vale el texto, y Whisper dirá qué partes se cantan.
    return min(mismo, key=lambda h: abs((h.get("duration") or 0) - dur)) if mismo else None


# ---------- una canción ----------

MIN_PALABRAS = 20  # menos (sin texto de LRCLIB) no se considera letra
MIN_OIDAS = 0.1  # con texto de LRCLIB: menos parte oída por Whisper...
MIN_SCORE = 0.1  # ...y peor alineado medio que esto: no se canta ese texto


def hacer(audio: Path, e: dict, lrclib_id: int | None, guardar_voz: bool = False) -> dict:
    """La letra de una canción. La voz separada (~20 MB) se borra al acabar, salvo guardar_voz (para pruebas)."""
    try:
        return _hacer(audio, e, lrclib_id)
    finally:
        if not guardar_voz:
            (letras.VOCES / f"{e['sha']}.flac").unlink(missing_ok=True)


def _hacer(audio: Path, e: dict, lrclib_id: int | None) -> dict:
    t0 = time.perf_counter()
    rec = letras.lrclib_id(lrclib_id) if lrclib_id else buscar_lrclib(e)
    base = {"version": VERSION, "sha": e["sha"], "audio": str(audio), "title": e["title"], "artist": e["artist"],
            "album": e["album"], "duration_ms": e["duration_ms"], "lrclib_id": rec and rec.get("id")}

    def fin(**kw) -> dict:
        return base | kw | {"segundos": round(time.perf_counter() - t0, 1)}

    if rec and rec.get("instrumental") and not rec.get("plainLyrics"):
        return fin(source="instrumental", lines=[])
    texto = letras.lineas_texto(rec["plainLyrics"]) if rec and rec.get("plainLyrics") else []
    vp = letras.voz(audio, e["sha"])
    v16 = letras.cargar_16k(vp)
    # Whisper adivina el idioma con los primeros segundos y a veces falla (Sabina "en inglés"): entonces no oye nada
    trans = letras.transcribir(vp, e["sha"], letras.idioma_texto(texto) if texto else None)
    lineas, zonas, origen = letras.zonas_whisper(texto, trans)
    if not lineas:
        return fin(source="none", language=trans["language"], lines=[])
    lines = letras.limpiar(letras.alinear(v16, lineas, zonas=zonas, origen=origen), v16)
    palabras = sum(len(l["words"]) for l in lines)
    if not texto and palabras < MIN_PALABRAS:
        return fin(source="none", language=trans["language"], lines=[])
    oidas = sum(l.get("zona", False) for l in lines if l.get("origen") != "whisper")
    if texto and lines and oidas < MIN_OIDAS * len(texto) and sum(l["score"] for l in lines) / len(lines) < MIN_SCORE:
        # ni Whisper la oye ni el alineado la encuentra: ese texto no se canta aquí (otra parte de la obra, otra versión)
        return fin(source="none", language=trans["language"], lines=[], lineas_texto=len(texto), lineas_oidas=oidas,
                   lineas_whisper=0)
    return fin(source="lrclib" if texto else "whisper", language=trans["language"], lines=lines,
               lineas_texto=len(texto), lineas_oidas=oidas, lineas_whisper=sum(l.get("origen") == "whisper" for l in lines))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("carpetas", nargs="*", type=Path, default=[MUSICA])
    ap.add_argument("--charts", nargs="*", type=Path, default=CHARTS)
    ap.add_argument("--limite", type=int, default=0)
    ap.add_argument("--rehacer", action="store_true")
    ap.add_argument("--guardar-voz", action="store_true", help="no borrar la voz separada (para pruebas)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    for n in ("audio_separator", "stable_whisper", "httpx", "urllib3"):
        logging.getLogger(n).setLevel(logging.WARNING)
    HECHAS.mkdir(parents=True, exist_ok=True)
    ids = ids_music_hero(a.charts)
    ind = Indice()
    lista = audios(a.carpetas)
    log.info("%d canciones", len(lista))
    hechas = errores = 0
    t0 = time.perf_counter()
    for k, p in enumerate(lista, 1):
        try:
            e = ind.de(p)
        except Exception as ex:  # noqa: BLE001
            log.warning("[%d/%d] %s: no se puede leer: %r", k, len(lista), p.name, ex)
            continue
        salida = HECHAS / f"{e['sha']}.json"
        if salida.exists() and not a.rehacer:
            continue
        try:
            d = hacer(p, e, ids.get(e["sha"]), a.guardar_voz)
        except Exception as ex:  # noqa: BLE001 - una canción rara no para el lote
            errores += 1
            log.warning("[%d/%d] %s - %s: error %r", k, len(lista), e["artist"], e["title"], ex)
            continue
        tmp = salida.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(salida)
        hechas += 1
        ind.guarda()
        log.info("[%d/%d] %s - %s: %s, %d líneas%s (%.0f s)", k, len(lista), e["artist"], e["title"], d["source"],
                 len(d["lines"]), f", {d['lineas_oidas']}/{d['lineas_texto']} oídas, +{d['lineas_whisper']} de Whisper"
                 if d.get("lineas_texto") else "", d["segundos"])
        if a.limite and hechas >= a.limite:
            break
    ind.guarda()
    log.info("Fin: %d hechas, %d errores, %.1f min", hechas, errores, (time.perf_counter() - t0) / 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
