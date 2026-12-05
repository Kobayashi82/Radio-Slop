"""Mix con los locutores de la emisora española (Aliya y Jon): misma música, pero hablan en español.

Las canciones de IA siguen en inglés, como la música real que suena; de vez en cuando, una en español.
"""
from .es import *  # noqa: F401,F403
from .mix import canciones_de, pide_real, por_letra, sugerir  # noqa: F401  (encargos internos, en inglés)

EMISORA = "mix"
MUSICA_REAL = True
CANCIONES = "en"  # el idioma de las canciones de IA
PROPIAS = 0.2  # de ellas, las que salen en el idioma de los locutores
