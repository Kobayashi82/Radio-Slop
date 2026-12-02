"""Leer, medir y codificar audio con ffmpeg."""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 48000
OBJETIVO = {"cancion": -16.0, "locucion": -15.0, "cuna": -15.0}  # LUFS
SIN_VENTANA = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def medir(ruta: Path, tipo: str) -> tuple[float, float]:
    """(duración en segundos, ganancia en dB para llegar al volumen de emisión)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(ruta)],
                       capture_output=True, text=True, check=True, creationflags=SIN_VENTANA)
    dur = float(json.loads(r.stdout)["format"]["duration"])
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(ruta), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
                       creationflags=SIN_VENTANA)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    lufs = float(m[-1]) if m else OBJETIVO[tipo]
    if lufs < -60:
        raise ValueError(f"{ruta}: audio en silencio")
    return dur, round(max(-15.0, min(15.0, OBJETIVO[tipo] - lufs)), 2)


def decodificar(ruta: Path, ganancia: float = 0.0) -> tuple[np.ndarray, float]:
    """Estéreo a 48 kHz, float32 (n, 2), sin los silencios de los extremos, y los segundos quitados por delante."""
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(ruta), "-af", f"volume={ganancia}dB,alimiter=limit=0.94:level=false",
         "-ar", str(SR), "-ac", "2", "-f", "f32le", "-"], capture_output=True, check=True, creationflags=SIN_VENTANA)
    return recortar(np.frombuffer(r.stdout, np.float32).reshape(-1, 2))


def recortar(a: np.ndarray, umbral: float = 0.003) -> tuple[np.ndarray, float]:
    n = SR // 50
    bloques = len(a) // n
    if not bloques:
        return a, 0.0
    picos = np.abs(a[:bloques * n]).reshape(bloques, -1).max(axis=1)
    suenan = np.flatnonzero(picos > umbral)
    if not len(suenan):
        return a[:0], 0.0
    ini = max(0, suenan[0] - 2) * n
    return a[ini:(suenan[-1] + 5) * n], ini / SR


def a_mp3(origen: Path) -> Path:
    """La voz ocupa mucho en WAV: se guarda en MP3."""
    destino = origen.with_suffix(".mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(origen), "-c:a", "libmp3lame", "-b:a", "96k", "-ac", "1", str(destino)],
                   check=True, capture_output=True, creationflags=SIN_VENTANA)
    return destino


def desde(origen: Path, segundo: float, destino: Path):
    """Copia sin el principio, con una entrada suave."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(origen), "-af", f"atrim=start={segundo:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.05",
                    *(["-c:a", "libmp3lame", "-b:a", "128k"] if destino.suffix == ".mp3" else []), str(destino)],
                   check=True, capture_output=True, creationflags=SIN_VENTANA)


def codificador(formato: str, bitrate: int) -> subprocess.Popen:
    salida = (["-c:a", "libopus", "-b:a", f"{bitrate}k", "-vbr", "on", "-application", "audio", "-page_duration", "200000", "-f", "ogg"]
              if formato == "opus" else
              ["-c:a", "libmp3lame", "-b:a", f"{bitrate}k", "-reservoir", "0", "-write_xing", "0", "-id3v2_version", "0", "-f", "mp3"])
    return subprocess.Popen(
        ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "-", *salida, "-flush_packets", "1", "-"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=SIN_VENTANA, bufsize=0)
