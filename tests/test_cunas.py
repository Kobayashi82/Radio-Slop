from radio.almacen import Almacen


def test_coletillas(tmp_path, monkeypatch):
    monkeypatch.setattr("radio.audio.medir", lambda f, t: (5.0, 0.0))
    a = Almacen(tmp_path)
    assert a.cuna(2) is None  # sin audios, no hay
    (tmp_path / "cunas").mkdir()
    for n in "ab":
        (tmp_path / "cunas" / f"{n}.mp3").write_bytes(b"x")
    f = tmp_path / "x.mp3"
    f.write_bytes(b"x")
    for n in "123":
        a.anadir(f, "cancion", n, 100, pid=n)
    una = a.cuna(2)
    e = a.empezar(una, True)
    a.terminar(e)
    assert a.ruta_audio(una).exists()
    a.empezar(a.cola()[0], False)
    assert a.cuna(2) is None  # acaba de sonar
    a.empezar(a.cola()[0], False)
    otra = a.cuna(2)
    assert otra["id"] != una["id"]
    assert [h["tipo"] for h in a.historial()] == ["cancion"]
    a.limpiar(0)
    assert a.ruta_audio(una).exists() and a.cuna(2)["estado"] == "fija"
    a.cerrar()
