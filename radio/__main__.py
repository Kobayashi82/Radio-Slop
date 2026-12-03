"""uv run python -m radio emitir | producir | importar <audio> --tipo ... --titulo ... | cola"""
import argparse
import json
import logging
import sys
from pathlib import Path

from . import audio, config, idiomas
from .almacen import TIPOS, Almacen


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="radio")
    ap.add_argument("--idioma", choices=list(idiomas.TODOS), help="para cola, importar y producir --bloques: solo esta emisora (si no, la inglesa)")
    sub = ap.add_subparsers(dest="orden", required=True)
    sub.add_parser("emitir", help="arranca la emisora y la web")
    sub.add_parser("cola", help="enseña lo pendiente")
    pro = sub.add_parser("producir", help="llena la cola mientras esté en marcha")
    pro.add_argument("--bloques", type=int, help="prepara solo estos bloques y acaba")
    pro.add_argument("--molde", help="con --bloques: el molde que deben llevar")
    imp = sub.add_parser("importar", help="mete un audio en la cola")
    imp.add_argument("audio", type=Path)
    imp.add_argument("--tipo", choices=TIPOS, required=True)
    imp.add_argument("--titulo", required=True)
    imp.add_argument("--info", default="{}", help="JSON con letra, estilo, texto, fuentes...")
    a = ap.parse_args()
    cfg = config.cargar()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if a.orden == "emitir":
        import threading

        import uvicorn

        from .servidor import crear, crear_admin
        admin = uvicorn.Server(uvicorn.Config(crear_admin(cfg), host=cfg.host_admin, port=cfg.puerto_admin,
                                              access_log=False, log_level="warning"))
        admin.install_signal_handlers = lambda: None
        threading.Thread(target=admin.run, daemon=True).start()
        # Los oyentes tienen la conexión abierta siempre: al parar, no se les espera.
        uvicorn.run(crear(cfg), host=cfg.host, port=cfg.puerto, access_log=False, timeout_graceful_shutdown=2,
                    proxy_headers=False)
        return
    if a.orden == "producir":
        import signal
        import threading

        from .productor import Director, Productor
        logging.getLogger("httpx").setLevel(logging.WARNING)
        parar = threading.Event()
        p = Director([Productor(c, parar) for c in cfg.emisoras() if a.idioma in (None, c.idioma)], parar)
        for s in (signal.SIGINT, signal.SIGTERM):
            signal.signal(s, lambda *_: p.parar.set())
        try:
            p.lote({x: a.bloques for x in p.productores}, a.molde) if a.bloques is not None else p.producir()
        except InterruptedError:
            pass
        return
    alm = Almacen(cfg.emisora(a.idioma or "en").datos)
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
