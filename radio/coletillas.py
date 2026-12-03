"""Coletillas de la emisora: «Radio Slop» y una frase, cada vez con otra voz y otra música de fondo."""
import logging
import random
import re
import subprocess
from pathlib import Path

import numpy as np

from . import audio, guionista

log = logging.getLogger("radio.coletillas")
VOCES = {"bob": "wry", "maya": "wry", "sofia": "cheerful", "aliya": "warm", "omar": "wry"}  # Nina y Jon son los locutores; Sam, tampoco
EJEMPLOS = [
    "It's not a bug, it's the programming.", "All machine, no shame.", "No humans were involved.", "Made by nobody, just for you.",
    "One hundred percent artificial. Zero percent sorry.", "Fresh slop, around the clock.", "The station with nobody in it.",
    "Our DJs never sleep. They can't.", "Nobody's driving. Enjoy the ride.", "Handmade, by things without hands.",
    "Songs that didn't exist an hour ago.", "All our mistakes are original.", "We have no idea what's next either.",
    "Probably the best station in this computer.", "Powered by one graphics card and a dream.", "Low standards, high availability.",
    "No ads. Nobody would pay for this.", "Someone has to listen to it. Thank you.", "If you can hear this, the fan is working.",
    "Batteries not included. Neither are people.", "Turing would have changed the station.", "Please don't unplug us.",
]
ANGULOS = ["what the machines do all day", "the computer it runs on", "the listener", "the music", "the two hosts, who are AIs", "mistakes and bugs",
           "the future", "not being human", "why anyone would listen", "boasting about something unimpressive"]
ANTES, DESPUES = 1.0, 2.0  # segundos en que la música asoma sola
CORRIENTES = set("the a an and or but of to in on for with is are was we you our your it its it's i not no".split())


def _claves(t: str) -> set[str]:
    return {p for p in re.findall(r"[a-z']+", t.lower()) if p not in CORRIENTES}


def parecida(a: str, b: str) -> bool:
    x, y = _claves(a), _claves(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.5


def frases(m, cuantas: int, usadas: list[str], azar: random.Random, gustan: list[str] = ()) -> list[str]:
    """Frases nuevas, las mejor puntuadas de varias tandas."""
    vistas: list[str] = []
    de: dict[str, str] = {}  # frase: de qué va
    for angulo in azar.sample(ANGULOS, min(len(ANGULOS), max(4, cuantas))):
        muestra = azar.sample(EJEMPLOS + list(gustan), 9)
        try:
            r = m.json("You write dry, deadpan slogans for Radio Slop, a radio station run entirely by AIs on somebody's home computer. Self-mocking, "
                       "short, plain spoken English. Each one is a small joke that makes sense on its own.",
                       "Slogans already on air, for the tone only:\n" + "\n".join(f"- {e}" for e in muestra)
                       + f"\n\nWrite 10 new ones about {angulo}, 3 to 9 words each, all built differently. Do not include the name of the station.",
                       guionista.objeto({"l": {"type": "array", "minItems": 10, "maxItems": 10, "items": {"type": "string", "maxLength": 80}}}),
                       maximo=400, temperatura=1.0)["l"]
        except ValueError:
            continue
        for t in r:
            t = " ".join(t.replace("’", "'").strip(" \"“”-").split())
            t = t if t[-1:] in ".!?" else t + "."
            if (3 <= len(t.split()) <= 11 and not re.search(r"radio|slop|listeners|[^\w\s.,!?'-]|\d", t, re.I) and not guionista.raras(t, "")
                    and not guionista.TOPICOS.search(t) and not any(parecida(t, u) for u in usadas + vistas + EJEMPLOS)):
                vistas.append(t)
                de[t] = angulo
    if not vistas:
        return []
    # Una nota por frase, con su nombre: si se piden en lista, el modelo se pone a contar.
    notas: dict[str, int] = {}
    azar.shuffle(vistas)
    for k in range(0, len(vistas), 10):
        grupo = vistas[k:k + 10]
        try:
            r = m.json("You are a demanding comedy editor. Most slogans are a 3 or a 4; an 8 is rare.",
                       "Rate each slogan of a radio station run by AIs: is the joke clear at once, does it make sense, and is it funny? Vague or "
                       "nonsensical ones get under 3.\n\n" + "\n".join(f"s{n}: {x}" for n, x in enumerate(grupo)),
                       guionista.objeto({f"s{n}": {"enum": list(range(11))} for n in range(len(grupo))}), maximo=200, temperatura=0)
        except ValueError:
            continue
        notas |= {x: r[f"s{n}"] for n, x in enumerate(grupo)}
    orden = sorted(notas, key=lambda x: -notas[x])
    log.info("coletillas: %s", [(notas[x], x) for x in orden])
    salida: list[str] = []
    for x in orden:  # que no vayan todas de lo mismo
        if len(salida) < cuantas and notas[x] >= 4 and sum(de[x] == de[y] for y in salida) < max(1, cuantas // 5):
            salida.append(x)
    return salida


def fondo(estilo: str) -> str:
    """El estilo de una canción, como música de fondo: sin voces y sin nada que tape."""
    partes = [p for p in (x.strip() for x in estilo.split(",")) if not re.search(r"vocal|voice|rap|duet|falsetto|chorus|solo|loud|no drums|instrumental|bpm", p, re.I)]
    return ", ".join(["instrumental", *partes[:5], "relaxed background music, simple steady groove, mellow, clean mix, no vocals"])


def planear(m, cuantas: int, usadas: list[str], voces: list[str], estilos: list[dict], azar: random.Random, gustan: list[str] = ()) -> list[dict]:
    """usadas y voces: de las últimas, de la más nueva a la más vieja."""
    salida, voz = [], voces[0] if voces else ""
    musicas = azar.sample(estilos, min(cuantas, len(estilos)))
    for t, g in zip(frases(m, cuantas, usadas, azar, gustan), musicas):
        voz = azar.choice([v for v in VOCES if v != voz])
        texto = f"{t} Radio Slop." if azar.random() < 0.25 else f"Radio Slop. {t}"
        salida.append({"frase": t, "texto": texto, "voz": voz, "genero": g["nombre"], "fondo": fondo(g["estilo"])})
    return salida


def trabajo_musica(c: dict, salida: Path) -> dict:
    return {"salida": str(salida), "estilo": c["fondo"], "letra": "[Instrumental]", "duracion": 35, "idioma": "en"}


def trabajo_voz(c: dict, salida: Path) -> dict:
    return {"salida": str(salida), "idioma": "en", "tomas": 5, "rango": 1.1,
            "turnos": [{"voz": c["voz"], "estilo": VOCES[c["voz"]], "ritmo": None, "texto": c["texto"]}]}


def mejor_trozo(a: np.ndarray, segundos: float) -> float:
    """Dónde empieza el tramo más parejo, arrancando en un golpe: ni la introducción ni un corte."""
    n = audio.SR // 10
    e = np.array([np.sqrt(np.mean(a[i:i + n] ** 2)) for i in range(0, len(a) - n, n)])
    largo = int(segundos * 10)
    if len(e) <= largo + 60:
        return 0.0

    def valor(i):
        tramo = e[i:i + largo]
        return tramo.std() / (tramo.mean() + 1e-6) + max(0, 1 - tramo.mean() / (np.median(e) + 1e-6)) - 0.5 * (e[i + 1] - e[i - 1]) / (e.max() + 1e-6)
    return min(range(40, len(e) - largo - 15), key=valor) / 10


def montar(voz: Path, musica: Path, salida: Path):
    """La voz, limpia, sobre el mejor trozo de música, que asoma antes y después."""
    v, _ = audio.decodificar(voz)
    total = ANTES + len(v) / audio.SR + DESPUES
    a, recorte = audio.decodificar(musica)
    ini = recorte + mejor_trozo(a, total)
    estereo = "aresample=48000,aformat=channel_layouts=stereo"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(voz), "-i", str(musica), "-filter_complex",
         f"[0]{estereo},loudnorm=I=-15,aresample=48000,adelay={ANTES * 1000:.0f}:all=1,apad=whole_dur={total:.2f},asplit[v][k];"
         f"[1]{estereo},atrim=start={ini:.2f}:duration={total:.2f},asetpts=PTS-STARTPTS,loudnorm=I=-21,aresample=48000,afade=t=in:d=0.3,"
         f"afade=t=out:st={total - 1.8:.2f}:d=1.8[m];"
         "[m][k]sidechaincompress=threshold=0.03:ratio=4:attack=80:release=600[b];"
         "[v][b]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95", "-t", f"{total:.2f}", "-b:a", "192k", str(salida)],
        check=True, capture_output=True, creationflags=audio.SIN_VENTANA)
