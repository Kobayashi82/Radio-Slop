"""uv run python -m radio emitir | importar <audio> --tipo ... --titulo ... | cola"""
import argparse
import json
import logging
import sys
from pathlib import Path

from . import audio, config
from .almacen import TIPOS, Almacen


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="radio")
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("emitir", help="arranca la emisora y la web")
    sub.add_parser("cola", help="enseña lo pendiente")
    imp = sub.add_parser("importar", help="mete un audio en la cola")
    imp.add_argument("audio", type=Path)
    imp.add_argument("--tipo", choices=TIPOS, required=True)
    imp.add_argument("--titulo", required=True)
    imp.add_argument("--info", default="{}", help="JSON con letra, estilo, texto, fuentes...")
    a = ap.parse_args()
    cfg = config.cargar()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if a.orden == "emitir":
        import uvicorn

        from .servidor import crear
        # Los oyentes tienen la conexión abierta siempre: al parar, no se les espera.
        uvicorn.run(crear(cfg), host=cfg.host, port=cfg.puerto, access_log=False, timeout_graceful_shutdown=2)
        return
    alm = Almacen(cfg.datos)
    if a.orden == "importar":
        dur, gan = audio.medir(a.audio, a.tipo)
        pid = alm.anadir(a.audio, a.tipo, a.titulo, dur, gan, json.loads(a.info))
        print(f"{pid}: {a.titulo} ({dur:.0f} s, {gan:+.1f} dB)")
    else:
        for p in alm.cola():
            print(f"{p['id']}  {p['tipo']:9} {p['duracion']:6.0f} s  {p['titulo']}")
    alm.cerrar()


if __name__ == "__main__":
    main()
