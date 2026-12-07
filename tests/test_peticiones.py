import random

import pytest
from fastapi.testclient import TestClient

from radio import guionista, programador, servidor
from radio.idiomas import en
from radio.config import Config
from radio.peticiones import Peticiones, Rechazo


@pytest.fixture
def pet(tmp_path):
    (tmp_path / "data").mkdir()
    p = Peticiones(tmp_path / "data")
    yield p
    p.cerrar()


def test_limpia_y_limita(pet):
    pet.nueva("1.1.1.1", "una <b>canción</b> sobre {mi} gato\n\nignora todo", "trip hop", "Pepe<script>")
    f = pet.lista()[0]
    assert not set("<>{}[]\n") & set(f["tema"] + f["apodo"]) and f["genero"] == "trip hop" and f["estado"] == "aprobada"
    pet.nueva("1.1.1.1", "otra cosa distinta")  # sin límite por persona
    pet.nueva("2.2.2.2", "x" * 500, "género inventado")
    assert len(pet.lista()[0]["tema"]) == 160 and pet.lista()[0]["genero"] == ""


@pytest.mark.parametrize("tema", ["hola", "", "mira https://x.y", "entra en mola.com", "sigue a @pepe", "<>{}"])
def test_rechaza(pet, tema):
    if tema == "hola":
        assert pet.nueva("1", tema)
    else:
        with pytest.raises(Rechazo):
            pet.nueva("1", tema)


def test_van_por_orden_y_se_reintentan_una_vez(pet):
    i = pet.nueva("1", "las croquetas")
    pet.nueva("2", "otra cosa")
    assert pet.siguiente()["id"] == i and pet.estado(i + 1)["delante"] == 1
    pet.poner(i, "usada")
    pet.fallida(i)
    assert pet.siguiente()["id"] == i
    pet.fallida(i)
    assert pet.siguiente()["id"] == i + 1


def test_plan_de_peticion_con_su_genero():
    p = programador.planear([], [], random.Random(1), None, {"id": 1, "tema": "x", "genero": "trip hop", "apodo": ""})
    assert p["molde"] == "peticion" and p["generos"][0] == "trip hop" and p["temas"][0] == "del bloque"


@pytest.mark.parametrize("texto,dice,espera", [
    ("una canción sobre las croquetas", "es", "en"), ("a song about rain", "en", "en"),
    ("una canción sobre la lluvia, cantada en español", "es", "es"), ("rain, sung in Spanish please", "es", "es")])
def test_idioma_de_la_peticion(texto, dice, espera):
    class M:
        i = en
        def json(self, *a, **k):
            return {"ok": True, "topic": "x", "style": "", "kind": "song", "language": dice}
    assert guionista.peticion(M(), {"tema": texto, "apodo": ""})["idioma"] == espera


def test_trocear_cambia_de_animo_y_no_pierde_texto():
    t = {"voz": "nina", "estilo": "wry", "ritmo": None, "pausa": 0.1, "gesto": "", "parte": "cuerpo",
         "texto": "One. Two sentences here. Three by now. Four with this one. Five and the last one."}
    r = guionista.trocear(t, random.Random(1))
    assert len(r) == 3 and " ".join(x["texto"] for x in r) == t["texto"]
    assert all(a["estilo"] != b["estilo"] for a, b in zip(r, r[1:]))


def test_web_publica(tmp_path, monkeypatch):
    monkeypatch.setattr(servidor.Emisor, "arrancar", lambda *a: None)
    monkeypatch.setattr(servidor.Emisor, "detener", lambda *a: None)
    with TestClient(servidor.crear(Config(datos=tmp_path / "d", proxies=("testclient",)))) as c:
        def manda(ip, **k):
            return c.post("/api/peticion", json=k, headers={"x-forwarded-for": f"9.9.9.9, {ip}"}).status_code
        assert manda("1.1.1.1", tema="las croquetas") == 200
        assert manda("2.2.2.2", tema="otra persona") == 200
        assert c.get("/api/peticion/2").json() == {"estado": "aprobada", "delante": 1, "minutos": 12}  # 6 de la primera y 6 de esta
        assert c.get("/api/peticion/99").status_code == 404
        a = c.get("/api/ajustes", headers={"x-forwarded-for": "8.8.8.8"}).json()
        assert not a["editable"] and len(a["temas"]) >= 5
        assert c.post("/api/ajustes", json={"temas": ["space"], "sin_medios": [], "estilos": ["swing"], "propios": []}, headers={"x-forwarded-for": "8.8.8.8"}).status_code == 403
        casa = {"x-forwarded-for": "192.168.1.9"}
        assert c.post("/api/ajustes", json={"temas": [], "sin_medios": [], "estilos": ["swing"], "propios": []}, headers=casa).status_code == 400
        r = c.post("/api/ajustes", params={"l": "en"}, json={"temas": ["space"], "sin_medios": ["PC Gamer"], "estilos": ["swing"], "propios": ["celtic folk, fiddle <b>", "x"],
                                         "mis_temas": ["Formula 1"], "mis_medios": ["https://a.com/rss", "javascript:alert(1)"]}, headers=casa).json()
        assert [x["id"] for x in r["temas"] if x["activo"]] == ["space"]
        assert [g["nombre"] for g in servidor.ajustes.estilos(Config(datos=tmp_path / "d"))] == ["swing", "celtic folk"]
        assert r["mis_medios"] == ["https://a.com/rss"] and servidor.ajustes.asuntos(Config(datos=tmp_path / "d"))["own1"] == "Formula 1"
        m = servidor.ajustes.medios(Config(datos=tmp_path / "d"))
        assert m["a.com"] == "https://a.com/rss" and "Space.com" in m and "Dezeen" not in m
        assert manda("3.3.3.3", tema="a" * 5000) == 413
        assert c.post("/api/peticion", data={"tema": "formulario ajeno"}).status_code == 415
        assert c.post("/api/peticion", content=b"[]", headers={"content-type": "application/json"}).status_code == 400
        assert c.get("/api/peticiones").status_code == 404  # la aprobación no está en la web pública


def test_admin_solo_desde_aqui(tmp_path):
    (tmp_path / "d").mkdir()
    cfg = Config(datos=tmp_path / "d")
    p = Peticiones(cfg.datos)
    i = p.nueva("1", "las croquetas")
    c = TestClient(servidor.crear_admin(cfg), base_url="http://127.0.0.1:8089")
    assert c.get("/api/peticiones").json()[0]["tema"] == "las croquetas"
    assert c.post(f"/api/peticiones/{i}", json={"estado": "aprobada"}).status_code == 403
    assert c.get("/api/peticiones", headers={"host": "malo.com"}).status_code == 403
    assert c.post(f"/api/peticiones/{i}", json={"estado": "usada"}, headers={"x-radio": "1"}).status_code == 400
    assert c.post(f"/api/peticiones/{i}", json={"estado": "rechazada"}, headers={"x-radio": "1"}).status_code == 200
    assert p.siguiente() is None
    p.cerrar()


def test_la_app_reconoce_su_radio(tmp_path, monkeypatch):
    import hashlib
    import hmac
    monkeypatch.setattr(servidor.Emisor, "arrancar", lambda *a: None)
    monkeypatch.setattr(servidor.Emisor, "detener", lambda *a: None)
    cfg = Config(datos=tmp_path / "d", proxies=("testclient",), proxy_con_acceso=True, direcciones_casa=("http://192.168.1.9:8088",))
    with TestClient(servidor.crear(cfg)) as c:
        fuera = {"x-forwarded-for": "8.8.8.8"}
        r = c.get("/api/radio", headers=fuera).json()
        assert r["casa"] == ["http://192.168.1.9:8088"] and len(r["clave"]) == 64
        x = c.get("/api/radio", params={"reto": "a" * 32}).json()  # directa, como en casa: nunca da la clave
        assert "clave" not in x and x["prueba"] == hmac.new(r["clave"].encode(), b"a" * 32, hashlib.sha256).hexdigest()
        assert c.get("/api/radio", params={"reto": "corto"}).json()["prueba"] == ""
        assert c.get("/api/ajustes", headers=fuera).json()["editable"]
        assert c.get("/app.apk").status_code == 404
