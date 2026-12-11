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


def test_saltar_pasa_a_lo_siguiente_y_escribe_el_colchon_de_golpe(tmp_path):
    import threading
    import time

    import numpy as np

    from radio import audio
    from radio.config import Config
    from radio.emisor import COLCHON, Emisor, Pista

    class Almacen:
        def terminar(self, *_): pass
        def posicion(self, *_): pass
        def pendiente(self): return None

    e = Emisor(Almacen(), Config(datos=tmp_path))
    piezas = [Pista({"tipo": "cancion", "titulo": t, "info": "{}"}, np.zeros((audio.SR * 60, 2), np.float32), 0, 1) for t in "ab"]
    e._cargar = lambda: piezas.pop(0) if piezas else None
    e._esperar_oyentes = lambda: False
    e.pausada = False

    def escribir(pcm):
        e.escritas += len(pcm) // 4
    e._escribir = escribir
    hilo = threading.Thread(target=e._bucle_emision, daemon=True)
    hilo.start()
    try:
        while not (e.actual and e.actual.pieza["titulo"] == "a" and e.escritas > audio.SR):
            time.sleep(0.05)
        antes = e.escritas / audio.SR
        assert e.saltar()
        t = time.monotonic()
        while e.saltada is None and time.monotonic() - t < 5:
            time.sleep(0.02)
        assert e.actual.pieza["titulo"] == "b" and abs(e.saltada - antes) < 0.5
        assert e.escritas / audio.SR >= e.saltada + COLCHON and time.monotonic() - t < 3  # sin esperar al reloj
    finally:
        e._parar.set()
        hilo.join(5)
