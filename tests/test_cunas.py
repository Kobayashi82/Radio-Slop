import random

import numpy as np

from radio import coletillas as c
from radio.idiomas import en
from radio.almacen import Almacen


def test_suenan_una_vez_y_espaciadas(tmp_path):
    a = Almacen(tmp_path)
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    for n in "ab":
        a.anadir(f, "cuna", n, 7, info={"frase": n, "voces": ["bob"]}, pid=n, estado="reserva")
    for n in "123":
        a.anadir(f, "cancion", n, 100, pid=n)
    assert [p["id"] for p in a.cola()] == ["1", "2", "3"]  # no entran en la cola
    una = a.cuna(2)
    a.terminar(a.empezar(una, False))
    assert una["id"] == "a" and a.ruta_audio(una).exists()
    a.empezar(a.cola()[0], False)
    assert a.cuna(2) is None  # acaba de sonar
    a.empezar(a.cola()[0], False)
    assert a.cuna(2)["id"] == "b"
    assert a.votar("a", -1) and a.votar("a", 1) and not a.votar("b", 1)
    assert [(p["estado"], p["voto"]) for p in a.cunas(1)] == [("reserva", 0), ("emitida", 1)]
    assert a.gusto() == {}  # su voto no mueve los estilos de las canciones
    assert all(a.siguiente(0)[0]["tipo"] == "cancion" for _ in range(5))
    a.cerrar()


def test_frases():
    class M:
        i = en
        def json(self, s, u, esquema, **k):
            if "l" in esquema["properties"]:
                return {"l": ["Toasters envy our talent", "No humans were harmed or involved.", "Visit us at radio.com", "Two", "Cooled by a tired fan."]}
            return {k: 6 for k in esquema["properties"]}
    x = c.frases(M(), 5, ["We are cooled by one fan"], random.Random(1))
    assert x == ["Toasters envy our talent."]


def test_fondo_y_trozo():
    f = c.fondo("dream pop, hazy low female vocal, drum machine, 90 bpm")
    assert "female" not in f and "bpm" not in f and "drum machine" in f and f.startswith("instrumental")
    a = np.full((48000 * 35, 2), 0.2, np.float32)
    a[:48000 * 8] *= 0.05
    assert c.mejor_trozo(a, 8) >= 7.5
    assert c.mejor_trozo(a[:48000 * 9], 8) == 0


def test_el_productor_las_hace_con_el_lote(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from radio.config import Config
    from radio.productor import Productor
    p = Productor(Config(datos=tmp_path))
    monkeypatch.setattr(c, "planear", lambda m, n, *a: [
        {"frase": f"f{i}", "texto": f"Radio Slop. f{i}", "voz": "bob", "genero": "x", "fondo": "y", "idioma": "en", "animo": "wry"} for i in range(n)])
    monkeypatch.setattr(c, "montar", lambda v, m, s: s.write_bytes(b"x" if v.exists() and m.exists() else (_ for _ in ()).throw(OSError())))
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (7.0, 0.0))

    def ejecutar(cmd, cwd, reg, lim, parar, env=None, vigilar=None):
        for t in json.loads(Path(cmd[-1]).read_text(encoding="utf-8")):
            Path(t["salida"]).write_bytes(b"x")
            Path(t["salida"]).with_suffix(".json").write_text("{}")
    monkeypatch.setattr("radio.productor.ejecutar", ejecutar)
    p._idear_coletillas(None)
    assert len(p._coletillas()) == 2
    p.urgente = True
    assert p._coletillas() == []  # las peticiones, primero
    p.urgente = False
    for f, ruta in ((c.trabajo_musica, "musica.mp3"), (c.trabajo_voz, "voz.wav")):
        ts = p._trabajos_coletilla(f, ruta)
        assert len(ts) == 2
        (tmp_path / "t.json").write_text(json.dumps(ts))
        ejecutar([tmp_path / "t.json"], *[None] * 4)
        assert p._trabajos_coletilla(f, ruta) == []
    p.publicar()
    assert p._coletillas() == [] and [x["estado"] for x in p.alm.cunas()] == ["reserva"] * 2 and p.alm.cola() == []
    p._idear_coletillas(None)
    p.publicar()  # sin audio: se descartan sin más
    p._idear_coletillas(None)
    assert len(p._coletillas()) == 2 and len(p.alm.cunas()) == 2
    p.alm.cerrar()
    p.db.close()
