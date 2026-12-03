"""Los idiomas en los que emite la radio."""
from types import ModuleType

from . import en, es

TODOS: dict[str, ModuleType] = {x.CODIGO: x for x in (en, es)}


def cargar(codigo: str) -> ModuleType:
    return TODOS[codigo]
