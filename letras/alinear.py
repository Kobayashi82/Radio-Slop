"""Tiempos de la letra de canciones hechas por la radio: el texto ya se sabe, así que no se busca en LRCLIB.

    python alinear.py <trabajos>

Cada trabajo: {"audio", "letra", "idioma", "salida"}. Deja en «salida» {"subtitulos": [[inicio, fin, texto, ""]], "error"}.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

import letras


def alinear(t: dict) -> list[list]:
    audio = Path(t["audio"])
    sha = f"ia-{letras.sha_audio(audio)}"
    texto = letras.lineas_texto(t["letra"])
    if not texto:
        return []
    try:
        vp = letras.voz(audio, sha)
        v16 = letras.cargar_16k(vp)
        lineas, zonas, origen = letras.zonas_whisper(texto, letras.transcribir(vp, sha, t.get("idioma") or None))
        lines = letras.limpiar(letras.alinear(v16, lineas, zonas=zonas, origen=origen), v16)
    finally:  # solo sirven para esto
        (letras.VOCES / f"{sha}.flac").unlink(missing_ok=True)
        (letras.TRANSCRIPCIONES / f"{sha}.json").unlink(missing_ok=True)
    return [[l["start_ms"] / 1000, max(l["end_ms"], l["start_ms"] + 300) / 1000, l["text"], ""] for l in lines]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    for n in ("audio_separator", "stable_whisper", "httpx", "urllib3"):
        logging.getLogger(n).setLevel(logging.WARNING)
    for t in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")):
        t0, d = time.perf_counter(), {"subtitulos": [], "error": None}
        try:
            d["subtitulos"] = alinear(t)
        except Exception as e:  # noqa: BLE001 - sin tiempos la canción vale igual: sale sin subtítulos
            d["error"] = repr(e)
        Path(t["salida"]).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        logging.info("%s: %d líneas (%.1f s) %s", Path(t["audio"]).name, len(d["subtitulos"]), time.perf_counter() - t0, d["error"] or "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
