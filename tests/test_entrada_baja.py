"""La música que empieza debajo de una voz se queda baja hasta que la voz acaba, y luego sube."""
import numpy as np

from radio import audio
from radio.emisor import BAJO, SUBIDA, Pista


def test_baja_mientras_habla_y_luego_sube():
    p = Pista({"tipo": "cancion"}, np.ones((audio.SR * 10, 2), np.float32), 0.0, 1)
    p.entrada = audio.SR * 2  # la voz acaba a los 2 s
    x = np.concatenate([p.leer(audio.SR // 10) for _ in range(40)])[:, 0]
    assert np.allclose(x[:audio.SR * 2], BAJO)  # mientras habla, baja todo el rato
    assert x[audio.SR * 2 + SUBIDA // 2] < 1  # subiendo
    assert np.allclose(x[audio.SR * 2 + SUBIDA:], 1)  # después, entera
