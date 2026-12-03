"""Candidatas a coletilla de la emisora, para elegir de oído: uv run python -m tools.cunas

Deja data/cunas-candidatas/*.mp3 y una página para oírlas. Las que se copien a data/cunas empiezan a sonar.
No lanzarlo con el productor en marcha: los modelos no caben juntos en la GPU.
"""
import json
import subprocess
import sys
import threading

from radio import config
from radio.procesos import ejecutar

# Cantadas: la música y la voz, de ACE-Step.
CANTADAS = {
    "jazz": "1960s radio station jingle, close harmony female vocal group, brass stabs, upright bass, bright, vintage",
    "dream": "radio ident, dream pop, layered breathy female vocal harmonies, shimmering synth, huge reverb, soft",
    "vocoder": "radio ident, french touch, robot vocoder vocal, funky filtered bass, nu-disco, punchy",
    "rock": "radio station jingle, garage rock, loud electric guitar riff, shouted gang vocals, crashing drums",
    "acapella": "a cappella radio jingle, barbershop harmony, finger snaps, warm male voices, playful",
    "soul": "radio station jingle, 70s soul, powerful female vocal, horns, hammond organ, joyful",
    "synthwave": "radio ident, 80s synthwave, dramatic male vocal, gated drums, big analog synths, anthemic",
    "folk": "radio jingle, intimate indie folk, soft female and male duet, ukulele, whistling, cosy",
}
LETRAS = ["[Chorus]\nRadio Slop\nRadio Slop", "[Chorus]\nRadio Slop\nNobody's driving\nRadio Slop"]
FONDOS = {
    "pads": "instrumental, radio ident sting, warm analog synth pad swell, single bell note, dreamy, no drums, no vocals",
    "funk": "instrumental, radio station sting, funky bass, tight drums, clean wah guitar, punchy, no vocals",
    "guitarra": "instrumental, radio sting, reverb surf guitar lick, brushed drums, lazy, no vocals",
    "orquesta": "instrumental, grand cinematic orchestral fanfare, brass, timpani, short, triumphant, no vocals",
    "arpegio": "instrumental, french electronica ident, bright synth arpeggio, rising, soft kick, no vocals",
    "ascensor": "instrumental, elevator bossa nova muzak, vibraphone, cheesy, cheerful, no vocals",
}
# (voz, estilo, ritmo, texto, efecto, fondo)
HABLADAS = [
    ("sofia", "whispering", "slow", "Radio Slop.", "eco", "pads"),
    ("sofia", "warm", "slow", "Radio Slop. Made by nobody. Just for you.", "eco", "arpegio"),
    ("maya", "wry", None, "You're listening to Radio Slop. All machine, no shame.", "radio", "funk"),
    ("maya", "cheerful", None, "Radio Slop! Fresh slop, around the clock.", "radio", "ascensor"),
    ("aliya", "calm", "slow", "This is Radio Slop. Nobody is driving.", "eco", "guitarra"),
    ("aliya", "tender", "slow", "Radio Slop. Stay a little longer.", "eco", "pads"),
    ("omar", "dramatic", "slow", "Radio Slop. One hundred percent artificial. Zero percent sorry.", "grave", "orquesta"),
    ("omar", "documentary", "slow", "Radio Slop. No humans were involved.", "grave", "guitarra"),
    ("bob", "serious", "slow", "This. Is. Radio Slop.", "grave", "orquesta"),
    ("bob", "wry", None, "Radio Slop. It's not a bug, it's the programming.", "radio", "funk"),
    ("sam", "excited", None, "Radio Slop! The station with nobody in it!", "radio", "arpegio"),
    ("sam", "calm", None, "Radio Slop. You are the only human here.", "robot", "pads"),
]
EFECTOS = {  # la voz ya viene en estéreo a 48 kHz
    "eco": "highpass=f=90,acompressor=threshold=0.1:ratio=4:makeup=2,aecho=0.8:0.6:320|640:0.35|0.18",
    "radio": "highpass=f=120,acompressor=threshold=0.08:ratio=6:makeup=2.5,treble=g=3,aecho=0.8:0.5:60:0.2",
    "grave": "asetrate=44640,aresample=48000,bass=g=4,acompressor=threshold=0.08:ratio=6:makeup=2.5,aecho=0.8:0.6:180|420:0.3|0.15",
    "robot": "afftfilt=real='hypot(re,im)*cos(0)':imag='hypot(re,im)*sin(0)':win_size=512:overlap=0.75,highpass=f=110,aecho=0.8:0.5:240:0.3",
}


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)


def main():
    c = config.cargar()
    d = c.datos / "cunas-candidatas"
    obra = d / "obra"
    obra.mkdir(parents=True, exist_ok=True)
    musica = [{"salida": str(obra / f"canta-{n}-{i}.mp3"), "estilo": e, "letra": letra, "duracion": 12, "idioma": "en"}
              for n, e in CANTADAS.items() for i, letra in enumerate(LETRAS, 1)]
    musica += [{"salida": str(obra / f"fondo-{n}.mp3"), "estilo": e, "letra": "[Instrumental]", "duracion": 12, "idioma": "en"}
               for n, e in FONDOS.items()]
    voces = [{"salida": str(obra / f"voz-{i:02}.wav"), "idioma": "en", "tomas": 6, "rango": 1.1,
              "turnos": [{"voz": v, "estilo": e, "ritmo": r, "texto": t}]} for i, (v, e, r, t, _, _) in enumerate(HABLADAS, 1)]
    parar = threading.Event()
    for nombre, trabajos, cmd, cwd, env in (
            ("ace", musica, [c.ace / ".venv/Scripts/python.exe", c.trabajos / "ace.py"], c.ace, {}),
            ("libra", voces, [c.libra_python, c.trabajos / "libra.py", c.libra_modelo], c.datos, {"HF_HUB_OFFLINE": "1"})):
        (f := obra / f"{nombre}.trabajos.json").write_text(json.dumps(trabajos), encoding="utf-8")
        ejecutar([*cmd, f], cwd, c.datos / f"logs/cunas-{nombre}.log", 900, parar, env)
    lista = []
    for n in CANTADAS:
        for i, letra in enumerate(LETRAS, 1):
            if (o := obra / f"canta-{n}-{i}.mp3").exists():
                s = d / f"{len(lista) + 1:02}-{n}.mp3"
                ff("-i", o, "-af", "silenceremove=start_periods=1:start_threshold=-45dB,afade=t=out:st=9:d=2,atrim=0:11", "-b:a", "192k", s)
                lista.append((s.name, f"Cantada, {n}", " / ".join(letra.splitlines()[1:])))
    for i, (v, e, _, t, efecto, fondo) in enumerate(HABLADAS, 1):
        o, m = obra / f"voz-{i:02}.wav", obra / f"fondo-{fondo}.mp3"
        if o.exists() and m.exists():
            s = d / f"{len(lista) + 1:02}-{v}.mp3"
            estereo = "aresample=48000,aformat=channel_layouts=stereo"
            ff("-i", o, "-i", m, "-filter_complex",
               f"[0]{estereo},{EFECTOS[efecto]},adelay=700:all=1,loudnorm=I=-16,aresample=48000,apad=pad_dur=1.6,asplit[v][k];"
               f"[1]{estereo},silenceremove=start_periods=1:start_threshold=-45dB,loudnorm=I=-19,aresample=48000[m];"
               "[m][k]sidechaincompress=threshold=0.03:ratio=5:attack=40:release=500[b];"
               "[v][b]amix=inputs=2:duration=first:normalize=0,areverse,afade=t=in:d=1.4,areverse,alimiter=limit=0.95", "-b:a", "192k", s)
            lista.append((s.name, f"{v.title()} ({e}), fondo {fondo}", t))
    (d / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Coletillas</title><body style='font:16px sans-serif;background:#16130f;color:#f5ecdf;"
        "max-width:800px;margin:30px auto'><h1>Coletillas de Radio Slop</h1>" + "".join(
            f"<p><b>{n[:2]}</b> · {q}<br><i>{t}</i><br><audio controls preload=none src='{n}' style='width:100%'></audio>"
            for n, q, t in lista), encoding="utf-8")
    print(len(lista), "candidatas en", d / "index.html")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
