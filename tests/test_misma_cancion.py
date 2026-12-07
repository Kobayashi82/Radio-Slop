"""Dos archivos de la misma canción cuentan como una."""
from radio import reales


def test_misma_cancion_en_otra_version():
    a = reales.misma("Ms. Dynamite", "It Takes More")
    assert a == reales.misma("Ms Dynamite", "It Takes More (Radio Edit)") == reales.misma("Ms. Dynamite", "It Takes More - Live")
    assert a != reales.misma("Ms. Dynamite", "Dy-Na-Mi-Tee")


def test_ms_dynamite_no_se_parte():
    import random

    from radio import guionista
    t = {"voz": "nina", "estilo": "warm", "pausa": 0.1, "gesto": "", "texto": "I have a special for you. Ms. Dynamite. Her debut album won the Mercury Prize. "
         "She gave it all away. J. K. Rowling would approve."}
    trozos = [x["texto"] for x in guionista.trocear(t, random.Random(1))]
    assert not any(x.endswith(("Ms.", "J.", "K.")) for x in trozos)
    assert any("Ms. Dynamite" in x for x in trozos)
