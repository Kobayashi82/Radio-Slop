"""Que ningún test hable con el GPU Swap de verdad: ni turnos (se quedaría en la cola si la gráfica está ocupada) ni
que descargue modelos (el «suelto» del final de cada lote)."""

import pytest


@pytest.fixture(autouse=True)
def sueltos(monkeypatch):
    llamadas = []
    monkeypatch.setattr("radio.gpu.gs.suelto", lambda cliente, recursos=None, **k: llamadas.append(cliente) or [])
    return llamadas


@pytest.fixture(autouse=True)
def sin_gpu_swap(monkeypatch):
    from radio import gpu
    init = gpu.Turnos.__init__
    monkeypatch.setattr(gpu.Turnos, "__init__", lambda self, url, parar: init(self, "http://127.0.0.1:9", parar))
