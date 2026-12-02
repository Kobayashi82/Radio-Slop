"""Páginas Ogg: partir un flujo Opus en páginas y rehacerlas para quien entra a mitad, con su reloj desde cero."""
import struct

SERIE = 0x51097
CAB = struct.Struct("<4sBBqIIIB")


def _tabla() -> list[int]:
    t = []
    for i in range(256):
        r = i << 24
        for _ in range(8):
            r = (r << 1) ^ (0x04C11DB7 if r & 0x80000000 else 0)
        t.append(r & 0xFFFFFFFF)
    return t


TABLA = _tabla()


def crc(b: bytes) -> int:
    r = 0
    for x in b:
        r = ((r << 8) & 0xFFFFFFFF) ^ TABLA[(r >> 24) ^ x]
    return r


class Lector:
    """Acumula bytes y devuelve páginas enteras: (es_cabecera, posición en muestras, página)."""

    def __init__(self):
        self._b = bytearray()

    def mete(self, datos: bytes) -> list[tuple[bool, int, bytes]]:
        self._b += datos
        salida = []
        while len(self._b) >= CAB.size:
            if self._b[:4] != b"OggS":
                raise ValueError("flujo Ogg roto")
            n = self._b[26]
            if len(self._b) < 27 + n:
                break
            largo = 27 + n + sum(self._b[27:27 + n])
            if len(self._b) < largo:
                break
            pag = bytes(self._b[:largo])
            del self._b[:largo]
            cuerpo = pag[27 + n:]
            salida.append((cuerpo[:8] in (b"OpusHead", b"OpusTags"), struct.unpack_from("<q", pag, 6)[0], pag))
        return salida


def rehacer(pag: bytes, numero: int, granulo: int) -> bytes:
    """La misma página con otro número, otra posición y la serie común."""
    tipo = pag[5] & 0x01 | (0x02 if numero == 0 else 0)  # sin marca de final: la emisión no acaba
    b = bytearray(pag)
    CAB.pack_into(b, 0, b"OggS", 0, tipo, max(0, granulo), SERIE, numero, 0, pag[26])
    struct.pack_into("<I", b, 22, crc(bytes(b)))
    return bytes(b)
