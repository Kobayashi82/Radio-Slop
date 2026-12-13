"""La emisión: encadena piezas con fundidos, a tiempo real, y reparte el audio (Opus o MP3) entre los oyentes."""
import asyncio
import collections
import json
import logging
import random
import threading
import time
from pathlib import Path

import numpy as np

from . import audio, ogg, rehacer
from .almacen import Almacen
from .config import Config

log = logging.getLogger("radio.emisor")
BLOQUE = audio.SR // 10
# Mientras la voz habla sobre el principio de una canción, la música va baja; sube cuando la voz ha terminado.
BAJO = 0.2  # unos -14 dB
SUBIDA = int(audio.SR * 0.8)
ADELANTO = 2.0  # segundos que la emisión va por delante, para que el navegador no vaya justo
NUEVA, REPETIDA = -1, -2  # pistas cargadas que aún no han empezado a sonar
# Segundos que se pisan el final de una pieza y el principio de la siguiente (negativo: pausa).
CRUCE = {("cancion", "cancion"): 3.0, ("cancion", "voz"): 2.0, ("voz", "cancion"): 0.6, ("voz", "voz"): -0.4}


def familia(tipo: str) -> str:
    return "cancion" if tipo == "cancion" else "voz"


class Pista:
    """Una pieza cargada en memoria, con el punto por el que va."""

    def __init__(self, pieza: dict, datos: np.ndarray, recorte: float, emision: int, desde: int = 0):
        self.pieza, self.datos, self.emision, self.pos = pieza, datos, emision, desde
        self.recorte = recorte  # segundos de silencio quitados por delante
        self.fundido = 0  # muestras de la cola que se desvanecen
        self.entrada = 0  # muestras del principio que van bajas, por debajo de una voz; luego suben en SUBIDA

    @property
    def quedan(self) -> int:
        return len(self.datos) - self.pos

    def leer(self, n: int) -> np.ndarray:
        trozo = self.datos[self.pos:self.pos + n].copy()
        if self.fundido and len(trozo):
            resto = len(self.datos) - np.arange(self.pos, self.pos + len(trozo))
            trozo *= np.clip(resto / self.fundido, 0, 1).astype(np.float32)[:, None]
        if self.entrada and self.pos < self.entrada + SUBIDA and len(trozo):
            x = (np.arange(self.pos, self.pos + len(trozo)) - self.entrada) / SUBIDA
            trozo *= np.clip(BAJO + (1 - BAJO) * x, BAJO, 1).astype(np.float32)[:, None]
        self.pos += len(trozo)
        if len(trozo) < n:
            trozo = np.concatenate([trozo, np.zeros((n - len(trozo), 2), np.float32)])
        return trozo


class Canal:
    """Un formato de salida: su codificador, lo último enviado y, en Opus, las cabeceras que necesita quien entra."""

    def __init__(self, formato: str, bitrate: int):
        self.formato, self.bitrate = formato, bitrate
        # Un minuto y pico: quien vuelve tras un corte de red sigue donde lo dejó.
        self.reciente: collections.deque[tuple[float, float, bytes]] = collections.deque(maxlen=300)
        self.cabeceras: list[bytes] = []
        self.cod, self.base = None, 0.0  # base: instante de la emisión en que arrancó este codificador

    def abrir(self, base: float = 0.0):
        if self.cod:
            self.cod.kill()
        self.base, self.cod = base, audio.codificador(self.formato, self.bitrate)

    def trozos(self, parar):
        """(instante en que empieza, instante en que acaba, bytes)."""
        cod, leidos, antes, lector, cab = None, 0, 0.0, ogg.Lector(), []
        while not parar.is_set():
            if cod is not self.cod:
                cod, leidos, antes, lector, cab = self.cod, 0, self.base, ogg.Lector(), []
            datos = cod.stdout.read(4096)
            if not datos:
                time.sleep(0.1)  # el codificador ha muerto; _escribir lo repone
                continue
            if self.formato == "mp3":
                ini = self.base + leidos * 8 / (self.bitrate * 1000)
                leidos += len(datos)
                yield ini, ini + len(datos) * 8 / (self.bitrate * 1000), datos
                continue
            for es_cab, granulo, pag in lector.mete(datos):
                if es_cab:
                    cab.append(pag)
                    self.cabeceras = list(cab)
                    continue
                fin = self.base + max(0, granulo) / audio.SR
                yield antes, fin, pag
                antes = fin


COLCHON = 15  # segundos que recibe de golpe quien entra

RUIDO = np.random.default_rng()

class Emisor:
    def __init__(self, almacen: Almacen, cfg: Config):
        self.almacen, self.cfg = almacen, cfg
        self.actual: Pista | None = None
        self.pausada = True
        self._oyentes: set[asyncio.Queue] = set()
        self.canales = {f: Canal(f, b) for f, b in (("opus", cfg.bitrate_opus), ("mp3", cfg.bitrate))}
        # Reloj de la emisión: segundos de audio escritos. Cada trozo codificado tiene su instante,
        # y la web sabe qué oye: el instante de su primer trozo más lo que lleva reproducido.
        self.escritas = 0
        self.linea: collections.deque[dict] = collections.deque(maxlen=8)
        self.conexiones: dict[str, float] = {}
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._hay_oyentes = threading.Event()
        # Recién arrancada y sin nadie, espera ya en pausa.
        self._sin_oyentes_desde = time.monotonic() - cfg.pausa_sin_oyentes - 1
        self._presente_hasta = 0.0  # alguien en la web escuchando una repetición: cuenta como oyente
        self._salto = threading.Event()  # el oyente ha pedido pasar a lo siguiente
        self.saltada: float | None = None  # instante de la emisión en que empieza lo siguiente, tras el último salto
        self._hilos: list[threading.Thread] = []
        self._bucle: asyncio.AbstractEventLoop | None = None

    # -- Oyentes (desde el bucle de asyncio)
    @property
    def oyentes(self) -> int:
        return len(self._oyentes)

    def entrar(self, cliente: str = "", formato: str = "mp3", desde: float | None = None) -> asyncio.Queue | None:
        """Quien entra recibe de golpe los últimos segundos, para tener colchón; quien vuelve (desde), lo que se perdió."""
        cola: asyncio.Queue = asyncio.Queue(maxsize=800)
        with self._lock:
            if len(self._oyentes) >= self.cfg.max_oyentes:
                return None
            reciente = self.canales[formato].reciente
            ultimo = reciente[-1][1] if reciente else 0.0
            # Si no cuadra (el servidor se ha reiniciado), se entra como nuevo.
            if desde is None or not reciente or desde > ultimo + 2:
                desde = ultimo - COLCHON
            for t in reciente:
                if t[1] > desde:
                    cola.put_nowait(t)
            cola.cliente, cola.formato = cliente, formato
            self._oyentes.add(cola)
            self._hay_oyentes.set()
        return cola

    def saltar(self) -> bool:
        """Pasa a lo siguiente. Lo hace el hilo de la emisión; luego dice en saltada desde qué instante suena."""
        if self.pausada or self.actual is None:
            return False
        self.saltada = None
        self._salto.set()
        return True

    def presente(self, segundos: float = 25):
        """Quien escucha una repetición en la web sigue con la emisora: que no se pare por él."""
        self._presente_hasta = time.monotonic() + segundos
        self._hay_oyentes.set()

    def salir(self, cola: asyncio.Queue):
        with self._lock:
            self._oyentes.discard(cola)
            self.conexiones.pop(cola.cliente, None)
            self._si_no_queda_nadie()

    def _si_no_queda_nadie(self):
        if not self._oyentes:
            self._sin_oyentes_desde = max(time.monotonic(), self._presente_hasta)
            if time.monotonic() >= self._presente_hasta:
                self._hay_oyentes.clear()

    def _repartir(self, formato: str, datos: tuple[float, float, bytes]):
        with self._lock:
            if self.pausada:
                return
            self.canales[formato].reciente.append(datos)
            lentos = []
            for c in self._oyentes:
                if c.formato != formato:
                    continue
                try:
                    c.put_nowait(datos)
                except asyncio.QueueFull:
                    lentos.append(c)
            for c in lentos:  # se vacía para que quepa el aviso de cierre; el navegador volverá a conectar
                self._oyentes.discard(c)
                while not c.empty():
                    c.get_nowait()
                c.put_nowait(None)
            if lentos:
                self._si_no_queda_nadie()

    # -- Vida
    def arrancar(self, bucle: asyncio.AbstractEventLoop):
        self._bucle = bucle
        for c in self.canales.values():
            c.abrir()
            threading.Thread(target=self._leer, args=(c,), name=f"leer {c.formato}", daemon=True).start()
        h = threading.Thread(target=self._emitir, name="emitir", daemon=True)
        h.start()
        self._hilos.append(h)

    def detener(self):
        self._parar.set()
        self._hay_oyentes.set()
        for h in self._hilos:
            h.join(timeout=5)
        self._guardar()
        for c in self.canales.values():
            if c.cod:
                c.cod.kill()

    def _guardar(self):
        if p := self.actual:
            self.almacen.posicion(p.emision, p.pos / audio.SR)

    def _leer(self, canal: Canal):
        while not self._parar.is_set():
            try:
                for t in canal.trozos(self._parar):
                    try:
                        self._bucle.call_soon_threadsafe(self._repartir, canal.formato, t)
                    except RuntimeError:  # el bucle ya se ha cerrado
                        return
            except ValueError as e:
                log.error("%s: %s; arranco otro codificador", canal.formato, e)
                canal.abrir(self.escritas / audio.SR)

    def _escribir(self, pcm: bytes):
        for c in self.canales.values():
            try:
                c.cod.stdin.write(pcm)
            except OSError:
                if self._parar.is_set():
                    return
                log.error("El codificador %s se ha cerrado; arranco otro", c.formato)
                c.abrir((self.escritas + len(pcm) // 4) / audio.SR)
        self.escritas += len(pcm) // 4

    # -- Emisión
    def _cargar(self) -> Pista | None:
        while not self._parar.is_set():
            if p := self._cuna():
                return p
            sig = self.almacen.siguiente(self.cfg.sin_repetir)
            # Sin cola: antes que repetir, una de las carpetas del oyente.
            if (not sig or sig[1]) and self._relleno():
                continue
            if not sig:
                return None
            pieza, rep = sig
            try:
                datos, recorte = audio.decodificar(self.almacen.ruta_audio(pieza), pieza["ganancia"])
                if len(datos) < audio.SR // 2:
                    raise ValueError("audio vacío")
            except Exception:
                log.exception("No se puede emitir «%s»; la descarto", pieza["titulo"])
                self.almacen.descartar(pieza["id"])
                continue
            return Pista(pieza, datos, recorte, REPETIDA if rep else NUEVA)
        return None

    def _relleno(self) -> bool:
        """Pone en la cola una canción de la biblioteca que no haya sonado hace poco. Dice si lo ha hecho."""
        from . import ajustes, reales

        try:
            carpetas = ajustes.leer(self.cfg)["carpetas"]
            if not carpetas:
                return False
            gustan, no = self.almacen.votadas()
            c = reales.elegir_de_biblioteca(reales.Biblioteca(self.cfg).actualizar(carpetas), self.almacen.claves_recientes(),
                                            random.Random(), gustan=set(gustan), no=no)
            if not c:
                return False
            ruta = Path(c["ruta"])
            dur, gan = audio.medir(ruta, "cancion")
            hecha = reales.letra_hecha(self.cfg, c["sha"])
            letra = reales.texto_de(hecha)
            self.almacen.anadir(ruta, "cancion", c["title"], dur, gan, {
                "subtitulos": reales.subtitulos(hecha), "letra": "" if letra == "[Instrumental]" else letra, "estilo": c["genre"],
                "genero": "@real", "artista": c["artist"], "fuente": "biblioteca", "clave": c["sha"], "relleno": True})
            log.info("Cola vacía: de relleno, %s - %s", c["artist"], c["title"])
            return True
        except Exception:
            log.exception("No se puede poner una canción de relleno")
            return False

    def _cuna(self) -> Pista | None:
        """Una coletilla detrás de una canción, de vez en cuando."""
        if not self.actual or self.actual.pieza["tipo"] != "cancion":
            return None
        pieza = None
        try:
            if not (pieza := self.almacen.cuna(self.cfg.piezas_entre_cunas)):
                return None
            return Pista(pieza, *audio.decodificar(self.almacen.ruta_audio(pieza), pieza["ganancia"]), NUEVA)
        except Exception:
            log.exception("No se puede emitir la coletilla %s", pieza and pieza["id"])
            if pieza:
                self.almacen.descartar(pieza["id"])
            return None

    def _estrenar(self, p: Pista):
        if p.emision < 0:
            p.emision = self.almacen.empezar(p.pieza, p.emision == REPETIDA)
        self.actual = p
        self.linea.append({"pieza": p.pieza, "emision": p.emision, "recorte": p.recorte, "entra": self.escritas / audio.SR,
                           "inicio": (self.escritas - p.pos) / audio.SR, "duracion": len(p.datos) / audio.SR})
        log.info("Suena: [%s] %s (desde %.0f s)", p.pieza["tipo"], p.pieza["titulo"], p.pos / audio.SR)

    def _retomar(self) -> Pista | None:
        pend = self.almacen.pendiente()
        if not pend:
            return None
        pieza, emision, seg = pend
        try:
            datos, recorte = audio.decodificar(self.almacen.ruta_audio(pieza), pieza["ganancia"])
        except Exception:
            log.exception("No se puede retomar «%s»", pieza["titulo"])
            self.almacen.terminar(emision)
            return None
        # Una canción sigue casi donde estaba; una locución empieza de nuevo para no cortar la frase.
        desde = int(max(0.0, seg - 2) * audio.SR) if pieza["tipo"] == "cancion" else 0
        if desde and len(datos) - desde < audio.SR * 5:
            self.almacen.terminar(emision)
            return None
        if desde:
            n = min(audio.SR, len(datos) - desde)
            datos = datos.copy()
            datos[desde:desde + n] *= np.linspace(0, 1, n, dtype=np.float32)[:, None]
        return Pista(pieza, datos, recorte, emision, desde)

    def _emitir(self):
        while not self._parar.is_set():
            try:
                self._bucle_emision()
            except Exception:
                log.exception("Fallo en la emisión; sigo con lo siguiente")
                time.sleep(1)

    def _esperar_oyentes(self) -> bool:
        """Con nadie escuchando, se queda quieta donde está. Dice si ha estado en pausa."""
        # Si alguien está hablando, se le deja acabar.
        p = self.actual
        hablando = p is not None and not self.pausada and familia(p.pieza["tipo"]) == "voz" and p.quedan > 0
        if self.oyentes or hablando or time.monotonic() < self._presente_hasta or time.monotonic() - self._sin_oyentes_desde <= self.cfg.pausa_sin_oyentes:
            self.pausada = False
            return False
        self._guardar()
        with self._lock:
            self.pausada = True
            for c in self.canales.values():
                c.reciente.clear()
        self._hay_oyentes.wait()
        self.pausada = False
        return True

    @staticmethod
    def _cruce(a: Pista, b: Pista) -> float:
        cruce = CRUCE[familia(a.pieza["tipo"]), familia(b.pieza["tipo"])]
        if familia(a.pieza["tipo"]) == "voz" and b.pieza["tipo"] == "cancion":
            # La voz acaba sobre la introducción (hasta 3 s), pero nunca sobre el primer verso: deja 1,5 s antes de que
            # se cante y, si la canción canta desde el principio, hace una pausa.
            subs = json.loads(b.pieza.get("info") or "{}").get("subtitulos") or []
            if subs:
                cruce = max(-1.0, min(3.0, subs[0][0] - b.recorte - 1.5))
        return cruce

    def _bucle_emision(self):
        saliente: Pista | None = None
        proxima: Pista | None = None
        cargando: threading.Thread | None = None
        caja: list[Pista | None] = []
        pausa = 0  # muestras de silencio entre dos voces
        adelanto, salto = 0, 0.0  # trozos por escribir de golpe tras un salto, e instante en que empieza lo siguiente
        avisado = False
        solo = False  # el salto no lo ha pedido nadie en la web: sin escribir nada de golpe, que nadie va a volver a entrar
        if self.actual is None and (p := self._retomar()):
            self._estrenar(p)
        guardado = time.monotonic()
        reloj = guardado - ADELANTO
        while not self._parar.is_set():
            if self._esperar_oyentes():
                reloj = time.monotonic() - ADELANTO
                guardado = 0.0  # tras la pausa puede haber una cola nueva esperando
                continue

            # La siguiente se va cargando en otro hilo, con tiempo de sobra.
            act = self.actual
            if proxima is None and cargando is None and (act is None or act.quedan < audio.SR * 20 or self._salto.is_set()):
                caja = []
                cargando = threading.Thread(target=lambda c=caja: c.append(self._cargar()), daemon=True)
                cargando.start()
            if cargando and not cargando.is_alive():
                proxima, cargando = (caja[0] if caja else None), None
                if proxima is None and act is None and not avisado:
                    log.warning("No hay nada que emitir: cola vacía y sin canciones que repetir")
                    avisado = True
                elif proxima:
                    avisado = False

            if self._salto.is_set() and act is None:
                self._salto.clear()  # no hay nada que saltar
            elif self._salto.is_set() and proxima is not None:
                # Se apaga en un momento y entra la siguiente. Quien escucha va COLCHON segundos por detrás: se escribe de
                # golpe ese rato de la siguiente, y al volver a entrar (la web y la app lo hacen solas) la oye ya.
                f = min(act.quedan, audio.SR // 3)
                act.datos, act.fundido, act.entrada = act.datos[:act.pos + f], f, 0
                saliente, pausa = act, 0
                self._estrenar(proxima)
                act, proxima = proxima, None
                self._salto.clear()
                if not solo:
                    adelanto, salto = int(COLCHON / 0.1), self.escritas / audio.SR
                log.info("Salto a la cola nueva" if solo else "Saltada por el oyente")
                solo = False
            if act is not None and act.quedan == 0:
                self.almacen.terminar(act.emision)
                self.actual = act = None
            if act is None:
                if proxima is not None and pausa <= 0:
                    self._estrenar(proxima)
                    act, proxima = proxima, None
            elif proxima is not None:
                cruce = self._cruce(act, proxima)
                if cruce < 0:
                    if act.quedan <= BLOQUE:
                        pausa = int(-cruce * audio.SR)
                elif act.quedan <= int(cruce * audio.SR):
                    if familia(act.pieza["tipo"]) == "cancion":
                        act.fundido = act.quedan
                    elif familia(proxima.pieza["tipo"]) == "cancion":
                        proxima.entrada = act.quedan
                    saliente = act
                    self._estrenar(proxima)  # da por terminada la anterior
                    act, proxima = proxima, None

            # Sin nada que sonar, un ruido inaudible (-80 dB): el silencio puro en Opus ocupa tan poco que el navegador
            # tarda minutos en reunir lo que necesita para empezar, y luego va con todo ese retraso.
            mezcla = act.leer(BLOQUE) if act else (RUIDO.standard_normal((BLOQUE, 2)) * 1e-4).astype(np.float32)
            if not act and pausa > 0:
                pausa -= BLOQUE
            if saliente:
                mezcla += saliente.leer(BLOQUE)
                if saliente.quedan == 0:
                    saliente = None
            self._escribir((np.clip(mezcla, -1, 1) * 32767).astype("<i2").tobytes())

            if time.monotonic() - guardado > 5:
                self._guardar()
                guardado = time.monotonic()
                if proxima is not None and proxima.emision == NUEVA and self.almacen.descartada(proxima.pieza["id"]):
                    proxima = None  # la quitaron de la cola (rehacer.py) con ella ya cargada
                if rehacer.toca_saltar(self.cfg.datos):  # lo cargado es de la cola de antes: que vuelva a mirar
                    proxima, cargando = None, None
                    solo = act is not None and not self._salto.is_set()
                    if solo:
                        self._salto.set()
            if adelanto:  # tras un salto: estos trozos van de golpe, sin esperar al reloj
                adelanto -= 1
                if not adelanto:
                    self.saltada = salto
                continue
            reloj += 0.1
            espera = reloj - time.monotonic()
            if espera > 0:
                self._parar.wait(espera)
            elif espera < -2 - ADELANTO:  # el PC ha estado suspendido o muy cargado: no correr para recuperar
                reloj = time.monotonic() - ADELANTO
