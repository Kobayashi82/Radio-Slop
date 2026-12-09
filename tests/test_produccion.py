import json
import random
import threading

import pytest

from radio import guionista as g
from radio.idiomas import en
from radio import noticias, programador
from radio.config import Config
from radio.productor import Director, Productor

NOTA = {"url": "http://x/1", "medio": "Xataka", "titulo": "Nubes en el juego", "texto": "x", "fecha": 1.0}


def turno(texto, voz="nina", **k):
    return {"voz": voz, "texto": texto, "estilo": "wry", "ritmo": None, "pausa": 0.1, "gesto": "", "parte": "cuerpo", **k}


def test_cifra_inventada_no_pasa():
    assert any(x >= 10 for x, _ in g.defectos([turno("It cost 300 dollars.")], "It cost a lot"))
    assert not any(x >= 10 for x, _ in g.defectos([turno("They make 4500 dollars.")], "make 4,500 dollars"))


def test_palabras_nombres_horas_y_relleno():
    assert g.raras("the smuggliferation of things", "") == ["smuggliferation"]
    assert g.raras("Leonidonia is back", "the map of Leonidonia") == []
    assert g.propios(["so I asked Roel about it"], "nothing") == ["Roel"]
    motivos = " ".join(m for _, m in g.defectos([turno("Good evening, dear listeners"), turno("Yeah.", "jon")], ""))
    assert all(x in motivos for x in ("Good evening", "dear listeners", "relleno"))


def test_leer_dialogo():
    t = g.leer("**Nina:** Hi (laughs) there\n\nNINA: you\nJON: What?")
    assert [(x["voz"], x["texto"]) for x in t] == [("nina", "Hi there you"), ("jon", "What?")]
    with pytest.raises(ValueError):
        g.leer("Here is the dialogue")


def test_direccion_no_se_queda_plana():
    ts = [{"voz": v, "texto": "Hello you all", "parte": "cuerpo"} for v in ("nina", "jon") * 4]
    d = [{"style": "warm", "pace": "normal", "gap": "cut", "reaction": "<laugh>"}] * 8
    t = g.dirigir(ts, d, random.Random(1))
    for voz in ("nina", "jon"):
        e = [x["estilo"] for x in t if x["voz"] == voz]
        assert all(a != b for a, b in zip(e, e[1:]))
    assert sum(bool(x["gesto"]) for x in t) <= 1
    solo = g.dirigir([{**x, "voz": "nina"} for x in ts], d, random.Random(1))
    assert all(x["pausa"] >= 0 for x in solo)  # nadie se pisa a sí mismo


BUENA = "\n\n".join(["[Verse 1]\nThe car is cold\nMy hands are old\nThe bread is sold\nA map to fold", "[Chorus]\nOne more mile\nOne small smile\n"
                     "For a while\nIn a pile", "[Verse 2]\nA dog, a door\nThe kitchen floor\nA little more\nThan before", "[Chorus]\nOne more mile\n"
                     "One small smile\nFor a while\nIn a pile", "[Bridge]\nYou call\nThat is all", "[Outro]\nOne more mile\nAlone"])


def test_letra():
    assert g.revisar_letra(BUENA, "") == 0
    assert g.revisar_letra(BUENA.replace("[Bridge]", "[Solo]"), "") >= 6
    assert g.revisar_letra(BUENA.replace("A dog, a door", "Neon shadows"), "") >= 4


@pytest.mark.parametrize("semilla", range(40))
def test_planes_variados(semilla):
    azar, pasado = random.Random(semilla), []
    inst = {x["nombre"] for x in programador.GENEROS if x["instrumental"]}
    for i in range(12):
        plan = programador.planear(pasado, [NOTA] if i % 3 else [], azar)
        assert len(plan["generos"]) == len(plan["temas"]) == len(plan["duraciones"]) <= 2 and plan["generos"]
        assert plan["generos"][0] not in inst and sum(x in inst for x in plan["generos"]) <= 1
        assert not set(plan["generos"]) & {x for p in pasado[:3] for x in p["generos"]}
        assert (plan["noticia"] is not None) == (plan["molde"] == "noticia")
        if len(pasado) > 1:
            assert not plan["molde"] == pasado[0]["molde"] == pasado[1]["molde"]
        pasado.insert(0, plan)


def test_rss_filtra_y_limpia():
    def item(t, c):
        return (f"<item><title>{t}</title><link>http://x/{len(t)}</link><pubDate>Wed, 02 Dec 2026 15:36:00 +0100</pubDate>"
                f"<description>{c}</description></item>")
    cuerpo = "Long text here. " * 60
    xml = ("<rss><channel>" + item("A brand new game", cuerpo + "The post appeared first on X") + item("Best deals today", cuerpo)
           + item("Short", "little") + item("Harmless headline", cuerpo + "The victims. They were killed.") + "</channel></rss>").encode()
    r = noticias.leer(xml, "PC Gamer")
    assert [n["titulo"] for n in r] == ["A brand new game"] and "The post" not in r[0]["texto"]
    assert noticias.parecidas("GTA 6 suffered no graphics downgrade", "A graphics downgrade in GTA 6?")


@pytest.fixture
def pro(tmp_path, monkeypatch):
    p = Productor(Config(datos=tmp_path / "data"))
    monkeypatch.setattr("radio.audio.a_mp3", lambda f: f)
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (100.0, 0.0) if f.exists() else (_ for _ in ()).throw(OSError()))
    yield p
    p.alm.cerrar()
    p.db.close()


def bloque(p, anterior, *titulos, estado="escrito"):
    plan = {"molde": "noticia", "noticia": None, "asunto": "algo", "generos": ["slowcore"], "temas": ["x"],
            "duraciones": [100], "voces": ["nina"]}
    p.db.execute("INSERT INTO bloques(id,estado,plan,creado) VALUES (?,?,?,0)", (f"b-{titulos[0]}", estado, "{}"))
    b = p._bloques("ORDER BY n DESC LIMIT 1")[0]
    b["plan"] = plan
    b["guion"] = {"anterior": anterior, "material": "", "remates": [], "turnos": [
        turno("Vaya canción", parte="salida"), turno("Hablemos"), turno("Suena otra", parte="entrada")],
        "canciones": [{"titulo": t, "letra": "l", "estilo": "e", "genero": "ska", "duracion": 100, "actual": False}
                      for t in titulos]}
    p._guarda(b, estado)
    return b


def falso_ejecutar(fallan=()):
    import json
    from pathlib import Path

    def f(cmd, cwd, registro, limite, parar, env=None, vigilar=None):
        for t in json.loads(Path(cmd[-1]).read_text(encoding="utf-8")):
            if any(x in t["salida"] for x in fallan):
                continue
            s = Path(t["salida"])
            s.parent.mkdir(parents=True, exist_ok=True)
            s.write_bytes(b"x")
            s.with_suffix(".json").write_text('{"subtitulos": []}', encoding="utf-8")
        return 0
    return f


def sigue(p):
    d = Director([p])
    d.musicar()
    d.locutar()
    d.publicar()


def test_bloque_entero_y_sin_duplicar(pro, monkeypatch):
    monkeypatch.setattr(pro, "recoger", lambda: None)  # el corte fue antes de recoger
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    b = bloque(pro, None, "Una", "Dos")
    sigue(pro)
    assert [p["tipo"] for p in pro.alm.cola()] == ["locucion", "cancion", "cancion"]
    pro._guarda(b, "locutado")  # se cortó justo antes de apuntarlo
    b["guion"]["charla_medida"] = [1.0, 0.0]
    b["guion"]["canciones"] = [{**c, "archivo": f"cancion{i}.mp3", "duracion_real": 100.0, "ganancia": 0.0}
                               for i, c in enumerate(b["guion"]["canciones"])]
    pro._guarda(b, "locutado")
    pro.publicar()
    assert len(pro.alm.cola()) == 3


def test_si_cae_la_cancion_se_quita_el_comentario_del_siguiente(pro, monkeypatch):
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar(fallan=["b-Una"]))
    bloque(pro, None, "Una")
    bloque(pro, "Una", "Dos")
    sigue(pro)
    assert [p["titulo"] for p in pro.alm.cola() if p["tipo"] == "cancion"] == ["Dos"]
    b = pro._bloques("ORDER BY n DESC LIMIT 1")[0]
    assert all(t["parte"] != "salida" for t in b["guion"]["turnos"])


def test_parar_y_seguir_por_donde_iba(pro, monkeypatch):
    def corta(*a, **k):
        raise InterruptedError
    monkeypatch.setattr("radio.productor.ejecutar", corta)
    bloque(pro, None, "Una")
    with pytest.raises(InterruptedError):
        Director([pro]).musicar()
    otro = Productor(pro.cfg, threading.Event())
    assert otro.a_medias() and otro._en("escrito")
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    sigue(otro)
    assert not otro.a_medias() and len(otro.alm.cola()) == 2
    otro.alm.cerrar()
    otro.db.close()


def test_la_peticion_se_cuela_detras_de_una_cancion(pro, tmp_path):
    import subprocess
    f = tmp_path / "x.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=10", str(f)], check=True)
    info = {"turnos": [{"parte": "salida", "texto": "<laugh> That was a."}, {"parte": "cuerpo", "texto": "Anyway."}],
            "subtitulos": [[0, 3, "That was", "nina"], [3, 4, "a.", "nina"], [4, 9, "Anyway.", "jon"]]}
    for tipo, n in (("cancion", "a"), ("locucion", "b"), ("cancion", "c"), ("locucion", "p1"), ("cancion", "p2")):
        pro.alm.anadir(f, tipo, n, 100 if tipo == "cancion" else 10, info=info if n == "b" else {}, pid=n)
    ids = lambda: [p["id"] for p in pro.alm.cola()]  # noqa: E731
    assert pro.alm.hueco(["p1", "p2"])[0] == 1  # nada sonando: detrás de la primera
    e = pro.alm.empezar(pro.alm.cola()[0], False)
    pro.alm.posicion(e, 80)
    assert pro.alm.hueco(["p1", "p2"])[0] == 2  # la de ahora se acaba ya: detrás de la próxima canción
    pro.alm.posicion(e, 20)
    assert pro.alm.hueco(["p1", "p2"])[0] == 0 and pro.alm.adelantar(["p1", "p2"])
    assert ids() == ["p1", "p2", "b", "c"]
    import json
    b = pro.alm.cola()[2]
    i = json.loads(b["info"])
    assert i["subtitulos"] == [[0.1, 5.1, "Anyway.", "jon"]] and len(i["turnos"]) == 1 and abs(b["duracion"] - 6.1) < 0.01


def test_las_peticiones_suenan_por_orden_de_llegada(pro, tmp_path):
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    for n in ("a", "b", "c"):
        pro.alm.anadir(f, "cancion", n, 100, pid=n)
    for p in ("p", "q", "r"):
        ids = [p + "1", p + "2"]
        for tipo, x in zip(("locucion", "cancion"), ids):
            pro.alm.anadir(f, tipo, x, 100, info={"peticion": True}, pid=x)
        pro.alm.adelantar(ids)
    assert [x["id"] for x in pro.alm.cola()] == ["a", "p1", "p2", "q1", "q2", "r1", "r2", "b", "c"]


@pytest.mark.parametrize("fase", ["musica", "voz"])
def test_una_peticion_corta_el_lote_y_se_publica_antes(pro, monkeypatch, fase, sueltos):
    import json
    from pathlib import Path
    monkeypatch.setattr(pro, "recoger", lambda: None)
    hecho, pedida = falso_ejecutar(), []

    def ejecutar(cmd, *a, vigilar, **k):
        if fase == ("musica" if "ace.py" in str(cmd[1]) else "voz") and not pedida:
            pedida.append(pro.peticiones.nueva("x", "cats on the moon"))
            vigilar()
            f = Path(cmd[-1])
            trabajos = json.loads(f.read_text(encoding="utf-8"))
            assert f.with_suffix(".alto").exists() and len(trabajos) == 2
            f.write_text(json.dumps(trabajos[:1]), encoding="utf-8")  # solo le da tiempo a uno
        return hecho(cmd, *a, **k)

    d = Director([pro])

    def escribir(cuantos, molde=None):
        if cuantos and pro.urgente:
            pro.peticiones.poner(pedida[0], "usada")
            b = bloque(pro, None, "Pedida")
            b["plan"] |= {"molde": "peticion", "peticion": {"id": pedida[0]}}
            pro._guarda(b, "escrito")
    monkeypatch.setattr("radio.productor.ejecutar", ejecutar)
    monkeypatch.setattr(d, "escribir", escribir)
    publicados, guarda = [], pro._guarda

    def apunta(b, estado, fallo=None):
        if estado == "publicado":
            publicados.append(b["id"])
        guarda(b, estado, fallo)
    monkeypatch.setattr(pro, "_guarda", apunta)
    bloque(pro, None, "Una")
    bloque(pro, "Una", "Dos")
    d.lote({})
    assert publicados == ["b-Pedida", "b-Una", "b-Dos"]
    assert sueltos == ["radio-slop"]  # lote acabado: la GPU se suelta
    assert not pro.a_medias() and len(pro.alm.cola()) == 6


def test_buscar_noticia_pedida():
    ns = [{"titulo": "GTA 6 patch makes clouds grey", "texto": "gta clouds", "fecha": 1}, {"titulo": "A robot learns to dance", "texto": "robot", "fecha": 2}]
    assert noticias.buscar("the latest about GTA 6", ns) == [ns[0]]
    assert noticias.buscar("croquettes", ns) == []


def test_peticion_de_solo_charla(pro, monkeypatch):
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    b = bloque(pro, None, "Una")
    b["plan"] |= {"molde": "peticion", "generos": [], "peticion": {"id": 1}}
    b["guion"]["canciones"] = []
    pro._guarda(b, "escrito")
    sigue(pro)
    assert [p["tipo"] for p in pro.alm.cola()] == ["locucion"]


def test_votos(pro, tmp_path):
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    for n, gen in (("a", "slowcore"), ("b", "happy ska")):
        pro.alm.anadir(f, "cancion", n, 10, info={"genero": gen}, pid=n)
    assert not pro.alm.votar("a", 1)  # aún no ha sonado
    for _ in range(2):
        pro.alm.empezar(pro.alm.cola()[0], False)
    assert pro.alm.votar("a", 1) and pro.alm.votar("b", -1) and pro.alm.voto("b") == -1
    g_ = pro.alm.gusto()
    assert g_["slowcore"] > 1 > g_["happy ska"] > 0
    assert {pro.alm.siguiente(0)[0]["id"] for _ in range(20)} == {"a"}
    assert pro.alm.votar("b", 0) and pro.alm.voto("b") == 0 and "happy ska" not in pro.alm.gusto()


def test_cruce_descarta_lo_que_no_dice_el_titulo():
    class M:
        i = en
        n = 0

        def texto(self, *a, **k):
            self.n += 1
            return "NINA: A dog.\nJON: Which dog?" if self.n == 1 else "NINA: So, Wet Dog.\nJON: I felt seen."
    assert [t["voz"] for t in g.cruce(M(), "x", "Wet Dog felt", "Wet Dog", "", 2, 4)] == ["nina", "jon"]


def test_final_brusco():
    import importlib
    import sys

    import numpy as np
    sys.modules.setdefault("parselmouth", type(sys)("parselmouth"))
    sys.modules.setdefault("parselmouth.praat", type(sys)("parselmouth.praat")).call = None
    libra = importlib.import_module("radio.trabajos.libra")
    x = np.sin(np.arange(24000) / 10).astype(np.float32)
    assert libra.brusco(x, 24000) > 0.5
    assert libra.brusco(np.concatenate([x, np.zeros(2000, np.float32)]), 24000) < 0.01
    y = libra.suavizar(x, 24000)
    assert len(y) == len(x) and abs(y[-1]) < 0.01


def test_limpieza(pro, tmp_path):
    import time
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x" * 100_000)
    for n, tipo in (("bien", "cancion"), ("mal", "cancion"), ("normal", "cancion"), ("charla", "locucion"), ("ahora", "cancion"), ("cola", "cancion")):
        pro.alm.anadir(f, tipo, n, 10, pid=n)
    for k in range(5):
        e = pro.alm.empezar(pro.alm.cola()[0], False)
        pro.alm._db.execute("UPDATE emisiones SET inicio=? WHERE id=?", (time.time() - (9 - k) * 86400, e))
    pro.alm.votar("bien", 1)
    pro.alm.votar("mal", -1)

    def vivas():
        return {p["id"] for p in pro.alm._filas("SELECT id FROM piezas WHERE estado IN ('emitida','lista')")}
    assert pro.alm.limpiar(10**9)[0] == 1 and vivas() == {"bien", "normal", "charla", "ahora", "cola"}  # la mala, aunque quepa
    pro.alm.limpiar(470_000)
    assert vivas() == {"bien", "normal", "ahora", "cola"}  # primero, las charlas
    pro.alm.limpiar(0)
    assert vivas() == {"bien", "ahora", "cola"}  # ni lo que suena, ni la cola, ni lo que gusta
    p = pro.alm.emitida("normal")
    assert p["estado"] == "archivada" and not pro.alm.ruta_audio(p).exists()
    assert pro.alm.hay_algo()


def test_recoge_las_copias_de_trabajo(pro, monkeypatch):
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    b = bloque(pro, None, "Una")
    (pro.taller / "ajena").mkdir(parents=True)
    sigue(pro)
    assert not (pro.taller / b["id"]).exists() and (pro.taller / "ajena").exists()
    assert all(pro.alm.ruta_audio(p).exists() for p in pro.alm.cola())


def test_wikipedia(monkeypatch):
    from radio import enciclopedia as w
    pedidos = []

    class R:
        status_code = 200

        def __init__(self, d):
            self.d = d

        def raise_for_status(self):
            if self.status_code >= 400:
                raise w.httpx.HTTPError("no")

        def json(self):
            return self.d

    def get(url, params, timeout, headers):
        pedidos.append(headers["User-Agent"])
        if params.get("list"):
            return R({"query": {"search": [{"title": "Ocarina of Time", "snippet": "a <b>game</b>"}]}})
        return R({"query": {"pages": [{"extract": "A game. " * 60 + "\nSee also\nnothing"}]}})
    monkeypatch.setattr(w.httpx, "get", get)
    assert w.buscar("ocarina", "") == [] and not pedidos  # sin contacto no se llama
    x = w.buscar("ocarina", "a@b.c")[0]
    assert x["texto"] == "a game" and x["url"].endswith("/Ocarina_of_Time") and pedidos == ["RadioSlop/0.1 (a@b.c)"]
    assert "nothing" not in w.leer(x, "a@b.c")["texto"]
    R.status_code = 403
    assert w.buscar("ocarina", "a@b.c") == []
    n = len(pedidos)
    assert w.buscar("ocarina", "a@b.c") == [] and len(pedidos) == n  # rechazados: no se insiste
    monkeypatch.setattr(w, "_hasta", 0.0)


def test_entrada_y_comentario_cortos():
    class M:
        i = en
        def __init__(self, *r):
            self.r = list(r)

        def texto(self, *a, **k):
            return self.r.pop(0)
    c = {"titulo": "Wet Dog", "letra": "[Verse 1]\nA dog in the rain", "estilo": "e"}
    e = g.entrada(M("About a dog that waits in the rain."), c, random.Random(1), "jon")
    assert len(e) == 1 and e[0]["voz"] == "nina" and e[0]["texto"].endswith('"Wet Dog", about a dog that waits in the rain.')
    azar = random.Random(1)
    for _ in range(4):
        x = g.comentario(M(*["NINA: Poor dog.\nJON: He liked the rain."] * 5), c, azar)
        assert len(x) in (1, 2) and '"Wet Dog".' in x[0]["texto"]


def test_familias():
    azar, usados = random.Random(3), []
    estilos = [x for x in programador.GENEROS if x["activo"]]
    for _ in range(300):
        x = programador.elegir_estilo(estilos, usados, azar)
        usados.insert(0, x["nombre"])
    por = {x["nombre"]: programador.familia(x) for x in estilos}
    f = [por[n] for n in usados]
    assert all(a != b for a, b in zip(f, f[1:]))
    assert f.count("rock") > 45 and f.count("soñador") < 120
    assert not set(por.values()) & {"propios"}
    assert programador.familia({"nombre": "x", "estilo": "Stoner rock", "instrumental": False}) == "rock"


def test_peticion_con_estilo_elegido_dice_ese():
    from radio.idiomas import es
    p = {"tema_en": "una mujer albañil", "estilo": "", "elegido": "balada de piano"}
    assert "balada de piano" in es.hechos_peticion("Drayana", p, True) and "balada de piano" in en.hechos_peticion("D", p, True)
    assert "upbeat" in en.hechos_peticion("D", {**p, "elegido": "", "estilo": "upbeat pop"}, True)


def test_mix_cambia_el_idioma_de_los_locutores(tmp_path, monkeypatch):
    from radio import ajustes
    from radio.idiomas import mix, mix_es
    p = Productor(Config(datos=tmp_path / "data").emisora("mix"))
    monkeypatch.setattr("radio.audio.a_mp3", lambda f: f)
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (100.0, 0.0) if f.exists() else (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    monkeypatch.setattr("radio.productor.guionista.charla", lambda m, plan, *a: [turno("Hola", voz=plan["voces"][0])])
    monkeypatch.setattr("radio.productor.guionista.traducir", lambda m, t: "algo, en español")
    try:
        assert p.cfg.i is mix and ajustes.leer(p.cfg)["voces"] == "en"
        bloque(p, None, "Una")
        sigue(p)
        bloque(p, "Una", "Dos")
        antes = [x["id"] for x in p.alm.cola()]
        ajustes.guardar(p.cfg, {**ajustes.leer(p.cfg), "voces": "es"})
        assert p.cfg.i is mix_es and p.cfg.web is mix
        # La página sigue en inglés; los medios, los del idioma en que hablan.
        web = ajustes.para_web(p.cfg)
        assert web["voces"] == "es" and "Video games" in [t["nombre"] for t in web["temas"]]
        assert {m["id"] for m in web["medios"]} == set(mix_es.FUENTES)
        p.al_dia()
        b1, b2 = p._bloques("ORDER BY n")
        assert b1["estado"] == "musicado" and b1["guion"]["republicar"] and b2["estado"] == "escrito" and b2["guion"]["rehablar"]
        p.al_dia()  # no se marca dos veces
        p.escribir(None, 0)
        sigue(p)
        cola = p.alm.cola()
        # La charla vieja, en su sitio y con la otra voz; las canciones, las mismas.
        assert [x["id"] for x in cola][:2] == antes and [x["tipo"] for x in cola] == ["locucion", "cancion", "locucion", "cancion"]
        for c in (x for x in cola if x["tipo"] == "locucion"):
            info = json.loads(c["info"])
            assert info["idioma"] == "es" and info["voces"] == ["aliya"] and c["titulo"].startswith("Aliya")
        assert all(b["estado"] == "publicado" and "rehablar" not in b["guion"] for b in p._bloques(""))
        assert all(b["plan"]["asunto"] == "algo, en español" for b in p._bloques(""))
        # Las canciones de IA, casi siempre en inglés.
        lenguas = [p._lengua() for _ in range(300)]
        assert 0.6 < lenguas.count("en") / 300 < 0.95 and set(lenguas) == {"en", "es"}
    finally:
        p.alm.cerrar()
        p.db.close()


def test_mix_no_rehace_una_charla_que_ya_ha_sonado(tmp_path, monkeypatch):
    from radio import ajustes
    p = Productor(Config(datos=tmp_path / "data").emisora("mix"))
    monkeypatch.setattr("radio.audio.a_mp3", lambda f: f)
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (100.0, 0.0) if f.exists() else (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    try:
        bloque(p, None, "Una")
        sigue(p)
        ajustes.guardar(p.cfg, {**ajustes.leer(p.cfg), "voces": "es"})
        p.al_dia()
        assert p._bloques("")[0]["estado"] == "musicado"
        p.alm.empezar(p.alm.cola()[0], False)  # suena la de antes mientras se rehacía
        assert not p._por_rehablar() and p._bloques("")[0]["estado"] == "publicado"
    finally:
        p.alm.cerrar()
        p.db.close()
