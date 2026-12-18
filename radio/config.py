"""Configuración: valores por defecto, que config.toml (si existe) puede cambiar."""
import json
import sys
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from . import idiomas

RAIZ = Path(__file__).resolve().parent.parent
KLAB = RAIZ.parent.parent  # la carpeta de K-Lab: la radio está en Audio\Radio Slop; los motores y ACE, al lado


@dataclass
class Config:
    host: str = "127.0.0.1"
    puerto: int = 8088
    datos: Path = RAIZ / "data"
    bitrate: int = 128  # kbps del MP3, constante: con él se calcula qué está oyendo cada uno
    bitrate_opus: int = 80  # kbps del Opus, que es lo que usan casi todos los navegadores
    max_oyentes: int = 50
    # Página para aprobar peticiones. Va en otro puerto, para no publicarla por descuido con la radio.
    host_admin: str = "127.0.0.1"
    puerto_admin: int = 8089
    # Proxies de los que se acepta la IP del visitante (Caddy en el VPS, por el túnel).
    proxies: tuple = ("127.0.0.1", "10.0.0.1")
    # Lo que llega por esos proxies ya ha pasado por un control de acceso (Authelia): se le deja votar y ajustar.
    proxy_con_acceso: bool = False
    # Correo o web con la que identificarse ante Wikipedia, que lo exige. Vacío: no se usa.
    contacto_wikipedia: str = ""
    # Direcciones de la red de casa que se le dicen a la app; vacío, se averiguan.
    direcciones_casa: tuple = ()
    # Sin oyentes durante estos segundos, la emisión se queda en pausa donde está.
    pausa_sin_oyentes: float = 30
    # Al repetir piezas por falta de cola, no se repite ninguna de las últimas N.
    sin_repetir: int = 8
    # Piezas que suenan, como poco, entre una coletilla y otra, y cuántas se tienen hechas de reserva.
    piezas_entre_cunas: int = 5
    cunas_de_reserva: int = 4
    # Producción: con menos minutos en cola que estos, se prepara otro lote.
    cola_minima: float = 15
    bloques_por_lote: int = 4
    bonsai: Path = KLAB / "Motores/Llama-CPP (Bonsai)"
    bonsai_modelo: str = "models/Bonsai 2.5 27B/Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf"
    puerto_llm: int = 8190  # el llama-server propio, solo si Llama-Swap no está en marcha
    # Desde el 9-dic, Qwen4 35B A3B en Strata, compartido con Echo y Anyone por Llama-Swap (atiende una petición cada
    # vez); GPU Swap reparte la GPU. Si Llama-Swap no está en marcha, el llama-server propio de arriba (Bonsai).
    llama_swap: str = "http://127.0.0.1:8082"
    llama_swap_arranque: Path = KLAB / "Motores/Llama-Swap/Llama-Swap.vbs"  # si está cerrado, se arranca
    modelo_llm: str = "strata-qwen4-35b-a3b-shared:nothink"
    gpuswap: str = "http://127.0.0.1:8095"
    # Quién hace las canciones: "acemusic" (ACE Music v1 Flash, desde el 13-dic) o "acestep" (ACE-Step 1.5, más rápido).
    musica: str = "acemusic"
    acemusic: Path = KLAB / "Audio/ACE Music/ACE Music"
    ace: Path = KLAB / "Audio/ACE Step/ACE Step"
    libra_python: Path = RAIZ / "data/tts/env-libra/Scripts/python.exe"
    libra_modelo: Path = RAIZ / "data/tts/models/libra"
    trabajos: Path = RAIZ / "radio/trabajos"
    # Letra sincronizada de canciones reales (subproyecto letras/, con su propio entorno).
    letras: Path = RAIZ / "letras"
    letras_datos: Path = RAIZ / "data/letras"

    def orden_musica(self, f: Path) -> tuple[list, Path]:
        """Cómo se lanza el trabajo de música con la lista f, y en qué carpeta."""
        if self.musica == "acestep":
            return [self.ace / ".venv/Scripts/python.exe", self.trabajos / "ace.py", f], self.ace
        return [sys.executable, self.trabajos / "acemusic.py", self.acemusic, self.datos / "acemusic", self.letras, f], self.datos

    @property
    def i(self):
        """El paquete del idioma en que hablan ahora los locutores (lo elegido en la web)."""
        return idiomas.TODOS.get(_voces(self.datos / "ajustes.json"), idiomas.en)


_leidas: dict[Path, tuple[float, str]] = {}


def _voces(ruta: Path) -> str:
    """El idioma de los locutores guardado en ajustes.json (se mira a menudo: solo se vuelve a leer si ha cambiado)."""
    try:
        t = ruta.stat().st_mtime_ns
        if (x := _leidas.get(ruta)) and x[0] == t:
            return x[1]
        v = json.loads(ruta.read_text(encoding="utf-8")).get("voces", "")
    except (OSError, ValueError, AttributeError):
        return ""
    _leidas[ruta] = (t, v)
    return v


def cargar(ruta: Path = RAIZ / "config.toml") -> Config:
    datos = tomllib.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    validos = {f.name for f in fields(Config)}
    if sobran := set(datos) - validos:
        raise ValueError(f"config.toml: claves desconocidas: {', '.join(sorted(sobran))}")
    if datos.get("musica", "acemusic") not in ("acemusic", "acestep"):
        raise ValueError("config.toml: musica tiene que ser «acemusic» o «acestep»")
    for f in fields(Config):
        if f.type is Path and f.name in datos:
            datos[f.name] = Path(datos[f.name])
    return Config(**datos)
