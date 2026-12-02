"""Mide un lote completo de la radio: guion y letras (Bonsai), canciones (ACE-Step) y locución (Paradee).

Uso: uv run tools/medir.py [bloques]
Resultado en data/medida/: audios, guion.json y resumen.json.
"""
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import soundfile as sf  # la voz necesita: uv run --with "paradee @ git+https://github.com/sahilmahendrakar/paradee" tools/medir.py

RAIZ = Path(__file__).resolve().parent.parent
OUT = RAIZ / "data" / "medida"
BONSAI = Path(os.getenv("RADIO_BONSAI", r"E:\ProjectAI\LLM\Llama-CPP (Bonsai)"))
ACE = Path(os.getenv("RADIO_ACESTEP", r"E:\ProjectAI\ACE Step\ACE Step"))
P_LLM, P_ACE = 8190, 8191
GENEROS = ["pop electrónico de los 80", "rumba flamenca moderna", "rock alternativo"]
tiempos: dict[str, float] = {}
vram: dict[str, int] = {}


def vram_usada() -> int:
    return int(subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], text=True).split()[0])


@contextmanager
def medir(nombre):
    pico, fin = [0], threading.Event()

    def vigilar():
        while not fin.is_set():
            pico[0] = max(pico[0], vram_usada())
            fin.wait(0.5)
    h = threading.Thread(target=vigilar)
    h.start()
    t = time.perf_counter()
    try:
        yield
    finally:
        tiempos[nombre] = round(time.perf_counter() - t, 1)
        fin.set()
        h.join()
        vram[nombre] = pico[0]
        print(f"{nombre}: {tiempos[nombre]} s, pico de VRAM {pico[0]} MiB", flush=True)


@contextmanager
def servidor(nombre, cmd, cwd, url, env=None):
    with open(OUT / f"{nombre}.log", "w", encoding="utf-8") as log:
        p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                             env={**os.environ, **(env or {})}, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            with medir(f"{nombre}: carga"):
                limite = time.time() + 300
                while True:
                    if p.poll() is not None:
                        raise RuntimeError(f"{nombre} se ha cerrado; mira {nombre}.log")
                    try:
                        if httpx.get(url, timeout=2).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    if time.time() > limite:
                        raise TimeoutError(nombre)
                    time.sleep(0.5)
            yield
        finally:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
            p.wait()


ESQUEMA = {
    "type": "object",
    "properties": {
        "locucion": {"type": "string"}, "titulo": {"type": "string"},
        "estilo": {"type": "string"}, "letra": {"type": "string"}},
    "required": ["locucion", "titulo", "estilo", "letra"],
}


def guion(genero, anteriores):
    r = httpx.post(f"http://127.0.0.1:{P_LLM}/v1/chat/completions", timeout=600, json={
        "messages": [
            {"role": "system", "content":
             "Eres Alex, locutor de Radio Slop, una radio española hecha por una IA: cercano, irónico y breve. "
             "Responde en JSON. locucion: unas 120 palabras en español de España, para leer en voz alta, sin emojis "
             "ni acotaciones; cuenta una curiosidad y presenta la canción. estilo: en inglés, género, instrumentos, "
             "voz y ambiente, menos de 40 palabras. letra: original, en español, con etiquetas [Verse 1], [Chorus], "
             "[Verse 2], [Chorus], [Bridge], [Chorus], [Outro] cada una en su línea y versos cortos."},
            {"role": "user", "content": f"Género: {genero}. Ya emitido: {', '.join(anteriores) or 'nada'}."}],
        "chat_template_kwargs": {"enable_thinking": False}, "max_tokens": 2500,
        "response_format": {"type": "json_schema", "json_schema": {"name": "bloque", "schema": ESQUEMA}},
    })
    r.raise_for_status()
    d = r.json()
    print("  tokens/s:", round(d.get("timings", {}).get("predicted_per_second", 0), 1), d["usage"], flush=True)
    return json.loads(d["choices"][0]["message"]["content"])


def cancion(b, i):
    url = f"http://127.0.0.1:{P_ACE}"
    r = httpx.post(f"{url}/release_task", timeout=300, json={
        "prompt": b["estilo"], "lyrics": b["letra"], "vocal_language": "es", "thinking": True,
        "audio_duration": 180, "batch_size": 1, "inference_steps": 8, "audio_format": "mp3",
        "use_cot_caption": False, "use_cot_language": False})
    r.raise_for_status()
    tarea = r.json()["data"]["task_id"]
    limite = time.time() + 400
    while time.time() < limite:
        e = httpx.post(f"{url}/query_result", json={"task_id_list": [tarea]}, timeout=60).json()["data"][0]
        if e["status"] == 1:
            f = json.loads(e["result"])[0]["file"]
            (OUT / f"cancion{i}.mp3").write_bytes(httpx.get(url + f, timeout=60).content)
            return
        if e["status"] == 2:
            raise RuntimeError(e)
        time.sleep(0.5)
    raise TimeoutError("canción")


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    OUT.mkdir(parents=True, exist_ok=True)
    print("VRAM al empezar:", vram_usada(), "MiB", flush=True)
    bloques = []
    with servidor("bonsai", [
            BONSAI / "bin/cuda/llama-server.exe", "-m",
            BONSAI / "models/Bonsai 2.5 27B/Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf",
            "--spec-type", "draft-mtp", "--spec-draft-n-min", "0", "--spec-draft-n-max", "3", "--spec-draft-p-min", "0",
            "--jinja", "-fa", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--parallel", "1",
            "--temp", "1.0", "--top-p", "0.95", "--top-k", "20", "--min-p", "0", "--presence-penalty", "1.5",
            "-ngl", "99", "-c", "16384", "--host", "127.0.0.1", "--port", P_LLM],
            BONSAI, f"http://127.0.0.1:{P_LLM}/health"):
        for i in range(n):
            with medir(f"guion {i + 1}"):
                bloques.append(guion(GENEROS[i % len(GENEROS)], [b["titulo"] for b in bloques]))
    (OUT / "guion.json").write_text(json.dumps(bloques, ensure_ascii=False, indent=2), encoding="utf-8")
    time.sleep(2)
    print("VRAM tras cerrar Bonsai:", vram_usada(), "MiB", flush=True)

    with medir("paradee: carga"):
        from paradee import SAMPLE_RATE, Paradee
        tts = Paradee()
    for i, b in enumerate(bloques, 1):
        with medir(f"voz {i}"):
            audio = tts(b["locucion"], voice="em_alex")
        sf.write(OUT / f"voz{i}.wav", audio, SAMPLE_RATE)
        print(f"  {len(audio) / SAMPLE_RATE:.1f} s de audio", flush=True)

    with servidor("acestep", [
            ACE / ".venv/Scripts/python.exe", ACE / "acestep/api_server.py", "--host", "127.0.0.1", "--port", P_ACE,
            "--lm-model-path", "acestep-5Hz-lm-1.7B"],
            ACE, f"http://127.0.0.1:{P_ACE}/health",
            {"ACESTEP_CONFIG_PATH": "acestep-v15-turbo", "ACESTEP_LM_BACKEND": "vllm", "PYTHONIOENCODING": "utf-8"}):
        for i, b in enumerate(bloques, 1):
            with medir(f"canción {i}"):
                cancion(b, i)
    time.sleep(2)
    print("VRAM al acabar:", vram_usada(), "MiB", flush=True)
    (OUT / "resumen.json").write_text(
        json.dumps({"segundos": tiempos, "vram_mib": vram}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
