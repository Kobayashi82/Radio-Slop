import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from radio import guionista, idiomas, programador, servidor
from radio.config import Config
from radio.idiomas import en, es
from radio.productor import Director, Productor


def test_los_paquetes_tienen_lo_mismo():
    def cosas(x):
        return {n for n in dir(x) if not n.startswith("_") and n not in ("en", "re", "LETRISTA_VIVO", "corregir", "nota_letra")}
    assert cosas(en) == cosas(es)
    for i in (en, es):
        assert set(i.GRUPOS) == {"calm", "lively", "instrumental"} and set(i.RECHAZOS) == {"enlaces", "corto", "lleno"}
        assert all(set(t.split()) <= set(i.ASUNTOS) for _, t in i.FUENTES.values())
        assert set(i.NOMBRES) <= {g["nombre"] for g in programador.GENEROS} | {"on request"}
        assert set(i.ABRE) == {"noticia", "debate", "peticion", "pensamiento", "especial", "resumen"} and not set(i.COLETILLAS_VOCES) & set(i.LOCUTORES)


def test_cada_idioma_revisa_lo_suyo():
    assert guionista.raras("la furgoneta amarilla", "", es) == [] and guionista.raras("la furgoneta amarilla", "", en)
    assert [t["voz"] for t in guionista.leer("ALIYA: Hola\nJON: ¿Qué?", es)] == ["aliya", "jon"]
    with pytest.raises(ValueError):
        guionista.leer("NINA: Hola", es)
    assert guionista.numeros("cuesta 1.800 euros y 3,5 más") == guionista.numeros("1,800 and 3.5")
    ts = [{"voz": v, "texto": "Hola a todos", "parte": "cuerpo"} for v in ("aliya", "jon")]
    d = [{"style": "warm", "pace": "slow", "gap": "normal", "reaction": ""}] * 2
    assert [x["ritmo"] for x in guionista.dirigir(ts, d, random.Random(1), idi=es)] == [None, "slow"]
    assert programador.planear([], [], random.Random(1), "debate", idi=es)["voces"] == ["aliya", "jon"]


def test_la_web_no_mezcla_emisoras(tmp_path, monkeypatch):
    monkeypatch.setattr(servidor.Emisor, "arrancar", lambda *a: None)
    monkeypatch.setattr(servidor.Emisor, "detener", lambda *a: None)
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    with TestClient(servidor.crear(Config(datos=tmp_path / "d", proxies=("testclient",)))) as c:
        for l in ("en", "es"):
            a = c.app.state.emisoras[l].almacen
            a.anadir(f, "cancion", f"de {l}", 60, pid=f"c-{l}", info={"genero": "classic rock"})
            a.empezar(a.cola()[0], False)
            a.terminar(1)
            assert [h["titulo"] for h in c.get("/api/historial", params={"l": l}).json()] == [f"de {l}"]
            assert c.get(f"/api/pieza/c-{l}").json()["idioma"] == l and c.get("/" + l).status_code == 200
        assert c.get("/api/pieza/c-es").json()["genero"] == "rock clásico"
        casa = {"x-forwarded-for": "192.168.1.9"}
        assert c.post("/api/voto", json={"id": "c-es", "valor": 1}, headers=casa).json() == {"ok": True}
        assert c.app.state.emisoras["es"].almacen.voto("c-es") == 1 and c.app.state.emisoras["en"].almacen.voto("c-es") == 0
        r = c.post("/api/peticion", params={"l": "es"}, json={"tema": "x"}, headers=casa)
        assert r.json()["error"] == es.RECHAZOS["corto"]
        c.post("/api/peticion", params={"l": "es"}, json={"tema": "las croquetas"}, headers=casa)
        assert c.app.state.emisoras["es"].peticiones.siguiente() and not c.app.state.emisoras["en"].peticiones.siguiente()
        c.post("/api/ajustes", params={"l": "es"}, json={"temas": ["food"], "sin_medios": [], "estilos": ["rumba"], "propios": [], "tope_gb": 33}, headers=casa)
        ver = [c.get("/api/ajustes", params={"l": l}).json() for l in ("en", "es")]
        assert [x["tope_gb"] for x in ver] == [33, 33] and [len([e for e in x["estilos"] if e["activo"]]) for x in ver] == [len([g for g in programador.GENEROS if g["activo"]]), 1]


@pytest.fixture
def dos(tmp_path, monkeypatch):
    ps = [Productor(c) for c in Config(datos=tmp_path / "d").emisoras()[:2]]  # en y es
    yield ps
    for p in ps:
        p.alm.cerrar()
        p.db.close()


def test_reparto(dos, monkeypatch):
    d, (a, b) = Director(dos), dos
    minutos, algo = {a: 20, b: 40}, {a: True, b: True}
    for p in dos:
        monkeypatch.setattr(p, "minutos", lambda p=p: minutos[p])
        monkeypatch.setattr(p.alm, "hay_algo", lambda p=p: algo[p])
    assert d.reparto() == {}
    minutos[a] = 10
    assert d.reparto() == {a: 4}  # a la otra le sobra
    minutos[b] = 12
    assert d.reparto() == {a: 3, b: 3}  # cortas las dos: juntas
    minutos[b], algo[b] = 0, False
    assert d.reparto() == {b: 1}  # sin nada que emitir: lo primero


def test_un_solo_trabajo_de_gpu_para_las_dos(dos, monkeypatch):
    lanzados = []

    def ejecutar(cmd, cwd, reg, lim, parar, env=None, vigilar=None):
        ts = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
        lanzados.append((Path(cmd[-1]).stem, [t["idioma"] for t in ts]))
        for t in ts:
            Path(t["salida"]).parent.mkdir(parents=True, exist_ok=True)
            Path(t["salida"]).write_bytes(b"x")
            Path(t["salida"]).with_suffix(".json").write_text("{}")
    monkeypatch.setattr("radio.productor.ejecutar", ejecutar)
    monkeypatch.setattr("radio.audio.a_mp3", lambda f: f)
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (100.0, 0.0))
    for p in dos:
        guion = {"anterior": None, "material": "", "turnos": [{"voz": "jon", "texto": "Hola", "parte": "cuerpo"}], "canciones": [
            {"titulo": "T", "letra": "l", "estilo": "e", "genero": "ska", "duracion": 100, "actual": False, "idioma": p.cfg.idioma}]}
        plan = {"molde": "debate", "noticia": None, "asunto": "x", "generos": ["ska"], "temas": ["x"], "duraciones": [100], "voces": ["jon"]}
        p.db.execute("INSERT INTO bloques(id,estado,plan,guion,creado) VALUES (?,'escrito',?,?,0)", (p.cfg.idioma, json.dumps(plan), json.dumps(guion)))
    d = Director(dos)
    d.lote({})
    assert lanzados == [("ace", ["en", "es"]), ("libra", ["en", "es"])]
    assert [len(p.alm.cola()) for p in dos] == [2, 2] and not any(p.a_medias() for p in dos)


def test_peticiones_de_las_dos_por_orden(dos, monkeypatch):
    d, (a, b) = Director(dos), dos
    uno, dos_ = b.peticiones.nueva("x", "croquetas de bacalao"), a.peticiones.nueva("x", "a cat on the moon")
    a.peticiones._db.execute("UPDATE peticiones SET creada=creada+5")
    hechas = []

    def escribir(cuantos, molde=None):
        (p, n), = cuantos.items()
        assert d.activos == [p] and p.urgente and n == 1
        hechas.append(p.cfg.idioma)
        p.peticiones.poner(p.peticiones.siguiente()["id"], "usada")
    monkeypatch.setattr(d, "escribir", escribir)
    assert d.hay_prisa()
    d.atender()
    assert hechas == ["es", "en"] and d.activos == dos and not d.hay_prisa() and idiomas.cargar("es") is es


def test_tono_de_cada_emisora_y_en_los_encargos(tmp_path):
    from radio import ajustes
    cfg = Config(datos=tmp_path / "d", letras_datos=tmp_path / "l")
    a, b = cfg.emisora("en"), cfg.emisora("es")
    assert ajustes.leer(a)["tono"] == "normal"
    nuevo = ajustes.guardar(a, {**ajustes.leer(a), "tono": "crudo", "tope_gb": 30})
    for x in (a, b):  # lo que hace la web al guardar: el espacio es común; el tono, de cada una
        ajustes.poner_tope(x, nuevo["tope_gb"])
    assert ajustes.para_web(a)["tono"] == "crudo" and ajustes.leer(b)["tono"] == "normal" and ajustes.leer(b)["tope_gb"] == 30
    assert ajustes.guardar(a, {**ajustes.leer(a), "tono": "otro"})["tono"] == "crudo"  # lo que no existe no cambia nada

    class M:
        i, tono = en, "crudo"
    assert "no-filter" in guionista.tono(M, "charla") and guionista.tono(M, "nada") == ""
    M.tono = "normal"
    assert guionista.tono(M, "charla") == ""
    for idi in (en, es):
        assert set(idi.TONO) == {"picante", "crudo"} and all(set(v) == set(idi.TONO["picante"]) for v in idi.TONO.values())


def test_muletillas():
    assert any("specifically" in m for _, m in guionista.defectos([{"texto": "That is specifically what I meant, Nina."}], "", en))
    assert any("específica" in m for _, m in guionista.defectos([{"texto": "Es una cosa muy específica, Jon."}], "", es))
