"""Coletillas de la emisora: «Radio Slop» y una frase, cada vez con otra voz y otra música de fondo."""
import logging
import random
import re
import subprocess
from pathlib import Path

import numpy as np

from . import audio, guionista

log = logging.getLogger("radio.coletillas")
ANTES, DESPUES = 1.0, 2.0  # segundos en que la música asoma sola


def _claves(t: str, idi) -> set[str]:
    return {p for p in re.findall(r"[^\W\d_]+(?:'[a-z]+)?", t.lower()) if p not in idi.CORRIENTES}


def parecida(a: str, b: str, idi) -> bool:
    x, y = _claves(a, idi), _claves(b, idi)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.5


def frases(m, cuantas: int, usadas: list[str], azar: random.Random, gustan: list[str] = ()) -> list[str]:
    """Frases nuevas, las mejor puntuadas de varias tandas."""
    vistas: list[str] = []
    de: dict[str, str] = {}  # frase: de qué va
    for angulo in azar.sample(m.i.ANGULOS, min(len(m.i.ANGULOS), max(4, cuantas))):
        muestra = azar.sample(m.i.COLETILLAS + list(gustan), 9)
        try:
            r = m.json(*m.i.pedir_coletillas(muestra, angulo),
                       guionista.objeto({"l": {"type": "array", "minItems": 10, "maxItems": 10, "items": {"type": "string", "maxLength": 80}}}),
                       maximo=400, temperatura=1.0)["l"]
        except ValueError:
            continue
        for t in r:
            t = " ".join(t.replace("’", "'").strip(" \"“”-").split())
            t = t if t[-1:] in ".!?" else t + "."
            if (3 <= len(t.split()) <= 11 and not m.i.COLETILLA_MALA.search(t) and not re.search(r"[^\w\s.,!?¡¿'-]|\d", t) and not guionista.raras(t, "", m.i)
                    and not m.i.TOPICOS.search(t) and not any(parecida(t, u, m.i) for u in usadas + vistas + m.i.COLETILLAS)):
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
            r = m.json(*m.i.nota_coletillas(grupo),
                       guionista.objeto({f"s{n}": {"enum": list(range(11))} for n in range(len(grupo))}), maximo=200, temperatura=0)
        except ValueError:
            continue
        notas |= {x: r[f"s{n}"] for n, x in enumerate(grupo)}
    orden = sorted(notas, key=lambda x: -notas[x])
    log.info("coletillas: %s", [(notas[x], x) for x in orden])
    salida: list[str] = []
    for x in orden:  # que no vayan todas de lo mismo
        if len(salida) < cuantas and notas[x] >= m.i.COLETILLA_NOTA and sum(de[x] == de[y] for y in salida) < max(1, cuantas // 5):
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
        voz = azar.choice([v for v in m.i.COLETILLAS_VOCES if v != voz])
        texto = f"{t} Radio Slop." if azar.random() < 0.25 else f"Radio Slop. {t}"
        salida.append({"idioma": m.i.CODIGO, "animo": m.i.COLETILLAS_VOCES[voz], "frase": t, "texto": texto, "voz": voz, "genero": g["nombre"], "fondo": fondo(g["estilo"])})
    return salida


def trabajo_musica(c: dict, salida: Path) -> dict:
    return {"salida": str(salida), "estilo": c["fondo"], "letra": "[Instrumental]", "duracion": 35, "idioma": "en"}


def trabajo_voz(c: dict, salida: Path) -> dict:
    return {"salida": str(salida), "idioma": c.get("idioma", "en"), "tomas": 5, "rango": 1.1,
            "turnos": [{"voz": c["voz"], "estilo": c.get("animo", "wry"), "ritmo": None, "texto": c["texto"]}]}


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
