"""Compara a ciegas cómo escriben dos modelos locales: mismos encargos, varias tomas, velocidad y memoria.

Uso: uv run tools/comparar_modelos.py [tomas]   → data/comparativa/ciega.html y clave.json
"""
import html
import json
import random
import subprocess
import sys
import time
from pathlib import Path

import httpx

RAIZ = Path(__file__).resolve().parent.parent
OUT = RAIZ / "data/comparativa"
LLM = Path(r"E:\ProjectAI\LLM")
TEXTO = (RAIZ / "data/encargo_modelos.txt").read_text(encoding="utf-8")
DIALOGO, LETRA = (x.split("===\n", 1)[1].strip() for x in TEXTO.split("=== ENCARGO ")[1:])
GTA = DIALOGO.split("HECHOS:")[0].replace("«Dos toneladas de nada»", "«Nublado en Leonida»") + """HECHOS:
- Muchos jugadores acusan a Rockstar de haber empeorado los gráficos de GTA 6 con un parche.
- Digital Foundry lo ha comparado en PS5 Pro, PS5 y Xbox Series X: el juego se ve prácticamente idéntico.
- La culpa es de las nubes: el parche arregló un fallo que dejaba el tiempo parado, y ahora hay más días grises.
- Lo cuentan Vida Extra y 3DJuegos."""
ENCARGOS = {"Diálogo: los chips de Nvidia": DIALOGO, "Diálogo: las nubes de GTA 6": GTA, "Letra: Dos toneladas de nada": LETRA}
MODELOS = {
    "bonsai": ([LLM / "Llama-CPP (Bonsai)/bin/cuda/llama-server.exe", "-m",
                LLM / "Llama-CPP (Bonsai)/models/Bonsai 2.5 27B/Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf", "--spec-type",
                "draft-mtp", "--spec-draft-n-max", "3", "-ngl", "99"], {"temperature": 0.8, "top_p": 0.95, "top_k": 20}),
    "muse": ([LLM / "Llama-CPP/llama-server.exe", "-m",
              LLM / "Models/Muse Glimmer 30B/Muse-Glimmer-30B-KQuant-17GB-Q4_K_M.gguf", "--fit", "on", "--load-mode",
              "none"], {"temperature": 1.0, "top_p": 0.95, "top_k": 64}),
}


def vram():
    return int(subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"]).split()[0])


def probar(nombre, tomas):
    cmd, muestreo = MODELOS[nombre]
    t0, salida = time.time(), []
    with open(OUT / f"{nombre}.log", "w", encoding="utf-8") as log:
        p = subprocess.Popen([str(c) for c in cmd] + ["--jinja", "-fa", "on", "--parallel", "1", "-c", "8192", "--host",
                             "127.0.0.1", "--port", "8190"], stdout=log, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        while True:
            if p.poll() is not None:
                raise SystemExit(f"{nombre}: el servidor se ha cerrado; mira {nombre}.log")
            try:
                if httpx.get("http://127.0.0.1:8190/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        print(f"{nombre}: carga {time.time() - t0:.0f} s, VRAM {vram()} MiB", flush=True)
        for encargo, texto in ENCARGOS.items():
            for i in range(tomas):
                t = time.time()
                r = httpx.post("http://127.0.0.1:8190/v1/chat/completions", timeout=900, json={
                    "messages": [{"role": "user", "content": texto}], "max_tokens": 1500, "seed": 100 + i, "min_p": 0,
                    "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}, **muestreo})
                r.raise_for_status()
                d = r.json()
                m = d["choices"][0]["message"]
                v = d.get("timings", {}).get("predicted_per_second", 0)
                print(f"  {encargo} {i + 1}: {time.time() - t:.0f} s, {v:.1f} tokens/s, {d['usage']['completion_tokens']} "
                      f"tokens, razonó {len(m.get('reasoning_content') or '')} letras, VRAM {vram()}", flush=True)
                salida.append((encargo, i, m["content"] or "(vacío)"))
    finally:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        p.wait()
        time.sleep(3)
    return salida


def main():
    tomas = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    OUT.mkdir(parents=True, exist_ok=True)
    todo = {n: probar(n, tomas) for n in MODELOS}
    (OUT / "textos.json").write_text(json.dumps(todo, ensure_ascii=False, indent=1), encoding="utf-8")
    azar, clave = random.Random(), {}
    h = """<!doctype html><html lang="es"><meta charset="utf-8"><title>Comparativa a ciegas</title><style>
body{font:16px/1.5 system-ui;background:#17181b;color:#eee;margin:24px}section{display:grid;grid-template-columns:1fr 1fr;gap:18px}
pre{white-space:pre-wrap;font:inherit;background:#222428;padding:16px;border-radius:12px;margin:0}h3{margin:6px 0}</style>
<h1>¿Cuál te gusta más?</h1><p>En cada pareja el orden es al azar.</p>"""
    n = 0
    for k in range(len(todo["bonsai"])):
        n += 1
        orden = list(MODELOS)
        azar.shuffle(orden)
        clave[n] = {"A": orden[0], "B": orden[1]}
        h += f"<h2>{n}. {html.escape(todo['bonsai'][k][0])}</h2><section>"
        for letra, m in zip("AB", orden):
            h += f"<div><h3>{n}{letra}</h3><pre>{html.escape(todo[m][k][2].strip())}</pre></div>"
        h += "</section>"
    (OUT / "ciega.html").write_text(h, encoding="utf-8")
    (OUT / "clave.json").write_text(json.dumps(clave, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
