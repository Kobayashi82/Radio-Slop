"""Las emisoras y el idioma en que habla cada una. Una emisora es un paquete: CODIGO es su idioma y EMISORA (si no,
CODIGO) cómo se llama la emisora.

Mix puede hablar en varios idiomas: VOCES dice qué paquete usa con cada uno (lo elige la web; ver Config.i)."""
from types import ModuleType

from . import en, es, mix, mix_es

TODOS: dict[str, ModuleType] = {getattr(x, "EMISORA", x.CODIGO): x for x in (en, es, mix)}
mix.VOCES = {"en": mix, "es": mix_es}


def cargar(codigo: str) -> ModuleType:
    return TODOS[codigo]
