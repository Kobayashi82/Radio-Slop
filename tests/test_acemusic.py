"""El trabajo de música con ACE Music: sin GPU, con un servicio y un alineador de mentira."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from radio.config import Config, cargar
from radio.trabajos import acemusic


@pytest.fixture
def lote(tmp_path, monkeypatch):
    trabajos = [{"salida": str(tmp_path / f"{n}.mp3"), "estilo": "dream pop", "letra": letra, "duracion": 100, "idioma": "en"}
                for n, letra in (("a", "[Verse 1]\nStay"), ("b", "[Instrumental]"))]
    f = tmp_path / "ace.json"
    f.write_text(json.dumps(trabajos), encoding="utf-8")
    x = SimpleNamespace(f=f, hechas=[], alineadas=[], cerrado=[], dir=tmp_path, falla=set(), alinea=True, abierto=False)

    def hacer(base, t):
        x.hechas.append(Path(t["salida"]).stem)
        if x.hechas[-1] in x.falla:
            raise RuntimeError("no")
        Path(t["salida"]).write_bytes(b"x")
        return 7

    def run(cmd, **k):
        for t in json.loads(Path(cmd[-1]).read_text(encoding="utf-8")):
            x.alineadas.append(Path(t["audio"]).stem)
            if x.alinea:
                Path(t["salida"]).write_text(json.dumps({"subtitulos": [[1, 2, "Stay", ""]], "error": None}))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(acemusic, "responde", lambda base: x.abierto)
    monkeypatch.setattr(acemusic, "arrancar", lambda ace, taller: "servicio")
    monkeypatch.setattr(acemusic, "esperar", lambda base, p=None, limite=0: None)
    monkeypatch.setattr(acemusic, "cerrar", lambda base, p: x.cerrado.append(p))
    monkeypatch.setattr(acemusic, "hacer", hacer)
    monkeypatch.setattr(acemusic.subprocess, "run", run)
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(reconfigure=lambda **k: None, write=lambda t: None, flush=lambda: None))

    def lanzar():
        monkeypatch.setattr(sys, "argv", ["acemusic.py", "ace", "taller", "letras", str(f)])
        with pytest.raises(SystemExit) as e:
            acemusic.main()
        return e.value.code
    x.lanzar, x.leer = lanzar, lambda n: json.loads((tmp_path / f"{n}.json").read_text(encoding="utf-8"))
    return x


def test_lote(lote):
    assert lote.lanzar() == 0 and lote.hechas == ["a", "b"] and lote.alineadas == ["a"] and lote.cerrado == ["servicio"]
    assert lote.leer("a")["subtitulos"] == [[1, 2, "Stay", ""]] and lote.leer("b")["subtitulos"] == []
    assert not list(lote.dir.glob("*.pendiente")) + list(lote.dir.glob("*.tiempos"))
    lote.lanzar()
    assert lote.hechas == ["a", "b"]  # lo hecho se salta


def test_si_se_corta_antes_de_los_tiempos_no_repite_la_cancion(lote):
    (lote.dir / "a.mp3").write_bytes(b"x")
    (lote.dir / "a.pendiente").write_text("7")
    assert lote.lanzar() == 0 and lote.hechas == ["b"] and lote.leer("a")["subtitulos"]


def test_un_mp3_a_medias_se_repite(lote):
    (lote.dir / "a.mp3").write_bytes(b"x")
    lote.lanzar()
    assert lote.hechas == ["a", "b"]


def test_sin_tiempos_la_cancion_vale(lote):
    lote.alinea = False
    assert lote.lanzar() == 0 and lote.leer("a")["subtitulos"] == [] and lote.leer("a")["error_tiempos"]


def test_una_mala_no_tira_el_lote_y_con_prisa_para(lote):
    lote.falla = {"a"}
    assert lote.lanzar() == 2 and not (lote.dir / "a.json").exists() and (lote.dir / "b.json").exists()
    lote.f.with_suffix(".alto").touch()
    lote.hechas.clear()
    lote.lanzar()
    assert lote.hechas == []


def test_el_que_abrio_el_oyente_no_se_cierra(lote):
    lote.abierto = True
    assert lote.lanzar() == 0 and lote.cerrado == []


def test_peticion():
    t = {"estilo": "dream pop", "letra": "[Verse 1]\nStay", "duracion": 100}
    assert acemusic.peticion(t) | {"seed": 0} == {"caption": "dream pop", "lyrics": "[Verse 1]\nStay", "duration": 100.0, "abc": True, "seed": 0}
    p = acemusic.peticion(t | {"letra": "[Instrumental]"})
    assert p["caption"] == "instrumental, dream pop" and p["lyrics"] == "" and not p["abc"]


def test_motor(tmp_path):
    f = tmp_path / "ace.json"
    assert Config().orden_musica(f)[0][1].name == "acemusic.py" and Config(musica="acestep").orden_musica(f)[0][1].name == "ace.py"
    (tmp_path / "config.toml").write_text('musica = "suno"')
    with pytest.raises(ValueError):
        cargar(tmp_path / "config.toml")


def test_si_la_letra_no_cabe_se_alarga_sin_pasarse():
    t = {"estilo": "x", "letra": "[Verse 1]\n" + "la\n" * 20, "duracion": 115}
    assert acemusic.duracion(t) == 130 and acemusic.duracion(t | {"duracion": 140}) == 140
    assert acemusic.duracion(t | {"letra": "la\n" * 30}) == 150


def test_fundido_solo_si_acaba_de_golpe(tmp_path):
    import subprocess
    for nombre, filtro in (("golpe", "anull"), ("apagada", "afade=t=out:st=3:d=2")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=6", "-af", filtro, str(tmp_path / f"{nombre}.flac")], check=True)
    assert acemusic.filtro_final(tmp_path / "golpe.flac")[1].startswith("afade=t=out:st=3.00") and not acemusic.filtro_final(tmp_path / "apagada.flac")
