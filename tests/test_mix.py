"""La emisora Mix: canciones reales (carpetas del usuario y YouTube) entre las de ACE."""
import json
import random
import subprocess

import pytest

from radio import ajustes, guionista, idiomas, programador, reales
from radio.config import Config
from radio.idiomas import en, mix
from radio.productor import Productor


def test_mix_habla_ingles_y_es_otra_emisora(tmp_path):
    c = Config(datos=tmp_path).emisora("mix")
    assert idiomas.cargar("mix") is mix and c.i.CODIGO == "en" and c.datos == tmp_path / "mix"
    assert mix.MUSICA_REAL and not getattr(en, "MUSICA_REAL", False)
    assert mix.dicha({"titulo": "Breathe In", "artista": "Low Roar"}) == "\"Breathe In\" by Low Roar"
    assert "real song by Low Roar" in mix.datos_de({"titulo": "x", "letra": "", "artista": "Low Roar"})


def test_plan_con_canciones_reales():
    azar = random.Random(1)
    todas = programador.planear([], [], azar, "debate", reales=1.0)
    assert todas["generos"] and set(todas["generos"]) == {programador.REAL} and todas["temas"] == [""] * len(todas["generos"])
    ninguna = programador.planear([], [], azar, "debate", reales=0.0)
    assert programador.REAL not in ninguna["generos"]
    # Las peticiones siguen siendo canciones de ACE.
    pet = programador.planear([], [], azar, None, {"id": "p", "tema": "x", "genero": "", "apodo": ""}, reales=1.0)
    assert programador.REAL not in pet["generos"]


def test_ajustes_de_mix(tmp_path):
    c = Config(datos=tmp_path).emisora("mix")
    web = ajustes.para_web(c)
    assert web["real"] and web["pct_ia"] == 15 and web["carpetas"] == []
    a = ajustes.leer(c)
    nuevo = ajustes.guardar(c, {**a, "carpetas": [str(tmp_path), str(tmp_path / "no-existe")], "pct_ia": 140, "pct_youtube": -3})
    assert nuevo["carpetas"] == [str(tmp_path)] and nuevo["pct_ia"] == 100 and nuevo["pct_youtube"] == 0
    assert not ajustes.para_web(Config(datos=tmp_path))["real"]


def test_sugerencias_se_leen():
    class M:
        i = mix

        def texto(self, *a, **k):
            return "1. Beach House - Space Song\n- \"Mazzy Star\" - Fade Into You\nHere you go:\nnada"
    assert guionista.sugerencias(M(), ["Low Roar"], ["dream pop"], []) == [("Beach House", "Space Song"), ("Mazzy Star", "Fade Into You")]


def test_youtube_descarta_versiones(monkeypatch):
    monkeypatch.setattr(reales, "buscar_youtube", lambda q, n=5: [
        {"id": "a", "titulo": "Low Roar - Breathe In (Live at KEXP)", "canal": "KEXP", "duracion": 300},
        {"id": "b", "titulo": "Breathe In", "canal": "Someone Else", "duracion": 300},
        {"id": "c", "titulo": "Breathe In", "canal": "Low Roar - Topic", "duracion": 20},
        {"id": "d", "titulo": "Low Roar - Breathe In (Official Video)", "canal": "LOWROARMUSIC", "duracion": 420}])
    assert reales.encontrar("Low Roar", "Breathe In")["id"] == "d"
    # Sin pedirla, nada de más de 4 minutos.
    assert reales.encontrar("Low Roar", "Breathe In", reales.MAX_YT) is None


@pytest.fixture
def mixp(tmp_path):
    p = Productor(Config(datos=tmp_path / "d", letras_datos=tmp_path / "letras").emisora("mix"))
    yield p
    p.alm.cerrar()
    p.db.close()


def _tono(ruta, segundos=100, hz=440):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={segundos}",
                    "-ar", "44100", str(ruta)], check=True)


def test_cancion_de_la_biblioteca_hasta_la_cola(mixp, tmp_path):
    musica = tmp_path / "musica"
    musica.mkdir()
    _tono(musica / "uno.mp3")
    sha = reales._sha(musica / "uno.mp3")
    (tmp_path / "letras" / "hechas").mkdir(parents=True)
    (tmp_path / "letras" / "hechas" / f"{sha}.json").write_text(json.dumps({"source": "lrclib", "lines": [
        {"start_ms": 1000, "end_ms": 3000, "text": "Hello there", "words": []}]}), encoding="utf-8")
    cancion = {"titulo": "Uno", "artista": "Alguien", "estilo": "", "genero": programador.REAL, "letra": "Hello there",
               "fuente": {"tipo": "biblioteca", "ruta": str(musica / "uno.mp3")}, "clave": sha, "sha": sha,
               "origen": str(musica / "uno.mp3"), "duracion": 100, "actual": False, "idioma": "en"}
    ace = {"titulo": "Dos", "letra": "la la", "estilo": "pop", "genero": "pop", "duracion": 100, "actual": False, "idioma": "en"}
    plan = {"molde": "debate", "noticia": None, "asunto": "x", "generos": [programador.REAL, "pop"], "temas": ["", "x"],
            "duraciones": [0, 100], "voces": ["nina", "jon"]}
    guion = {"canciones": [cancion, ace], "turnos": [], "material": "", "anterior": None}
    mixp.db.execute("INSERT INTO bloques(id,estado,plan,guion,creado) VALUES ('b1','escrito',?,?,0)", (json.dumps(plan), json.dumps(guion)))
    # A ACE solo va la suya; la real no necesita trabajo de letras: ya la tiene.
    assert [t["letra"] for t in mixp.trabajos_musica(False)] == ["la la"]
    mixp.preparar_reales()
    assert mixp.trabajos_letras() == []
    taller = mixp.taller / "b1"
    assert (taller / "cancion0.mp3").exists()
    assert json.loads((taller / "cancion0.json").read_text(encoding="utf-8"))["subtitulos"] == [[1.0, 3.0, "Hello there", ""]]


def test_sin_letra_pide_trabajo_y_luego_sigue_sin_ella(mixp, tmp_path):
    musica = tmp_path / "m"
    musica.mkdir()
    _tono(musica / "dos.mp3")
    sha = reales._sha(musica / "dos.mp3")
    cancion = {"titulo": "Dos", "artista": "X", "estilo": "", "genero": programador.REAL, "letra": "",
               "fuente": {"tipo": "biblioteca", "ruta": str(musica / "dos.mp3")}, "clave": sha, "sha": sha,
               "origen": str(musica / "dos.mp3"), "duracion": 100, "actual": False, "idioma": "en"}
    plan = {"molde": "debate", "noticia": None, "asunto": "x", "generos": [programador.REAL], "temas": [""], "duraciones": [0], "voces": ["nina"]}
    mixp.db.execute("INSERT INTO bloques(id,estado,plan,guion,creado) VALUES ('b2','escrito',?,?,0)",
                    (json.dumps(plan), json.dumps({"canciones": [cancion], "turnos": [], "material": "", "anterior": None})))
    mixp.preparar_reales()
    assert [t["sha"] for t in mixp.trabajos_letras()] == [sha]
    mixp.preparar_reales(final=True)  # el trabajo no la ha sacado: sale sin subtítulos
    assert mixp.trabajos_letras() == []
    assert json.loads((mixp.taller / "b2" / "cancion0.json").read_text(encoding="utf-8"))["subtitulos"] == []


def test_cola_vacia_de_mix_tira_de_la_biblioteca(tmp_path):
    from radio.almacen import Almacen
    from radio.emisor import Emisor

    musica = tmp_path / "musica"
    musica.mkdir()
    for n, hz in (("a", 440), ("b", 550)):
        _tono(musica / f"{n}.mp3", 95, hz)
    c = Config(datos=tmp_path / "d", letras_datos=tmp_path / "letras").emisora("mix")
    ajustes.guardar(c, {**ajustes.leer(c), "carpetas": [str(musica)]})
    alm = Almacen(c.datos)
    e = Emisor(alm, c)
    try:
        uno = e._cargar()
        alm.terminar(alm.empezar(uno.pieza, False))
        dos = e._cargar()
        assert uno.pieza["tipo"] == dos.pieza["tipo"] == "cancion"
        assert {uno.pieza["titulo"], dos.pieza["titulo"]} == {"a", "b"}  # la segunda no repite la primera
        assert json.loads(dos.pieza["info"])["fuente"] == "biblioteca"
    finally:
        alm.cerrar()


def test_peticion_de_un_artista_que_esta_en_la_biblioteca(mixp, tmp_path, monkeypatch):
    musica = tmp_path / "mus"
    musica.mkdir()
    for artista, titulo, hz in (("Low Roar", "Breathe In", 440), ("Otro", "Nada", 550)):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration=100", "-metadata",
                        f"artist={artista}", "-metadata", f"title={titulo}", str(musica / f"{titulo}.mp3")], check=True)
    ajustes.guardar(mixp.cfg, {**ajustes.leer(mixp.cfg), "carpetas": [str(musica)]})
    monkeypatch.setattr(guionista, "cancion_pedida", lambda m, t: ("low roar", "", ""))
    monkeypatch.setattr(reales, "letra_lrclib", lambda *a: "")
    x = mixp._peticion_real(None, "algo de Low Roar")
    assert x["artista"] == "Low Roar" and x["titulo"] == "Breathe In" and x["fuente"]["tipo"] == "biblioteca"
    assert mix.hechos_peticion("Kobayashi", {"real": mix.dicha(x), "tema": "algo de Low Roar"}, True).startswith(
        "- Kobayashi asked to hear \"Breathe In\" by Low Roar.")
    monkeypatch.setattr(guionista, "cancion_pedida", lambda m, t: ("", "", ""))
    assert mixp._peticion_real(None, "una canción sobre mi gato") is None


def test_votos_en_la_biblioteca():
    c = [{"sha": s, "artist": s, "duration_ms": 200000} for s in ("a", "b", "c")]
    azar = random.Random(3)
    salen = [reales.elegir_de_biblioteca(c, set(), azar, gustan={"a"}, no={"c"})["sha"] for _ in range(300)]
    assert "c" not in salen and salen.count("a") > 2 * salen.count("b")


def test_especial_de_un_artista_con_varias(mixp, tmp_path, monkeypatch):
    from radio import productor
    monkeypatch.setattr(productor, "ESPECIAL", 1.0)
    ajustes.guardar(mixp.cfg, {**ajustes.leer(mixp.cfg), "carpetas": [str(tmp_path)]})
    lib = [{"title": f"{a}{k}", "artist": a, "sha": f"{a}{k}", "duration_ms": 200000, "album": "", "genre": "", "ruta": "x"}
           for a, n in (("Low Roar", 3), ("Bon Iver", 2), ("Varios", 5)) for k in range(n)]
    monkeypatch.setattr(reales.Biblioteca, "actualizar", lambda self, c: lib)
    e = mixp._especial([], en)
    assert e["molde"] == "especial" and e["artista"] == "Low Roar" and e["generos"] == [programador.REAL] * 3
    assert e["asunto"] == "Special: Low Roar" and mixp._especial([{"molde": "especial"}], en) is None
    c = mixp._cancion_real(None, [], "Low Roar")
    assert c["artista"] == "Low Roar"


def test_datos_de_wikipedia_se_guardan(mixp, monkeypatch):
    from radio import enciclopedia
    pedidos = []

    def articulos(nombre, pista, quien):
        pedidos.append(nombre)
        return None if "Nadie" in nombre + pista else [{"texto": f"texto de {nombre}"}]
    monkeypatch.setattr(enciclopedia, "articulos", articulos)
    monkeypatch.setattr(guionista, "hechos_de", lambda m, t, que: [f"dato de {t}"])
    c = {"titulo": "Breathe In", "artista": "Low Roar"}
    assert mixp._ficha(None, c) == (["dato de texto de Breathe In"], ["dato de texto de Low Roar"])
    assert mixp._ficha(None, c) and pedidos == ["Low Roar", "Breathe In"]  # la segunda vez, de lo guardado
    # Si Wikipedia no contesta, no se apunta como que no hay nada.
    assert mixp._ficha(None, {"titulo": "Algo", "artista": "Nadie"}) == ([], [])
    assert mixp._ficha(None, {"titulo": "Algo", "artista": "Nadie"}) == ([], []) and pedidos.count("Nadie") == 2


def test_presentacion_con_dato_y_voto():
    class Siempre(random.Random):
        def random(self):
            return 0.0

    class M:
        i = en

        def texto(self, *a, **k):
            return "They recorded it in a church in Iceland."
    c = {"titulo": "Breathe In", "artista": "Low Roar", "letra": "", "hechos": ["Low Roar recorded the album in a church in Iceland."],
         "gusta": "cancion"}
    t = guionista.entrada(M(), c, Siempre(1), "jon")[0]["texto"]
    assert "church in Iceland" in t and any(g in t for g in en.GUSTA["cancion"]) and "Breathe In" in t


def test_resumen_semanal(mixp, tmp_path, monkeypatch):
    import time as t
    hace = t.time() - 8 * 86400
    mixp.db.execute("INSERT INTO bloques(id,estado,plan,creado) VALUES ('viejo','publicado','{\"molde\":\"debate\"}',?)", (hace,))
    assert mixp._resumen(en) is None  # aún no hay votos
    musica = tmp_path / "m"
    musica.mkdir()
    for k, (titulo, info) in enumerate([("Breathe In", {"artista": "Low Roar", "clave": "sha1", "fuente": "biblioteca"}),
                                        ("La casa", {}), ("Otra", {"artista": "X", "clave": "yt:1", "fuente": "youtube"})]):
        _tono(musica / f"{k}.mp3", 5, 300 + k)
        pid = mixp.alm.anadir(musica / f"{k}.mp3", "cancion", titulo, 5, 0, info)
        mixp.alm.empezar(mixp.alm.pieza(pid), False)
        mixp.alm.votar(pid, 1)
        if k == 0:
            primera = mixp.alm.pieza(pid)
    mixp.alm.empezar(primera, True)  # la más oída
    r = mixp._resumen(en)
    assert r["molde"] == "resumen" and len(r["gustadas"]) == 3 and r["favorita"]["clave"] == "sha1" and r["generos"] == [programador.REAL]
    m = mixp._material_resumen(r, [{"titulo": "Breathe In", "artista": "Low Roar"}])
    assert "\"Breathe In\" by Low Roar" in m and "one of the station's own songs" in m and "favourite plays again" in m
    mixp.db.execute("INSERT INTO bloques(id,estado,plan,creado) VALUES ('r','publicado','{\"molde\":\"resumen\"}',?)", (t.time(),))
    assert mixp._resumen(en) is None  # una por semana


def test_lo_de_youtube_que_gusta_se_guarda(tmp_path):
    _tono(tmp_path / "a.mp3", 5)
    f = reales.guardar_descubierta(tmp_path / "a.mp3", tmp_path / "Descubiertas", "Low Roar", "Breathe In?", [[1.5, 3.0, "Hello there", ""], [61.25, 63, "Bye", ""]])
    assert f.name == "Low Roar - Breathe In.mp3" and f.exists()
    assert reales.etiquetas(f)["artist"] == "Low Roar" and reales.etiquetas(f)["title"] == "Breathe In?"
    assert f.with_suffix(".lrc").read_text(encoding="utf-8").splitlines()[2:] == ["[00:01.50]Hello there", "[01:01.25]Bye"]
    assert reales.guardar_descubierta(tmp_path / "a.mp3", tmp_path / "Descubiertas", "Low Roar", "Breathe In?", []) is None  # ya está


def test_cancion_de_youtube_y_peticion_de_youtube(mixp, monkeypatch):
    monkeypatch.setattr(guionista, "sugerencias", lambda m, a, e, ev: [("Beach House", "Space Song")])
    monkeypatch.setattr(reales, "encontrar", lambda a, t, maximo=reales.MAX_S: {"id": "abc", "titulo": t, "canal": a, "duracion": 200})
    monkeypatch.setattr(reales, "letra_lrclib", lambda *a: "")
    ajustes.guardar(mixp.cfg, {**ajustes.leer(mixp.cfg), "pct_youtube": 100})
    x = mixp._cancion_real(None, [])
    assert x["fuente"] == {"tipo": "youtube", "id": "abc"} and x["artista"] == "Beach House" and x["clave"] == "yt:abc"
    monkeypatch.setattr(guionista, "cancion_pedida", lambda m, t: ("Beach House", "Space Song", ""))
    assert mixp._peticion_real(None, "pon Space Song")["clave"] == "yt:abc"


def test_quien_escucha_una_repeticion_mantiene_la_emisora(tmp_path):
    import time as t
    from radio.almacen import Almacen
    from radio.emisor import Emisor
    alm = Almacen(tmp_path)
    try:
        e = Emisor(alm, Config(datos=tmp_path, pausa_sin_oyentes=0))
        e._sin_oyentes_desde = t.monotonic() - 100
        e.presente()
        assert e._esperar_oyentes() is False and not e.pausada  # sin oyentes del directo, pero con alguien en una repetición
    finally:
        alm.cerrar()


def test_recoger_limpia_lo_que_sobra_de_youtube(mixp):
    """Lo bajado de YouTube que no usa ningún bloque (fallidos, descartados) se borra; lo recién bajado o en uso, no."""
    import os
    import time

    yt = mixp.cfg.datos / "youtube"
    yt.mkdir(parents=True)
    viejo = time.time() - 2 * 3600
    for nombre in ("usado.webm", "huerfano.webm", "huerfano2.webm.part", "nuevo.webm"):
        (yt / nombre).write_bytes(b"x")
        if nombre != "nuevo.webm":
            os.utime(yt / nombre, (viejo, viejo))
    guion = {"canciones": [{"genero": programador.REAL, "fuente": {"tipo": "youtube", "id": "usado"}}]}
    mixp.db.execute("INSERT INTO bloques(id,estado,plan,guion,creado) VALUES ('b1','escrito','{}',?,0)", (json.dumps(guion),))
    mixp.recoger()
    assert sorted(f.name for f in yt.iterdir()) == ["nuevo.webm", "usado.webm"]


def test_mucha_ia_fuerza_reales():
    R = programador.REAL
    p = lambda molde, *g: {"molde": molde, "generos": list(g)}
    assert Productor._mucha_ia([p("debate", "rock", R), p("noticia", "pop", "rock"), p("enlace", R)], 15)
    assert not Productor._mucha_ia([p("debate", R, R), p("noticia", R, "pop")] + [p("enlace", R)] * 10, 15)
    # las peticiones no cuentan
    assert not Productor._mucha_ia([p("peticion", "rock")] * 5 + [p("debate", R, R)] * 3, 15)


def test_peticion_dedicada():
    from radio.idiomas import es
    p = {"tema_en": "a song for Mario", "tema": "dedicada a Mario", "estilo": "", "elegido": "rock",
         "matiz": "modern upbeat rock", "dedicatoria": "Mario"}
    for idi in (en, es):
        h = idi.hechos_peticion("K", p, True)
        assert h.count("Mario") >= 4 and "modern upbeat rock" in h


def test_la_voz_no_pisa_el_primer_verso():
    import json
    from types import SimpleNamespace as N

    from radio.emisor import Emisor
    voz = N(pieza={"tipo": "locucion"}, recorte=0.0)
    cancion = lambda primero: N(pieza={"tipo": "cancion", "info": json.dumps({"subtitulos": [[primero, primero + 3, "la", ""]] if primero is not None else []})}, recorte=0.0)  # noqa: E731
    assert Emisor._cruce(voz, cancion(None)) == 0.6  # sin letra: el fundido de siempre
    assert Emisor._cruce(voz, cancion(20.0)) == 3.0  # introducción larga: la voz la pisa
    assert Emisor._cruce(voz, cancion(2.0)) == 0.5  # la voz acaba 1,5 s antes de que se cante
    assert Emisor._cruce(voz, cancion(0.0)) == -1.0  # canta desde el principio: pausa


def test_lleva_verso_aunque_se_recuerde_mal():
    letra = "When the night has come\nAnd the land is dark\nAnd the moon is the only light we'll see"
    assert reales.lleva_verso(letra, "and the land is dark and the moon is the only light")
    assert reales.lleva_verso(letra, "when the night comes and the land is dark")  # mal recordado
    assert not reales.lleva_verso(letra, "is this the real life is this just fantasy")
    assert not reales.lleva_verso(letra, "the moon")  # demasiado corto para fiarse


def test_peticion_por_verso_comprueba_la_letra(mixp, monkeypatch):
    monkeypatch.setattr(guionista, "cancion_pedida", lambda m, t: ("", "", "the land is dark and the moon is the only light"))
    monkeypatch.setattr(guionista, "por_letra", lambda m, v: [("Someone", "Wrong Song"), ("Ben E. King", "Stand by Me")])
    monkeypatch.setattr(reales, "candidatas_youtube", lambda v: [])
    letras = {"Wrong Song": "nothing to do with it at all", "Stand by Me": "When the night has come\nAnd the land is dark\nAnd the moon is the only light we'll see"}
    monkeypatch.setattr(reales, "letra_lrclib", lambda cfg, a, t, d: letras.get(t, ""))
    monkeypatch.setattr(reales, "encontrar", lambda a, t, maximo=reales.MAX_S: {"id": "sbm", "titulo": t, "canal": a, "duracion": 180})
    x = mixp._peticion_real(None, "no sé el título, una que dice the land is dark and the moon is the only light")
    assert (x["artista"], x["titulo"], x["fuente"]["id"]) == ("Ben E. King", "Stand by Me", "sbm")
    # Si ninguna lleva el verso, nada: se hará una canción nueva sobre eso.
    letras["Stand by Me"] = "otra letra"
    assert mixp._peticion_real(None, "...") is None


def test_plan_hecho_en_otro_idioma_se_pasa_al_de_los_locutores(mixp, monkeypatch):
    monkeypatch.setattr(guionista, "traducir", lambda m, t: "whether a smart fridge is mocking your insomnia")
    plan = {"voces": ["aliya", "jon"], "molde": "debate", "asunto": "si una nevera inteligente se burla de tu insomnio", "giro": "x"}
    mixp._plan_al_idioma(None, plan)
    assert plan["asunto"] == "whether a smart fridge is mocking your insomnia"
    assert plan["voces"] == list(mixp.cfg.i.LOCUTORES[:2])


def test_charla_que_no_se_puede_rehacer_no_suena_en_el_otro_idioma(mixp, monkeypatch):
    def falla(*a):
        raise ValueError("ninguna charla pasa la revisión")
    monkeypatch.setattr(guionista, "charla", falla)
    monkeypatch.setattr(guionista, "traducir", lambda m, t: t)
    quitadas = []
    monkeypatch.setattr(mixp.alm, "descartar", quitadas.append)
    b = {"n": 1, "id": "b1", "estado": "musicado", "plan": {"voces": ["aliya", "jon"], "molde": "debate", "asunto": "x", "giro": "", "noticia": None},
         "guion": {"habla": "es", "rehablar": True, "republicar": True, "material": "", "canciones": [], "turnos": []}}
    mixp._rehablar(None, b)  # primer fallo: se reintenta, sigue en el idioma de antes
    assert b["guion"]["habla"] == "es" and b["guion"]["rehablar"] and not quitadas
    mixp._rehablar(None, b)  # segundo: fuera de la cola
    assert quitadas == ["b1-charla"] and b["estado"] == "publicado" and b["guion"]["habla"] == "es"
