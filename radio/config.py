"""Configuración: valores por defecto, que config.toml (si existe) puede cambiar."""
import json
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path

from . import idiomas

RAIZ = Path(__file__).resolve().parent.parent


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
    bonsai: Path = Path(r"E:\ProjectAI\LLM\Llama-CPP (Bonsai)")
    bonsai_modelo: str = "models/Bonsai 2.5 27B/Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf"
    puerto_llm: int = 8190  # el llama-server propio, solo si Llama-Swap no está en marcha
    # Desde el 9-dic, Qwen4 35B A3B en Strata, compartido con Echo y Anyone por Llama-Swap (atiende una petición cada
    # vez); GPU Swap reparte la GPU. Si Llama-Swap no está en marcha, el llama-server propio de arriba (Bonsai).
    llama_swap: str = "http://127.0.0.1:8082"
    modelo_llm: str = "strata-qwen4-35b-a3b-shared:nothink"
    gpuswap: str = "http://127.0.0.1:8095"
    ace: Path = Path(r"E:\ProjectAI\ACE Step\ACE Step")
    libra_python: Path = RAIZ / "data/tts/env-libra/Scripts/python.exe"
    libra_modelo: Path = RAIZ / "data/tts/models/libra"
    trabajos: Path = RAIZ / "radio/trabajos"
    # Letra sincronizada de canciones reales (subproyecto letras/, con su propio entorno).
    letras: Path = RAIZ / "letras"
    letras_datos: Path = RAIZ / "data/letras"
    idioma: str = "en"

    @property
    def i(self):
        """El paquete del idioma de esta emisora. En Mix, el de los locutores elegidos en la web."""
        x = idiomas.cargar(self.idioma)
        return x.VOCES.get(_voces(self.datos / "ajustes.json"), x) if hasattr(x, "VOCES") else x

    @property
    def web(self):
        """El de la página, que no cambia con los locutores."""
        return idiomas.cargar(self.idioma)

    def emisora(self, idioma: str) -> "Config":
        """La misma configuración para otra emisora. La inglesa usa la carpeta de datos tal cual; las demás, una propia dentro."""
        return replace(self, idioma=idioma, datos=self.datos if idioma == "en" else self.datos / idioma)

    def emisoras(self) -> list["Config"]:
        return [self.emisora(x) for x in idiomas.TODOS]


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
    for f in fields(Config):
        if f.type is Path and f.name in datos:
            datos[f.name] = Path(datos[f.name])
    return Config(**datos)
