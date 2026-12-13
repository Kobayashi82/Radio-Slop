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


def test_lo_viejo_se_va_cuando_hay_nuevo_y_las_peticiones_se_quedan(alm):
    alm.poner("vieja"), alm.poner("pedida", peticion=True)
    carpeta = alm.datos / alm.pieza("vieja")["carpeta"]
    assert rehacer.pedir(alm.datos, alm) and not rehacer.pedir(alm.datos, alm)
    assert ids(alm) == ["vieja", "pedida"]  # mientras se prepara, sigue sonando
    alm.poner("nueva")
    assert rehacer.acabar(alm.datos, alm) == 1
    assert ids(alm) == ["pedida", "nueva"] and not carpeta.exists() and not rehacer.pendiente(alm.datos)
    assert alm.descartada("vieja") and not alm.descartada("nueva")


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
    assert lotes == [p.cfg.bloques_por_lote]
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
