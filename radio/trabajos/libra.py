"""Locuciones y diálogos con Libra, que está en el servicio de voz de K-Lab (compartida con Echo):

    python libra.py <dirección de K-Lab> trabajos.json

trabajos.json: [{"salida": ".../voz.wav", "turnos": [{"voz": "maya", "estilo": "wry", "ritmo": "fast",
"pausa": -0.1, "texto": "<laugh> Vale."}]}]
pausa: segundos desde que acaba el turno anterior; negativa, lo pisa.
Junto a cada WAV deja un .json con los subtítulos. Lo ya hecho se salta.
"""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import prosodia  # noqa: E402
import subs  # noqa: E402

RMS = 0.07
KLAB = Path(__file__).resolve().parents[4] / "K-Lab/bin/K-Lab.exe"


class Libra:
    """El Libra de K-Lab, por su API de audio (la de OpenAI, con lo propio de Libra)."""
    sample_rate = 24000

    def __init__(self, url: str):
        self.url = url
        try:
            self._pedir("load", {"model": "libra"})
        except urllib.error.HTTPError:
            raise
        except OSError:
            # K-Lab arranca con Windows; si está cerrado, se abre.
            subprocess.Popen([str(KLAB), "--oculto"], cwd=KLAB.parent)
            fin = time.monotonic() + 40
            while True:
                try:
                    self._pedir("load", {"model": "libra"})
                    break
                except urllib.error.HTTPError:
                    raise
                except OSError:
                    if time.monotonic() > fin:
                        raise
                    time.sleep(1)

    def _pedir(self, ruta: str, datos: dict) -> bytes:
        p = urllib.request.Request(f"{self.url}/v1/audio/{ruta}", json.dumps(datos).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(p, timeout=180) as r:
            return r.read()

    def synthesize(self, texto: str, **opciones) -> np.ndarray:
        b = self._pedir("speech", {"input": texto, "response_format": "pcm", **opciones})
        return np.frombuffer(b, "<i2").astype(np.float32) / 32767

    def save(self, ruta: str, a: np.ndarray):
        with wave.open(ruta, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes((np.clip(a, -1, 1) * 32767).astype("<i2").tobytes())


def recortar(a, sr):
    n = sr // 100
    e = np.array([np.abs(a[i:i + n]).max() for i in range(0, len(a), n)])
    ix = np.flatnonzero(e > 0.02 * e.max())
    return a[max(0, ix[0] - 3) * n:(ix[-1] + 12) * n] if len(ix) else a


def brusco(a, sr):
    """Cuánto suena todavía al acabar, respecto al resto: alto, si la voz se ha comido el final."""
    cola = a[-int(0.03 * sr):]
    return float(np.sqrt(np.mean(cola ** 2)) / (np.sqrt(np.mean(a ** 2)) + 1e-9))


def suavizar(a, sr):
    """Entrada y salida sin golpe."""
    a = a.copy()
    i, f = int(0.005 * sr), min(len(a) // 4, int(0.04 * sr))
    a[:i] *= np.linspace(0, 1, i)
    a[-f:] *= np.linspace(1, 0, f) ** 1.5
    return a


def hacer(t, tts, sr):
    temperatura = float(t.get("temperatura", 0.75))
    tomas, rango = int(t.get("tomas", 4)), float(t.get("rango", 1.25))
    audios = []
    for i, x in enumerate(t["turnos"]):
        pruebas = []
        for k in range(tomas * 3):
            # Con las tomas pedidas basta, si alguna acaba bien.
            if k >= tomas and any(brusco(a, sr) < 0.12 for a in pruebas):
                break
            a = tts.synthesize(x["texto"], voice=x["voz"], style=x.get("estilo") or "warm", pace=x.get("ritmo"),
                               lang=t.get("idioma", "es"), temperature=temperatura, seed=int(t.get("semilla", 3)) + 31 * k,
                               gap=0.12)
            a = recortar(np.asarray(a, np.float32).squeeze(), sr)
            if len(a) > sr // 10:
                pruebas.append(a)
        if not pruebas:
            raise RuntimeError(f"turno {i + 1} vacío")
        # La más expresiva, entre las de duración normal: las raras suelen llevar palabras de más o de menos.
        enteras = [a for a in pruebas if brusco(a, sr) < 0.12] or [min(pruebas, key=lambda a: brusco(a, sr))]
        tipica = float(np.median([len(a) for a in pruebas]))
        buenas = [a for a in enteras if 0.85 < len(a) / tipica < 1.18] or enteras
        a = max(buenas, key=lambda a: prosodia.viveza(a, sr))
        # Quien habla despacio se iguala a un mínimo de letras por segundo, sin pasarse.
        minimo = t.get("minimo", {}).get(x["voz"])
        letras = len(subs.ETIQUETA.sub("", x["texto"]))
        if minimo and letras > 12:
            a = prosodia.acelerar(a, sr, max(0.8, min(1.0, letras / minimo / (len(a) / sr))))
        audios.append(suavizar(prosodia.ampliar(a, sr, rango), sr))
    # Cada voz se iguala en conjunto, no turno a turno: quien grita debe sonar más alto.
    nivel = {}
    for x in t["turnos"]:
        nivel[x["voz"]] = float(np.median([np.sqrt(np.mean(a ** 2))
                                           for y, a in zip(t["turnos"], audios) if y["voz"] == x["voz"]]))
    pos, pistas, lineas = 0, [], []
    for i, (x, a) in enumerate(zip(t["turnos"], audios)):
        ini = max(0, pos + int(float(x.get("pausa") or 0) * sr)) if i else 0
        pistas.append((ini, a * (RMS / max(nivel[x["voz"]], 1e-5))))
        lineas += subs.de_turno(x["texto"], ini / sr, (ini + len(a)) / sr, x["voz"])
        pos = ini + len(a)
    mezcla = np.zeros(max(i + len(a) for i, a in pistas) + sr // 4, np.float32)
    for ini, a in pistas:
        mezcla[ini:ini + len(a)] += a
    mezcla *= 0.9 / np.abs(mezcla).max()
    salida = Path(t["salida"])
    salida.parent.mkdir(parents=True, exist_ok=True)
    tts.save(str(salida), mezcla)
    salida.with_suffix(".json").write_text(json.dumps({"subtitulos": lineas}, ensure_ascii=False, indent=1),
                                           encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    trabajos = [t for t in json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
                if not Path(t["salida"]).with_suffix(".json").exists()]
    if not trabajos:
        return
    t0 = time.perf_counter()
    tts = Libra(sys.argv[1])
    print(f"@carga {time.perf_counter() - t0:.1f}", flush=True)
    fallos = 0
    for t in trabajos:
        if Path(sys.argv[2]).with_suffix(".alto").exists():  # hay algo más urgente: lo que falta, luego
            break
        t1 = time.perf_counter()
        try:
            hacer(t, tts, tts.sample_rate)
            print(f"@hecha {time.perf_counter() - t1:.1f} {t['salida']}", flush=True)
        except Exception as e:
            fallos += 1
            print(f"@fallo {t['salida']}: {e!r}", flush=True)
    sys.exit(2 if fallos else 0)


if __name__ == "__main__":
    main()
