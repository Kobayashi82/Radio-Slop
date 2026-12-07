"""Web pública de todas las emisoras: página, audio y estado. El parámetro «l» dice cuál; sin él, la inglesa."""
import asyncio
import ipaddress
import json
import logging
import sqlite3
import statistics
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from . import ajustes, audio, casa, idiomas, ogg, reales
from .almacen import Almacen, slug
from .config import Config
from .emisor import Emisor
from .peticiones import Peticiones, Rechazo
from .programador import GENEROS

log = logging.getLogger("radio.servidor")

WEB = Path(__file__).parent / "web"
PUBLICO = ("estilo", "fuentes", "voces")  # lo que la web enseña de info


def origen(p: dict, info: dict) -> str:
    """De dónde sale una canción: ai (ACE), yt (YouTube) o lib (carpetas del oyente). Vacío si no es canción."""
    if p["tipo"] != "cancion":
        return ""
    return {"youtube": "yt", "biblioteca": "lib"}.get(info.get("fuente", ""), "ai")


def publica(p: dict) -> dict:
    info = json.loads(p.get("info") or "{}")
    titulo = f"{p['titulo']} · {info['artista']}" if info.get("artista") else p["titulo"]  # las reales, con su artista
    return {"id": p["id"], "tipo": p["tipo"], "titulo": titulo, "duracion": p["duracion"], "origen": origen(p, info),
            **{k: info[k] for k in PUBLICO if k in info}}


def en_linea(x: dict) -> dict:
    """Una pieza de la línea de tiempo, con los subtítulos referidos a su propio principio ya recortado."""
    info = json.loads(x["pieza"].get("info") or "{}")
    r = x["recorte"]
    return {**publica(x["pieza"]), "emision": x["emision"], "entra": round(x["entra"], 2),
            "inicio": round(x["inicio"], 2), "duracion": round(x["duracion"], 2),
            "subtitulos": [[round(a - r, 2), round(b - r, 2), t, q] for a, b, t, q in info.get("subtitulos", [])]}


class Emisora:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.almacen = Almacen(cfg.datos)
        self.emisor = Emisor(self.almacen, cfg)
        self.peticiones = Peticiones(cfg.datos)



def llegada(cola: list[dict], tipo: str, queda: float, lista: float) -> float:
    """Segundos hasta que suene algo que estará listo dentro de «lista»: como almacen.hueco, detrás de la canción que
    suene entonces si le queda más de 45 s; si no, detrás de la siguiente canción de la cola."""
    tramos, t = [(tipo, queda)], queda  # (tipo, cuándo acaba)
    for p in cola:
        t += p["duracion"]
        tramos.append((p["tipo"], t))
    for k, (tp, fin) in enumerate(tramos):
        if fin <= lista:
            continue
        if tp == "cancion" and fin - lista > 45:
            return fin
        return next((f for tp2, f in tramos[k + 1:] if tp2 == "cancion"), tramos[-1][1])
    return lista


def crear(cfg: Config) -> FastAPI:
    todas = {x.idioma: Emisora(x) for x in cfg.emisoras()}

    def de(l: str) -> Emisora:
        return todas.get(l) or todas.get("mix") or todas["en"]  # sin elegir, Mix

    @asynccontextmanager
    async def vida(_app):
        for e in todas.values():
            e.emisor.arrancar(asyncio.get_running_loop())
        yield
        await asyncio.gather(*(asyncio.to_thread(e.emisor.detener) for e in todas.values()))
        for e in todas.values():
            e.peticiones.cerrar()
            e.almacen.cerrar()

    app = FastAPI(title="Radio Slop", lifespan=vida, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.emisoras = todas

    def emitir(c: str, formato: str, l: str, desde: float | None = None, absoluto: bool = False):
        c, emisor = c[:40], de(l).emisor

        async def flujo():
            # Se entra al empezar a enviar: si el cliente se va antes, no queda un oyente fantasma.
            cola = emisor.entrar(c, formato, desde)
            if cola is None:
                return
            base, numero = None, 0
            try:
                while (trozo := await cola.get()) is not None:
                    ini, fin, datos = trozo
                    if base is None:
                        base = ini
                        if c:
                            emisor.conexiones[c] = ini
                        if formato == "opus":
                            for numero, cab in enumerate(emisor.canales["opus"].cabeceras):
                                yield ogg.rehacer(cab, numero, 0)
                    if formato == "opus":
                        # Para cada oyente, su emisión empieza en el segundo cero; la app pide el instante real, para empalmar.
                        numero += 1
                        datos = ogg.rehacer(datos, numero, round((fin if absoluto else fin - base) * audio.SR))
                    yield datos
            finally:
                emisor.salir(cola)

        if emisor.oyentes >= cfg.max_oyentes:
            return Response("Full house", status_code=503, headers={"Retry-After": "30"})
        return StreamingResponse(flujo(), media_type="audio/ogg" if formato == "opus" else "audio/mpeg", headers={
            "Cache-Control": "no-store", "X-Accel-Buffering": "no", "icy-name": "Radio Slop"})

    @app.get("/stream.mp3")
    async def stream_mp3(c: str = "", l: str = ""):
        return emitir(c, "mp3", l)

    @app.get("/stream.opus")
    async def stream_opus(c: str = "", l: str = "", desde: float | None = None, abs: int = 0):
        return emitir(c, "opus", l, desde, bool(abs))

    @app.get("/api/estado")
    def estado(c: str = "", l: str = ""):
        emisor, almacen = de(l).emisor, de(l).almacen
        return {
            "pausada": emisor.pausada, "vacia": emisor.actual is None and not almacen.cola(),
            "base": emisor.conexiones.get(c[:40]),  # instante de la emisión en que empezó a oír este navegador
            "reloj": round(emisor.escritas / audio.SR, 2),
            "linea": [{**en_linea(x), "voto": almacen.voto(x["pieza"]["id"])} for x in list(emisor.linea)[-3:]],
            "cola_minutos": round(sum(c["duracion"] for c in almacen.cola()) / 60, 1),
        }

    @app.get("/api/cola")
    def cola(l: str = ""):
        """Lo que viene y lo que se está preparando."""
        e = de(l)
        haciendo = []
        try:
            db = sqlite3.connect(f"file:{e.cfg.datos / 'radio.db'}?mode=ro", uri=True, timeout=2)
            for bid, estado, plan, guion in db.execute("SELECT id, estado, plan, guion FROM bloques WHERE estado IN "
                                                  "('planeado','escrito','musicado','locutado') ORDER BY n"):
                plan, guion = json.loads(plan), json.loads(guion)
                if guion.get("republicar") and not e.almacen.en_cola(f"{bid}-charla"):  # se rehacía, pero ya ha sonado
                    continue
                tema = (plan.get("noticia") or {}).get("titulo") or plan.get("asunto") or (plan.get("peticion") or {}).get("tema", "")
                canciones = [{"titulo": c["titulo"] + (f" · {c['artista']}" if c.get("artista") else ""),
                              "origen": {"youtube": "yt", "biblioteca": "lib"}.get((c.get("fuente") or {}).get("tipo", ""), "ai")}
                             for c in guion.get("canciones", [])]
                haciendo.append({"estado": estado, "molde": plan["molde"], "tema": tema, "canciones": canciones,
                                 "peticion": plan["molde"] == "peticion"})
            db.close()
        except sqlite3.Error:
            pass
        esperan = [{"tema": p["tema"], "apodo": p["apodo"]} for p in e.peticiones.lista() if p["estado"] in ("pendiente", "aprobada")]
        return {"cola": [publica(p) for p in e.almacen.cola()], "haciendo": haciendo, "peticiones": esperan}

    @app.get("/api/historial")
    def historial(l: str = ""):
        return [{**publica(h), "inicio": h["inicio"], "repeticion": bool(h["repeticion"]), "pagina": h["estado"] in ("emitida", "archivada")}
                for h in de(l).almacen.historial(30)]

    @app.get("/api/generos")
    def generos(l: str = ""):
        return sorted(({"id": g["nombre"], "nombre": ajustes.mayuscula(ajustes.nombre(de(l).cfg, g["nombre"], True))} for g in GENEROS), key=lambda x: x["nombre"])

    def ip_de(r: Request) -> str:
        ip = r.client.host if r.client else "?"
        if ip in cfg.proxies and (cadena := r.headers.get("x-forwarded-for")):
            ip = cadena.split(",")[-1].strip()  # la que añade nuestro proxy; las demás las puede inventar el cliente
        return ip

    def por_proxy(r: Request) -> bool:
        """Ha entrado desde fuera por nuestro proxy, que ya ha comprobado quién es."""
        return cfg.proxy_con_acceso and bool(r.client) and r.client.host in cfg.proxies and bool(r.headers.get("x-forwarded-for"))

    def de_casa(r: Request) -> bool:
        if por_proxy(r):
            return True
        try:
            return ipaddress.ip_address(ip_de(r)).is_private
        except ValueError:
            return False

    async def cuerpo_json(r: Request) -> dict:
        # Exigir JSON impide que otra web la mande por el visitante sin que se note.
        if not r.headers.get("content-type", "").startswith("application/json"):
            raise HTTPException(415)
        cuerpo = b""
        async for trozo in r.stream():
            cuerpo += trozo
            if len(cuerpo) > 2048:
                raise HTTPException(413)
        try:
            d = json.loads(cuerpo)
            if not isinstance(d, dict):
                raise ValueError
        except ValueError:
            raise HTTPException(400) from None
        return d

    @app.post("/api/voto")
    async def voto(r: Request):
        if not de_casa(r):
            raise HTTPException(403)
        d = await cuerpo_json(r)
        if type(d.get("valor")) is not int or not any(e.almacen.votar(str(d.get("id")), d["valor"]) for e in todas.values()):
            raise HTTPException(400)
        if d["valor"] > 0:
            asyncio.get_running_loop().run_in_executor(None, descubierta, str(d.get("id")))
        return {"ok": True}

    def descubierta(pid: str):
        """Lo de YouTube que gusta se queda: a la primera carpeta de música, en Descubiertas."""
        for e in todas.values():
            p = e.almacen.emitida(pid) or next((x for x in e.almacen.cola() if x["id"] == pid), None)
            if not p:
                continue
            info = json.loads(p["info"])
            carpetas = ajustes.leer(e.cfg).get("carpetas") if getattr(e.cfg.web, "MUSICA_REAL", False) else None
            if info.get("fuente") == "youtube" and carpetas and p["estado"] != "archivada":
                try:
                    reales.guardar_descubierta(e.almacen.ruta_audio(p), Path(carpetas[0]) / "Descubiertas", info.get("artista", ""),
                                               p["titulo"], info.get("subtitulos", []))
                except Exception as ex:
                    log.warning("No se ha podido guardar «%s»: %r", p["titulo"], ex)
            return

    @app.get("/api/radio")
    def quien_soy(r: Request, reto: str = ""):
        """Para la app. La clave solo se da por el camino cifrado y con acceso; en casa, la radio demuestra que la tiene."""
        if por_proxy(r):
            return {"radio": "Radio Slop", "clave": casa.secreto(cfg.datos), "casa": casa.direcciones(cfg.puerto, cfg.direcciones_casa)}
        return {"radio": "Radio Slop", "prueba": casa.prueba(cfg.datos, reto[:64]) if len(reto) >= 16 else ""}

    @app.get("/api/app")
    def version_app():
        try:
            return json.loads((cfg.datos / "app/RadioSlop.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise HTTPException(404) from None

    @app.get("/app.apk")
    def apk():
        f = cfg.datos / "app/RadioSlop.apk"
        if not f.exists():
            raise HTTPException(404)
        return FileResponse(f, media_type="application/vnd.android.package-archive", filename="RadioSlop.apk")

    @app.get("/api/ajustes")
    def ajustes_ver(r: Request, l: str = ""):
        casa = de_casa(r)
        return {**ajustes.para_web(de(l).cfg), "editable": casa, "ocupado": sum(e.almacen.ocupado() for e in todas.values()) if casa else 0}

    @app.post("/api/ajustes")
    async def ajustes_poner(r: Request, l: str = ""):
        if not de_casa(r):
            raise HTTPException(403)
        try:
            nuevo = ajustes.guardar(de(l).cfg, await cuerpo_json(r))
            for e in todas.values():
                ajustes.poner_tope(e.cfg, nuevo["tope_gb"])
        except ValueError:
            raise HTTPException(400) from None
        return ajustes.para_web(de(l).cfg)

    @app.post("/api/peticion")
    async def peticion(r: Request, l: str = ""):
        d, ip = await cuerpo_json(r), ip_de(r)
        try:
            pid = await asyncio.to_thread(de(l).peticiones.nueva, ip, d.get("tema", ""), d.get("genero", ""), d.get("apodo", ""))
        except Rechazo as e:
            return JSONResponse({"error": de(l).cfg.i.RECHAZOS[str(e)]}, status_code=400)
        return {"ok": True, "id": pid}

    @app.get("/api/peticion/mia")
    def la_mia(r: Request, l: str = ""):
        """La última petición de quien pregunta (por su dirección): la web la sigue aunque se haya enviado desde otra página."""
        if (pid := de(l).peticiones.de(ip_de(r))) is None:
            raise HTTPException(404)
        return {"id": pid}

    @app.get("/api/peticion/{pid}")
    def como_va(pid: int, l: str = ""):
        # Solo en qué punto está: lo que escribió cada cual no se enseña.
        emisor, almacen, peticiones = de(l).emisor, de(l).almacen, de(l).peticiones
        e = peticiones.estado(pid)
        if not e:
            raise HTTPException(404)
        ahora = next(iter(list(emisor.linea)[-1:]), None)
        queda = max(0.0, ahora["inicio"] + ahora["duracion"] - emisor.escritas / audio.SR) if ahora else 0.0
        # Lo que aún no está hecho: lo que suelen tardar las últimas, menos lo que lleva, más las de delante. Cuando esté
        # hecha no suena enseguida: se cuela detrás de una canción, así que se mira la cola tal como irá sonando.
        prod = produccion(de(l))
        tipo = ahora["pieza"]["tipo"] if ahora else ""
        falta = lambda delante: round(llegada(almacen.cola(), tipo, queda, max(60.0, prod - (time.time() - e["creada"])) + delante * prod) / 60)  # noqa: E731
        if e["estado"] in ("pendiente", "aprobada"):
            return {"estado": e["estado"], "delante": e["delante"], "minutos": falta(e["delante"])}
        if e["estado"] != "usada":
            return {"estado": e["estado"]}
        bloque = almacen.bloque_de_peticion(pid)
        yo = f"{bloque}-charla"
        if ahora and ahora["pieza"]["id"] == yo:
            return {"estado": "sonando"}
        espera = queda
        for i, p in enumerate(almacen.cola()):
            if p["id"] == yo:
                return {"estado": "en cola", "bloques": i, "minutos": round(espera / 60)}
            espera += p["duracion"]
        if almacen.emitida(yo):
            return {"estado": "sonada"}
        return {"estado": "preparando", "bloques": almacen.hueco()[0], "minutos": falta(0)}

    def produccion(e) -> float:
        """Lo que suele tardar una petición en estar en la cola (la mediana de las últimas), en segundos."""
        t = []
        for p in e.peticiones.usadas():
            b = e.almacen.bloque_de_peticion(p["id"])
            if b and (x := e.almacen.pieza(f"{b}-charla")):
                t.append(x["creada"] - p["creada"])
        return statistics.median(t) if t else 360.0

    # Solo lo que ya ha sonado: lo que está en cola no se puede oír antes.
    def ya_emitida(pid: str) -> tuple[dict, Emisora]:
        for e in todas.values():
            if p := e.almacen.emitida(pid):
                return p, e
        raise HTTPException(404)

    @app.get("/api/pieza/{pid}")
    def pieza(pid: str):
        p, e = ya_emitida(pid)
        info = json.loads(p["info"])
        return {**publica(p), "idioma": e.cfg.idioma, "audio": p["estado"] == "emitida", "letra": info.get("letra", ""), "genero": ajustes.nombre(e.cfg, info.get("genero", ""), True),
                "subtitulos": info.get("subtitulos", []), "voto": e.almacen.voto(p["id"])}

    @app.post("/api/presente")
    def presente(l: str = ""):
        """La web escucha una repetición: la emisora sigue como si la oyera."""
        de(l).emisor.presente()
        return {"ok": True}

    @app.get("/audio/{pid}")
    def archivo(pid: str, descargar: bool = False):
        p, e = ya_emitida(pid)
        ruta = e.almacen.ruta_audio(p)
        if not ruta.exists():
            raise HTTPException(404)
        tipo = {".mp3": "audio/mpeg", ".wav": "audio/wav"}.get(ruta.suffix, "application/octet-stream")
        nombre = f"radio-slop_{slug(p['titulo'])}{ruta.suffix}"
        return FileResponse(ruta, media_type=tipo, filename=nombre,
                            content_disposition_type="attachment" if descargar else "inline")

    @app.get("/p/{pid}")
    def pagina(pid: str):
        """Una pieza ya emitida: la página de siempre, que la pone en el reproductor (modo repetición)."""
        ya_emitida(pid)
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/icono.png")
    def icono():
        return FileResponse(WEB / "icono.png", headers={"Cache-Control": "max-age=86400"})

    @app.get("/")
    @app.get("/en")
    @app.get("/es")
    @app.get("/mix")
    def portada():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def crear_admin(cfg: Config) -> FastAPI:
    """Aprobar peticiones. Sin contraseña: solo escucha en este PC."""
    todas = {x.idioma: Peticiones(x.datos) for x in cfg.emisoras() if x.datos.mkdir(parents=True, exist_ok=True) is None}
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    buenos = {f"{h}:{cfg.puerto_admin}" for h in ("127.0.0.1", "localhost", cfg.host_admin)}

    @app.middleware("http")
    async def solo_aqui(r: Request, sigue):
        # Que una web cualquiera no pueda usar el navegador para llegar aquí.
        if r.headers.get("host") not in buenos or (r.method != "GET" and r.headers.get("x-radio") != "1"):
            return Response(status_code=403)
        return await sigue(r)

    @app.get("/")
    def pagina():
        return FileResponse(WEB / "admin.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/peticiones")
    def lista():
        return sorted(({**p, "idioma": l} for l, x in todas.items() for p in x.lista()), key=lambda p: -p["creada"])

    @app.post("/api/peticiones/{pid}")
    async def poner(pid: int, r: Request, l: str = "en"):
        estado = (await r.json()).get("estado")
        if estado not in ("aprobada", "rechazada") or l not in idiomas.TODOS or not todas[l].poner(pid, estado):
            raise HTTPException(400)
        return {"ok": True}

    return app
