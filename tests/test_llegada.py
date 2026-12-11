"""Cuándo suena una petición: no al estar hecha, sino detrás de una canción."""
from radio.servidor import hasta_lote, llegada

C = lambda d: {"tipo": "cancion", "duracion": d}  # noqa: E731
H = lambda d: {"tipo": "locucion", "duracion": d}  # noqa: E731


def test_entra_tras_la_cancion_que_suena_si_le_queda():
    assert llegada([H(60), C(200)], "cancion", 180, 120) == 180


def test_si_a_la_cancion_le_queda_poco_espera_a_la_siguiente():
    # Lista a los 150 s: a la que suena le quedan 30; luego charla (hasta 240) y canción (hasta 440).
    assert llegada([H(60), C(200)], "cancion", 180, 150) == 440


def test_si_suena_una_charla_va_tras_la_siguiente_cancion():
    assert llegada([C(200), H(60), C(180)], "locucion", 90, 60) == 290


def test_con_la_cola_vacia_suena_al_estar_hecha():
    assert llegada([], "cancion", 10, 150) == 150


def test_cuando_empieza_el_siguiente_lote():
    cola = [C(200), H(60), C(180)]  # 440 s en cola
    assert hasta_lote(cola, 50, 500) == 0  # ya por debajo: enseguida
    assert hasta_lote(cola, 50, 300) == 50  # al acabar lo que suena, la cola baja a 240
    assert hasta_lote(cola, 50, 200) == 250  # y luego tras la canción, a 180
