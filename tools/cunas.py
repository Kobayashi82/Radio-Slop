"""Muestras de coletillas, hechas igual que en la emisora: uv run python -m tools.cunas [cuántas] [idioma]

Deja data/cunas-candidatas/<fecha>/ con una página para oírlas. No lanzarlo con el productor generando: los modelos no caben
juntos en la GPU.
"""
import json
import logging
import random
import sys
import threading
import time

from radio import ajustes, coletillas, config, guionista
from radio.procesos import ejecutar, servidor


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    azar, parar = random.Random(), threading.Event()
    c = config.cargar().emisora(sys.argv[2] if len(sys.argv) > 2 else "en")
    (c.datos / "logs").mkdir(parents=True, exist_ok=True)
    d = c.datos / "cunas-candidatas" / time.strftime("%Y%m%d-%H%M")
    d.mkdir(parents=True)
    cmd = [c.bonsai / "bin/cuda/llama-server.exe", "-m", c.bonsai / c.bonsai_modelo, "--jinja", "-fa", "on", "--parallel", "1", "-ngl", "99",
           "-c", "8192", "--host", "127.0.0.1", "--port", "8191"]
    with servidor(cmd, c.bonsai, c.datos / "logs/cunas-bonsai.log", "http://127.0.0.1:8191/health", parar):
        planes = coletillas.planear(guionista.Modelo(8191, parar, c.i), int(sys.argv[1]) if len(sys.argv) > 1 else 10, [], [],
                                    [g for g in ajustes.estilos(c) if not g.get("propio")], azar)
    ruta = lambda i, x: d / f"{i:02}-{x}"  # noqa: E731
    for nombre, trabajos, orden, cwd, env in (
            ("ace", [coletillas.trabajo_musica(p, ruta(i, "fondo.mp3")) for i, p in enumerate(planes, 1)],
             [c.ace / ".venv/Scripts/python.exe", c.trabajos / "ace.py"], c.ace, {}),
            ("libra", [coletillas.trabajo_voz(p, ruta(i, "voz.wav")) for i, p in enumerate(planes, 1)],
             [c.libra_python, c.trabajos / "libra.py", c.libra_modelo], c.datos, {"HF_HUB_OFFLINE": "1"})):
        (f := d / f"{nombre}.json").write_text(json.dumps(trabajos), encoding="utf-8")
        ejecutar([*orden, f], cwd, c.datos / f"logs/cunas-{nombre}.log", 900, parar, env)
    html = ""
    for i, p in enumerate(planes, 1):
        coletillas.montar(ruta(i, "voz.wav"), ruta(i, "fondo.mp3"), ruta(i, "coletilla.mp3"))
        html += (f"<p><b>{i:02}</b> · {p['voz'].title()} · fondo {p['genero']}<br><i>{p['texto']}</i><br>"
                 f"<audio controls preload=none src='{i:02}-coletilla.mp3' style='width:100%'></audio>")
    (d / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Coletillas</title><body style='font:16px sans-serif;background:#16130f;color:#f5ecdf;"
        f"max-width:800px;margin:30px auto'><h1>Coletillas de Radio Slop</h1>{html}", encoding="utf-8")
    for p in planes:
        print(p["voz"], "|", p["genero"], "|", p["texto"], "|", p["fondo"])
    print(d / "index.html")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
