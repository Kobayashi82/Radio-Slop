"""Turnos de GPU con GPU Swap (E:\\ProjectAI\\GPU Swap): Radio Slop pide turno de fondo para cada fase.

Si llega algo más urgente (Echo, Anyone en una conversación, un juego, la pausa), GPU Swap corta el turno: el
trabajo en marcha se mata al momento y la fase se repite cuando vuelva a haber turno (lo ya hecho se salta).
Si GPU Swap no está en marcha, todo sigue como antes.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from . import gpuswap_cliente as gs

log = logging.getLogger(__name__)

CLIENTE = "radio-slop"


class GpuCortada(InterruptedError):
    """GPU Swap ha pedido la GPU para otra cosa: dejar lo que se esté haciendo.
    Es un InterruptedError para que atraviese los `except InterruptedError: raise` sin marcar nada como fallido; el
    Director la recoge antes de que llegue arriba (donde InterruptedError quiere decir «parar el programa»)."""


class Turnos:
    def __init__(self, url: str, parar):
        self.url, self.parar = url, parar
        self.actual: gs.Turno | None = None

    def cortada(self) -> bool:
        return self.actual is not None and self.actual.cancelado()

    def suelto(self):
        """Lote acabado: la cola tiene para rato. Que GPU Swap descargue lo que haya quedado cargado (Qwen4, si
        después de escribir no hubo fase que lo echara) si nadie más lo ha usado hace poco. Sin GPU Swap, nada."""
        hechos = gs.suelto(CLIENTE, url=self.url)
        if hechos:
            log.info("GPU: suelto %s", ", ".join(hechos))

    @contextmanager
    def turno(self, necesita: list[str], segundos: float, que: str):
        t0 = time.perf_counter()
        try:
            t = gs.pedir(CLIENTE, necesita, "fondo", segundos, url=self.url, parar=self.parar)
        except gs.Denegado as e:
            if e.motivo == "parado":
                raise InterruptedError from None
            raise RuntimeError(f"GPU Swap no da turno para {que}: {e.motivo}") from None
        espera = time.perf_counter() - t0
        if espera > 2:
            log.info("GPU: turno para %s tras esperar %.0f s", que, espera)
        self.actual = t
        try:
            yield t
        finally:
            self.actual = None
            gs.soltar(t)
            if t.cancelado():
                log.info("GPU: %s cortado (%s); se repite cuando vuelva a haber turno", que, t.motivo)
