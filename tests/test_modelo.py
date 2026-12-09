"""El cliente del modelo repite una petición que falla con un 5xx suelto en vez de perder el bloque."""
import threading

import httpx

from radio import guionista
from radio.idiomas import en


class Resp:
    def __init__(self, codigo, texto="hola"):
        self.status_code = codigo
        self._texto = texto

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("error", request=httpx.Request("POST", "http://x"), response=None)

    def json(self):
        return {"choices": [{"message": {"content": self._texto}, "finish_reason": "stop"}]}


def _modelo():
    return guionista.Modelo("http://127.0.0.1:1", threading.Event(), en, "normal", "m")


def test_repite_tras_un_502(monkeypatch):
    respuestas = [Resp(502), Resp(200, "bien")]
    monkeypatch.setattr(guionista.httpx, "post", lambda *a, **k: respuestas.pop(0))
    monkeypatch.setattr(guionista.time, "sleep", lambda s: None)
    assert _modelo().texto("sistema", "encargo") == "bien"
    assert respuestas == []


def test_un_400_no_se_repite(monkeypatch):
    llamadas = []
    monkeypatch.setattr(guionista.httpx, "post", lambda *a, **k: llamadas.append(1) or Resp(400))
    try:
        _modelo().texto("sistema", "encargo")
    except httpx.HTTPStatusError:
        pass
    assert len(llamadas) == 1


def test_con_strata_los_topes_se_aplican_en_el_codigo(monkeypatch):
    mandados = []

    def post(*a, **k):
        mandados.append(k["json"]["response_format"]["json_schema"]["schema"])
        return Resp(200, '{"facts": ["Una frase corta. Y otra que ya no cabe en el tope.", "b", "c"]}')

    monkeypatch.setattr(guionista.httpx, "post", post)
    m = guionista.Modelo("http://127.0.0.1:1", threading.Event(), en, "normal", "strata-qwen4-35b-a3b-shared:nothink")
    esq = guionista.objeto({"facts": {"type": "array", "maxItems": 2, "items": {"type": "string", "maxLength": 20}}})
    r = m.json("s", "u", esq)
    assert "maxItems" not in str(mandados[0]) and "maxLength" not in str(mandados[0])
    assert r == {"facts": ["Una frase corta.", "b"]}
