"""Cambiar la cola por un lote nuevo sin quedarse en silencio."""
import json

import pytest
from fastapi.testclient import TestClient

from radio import rehacer
from radio.almacen import Almacen
from radio.config import Config
from radio.productor import Director, Productor
from radio.servidor import crear


@pytest.fixture
def alm(tmp_path):
    a = Almacen(tmp_path / "d")
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    a.poner = lambda pid, **info: a.anadir(f, "cancion", pid, 100, info=info, pid=pid)
    yield a
    a.cerrar()


def ids(a):
    return [p["id"] for p in a.cola()]


def test_primero_un_bloque_delante_y_luego_el_resto(alm):
    alm.poner("vieja1"), alm.poner("vieja2"), alm.poner("pedida", peticion=True)
    carpeta = alm.datos / alm.pieza("vieja1")["carpeta"]
    assert rehacer.pedir(alm.datos, alm) and not rehacer.pedir(alm.datos, alm) and rehacer.primero(alm.datos)
    assert ids(alm) == ["vieja1", "vieja2", "pedida"] and not rehacer.toca_saltar(alm.datos)
    alm.poner("nueva1")
    rehacer.acabar(alm.datos, alm)
    assert ids(alm) == ["pedida", "nueva1", "vieja1", "vieja2"] and not rehacer.primero(alm.datos)
    assert rehacer.toca_saltar(alm.datos) and not rehacer.toca_saltar(alm.datos)  # una sola vez
    alm.poner("nueva2")
    assert rehacer.acabar(alm.datos, alm) == 2
    assert ids(alm) == ["pedida", "nueva1", "nueva2"] and not carpeta.exists() and not rehacer.pendiente(alm.datos)
    assert alm.descartada("vieja1") and not alm.descartada("nueva1") and not rehacer.toca_saltar(alm.datos)


def test_si_ya_hay_bastante_va_de_una_vez(alm):
    alm.poner("vieja")
    rehacer.pedir(alm.datos, alm)
    alm.poner("nueva")
    assert rehacer.acabar(alm.datos, alm, bastante=1) == 1
    assert ids(alm) == ["nueva"] and not rehacer.pendiente(alm.datos) and rehacer.toca_saltar(alm.datos)


def test_si_no_sale_nada_nuevo_se_queda_la_cola(alm):
    alm.poner("vieja")
    rehacer.pedir(alm.datos, alm)
    assert rehacer.acabar(alm.datos, alm) == 0 and ids(alm) == ["vieja"] and not rehacer.pendiente(alm.datos)


def test_sin_pedirlo_no_toca_nada(alm):
    alm.poner("una")
    assert rehacer.acabar(alm.datos, alm) == 0 and ids(alm) == ["una"]


def test_lo_que_se_va_no_se_comenta(tmp_path):
    p = Productor(Config(datos=tmp_path / "d"))
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    p.alm.anadir(f, "cancion", "Vieja", 100, pid="v")
    assert p._ultima()["titulo"] == "Vieja"
    rehacer.pedir(p.cfg.datos, p.alm)
    assert p._ultima() is None
    p.alm.cerrar(), p.db.close()


def test_el_productor_hace_un_lote_aunque_la_cola_este_llena(tmp_path, monkeypatch):
    p = Productor(Config(datos=tmp_path / "d"))
    d, lotes = Director(p), []
    monkeypatch.setattr(p, "minutos", lambda: 60)
    monkeypatch.setattr(d, "recoger", lambda: None)
    monkeypatch.setattr(d, "lote", lambda n, molde=None: (lotes.append(n), d.parar.set()))
    rehacer.pedir(p.cfg.datos, p.alm)
    d.producir()
    assert lotes == [1] and not p.rapido
    p.alm.cerrar(), p.db.close()


def test_boton(tmp_path):
    app = crear(Config(datos=tmp_path / "d"))
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        assert not c.get("/api/ajustes").json()["rehaciendo"]
        assert c.post("/api/rehacer", json={}).json() == {"ok": True}
        assert c.get("/api/ajustes").json()["rehaciendo"] and c.get("/api/cola").json()["rehaciendo"]
    app = crear(Config(datos=tmp_path / "e"))
    with TestClient(app, client=("8.8.8.8", 1)) as c:
        assert c.post("/api/rehacer", json={}).status_code == 403


def test_la_emisora_salta_a_lo_nuevo_aunque_tuviera_otra_cargada(tmp_path):
    import threading
    import time

    import numpy as np

    from radio import audio
    from radio.emisor import Emisor, Pista

    class Falso:
        def terminar(self, *_): pass
        def posicion(self, *_): pass
        def pendiente(self): return None
        def descartada(self, _): return False

    e = Emisor(Falso(), Config(datos=tmp_path))
    cola, suenan = ["a", "b"], []
    # «a» está a punto de acabar: «b» se carga enseguida, y entonces llega la cola nueva.
    pista = lambda t, s: Pista({"id": t, "tipo": "cancion", "titulo": t, "info": "{}"}, np.zeros((int(audio.SR * s), 2), np.float32), 0, 1)  # noqa: E731
    e._cargar = lambda: pista(cola.pop(0), 15) if cola else None
    e._esperar_oyentes = lambda: False
    e.pausada = False
    e._escribir = lambda pcm: setattr(e, "escritas", e.escritas + len(pcm) // 4)
    e._estrenar = lambda p: (suenan.append(p.pieza["titulo"]), setattr(e, "actual", p))
    h = threading.Thread(target=e._bucle_emision, daemon=True)
    h.start()
    fin = time.monotonic() + 5
    while cola and time.monotonic() < fin:
        time.sleep(0.05)
    cola.append("nueva")
    (tmp_path / "saltar.ya").touch()
    fin = time.monotonic() + 9
    while "nueva" not in suenan and time.monotonic() < fin:
        time.sleep(0.05)
    e._parar.set()
    h.join(3)
    assert suenan == ["a", "nueva"] and not e._salto.is_set()
