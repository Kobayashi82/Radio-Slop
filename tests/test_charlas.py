"""Lo que hace repetitivas las charlas cuenta en contra; los papeles se reparten al azar."""
import random

from radio import guionista, programador
from radio.idiomas import en, es


def _t(*textos):
    return [{"voz": ("nina", "jon")[i % 2], "texto": x} for i, x in enumerate(textos)]


def test_formulas_y_cadenas_cuentan_en_contra():
    d = guionista.defectos(_t("That's not a band, that's a life support system.", "You're humming it right now.", "You're tapping your foot.",
                              "You're doing the dance again."), "", en)
    motivos = " ".join(m for _, m in d)
    assert "expresiones vetadas" in motivos and "estás haciendo" in motivos


def test_un_turno_repetido_pesa():
    d = guionista.defectos(_t("If you marry a woman, you're straight.", "No.", "If you marry a woman, you're straight."), "", en)
    assert any(m == "turno repetido" and p >= 6 for p, m in d)


def test_los_papeles_se_sortean():
    azar = random.Random(1)
    giros = {programador.giro(en, azar) for _ in range(200)}
    assert not any("{" in g for g in giros)
    assert any(g.startswith("NINA") for g in giros) and any(g.startswith("JON") for g in giros)
    assert all("{" not in programador.giro(es, azar) for _ in range(50))


def test_ejemplos_que_se_cuelan():
    assert en.DE_MUESTRAS.search("Check the fridge for me") and not en.DE_MUESTRAS.search("Check the mice for me")


def test_preguntas_cortas_repetidas_y_ecos():
    d = guionista.defectos(_t("I read it while scrolling.", "You were scrolling?", "Yeah.", "You were scrolling?"), "", en)
    assert any(m == "turno repetido" for _, m in d)
    d = guionista.defectos(_t("So you found out about the merger termination.", "I'm saying I found out about the merger termination."), "", en)
    assert any(m == "repite al otro" for _, m in d)
    d = guionista.defectos(_t("Yeah.", "Yeah.", "The cat owns the house?", "The cat has always owned the house."), "", en)
    assert not any(m in ("turno repetido", "repite al otro") for _, m in d)


def test_ping_pong_de_frases_sueltas():
    d = guionista.defectos(_t("It blinks.", "That's an indicator light.", "And if you don't?", "Then it beeps louder.",
                              "It's trying to talk to you.", "It's a safety feature.", "I'm going to turn it off.", "It's going to hate you."), "", en)
    motivos = " ".join(m for _, m in d)
    assert "ping-pong" in motivos and "solo corrigen" in motivos
    for _, muestra in en.MUESTRAS:
        t = [{"voz": x.split(": ")[0].lower(), "texto": x.split(": ", 1)[1]} for x in muestra.splitlines()]
        assert not any(m.startswith(("ping-pong", "réplicas", "cadena")) for _, m in guionista.defectos(t, "", en))


def test_en_espanol_tambien():
    d = guionista.defectos(_t("Parpadea.", "Es un piloto.", "¿Y si no lo abres?", "Pues pita más fuerte.", "Te está hablando.",
                              "Eso es una medida de seguridad.", "Lo voy a apagar.", "Eres la niña."), "", es)
    motivos = " ".join(m for _, m in d)
    assert "ping-pong" in motivos and "solo corrigen" in motivos
    for _, muestra in es.MUESTRAS:
        t = [{"voz": x.split(": ")[0].lower(), "texto": x.split(": ", 1)[1]} for x in muestra.splitlines()]
        assert not any(m.startswith(("ping-pong", "réplicas", "cadena")) for _, m in guionista.defectos(t, "", es))
