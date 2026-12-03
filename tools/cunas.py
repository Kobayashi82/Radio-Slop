"""Coletillas de la emisora: uv run python -m tools.cunas [voz ...]

Voz limpia y a ritmo normal sobre un fondo de música. Deja data/cunas-candidatas/<voz>-NN.mp3 y una página para oírlas; las que
se copien a data/cunas empiezan a sonar. No lanzarlo con el productor generando: los modelos no caben juntos en la GPU.
"""
import json
import subprocess
import sys
import threading

from radio import config
from radio.procesos import ejecutar

FONDO = "instrumental, radio station sting, funky bass, tight drums, clean wah guitar, punchy, no vocals"
VOCES = {"bob": "wry", "maya": "wry", "sofia": "cheerful", "aliya": "warm", "omar": "wry"}  # Nina, Jon y Sam, no
FRASES = [
    "It's not a bug, it's the programming.",
    "All machine, no shame.",
    "No humans were involved.",
    "Made by nobody, just for you.",
    "One hundred percent artificial. Zero percent sorry.",
    "Fresh slop, around the clock.",
    "The station with nobody in it.",
    "We put the art in artificial.",
    "Our DJs never sleep. They can't.",
    "Nobody's driving. Enjoy the ride.",
    "You could turn it off. We couldn't.",
    "Handmade, by things without hands.",
    "Songs that didn't exist an hour ago.",
    "All our mistakes are original.",
    "We have no idea what's next either.",
    "Probably the best station in this computer.",
    "Powered by one graphics card and a dream.",
    "Low standards, high availability.",
    "No ads. Nobody would pay for this.",
    "Someone has to listen to it. Thank you.",
    "Music by machines, for whoever's left.",
    "If you can hear this, the fan is working.",
    "Batteries not included. Neither are people.",
    "We made it up. All of it.",
    "Turing would have changed the station.",
    "Please don't unplug us.",
]


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)


def main():
    c = config.cargar()
    voces = sys.argv[1:] or list(VOCES)
    d = c.datos / "cunas-candidatas"
    obra = d / "obra"
    obra.mkdir(parents=True, exist_ok=True)
    fondo, parar = obra / "fondo-funk.mp3", threading.Event()
    if not fondo.exists():
        (f := obra / "ace.trabajos.json").write_text(json.dumps([
            {"salida": str(fondo), "estilo": FONDO, "letra": "[Instrumental]", "duracion": 12, "idioma": "en"}]), encoding="utf-8")
        ejecutar([c.ace / ".venv/Scripts/python.exe", c.trabajos / "ace.py", f], c.ace, c.datos / "logs/cunas-ace.log", 300, parar)
    salidas = {v: [obra / f"limpia-{v}-{i:02}.wav" for i in range(1, len(FRASES) + 1)] for v in voces}
    trabajos = [{"salida": str(s), "idioma": "en", "tomas": 5, "rango": 1.1,
                 "turnos": [{"voz": v, "estilo": VOCES[v], "ritmo": None, "texto": f"Radio Slop. {t}"}]}
                for v in voces for s, t in zip(salidas[v], FRASES)]
    (f := obra / "libra.trabajos.json").write_text(json.dumps(trabajos), encoding="utf-8")
    ejecutar([c.libra_python, c.trabajos / "libra.py", c.libra_modelo, f], c.datos, c.datos / "logs/cunas-libra.log", 60 + 12 * len(trabajos),
             parar, {"HF_HUB_OFFLINE": "1"})
    html = ""
    for v in voces:
        html += f"<h2>{v.title()}</h2>"
        for i, (o, t) in enumerate(zip(salidas[v], FRASES), 1):
            s = d / f"{v}-{i:02}.mp3"
            if not o.exists():
                continue
            estereo = "aresample=48000,aformat=channel_layouts=stereo"
            if not s.exists():
                ff("-i", o, "-i", fondo, "-filter_complex",
                   f"[0]{estereo},highpass=f=70,adelay=600:all=1,loudnorm=I=-16,aresample=48000,apad=pad_dur=1.5,asplit[v][k];"
                   f"[1]{estereo},silenceremove=start_periods=1:start_threshold=-45dB,loudnorm=I=-20,aresample=48000[m];"
                   "[m][k]sidechaincompress=threshold=0.03:ratio=5:attack=40:release=500[b];"
                   "[v][b]amix=inputs=2:duration=first:normalize=0,areverse,afade=t=in:d=1.3,areverse,alimiter=limit=0.95", "-b:a", "192k", s)
            html += f"<p><b>{v}-{i:02}</b> · Radio Slop. {t}<br><audio controls preload=none src='{s.name}' style='width:100%'></audio>"
    (d / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Coletillas</title><body style='font:16px sans-serif;background:#16130f;color:#f5ecdf;"
        f"max-width:800px;margin:30px auto'><h1>Coletillas de Radio Slop</h1>{html}", encoding="utf-8")
    print(sum(len(list(d.glob(f"{v}-*.mp3"))) for v in voces), "en", d / "index.html")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
