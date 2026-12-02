"""Canciones con ACE-Step. Se ejecuta con el Python de ACE-Step y desde su carpeta:

    <ace>/.venv/Scripts/python.exe ace.py trabajos.json

trabajos.json: [{"salida": ".../cancion.mp3", "estilo": "...", "letra": "...", "duracion": 105}]
Junto a cada MP3 deja un .json con los subtítulos y la semilla. Lo ya hecho se salta.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, os.getcwd())
import subs  # noqa: E402


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    trabajos = [t for t in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
                if not Path(t["salida"]).with_suffix(".json").exists()]
    if not trabajos:
        return
    from acestep.gpu_config import get_gpu_config, set_global_gpu_config
    from acestep.handler import AceStepHandler
    from acestep.inference import GenerationConfig, GenerationParams, generate_music
    from acestep.llm_inference import LLMHandler

    t0 = time.perf_counter()
    set_global_gpu_config(get_gpu_config())
    raiz = os.getcwd()
    dit, lm = AceStepHandler(), LLMHandler()
    msg, ok = dit.initialize_service(project_root=raiz, config_path=os.getenv("RADIO_DIT", "acestep-v15-turbo"),
                                     device="auto", use_flash_attention=True, offload_to_cpu=True)
    if not ok:
        raise SystemExit(f"DiT: {msg}")
    msg, ok = lm.initialize(checkpoint_dir=os.path.join(raiz, "checkpoints"), lm_model_path="acestep-5Hz-lm-1.7B",
                            backend=os.getenv("RADIO_LM", "vllm"), device="auto", offload_to_cpu=True)
    if not ok:
        raise SystemExit(f"LM: {msg}")
    print(f"@carga {time.perf_counter() - t0:.1f}", flush=True)
    fallos = 0
    for t in trabajos:
        if Path(sys.argv[1]).with_suffix(".alto").exists():  # hay algo más urgente: lo que falta, luego
            break
        t1 = time.perf_counter()
        try:
            hacer(t, dit, lm, GenerationParams, GenerationConfig, generate_music)
            print(f"@hecha {time.perf_counter() - t1:.1f} {t['salida']}", flush=True)
        except Exception as e:  # una canción mala no tira el lote
            fallos += 1
            print(f"@fallo {t['salida']}: {e!r}", flush=True)
    sys.exit(2 if fallos else 0)


def hacer(t, dit, lm, GenerationParams, GenerationConfig, generate_music):
    salida, dur = Path(t["salida"]), float(t["duracion"])
    p = GenerationParams(caption=t["estilo"], lyrics=t["letra"], vocal_language=t.get("idioma", "es"), duration=dur,
                         thinking=True, use_cot_caption=False, use_cot_language=False, inference_steps=8,
                         shift=float(t.get("shift", 1.0)), seed=int(t.get("semilla", -1)),
                         reference_audio=t.get("referencia"))
    c = GenerationConfig(batch_size=1, audio_format="mp3", mp3_bitrate="192k", use_random_seed=p.seed < 0,
                         seeds=None if p.seed < 0 else [p.seed])
    with tempfile.TemporaryDirectory() as tmp:
        r = generate_music(dit, lm, p, c, save_dir=tmp)
        if not r.success or not r.audios:
            raise RuntimeError(r.error or r.status_message)
        salida.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(r.audios[0]["path"], salida)
    x = r.extra_outputs
    lineas, error, crudo = [], None, ""
    try:
        lrc = dit.get_lyric_timestamp(
            pred_latent=x["pred_latents"][:1], encoder_hidden_states=x["encoder_hidden_states"][:1],
            encoder_attention_mask=x["encoder_attention_mask"][:1], context_latents=x["context_latents"][:1],
            lyric_token_ids=x["lyric_token_idss"][:1], total_duration_seconds=x["pred_latents"].shape[1] / 25.0,
            vocal_language=t.get("idioma", "es"), inference_steps=8, seed=42)
        if not lrc["success"]:
            raise RuntimeError(lrc["error"])
        crudo = lrc["lrc_text"]
        lineas = subs.de_lrc(crudo, x["pred_latents"].shape[1] / 25.0)
    except Exception as e:  # sin tiempos la canción vale igual: saldrá sin subtítulos
        error = repr(e)
        print(f"@sin_tiempos {error}", flush=True)
    salida.with_suffix(".json").write_text(json.dumps(
        {"subtitulos": lineas, "lrc": crudo, "semilla": x.get("seed_value"), "error_tiempos": error},
        ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
