"""Medir y ampliar la entonación de una voz (Praat)."""
import numpy as np
import parselmouth
from parselmouth.praat import call


def tonos(a: np.ndarray, sr: int) -> np.ndarray:
    """Tono de cada trozo sonoro, en semitonos respecto a su mediana, sin saltos de octava."""
    f = parselmouth.Sound(a.astype(np.float64), sr).to_pitch(0.01, 75, 500).selected_array["frequency"]
    f = f[f > 0]
    if len(f) < 12:
        return np.zeros(0)
    st = 12 * np.log2(f / np.median(f))
    return st[np.abs(st) < 9]


def viveza(a: np.ndarray, sr: int) -> float:
    """Cuánto se mueve la voz: tono (en semitonos) y, con menos peso, volumen (en dB)."""
    st = tonos(a, sr)
    if not len(st):
        return 0.0
    n = sr // 50
    e = np.sqrt(np.mean(a[:len(a) // n * n].reshape(-1, n) ** 2, axis=1))
    e = 20 * np.log10(e[e > 0.1 * e.max()] + 1e-9)
    return float(np.std(st) + 0.15 * np.std(e))


def ampliar(a: np.ndarray, sr: int, factor: float) -> np.ndarray:
    """Separa los tonos de su media por el factor dado, sin cambiar la duración ni el timbre."""
    if factor == 1 or not len(tonos(a, sr)):
        return a
    s = parselmouth.Sound(a.astype(np.float64), sr)
    m = call(s, "To Manipulation", 0.01, 75, 500)
    t = call(m, "Extract pitch tier")
    if call(t, "Get number of points") < 5:
        return a
    media = call(t, "Get mean (points)", 0, 0)
    # Con tope: las subidas muy grandes suenan a dibujos animados.
    call(t, "Formula", f"{media} * (max(0.6, min(1.75, self / {media}))) ^ {factor}")
    call([t, m], "Replace pitch tier")
    r = call(m, "Get resynthesis (overlap-add)").values[0].astype(np.float32)
    r = r[:len(a)] if len(r) >= len(a) else np.pad(r, (0, len(a) - len(r)))
    nivel = np.sqrt(np.mean(r ** 2))
    return r * float(np.sqrt(np.mean(a ** 2)) / nivel) if nivel > 1e-5 else a


def acelerar(a: np.ndarray, sr: int, factor: float) -> np.ndarray:
    """La misma voz en menos tiempo (factor < 1), sin cambiar el tono."""
    if factor >= 0.99 or len(a) < sr // 4:
        return a
    s = parselmouth.Sound(a.astype(np.float64), sr)
    m = call(s, "To Manipulation", 0.01, 75, 500)
    d = call(m, "Extract duration tier")
    call(d, "Add point", 0.0, factor)
    call([d, m], "Replace duration tier")
    r = call(m, "Get resynthesis (overlap-add)").values[0].astype(np.float32)
    nivel = np.sqrt(np.mean(r ** 2)) if len(r) else 0
    return r * float(np.sqrt(np.mean(a ** 2)) / nivel) if nivel > 1e-5 else a
