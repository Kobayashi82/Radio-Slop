"""Web pública: página, flujo MP3 y estado (solo lectura)."""
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, StreamingResponse

from . import audio
from .almacen import Almacen
from .config import Config
from .emisor import Emisor

WEB = Path(__file__).parent / "web"
PUBLICO = ("estilo", "fuentes", "voces")  # lo que la web enseña de info


def publica(p: dict) -> dict:
    info = json.loads(p.get("info") or "{}")
    return {"id": p["id"], "tipo": p["tipo"], "titulo": p["titulo"], "duracion": p["duracion"],
            **{k: info[k] for k in PUBLICO if k in info}}


def en_linea(x: dict) -> dict:
    """Una pieza de la línea de tiempo, con los subtítulos referidos a su propio principio ya recortado."""
    info = json.loads(x["pieza"].get("info") or "{}")
    r = x["recorte"]
    return {**publica(x["pieza"]), "emision": x["emision"], "entra": round(x["entra"], 2),
            "inicio": round(x["inicio"], 2), "duracion": round(x["duracion"], 2),
            "subtitulos": [[round(a - r, 2), round(b - r, 2), t, q] for a, b, t, q in info.get("subtitulos", [])]}


def crear(cfg: Config) -> FastAPI:
    almacen = Almacen(cfg.datos)
    emisor = Emisor(almacen, cfg)

    @asynccontextmanager
    async def vida(_app):
        emisor.arrancar(asyncio.get_running_loop())
        yield
        await asyncio.to_thread(emisor.detener)
        almacen.cerrar()

    app = FastAPI(title="Radio Slop", lifespan=vida, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.emisor, app.state.almacen = emisor, almacen

    @app.get("/stream.mp3")
    async def stream(c: str = ""):
        c = c[:40]

        async def mp3():
            # Se entra al empezar a enviar: si el cliente se va antes, no queda un oyente fantasma.
            cola = emisor.entrar(c)
            if cola is None:
                return
            try:
                while (trozo := await cola.get()) is not None:
                    if c and c not in emisor.conexiones:
                        emisor.conexiones[c] = trozo[0]
                    yield trozo[1]
            finally:
                emisor.salir(cola)

        if emisor.oyentes >= cfg.max_oyentes:
            return Response("Aforo completo", status_code=503, headers={"Retry-After": "30"})
        return StreamingResponse(mp3(), media_type="audio/mpeg", headers={
            "Cache-Control": "no-store", "X-Accel-Buffering": "no", "icy-name": "Radio Slop"})

    @app.get("/api/estado")
    def estado(c: str = ""):
        return {
            "pausada": emisor.pausada, "oyentes": emisor.oyentes,
            "base": emisor.conexiones.get(c[:40]),  # instante de la emisión en que empezó a oír este navegador
            "reloj": round(emisor.escritas / audio.SR, 2),
            "linea": [en_linea(x) for x in list(emisor.linea)[-3:]],
            "cola_minutos": round(sum(c["duracion"] for c in almacen.cola()) / 60, 1),
        }

    @app.get("/api/historial")
    def historial():
        return [{**publica(h), "inicio": h["inicio"], "repeticion": bool(h["repeticion"])}
                for h in almacen.historial(30)]

    @app.get("/")
    def portada():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    return app
