from radio.trabajos import subs


def test_partir_respeta_el_maximo_y_no_pierde_texto():
    t = "<laugh> Vale, vale. " + "palabra " * 40 + "fin."
    trozos = subs.partir(t, 60)
    assert all(len(x) <= 60 for x in trozos)
    assert " ".join(trozos).split() == subs.ETIQUETA.sub("", t).split()


def test_palabra_larguisima_no_se_atasca():
    assert "".join(subs.partir("x" * 200, 60)) == "x" * 200


def test_turno_cubre_su_tramo_sin_huecos():
    s = subs.de_turno("Hola. ¿Qué tal estás? Yo bien.", 2.0, 8.0, "maya")
    assert s[0][0] == 2.0 and s[-1][1] == 8.0
    assert all(a[1] == b[0] for a, b in zip(s, s[1:]))


def test_lrc_quita_secciones_y_limita():
    s = subs.de_lrc("[00:01.00][Verse 1]\n[00:02.50]Uno\n[00:05.00]Dos\n[00:08.00][Chorus]\n[00:30.00]Tres", 60)
    assert s == [[2.5, 5.0, "Uno", ""], [5.0, 8.0, "Dos", ""], [30.0, 36.6, "Tres", ""]]


def test_lrc_intro_larga_y_marcas_iguales():
    s = subs.de_lrc("[00:00.00]Uno\n[00:00.00]Dos\n[00:30.00]Tres\n[00:33.00]Cuatro\n[00:36.00]Cinco", 39)
    assert [x[2] for x in s] == ["Uno", "Dos", "Tres", "Cuatro", "Cinco"]
    assert s[0][0] > 20 and s[1][1] == 30.0
