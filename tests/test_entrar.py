"""Quien entra recibe un colchón; quien vuelve tras un corte, justo lo que se perdió."""
import collections
import threading
import types

from radio.emisor import COLCHON, Emisor


def _emisor(paginas: int):
    canal = types.SimpleNamespace(reciente=collections.deque(((i * 0.2, (i + 1) * 0.2, b"x") for i in range(paginas)), maxlen=300))
    return types.SimpleNamespace(_lock=threading.Lock(), cfg=types.SimpleNamespace(max_oyentes=5), canales={"opus": canal},
                                 _oyentes=set(), _hay_oyentes=threading.Event())


def _recibe(cola):
    fuera = []
    while not cola.empty():
        fuera.append(cola.get_nowait())
    return fuera


def test_quien_entra_recibe_el_colchon():
    e = _emisor(300)  # 60 s
    t = _recibe(Emisor.entrar(e, "a", "opus"))
    assert len(t) == round(COLCHON / 0.2)
    assert t[-1][1] == 60.0


def test_quien_vuelve_sigue_donde_lo_dejo():
    e = _emisor(300)
    t = _recibe(Emisor.entrar(e, "a", "opus", desde=30.0))
    assert t[0][0] == 30.0 and len(t) == 150


def test_si_el_instante_no_cuadra_entra_como_nuevo():
    e = _emisor(300)
    t = _recibe(Emisor.entrar(e, "a", "opus", desde=5000.0))  # el servidor se reinició
    assert len(t) == round(COLCHON / 0.2)
