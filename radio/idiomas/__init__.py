"""Los idiomas en que pueden hablar los locutores (se elige en la web; ver Config.i). CODIGO es el idioma de cada paquete."""
from types import ModuleType

from . import en, es

TODOS: dict[str, ModuleType] = {x.CODIGO: x for x in (en, es)}


def cargar(codigo: str) -> ModuleType:
    return TODOS[codigo]
