"""Las emisoras y el idioma en que habla cada una. Una emisora es un paquete: CODIGO es su idioma y EMISORA (si no,
CODIGO) cómo se llama la emisora."""
from types import ModuleType

from . import en, es, mix

TODOS: dict[str, ModuleType] = {getattr(x, "EMISORA", x.CODIGO): x for x in (en, es, mix)}


def cargar(codigo: str) -> ModuleType:
    return TODOS[codigo]
