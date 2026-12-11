import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from radio import guionista, programador, servidor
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


def test_una_sola_emisora_en_la_web(tmp_path, monkeypatch):
    """Las apps y páginas viejas mandan «l» (la emisora que oían): se ignora."""
    monkeypatch.setattr(servidor.Emisor, "arrancar", lambda *a: None)
    monkeypatch.setattr(servidor.Emisor, "detener", lambda *a: None)
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    with TestClient(servidor.crear(Config(datos=tmp_path / "d", proxies=("testclient",)))) as c:
        a = c.app.state.emisora.almacen
        a.anadir(f, "cancion", "una", 60, pid="c1", info={"genero": "classic rock"})
        a.empezar(a.cola()[0], False)
        a.terminar(1)
        for l in ("", "en", "es", "mix"):
            assert [h["titulo"] for h in c.get("/api/historial", params={"l": l}).json()] == ["una"]
        assert c.get("/api/pieza/c1").json()["genero"] == "classic rock"
        assert "idioma" not in c.get("/api/pieza/c1").json()
        r = c.get("/mix", follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"] == "/" and c.get("/").status_code == 200
        casa = {"x-forwarded-for": "192.168.1.9"}
        assert c.post("/api/voto", json={"id": "c1", "valor": 1}, headers=casa).json() == {"ok": True} and a.voto("c1") == 1
        assert c.post("/api/peticion", json={"tema": "x"}, headers=casa).json()["error"] == en.RECHAZOS["corto"]
        # Los locutores en español: los mensajes, en su idioma; la página sigue en inglés.
        ver = c.post("/api/ajustes", json={"temas": ["games"], "sin_medios": [], "estilos": ["rumba"], "propios": [], "tope_gb": 33, "voces": "es"}, headers=casa).json()
        assert ver["voces"] == "es" and ver["tope_gb"] == 33 and [e["nombre"] for e in ver["estilos"] if e["activo"]] == ["Rumba"]
        assert c.post("/api/peticion", params={"l": "en"}, json={"tema": "x"}, headers=casa).json()["error"] == es.RECHAZOS["corto"]
        c.post("/api/peticion", json={"tema": "las croquetas"}, headers=casa)
        assert c.app.state.emisora.peticiones.siguiente()


@pytest.fixture
def pro(tmp_path):
    p = Productor(Config(datos=tmp_path / "d"))
    yield p
    p.alm.cerrar()
    p.db.close()


def test_reparto(pro, monkeypatch):
    d, minutos, algo = Director(pro), [40], [True]
    monkeypatch.setattr(pro, "minutos", lambda: minutos[0])
    monkeypatch.setattr(pro.alm, "hay_algo", lambda: algo[0])
    assert d.reparto() == 0
    minutos[0] = 20  # se empieza con margen
    assert d.reparto() == 4
    minutos[0], algo[0] = 0, False
    assert d.reparto() == 1  # sin nada que emitir: lo primero


def test_lo_escrito_en_un_idioma_sale_en_ese_aunque_cambien_los_locutores(pro, monkeypatch):
    """El cambio de idioma se nota a partir del siguiente bloque: lo escrito antes se locuta y se titula como estaba."""
    from radio import ajustes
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
    for k, habla in enumerate(("es", "en")):
        guion = {"anterior": None, "material": "", "turnos": [{"voz": "jon", "texto": "Hola", "parte": "cuerpo"}, {"voz": "aliya", "texto": "Hola", "parte": "cuerpo"}],
                 "habla": habla, "canciones": [{"titulo": f"T{k}", "letra": "l", "estilo": "e", "genero": "ska", "duracion": 100, "actual": False, "idioma": "en"}]}
        plan = {"molde": "debate", "noticia": None, "asunto": "x", "generos": ["ska"], "temas": ["x"], "duraciones": [100], "voces": ["jon"], "habla": habla}
        pro.db.execute("INSERT INTO bloques(id,estado,plan,guion,creado) VALUES (?,'escrito',?,?,0)", (f"b{k}", json.dumps(plan), json.dumps(guion)))
    ajustes.guardar(pro.cfg, {**ajustes.leer(pro.cfg), "voces": "en"})  # se cambia a inglés con el primero ya escrito
    Director(pro).lote(0)
    assert lanzados == [("ace", ["en", "en"]), ("libra", ["es", "en"])]
    charlas = [p for p in pro.alm.cola() if p["tipo"] == "locucion"]
    assert [p["titulo"] for p in charlas] == ["Jon y Aliya: x", f"Jon {en.Y} Aliya: x"]
    assert [json.loads(p["info"])["idioma"] for p in charlas] == ["es", "en"] and not pro.a_medias()


def test_peticiones_por_orden(pro, monkeypatch):
    d = Director(pro)
    pro.peticiones.nueva("x", "croquetas de bacalao")
    pro.peticiones.nueva("x", "a cat on the moon")
    hechas = []

    def escribir(n, molde=None):
        assert pro.urgente and n == 1
        x = pro.peticiones.siguiente()
        hechas.append(x["tema"])
        pro.peticiones.poner(x["id"], "usada")
    monkeypatch.setattr(d, "escribir", escribir)
    assert d.hay_prisa()
    d.atender()
    assert hechas == ["croquetas de bacalao", "a cat on the moon"] and not pro.urgente and not d.hay_prisa()


def test_tono_y_en_los_encargos(tmp_path):
    from radio import ajustes
    a = Config(datos=tmp_path / "d", letras_datos=tmp_path / "l")
    assert ajustes.leer(a)["tono"] == "normal"
    ajustes.guardar(a, {**ajustes.leer(a), "tono": "crudo", "tope_gb": 30})
    assert ajustes.para_web(a)["tono"] == "crudo" and ajustes.leer(a)["tope_gb"] == 30
    assert ajustes.guardar(a, {**ajustes.leer(a), "tono": "otro"})["tono"] == "crudo"  # lo que no existe no cambia nada
    assert ajustes.leer(a)["noticias"] and ajustes.leer(a)["charlas"]  # de serie, hablan de todo
    ajustes.guardar(a, {**ajustes.leer(a), "noticias": False})
    assert not ajustes.para_web(a)["noticias"] and ajustes.leer(a)["charlas"]
    assert not ajustes.guardar(a, {**ajustes.leer(a), "noticias": "no"})["noticias"]  # lo que no es sí/no no cambia nada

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
