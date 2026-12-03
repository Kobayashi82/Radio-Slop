"""Trabajo de la radio: letra sincronizada de unas canciones (las de Mix que aún no la tienen).

    python trabajo.py <trabajos.json>

Cada trabajo: {"audio", "sha", "title", "artist", "album", "duration_ms"}. El resultado va a data/letras/hechas/<sha>.json
(lo mismo que deja el lote). Si aparece <trabajos>.alto, para al acabar la canción que tiene entre manos.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import lote


def main() -> int:
    f = Path(sys.argv[1])
    alto = f.with_suffix(".alto")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    for n in ("audio_separator", "stable_whisper", "httpx", "urllib3"):
        logging.getLogger(n).setLevel(logging.WARNING)
    lote.HECHAS.mkdir(parents=True, exist_ok=True)
    for t in json.loads(f.read_text(encoding="utf-8")):
        if alto.exists():
            break
        salida = lote.HECHAS / f"{t['sha']}.json"
        if salida.exists():
            continue
        e = {k: t.get(k, "") for k in ("sha", "title", "artist", "album")} | {"duration_ms": t.get("duration_ms", 0)}
        try:
            d = lote.hacer(Path(t["audio"]), e, None)
        except Exception as ex:  # noqa: BLE001 - sin letra la canción suena igual
            logging.warning("%s - %s: %r", e["artist"], e["title"], ex)
            d = {"version": lote.VERSION, "sha": t["sha"], "audio": t["audio"], "title": e["title"], "artist": e["artist"],
                 "source": "error", "lines": []}
        tmp = salida.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(salida)
        logging.info("%s - %s: %s, %d líneas (%s s)", e["artist"], e["title"], d["source"], len(d["lines"]), d.get("segundos"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
