"""Canciones con ACE Music v1 Flash. Solo usa la biblioteca estándar; habla con su servicio por HTTP:

    python acemusic.py <carpeta de ACE Music> <carpeta de trabajo> <carpeta letras/> trabajos.json

trabajos.json, como en ace.py: [{"salida": ".../cancion.mp3", "estilo": "...", "letra": "...", "duracion": 105}]
Arranca un servicio propio y lo cierra al acabar; si el oyente tiene ACE Music abierto, usa ese (dos no caben en la
gráfica) y lo deja como estaba. ACE Music no da los tiempos de la letra: los saca letras/alinear.py, después, con la
GPU ya libre. Junto a cada MP3 deja un .json con los subtítulos y la semilla. Lo ya hecho se salta.
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ABIERTO = "http://127.0.0.1:23766"  # el que abre «ACE Music - Start.vbs»
PUERTO = 23790  # el propio, fuera de los que ACE Music busca solo (23765-23784)
POR_VERSO, TOPE = 6.5, 150  # segundos que pide un verso de una canción lenta, y hasta dónde se alarga por eso
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def llamar(base: str, ruta: str, datos: dict | None = None, limite: float = 30):
    cuerpo = None if datos is None else json.dumps(datos).encode()
    pet = urllib.request.Request(base + ruta, cuerpo, {"Content-Type": "application/json"} if cuerpo else {})
    with urllib.request.urlopen(pet, timeout=limite) as r:
        return json.load(r)


def lista(base: str) -> bool:
    """Si el servicio responde y tiene los modelos cargados. Si ha fallado al cargarlos, lo dice."""
    try:
        estado = llamar(base, "/api/info", limite=3)["readiness"]
    except (OSError, ValueError, KeyError):
        return False
    if estado == "failed":
        raise SystemExit("ACE Music no ha podido cargar los modelos")
    return estado == "ready"


def responde(base: str) -> bool:
    try:
        llamar(base, "/api/identity", limite=3)
        return True
    except (OSError, ValueError):
        return False


def esperar(base: str, p: subprocess.Popen | None = None, limite: float = 420):
    """La primera carga de todas compila el modelo (unos 3 minutos); luego, menos de uno."""
    fin = time.monotonic() + limite
    while not lista(base):
        if p and p.poll() is not None:
            raise SystemExit(f"ACE Music se ha cerrado al arrancar (código {p.returncode})")
        if time.monotonic() > fin:
            raise SystemExit("ACE Music no responde")
        time.sleep(1)


def arrancar(ace: Path, taller: Path) -> subprocess.Popen:
    """Un servicio hijo de este proceso: si matan el trabajo, se va con él."""
    shutil.rmtree(taller / "canciones", ignore_errors=True)
    (taller / "canciones").mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__")}
    env |= {"ACEMUSIC_RUNTIME_DIR": str(ace / "runtime"), "XDG_CONFIG_HOME": str(taller / "config")}
    return subprocess.Popen([str(ace / "acemusic.exe"), "serve", "--port", str(PUERTO), "--models", str(ace / "models"),
                             "--out", str(taller / "canciones")], env=env, stdin=subprocess.DEVNULL, creationflags=SIN_VENTANA)


def cerrar(base: str, p: subprocess.Popen):
    try:
        llamar(base, "/api/shutdown", {})
        p.wait(timeout=20)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, creationflags=SIN_VENTANA)
        else:
            p.kill()


def duracion(t: dict) -> float:
    """La pedida, o algo más si la letra no cabe: ACE Music canta a su ritmo y corta donde se acaba el tiempo. (Si se le
    deja elegir a él, lo mismo hace 66 s que 200.)"""
    versos = sum(bool(v.strip()) and not v.startswith("[") for v in t["letra"].splitlines())
    return max(float(t["duracion"]), min(TOPE, POR_VERSO * versos))


def filtro_final(audio: Path) -> list[str]:
    """Un fundido si la canción acaba de golpe, sin haberse apagado sola."""
    def dice(cmd):
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=SIN_VENTANA)
    r = dice(["ffmpeg", "-hide_banner", "-sseof", "-0.5", "-i", str(audio), "-af", "volumedetect", "-f", "null", "-"]).stderr
    m = re.search(r"mean_volume: (-?[\d.]+) dB", r)
    if not m or float(m[1]) < -45:
        return []
    total = float(dice(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(audio)]).stdout)
    return ["-af", f"afade=t=out:st={max(total - 3, 0):.2f}:d=3"]


def peticion(t: dict) -> dict:
    """Con partitura (melodía y acordes) antes de la música, salvo en lo instrumental, que aquí es de fondo."""
    cantada = t["letra"] != "[Instrumental]"
    estilo = t["estilo"] if cantada or "instrumental" in t["estilo"].lower() else f"instrumental, {t['estilo']}"
    return {"caption": estilo, "lyrics": t["letra"] if cantada else "", "duration": duracion(t) if cantada else float(t["duracion"]), "abc": cantada,
            "seed": int(t.get("semilla", random.randrange(2**31)))}


def hacer(base: str, t: dict) -> int:
    salida = Path(t["salida"])
    s = llamar(base, "/api/sessions", peticion(t))
    while (estado := llamar(base, f"/api/sessions/{s['id']}")["status"]) not in ("complete", "stopped", "failed", "paused"):
        time.sleep(0.5)
    if estado != "complete":
        raise RuntimeError(f"ACE Music: {estado}")
    salida.parent.mkdir(parents=True, exist_ok=True)
    flac, tmp = salida.with_suffix(".flac"), salida.with_suffix(".tmp.mp3")
    with urllib.request.urlopen(f"{base}/api/sessions/{s['id']}/flac", timeout=120) as r, open(flac, "wb") as f:
        shutil.copyfileobj(r, f)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(flac), "-vn", *filtro_final(flac), "-b:a", "192k", str(tmp)], check=True, creationflags=SIN_VENTANA)
    flac.unlink()
    tmp.replace(salida)
    if base == ABIERTO:  # en la biblioteca del oyente no se dejan las canciones de la radio
        try:
            llamar(base, "/api/library", {"action": "delete_song", "id": s["id"]})
        except (OSError, ValueError):
            pass
    return s["options"].get("seed", -1)


def pendiente(t: dict) -> Path:
    """Canción hecha, a falta de los tiempos de la letra: si se corta ahí, no se repite la canción."""
    return Path(t["salida"]).with_suffix(".pendiente")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ace, taller, letras, f = (Path(x).resolve() for x in sys.argv[1:5])
    alto = f.with_suffix(".alto")
    trabajos = [t for t in json.loads(f.read_text(encoding="utf-8")) if not Path(t["salida"]).with_suffix(".json").exists()]
    fallos, faltan = 0, [t for t in trabajos if not (pendiente(t).exists() and Path(t["salida"]).exists())]
    if faltan:
        t0, p = time.perf_counter(), None
        base = ABIERTO
        if not responde(ABIERTO):
            base, p = f"http://127.0.0.1:{PUERTO}", arrancar(ace, taller)
        try:
            esperar(base, p)
            print(f"@carga {time.perf_counter() - t0:.1f}{'' if p else ' (el que ya estaba abierto)'}", flush=True)
            for t in faltan:
                if alto.exists():  # hay algo más urgente: lo que falta, luego
                    break
                t1 = time.perf_counter()
                try:
                    pendiente(t).unlink(missing_ok=True)
                    semilla = hacer(base, t)
                    pendiente(t).write_text(str(semilla), encoding="utf-8")
                    print(f"@hecha {time.perf_counter() - t1:.1f} {t['salida']}", flush=True)
                except Exception as e:  # una canción mala no tira el lote
                    fallos += 1
                    print(f"@fallo {t['salida']}: {e!r}", flush=True)
        finally:
            if p:
                cerrar(base, p)
    tiempos([t for t in trabajos if pendiente(t).exists()], f, letras)
    sys.exit(2 if fallos else 0)


def tiempos(hechas: list[dict], f: Path, letras: Path):
    """Los subtítulos de lo hecho. Sin ellos la canción vale igual."""
    cantadas = [{"audio": t["salida"], "letra": t["letra"], "idioma": t.get("idioma", "en"),
                 "salida": str(Path(t["salida"]).with_suffix(".tiempos"))} for t in hechas if t["letra"] != "[Instrumental]"]
    if cantadas:
        g = f.with_suffix(".alinear")
        g.write_text(json.dumps(cantadas, ensure_ascii=False), encoding="utf-8")
        t0 = time.perf_counter()
        r = subprocess.run([str(letras / ".venv/Scripts/python.exe"), str(letras / "alinear.py"), str(g)], cwd=letras,
                           stdin=subprocess.DEVNULL, creationflags=SIN_VENTANA)
        print(f"@tiempos {time.perf_counter() - t0:.1f} (código {r.returncode})", flush=True)
        g.unlink(missing_ok=True)
    for t in hechas:
        salida, x = Path(t["salida"]), {"subtitulos": [], "error": None}
        origen = salida.with_suffix(".tiempos")
        if t["letra"] != "[Instrumental]":
            try:
                x = json.loads(origen.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                x["error"] = repr(e)
        if x["error"]:
            print(f"@sin_tiempos {salida.name}: {x['error']}", flush=True)
        tmp = salida.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"subtitulos": x["subtitulos"], "semilla": pendiente(t).read_text(encoding="utf-8"),
                                   "error_tiempos": x["error"], "motor": "ACE Music v1 Flash"}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(salida.with_suffix(".json"))
        origen.unlink(missing_ok=True)
        pendiente(t).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
