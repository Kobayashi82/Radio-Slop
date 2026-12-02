import subprocess

import numpy as np

from radio import audio, ogg


def test_entrar_a_mitad_de_un_opus():
    onda = (np.sin(np.arange(audio.SR * 6) / 20) * 12000).astype("<i2").repeat(2).tobytes()
    c = audio.codificador("opus", 80)
    crudo = c.communicate(onda)[0]
    lector, pags = ogg.Lector(), []
    for i in range(0, len(crudo), 777):  # llega a trozos cualesquiera
        pags += lector.mete(crudo[i:i + 777])
    cab, datos = [p for e, _, p in pags if e], [(g, p) for e, g, p in pags if not e]
    assert len(cab) == 2 and len(datos) > 20
    assert ogg.rehacer(datos[3][1], 5, datos[3][0])[26:] == datos[3][1][26:]
    k = len(datos) // 2
    base = datos[k - 1][0]
    flujo = b"".join(ogg.rehacer(p, n, 0) for n, p in enumerate(cab))
    flujo += b"".join(ogg.rehacer(p, 2 + n, g - base) for n, (g, p) in enumerate(datos[k:]))
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-ar", str(audio.SR), "-ac", "2", "-f", "s16le", "-"], input=flujo, capture_output=True)
    assert not r.stderr
    assert abs(len(r.stdout) / 4 / audio.SR - (datos[-1][0] - base) / audio.SR) < 0.1
