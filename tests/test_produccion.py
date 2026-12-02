import random
import threading

import pytest

from radio import guionista as g
from radio import noticias, programador
from radio.config import Config
from radio.productor import Productor

NOTA = {"url": "http://x/1", "medio": "Xataka", "titulo": "Nubes en el juego", "texto": "x", "fecha": 1.0}


def turno(texto, voz="maya", **k):
    return {"voz": voz, "texto": texto, "estilo": "wry", "ritmo": "normal", "pausa": "normal", "gesto": "",
            "parte": "cuerpo", **k}


def test_cifra_inventada_no_pasa():
    assert any(x >= 10 for x, _ in g.defectos([turno("Ha costado 300 millones.")], "Costó mucho", ""))
    assert not any(x >= 10 for x, _ in g.defectos([turno("Gana 4500 dólares.")], "gana 4.500 dólares", ""))


def test_palabra_inventada_y_nombre_del_material():
    assert g.raras("sintomatización de la cosa", "") == ["sintomatización"]
    assert g.raras("Vuelve Leonidonia", "el mapa de Leonidonia") == []


def test_vetadas_y_horas():
    motivos = " ".join(m for _, m in g.defectos([turno("Buenas noches, ustedes")], "", ""))
    assert "ustedes" in motivos and "Buenas noches" in motivos


def test_direccion_no_se_queda_plana():
    t = g.dirigir([turno("Hola a todos", gesto="<laugh>", pausa="pisa") for _ in range(8)], random.Random(1))
    estilos = [x["estilo"] for x in t]
    assert all(len(set(estilos[i:i + 3])) > 1 for i in range(6))
    assert sum(bool(x["gesto"]) for x in t) <= 2
    assert all(x["pausa"] > -0.05 for x in t)  # nadie se pisa a sí mismo ni pisa la nada


@pytest.mark.parametrize("semilla", range(40))
def test_planes_variados_y_escaletas_validas(semilla):
    azar, pasado = random.Random(semilla), []
    for i in range(12):
        plan = programador.planear(pasado, [NOTA] if i % 3 else [], [NOTA] if i % 2 else [], azar)
        assert not pasado or plan["molde"] != pasado[0]["molde"]
        assert len(plan["generos"]) == len(plan["temas"]) == len(plan["duraciones"]) >= 1
        assert all(90 <= d <= 120 for d in plan["duraciones"])
        recientes = [x for p in pasado[:4] for x in p["generos"]]
        assert not set(plan["generos"]) & set(recientes)
        for anterior in (None, "Otra"):
            e = programador.escaleta(plan, anterior, "Una", azar)
            assert e[-1]["parte"] == "entrada" and e[-1]["voz"] == "maya"
            assert (e[0]["parte"] == "salida") == bool(anterior)
            assert {p["voz"] for p in e} <= set(plan["voces"])
        pasado.insert(0, plan)


def test_rss_filtra_y_limpia():
    def item(t, c):
        return (f"<item><title>{t}</title><link>http://x/{len(t)}</link><pubDate>Wed, 02 Dec 2026 15:36:00 +0100</pubDate>"
                f"<description>{c}</description></item>")
    cuerpo = "Texto largo. " * 60
    xml = ("<rss><channel>" + item("Un juego nuevo", cuerpo + "- La noticia salió en X") + item("Ofertas de hoy", cuerpo)
           + item("Corta", "poco") + "</channel></rss>").encode()
    r = noticias.leer(xml, "Xataka")
    assert [n["titulo"] for n in r] == ["Un juego nuevo"] and "La noticia" not in r[0]["texto"]
    assert noticias.parecidas("GTA 6 no ha sufrido recorte gráfico", "¿Recorte gráfico en GTA 6?")


@pytest.fixture
def pro(tmp_path, monkeypatch):
    p = Productor(Config(datos=tmp_path / "data"))
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (100.0, 0.0) if f.exists() else (_ for _ in ()).throw(OSError()))
    yield p
    p.alm.cerrar()
    p.db.close()


def bloque(p, anterior, *titulos, estado="escrito"):
    plan = {"molde": "noticia", "noticia": None, "asunto": "algo", "generos": ["ska"], "temas": ["x"],
            "duraciones": [100], "voces": ["maya"]}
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

    def f(cmd, cwd, registro, limite, parar, env=None):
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
    p.musicar()
    p.locutar()
    p.publicar()


def test_bloque_entero_y_sin_duplicar(pro, monkeypatch):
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
        pro.musicar()
    otro = Productor(pro.cfg, threading.Event())
    assert otro.a_medias() and otro._en("escrito")
    monkeypatch.setattr("radio.productor.ejecutar", falso_ejecutar())
    sigue(otro)
    assert not otro.a_medias() and len(otro.alm.cola()) == 2
    otro.alm.cerrar()
    otro.db.close()


@pytest.mark.parametrize("a,b,si", [
    ("toca la trompeta", "y la chaqueta", True), ("va a dormir", "de salir", True), ("la mañana", "la sangría", False),
    ("una canción", "el balcón", True), ("el agua fría", "la melodía", True), ("con el pájaro", "del cántaro", True)])
def test_rima(a, b, si):
    assert (g.rima(a) == g.rima(b)) == si


def test_estrofa_sin_rima_y_nombres_sin_origen():
    assert g.sin_rima(["la mesa", "un balón", "la cabeza", "la canción"]) == 0
    assert g.sin_rima(["la mesa", "un gato", "la lluvia", "el techo"]) >= 2
    assert g.propios(["un semáforo en Roel, dice"], "nada") == ["Roel"]
    assert g.propios(["lo vi en Xataka"], "[Xataka] algo") == []


def test_fuera_acusaciones_aunque_el_titular_engane():
    def mete(titulo, texto):
        return noticias.leer(f"<rss><channel><item><title>{titulo}</title><link>http://x/1</link><pubDate>Wed, 02 Dec 2026 "
                             f"15:36:00 +0100</pubDate><description>{texto}</description></item></channel></rss>".encode(), "X")
    largo = "Texto neutro y largo. " * 40
    assert mete("Un robot aprende a bailar", largo)
    assert not mete("Los chips que se han colado en China", largo)
    assert not mete("Un titular inocente", largo + "Fue acusado de contrabando y declaró bajo juramento.")
