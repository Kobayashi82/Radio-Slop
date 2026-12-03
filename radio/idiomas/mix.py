"""Mix: los locutores de la emisora inglesa con música real (las carpetas del usuario y YouTube) y algo de IA.

Habla inglés: todo lo del idioma es lo de en.py. CODIGO es el idioma; EMISORA, la emisora.
"""
from .en import *  # noqa: F401,F403

EMISORA = "mix"
MUSICA_REAL = True


def sugerir(artistas, estilos, evitar):
    """Canciones reales para Mix, a partir de lo que tiene el oyente."""
    return ("You are the music curator of a small indie radio station. You only name songs that really exist and that you know well.",
            f"The listener's own music includes: {', '.join(artistas)}.\nThe station's sound: {', '.join(estilos)}.\n"
            f"Suggest 10 real, existing songs this listener would love, mostly by other artists, mixing well known and lesser known ones."
            f" Not these: {', '.join(evitar) or 'none'}.\nOne per line, nothing else: Artist - Title")
