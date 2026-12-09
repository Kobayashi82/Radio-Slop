"""Que ningún test pida a GPU Swap de verdad que descargue modelos (el «suelto» del final de cada lote)."""

import pytest


@pytest.fixture(autouse=True)
def sueltos(monkeypatch):
    llamadas = []
    monkeypatch.setattr("radio.gpu.gs.suelto", lambda cliente, recursos=None, **k: llamadas.append(cliente) or [])
    return llamadas
