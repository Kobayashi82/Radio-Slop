import json
import time

import pytest

from radio.almacen import Almacen, slug


@pytest.fixture
def alm(tmp_path):
    a = Almacen(tmp_path / "data")
    yield a
    a.cerrar()


@pytest.fixture
def mete(alm, tmp_path):
    def f(titulo, tipo="cancion", **k):
        audio = tmp_path / "a.mp3"
        audio.write_bytes(b"x")
        return alm.anadir(audio, tipo, titulo, 100.0, info={"letra": "la"}, **k)
    return f


def emite(alm, n=8):
    p, rep = alm.siguiente(n)
    e = alm.empezar(p, rep)
    return p, rep, e


def test_slug():
    assert slug("¡Neón Perdido!") == "neon-perdido"
    assert slug("¿?") == "sin-titulo"


def test_orden_y_archivo_por_fecha(alm, mete):
    mete("Uno")
    mete("Dos", "locucion")
    p, rep, _ = emite(alm)
    assert (p["titulo"], rep) == ("Uno", False)
    assert p["carpeta"].startswith("emision/") and alm.ruta_audio(p).exists()
    assert "emitida" in json.loads((alm.ruta_audio(p).parent / "info.json").read_text(encoding="utf-8"))
    assert [c["titulo"] for c in alm.cola()] == ["Dos"]


def test_retomar_tras_parar(alm, mete):
    mete("Uno")
    p, _, e = emite(alm)
    alm.posicion(e, 42.5)
    otro = Almacen(alm.datos)
    pieza, emision, seg = otro.pendiente()
    assert (pieza["id"], emision, seg) == (p["id"], e, 42.5)
    otro.terminar(e)
    assert otro.pendiente() is None
    otro.cerrar()


def test_cola_vacia_repite_canciones_sin_locuciones(alm, mete):
    for t in ("A", "B", "C"):
        mete(t)
    mete("Habla", "locucion")
    for _ in range(4):
        _, _, e = emite(alm)
        alm.terminar(e)
    ultimo = None
    for _ in range(12):
        p, rep, e = emite(alm)
        alm.terminar(e)
        assert rep and p["tipo"] == "cancion" and p["id"] != ultimo
        ultimo = p["id"]


def test_una_sola_cancion_se_repite_antes_que_el_silencio(alm, mete):
    mete("Sola")
    for _ in range(3):
        p, _, e = emite(alm)
        alm.terminar(e)
        assert p["titulo"] == "Sola"


def test_nada_que_emitir(alm):
    assert alm.siguiente(8) is None


def test_noticia_caducada_no_suena(alm, mete):
    mete("Vieja", "locucion", caduca=time.time() - 1)
    mete("Nueva", "locucion", caduca=time.time() + 60)
    assert [c["titulo"] for c in alm.cola()] == ["Nueva"]
