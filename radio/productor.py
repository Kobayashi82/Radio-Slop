"""Llena la cola: escribe, pone música y locuta bloques, por turnos en la GPU.

Cada bloque avanza por estados (planeado → escrito → musicado → locutado → publicado) y cada paso queda en disco: si se
para, al volver sigue por donde iba.
"""
import json
import logging
import random
import shutil
import sqlite3
import threading
import time
import uuid

from . import ajustes, audio, coletillas, enciclopedia, guionista, noticias, programador
from .almacen import Almacen
from .config import Config
from .peticiones import Peticiones
from .procesos import ejecutar, servidor

log = logging.getLogger("radio.productor")
ESQUEMA = """
CREATE TABLE IF NOT EXISTS bloques (
  n INTEGER PRIMARY KEY, id TEXT NOT NULL, estado TEXT NOT NULL, plan TEXT NOT NULL, guion TEXT NOT NULL DEFAULT '{}',
  creado REAL NOT NULL, fallo TEXT);
CREATE TABLE IF NOT EXISTS noticias (
  url TEXT PRIMARY KEY, titulo TEXT NOT NULL, usada REAL NOT NULL);
"""


class Productor:
    def __init__(self, cfg: Config, parar: threading.Event | None = None):
        self.cfg, self.parar = cfg, parar or threading.Event()
        self.alm = Almacen(cfg.datos)
        self.db = sqlite3.connect(cfg.datos / "radio.db", timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(ESQUEMA)
        self.peticiones = Peticiones(cfg.datos)
        self.azar = random.Random()
        self.temas: list[str] = []  # ideas inventadas para este lote; vacías, se usan las de la lista
        self.vivos: list[str] = []  # lo mismo, para las canciones movidas
        self.debates: list[str] = []
        self.taller = cfg.datos / "taller"
        self.urgente = False  # haciendo solo peticiones; lo demás espera
        self.cortada = False  # la fase se ha dejado a medias porque ha llegado una petición
        self.con_molde = False

    # -- Bloques en la base de datos
    def _bloques(self, sql: str, *args) -> list[dict]:
        return [{**dict(f), "plan": json.loads(f["plan"]), "guion": json.loads(f["guion"])}
                for f in self.db.execute(f"SELECT * FROM bloques {sql}", args)]

    def _en(self, *estados) -> list[dict]:
        return self._bloques(f"WHERE estado IN ({','.join('?' * len(estados))}) ORDER BY n", *estados)

    def _turno(self, estado: str) -> list[dict]:
        """Los bloques de los que se ocupa ahora cada fase."""
        return [b for b in self._en(estado) if not self.urgente or b["plan"]["molde"] == "peticion"]

    def _hay_prisa(self) -> bool:
        """Ha llegado una petición mientras se hacía otra cosa."""
        return not self.urgente and not self.con_molde and self.peticiones.siguiente() is not None

    def _trabajar(self, trabajos: list[dict], f, *args):
        """Lanza un trabajo en la GPU; si llega una petición, se le pide que pare al acabar lo que tiene entre manos."""
        alto = f.with_suffix(".alto")
        f.parent.mkdir(parents=True, exist_ok=True)
        alto.unlink(missing_ok=True)
        f.write_text(json.dumps(trabajos, ensure_ascii=False), encoding="utf-8")

        def vigilar():
            if not alto.exists() and self._hay_prisa():
                alto.touch()
        try:
            ejecutar(*args, vigilar=vigilar)
        except TimeoutError as e:
            log.warning("%s", e)
        finally:
            self.cortada = alto.exists()
            alto.unlink(missing_ok=True)

    def _guarda(self, b: dict, estado: str, fallo: str | None = None):
        b["estado"] = estado
        self.db.execute("UPDATE bloques SET estado=?, plan=?, guion=?, fallo=? WHERE n=?", (
            estado, json.dumps(b["plan"], ensure_ascii=False), json.dumps(b["guion"], ensure_ascii=False), fallo, b["n"]))

    def _falla(self, b: dict, motivo: str):
        log.warning("Bloque %s descartado: %s", b["id"], motivo)
        self._guarda(b, "fallido", motivo)
        if pet := b["plan"].get("peticion"):
            self.peticiones.fallida(pet["id"])

    def _planear(self, candidatas, molde=None) -> dict:
        pasado = [b["plan"] for b in self._bloques("WHERE estado<>'fallido' ORDER BY n DESC LIMIT 30")]
        pet = self.peticiones.siguiente() if self.urgente else None
        if pet:
            self.peticiones.poner(pet["id"], "usada")
            pet = {k: pet[k] for k in ("id", "tema", "genero", "apodo")}
        gusto = self.alm.gusto()
        estilos = [{**g, "gusto": gusto.get(g["nombre"], 1)} for g in ajustes.estilos(self.cfg.datos)]
        usados = [t for p in pasado for t in p["temas"]] + [p["asunto"] for p in pasado]
        libres = [[x for x in l if x not in usados] for l in (self.temas, self.vivos, self.debates)]
        plan = programador.planear(pasado, candidatas, self.azar, molde, pet, *libres, estilos)
        bid = uuid.uuid4().hex[:8]
        n = self.db.execute("INSERT INTO bloques(id,estado,plan,creado) VALUES (?,'planeado',?,?)",
                            (bid, json.dumps(plan, ensure_ascii=False), time.time())).lastrowid
        if plan["noticia"]:
            self.db.execute("INSERT OR REPLACE INTO noticias VALUES (?,?,?)",
                            (plan["noticia"]["url"], plan["noticia"]["titulo"], time.time()))
        log.info("Bloque %s: %s, %s%s", bid, plan["molde"], ", ".join(plan["generos"]),
                 f", «{plan['noticia']['titulo'][:70]}»" if plan["noticia"] else "")
        return self._bloques("WHERE n=?", n)[0]

    # -- Fases
    def escribir(self, cuantos: int, molde: str | None = None):
        pendientes = self._turno("planeado")
        if not pendientes and cuantos <= 0:
            return
        c = self.cfg
        cmd = [c.bonsai / "bin/cuda/llama-server.exe", "-m", c.bonsai / c.bonsai_modelo, "--spec-type", "draft-mtp",
               "--spec-draft-n-min", "0", "--spec-draft-n-max", "3", "--spec-draft-p-min", "0", "--jinja", "-fa", "on",
               "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--parallel", "1", "-ngl", "99", "-c", "16384",
               "--host", "127.0.0.1", "--port", c.puerto_llm]
        con_noticias = cuantos and not self.urgente
        frescas = noticias.descargar(ajustes.medios(self.cfg.datos)) if con_noticias else []
        viejas = [(f["url"], f["titulo"]) for f in self.db.execute("SELECT * FROM noticias ORDER BY usada DESC LIMIT 300")]
        urls = {u for u, _ in viejas}

        def sin_usar(lista):
            return [x for x in lista if x["url"] not in urls
                    and not any(noticias.parecidas(x["titulo"], t) for _, t in viejas[:80])]

        with servidor(cmd, c.bonsai, self.cfg.datos / "logs/bonsai.log", f"http://127.0.0.1:{c.puerto_llm}/health",
                      self.parar):
            m = guionista.Modelo(c.puerto_llm, self.parar)
            candidatas, asuntos = [], ajustes.asuntos(self.cfg.datos)
            if con_noticias:
                try:
                    # Una muestra de todos los medios: si no, los que más publican ocuparían la lista.
                    libres = sin_usar(frescas)
                    candidatas = guionista.clasificar(m, self.azar.sample(libres, min(48, len(libres))), asuntos)
                    viejos = [p for b in self._bloques("ORDER BY n DESC LIMIT 12") for p in b["plan"]["temas"] + [b["plan"]["asunto"]]]
                    ejemplos, mios = self.azar.sample, [v for k, v in asuntos.items() if k.startswith("own")]
                    self.temas = guionista.ocurrencias(m, "situations for intimate songs", ejemplos(programador.TEMAS, 8), viejos)
                    self.vivos = guionista.ocurrencias(m, "situations for loud, energetic, funny or defiant songs", ejemplos(programador.TEMAS_VIVOS, 8), viejos)
                    self.debates = guionista.ocurrencias(m, "silly questions for two friends to argue about" + (f", some of them about {', '.join(mios)}" if mios else ""), ejemplos(programador.DEBATES, 6), viejos)
                except InterruptedError:
                    raise
                except Exception as e:
                    log.warning("No se pueden clasificar las noticias: %r", e)
                log.info("%d noticias aptas", len(candidatas))
            hechos = 0
            for intento in range(cuantos * 2 + len(pendientes)):
                if self._hay_prisa():
                    self.cortada = True
                    break
                if pendientes:
                    b = pendientes.pop(0)
                elif hechos < cuantos and (not self.urgente or self.peticiones.siguiente()):
                    b = self._planear(candidatas, molde)
                    u = b["plan"]["noticia"] and b["plan"]["noticia"]["url"]
                    candidatas = [x for x in candidatas if x["url"] != u]
                else:
                    break
                try:
                    t = time.perf_counter()
                    self._escribir_bloque(m, b)
                    self._guarda(b, "escrito")
                    hechos += 1
                    log.info("Bloque %s escrito en %.0f s", b["id"], time.perf_counter() - t)
                except InterruptedError:
                    raise
                except Exception as e:
                    self._falla(b, f"texto: {e!r}")
            if cuantos and not self.urgente and not self.cortada:
                self._idear_coletillas(m)

    # -- Coletillas: van con el lote, pero nunca lo paran
    def _idear_coletillas(self, m: guionista.Modelo):
        try:
            hechas = self.alm.cunas()
            faltan = self.cfg.cunas_de_reserva - sum(p["estado"] == "reserva" for p in hechas) - len(self._coletillas())
            if faltan <= 0:
                return
            infos = [json.loads(p["info"]) for p in hechas]
            gustan = [i["frase"] for i, p in zip(infos, hechas) if p["voto"] > 0 and "frase" in i]
            # Una frase suelta como estilo («warm female vocals») no vale de música de fondo.
            estilos = [g for g in ajustes.estilos(self.cfg.datos) if not g.get("propio")] or programador.GENEROS
            for p in coletillas.planear(m, min(2, faltan), [i["frase"] for i in infos if "frase" in i],
                                        [i["voces"][0] for i in infos if i.get("voces")], estilos, self.azar, gustan):
                d = self.taller / "coletillas" / uuid.uuid4().hex[:8]
                d.mkdir(parents=True)
                (d / "plan.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        except InterruptedError:
            raise
        except Exception as e:
            log.warning("Sin coletillas: %r", e)

    def _coletillas(self) -> list:
        """Carpetas de las que están a medias; con una petición entre manos, ninguna."""
        return [] if self.urgente else sorted(f.parent for f in (self.taller / "coletillas").glob("*/plan.json"))

    def _trabajos_coletilla(self, trabajo, nombre: str) -> list[dict]:
        return [trabajo(json.loads((d / "plan.json").read_text(encoding="utf-8")), d / nombre) for d in self._coletillas()
                if not (d / nombre).with_suffix(".json").exists()]

    def _publicar_coletillas(self):
        for d in self._coletillas():
            try:
                p = json.loads((d / "plan.json").read_text(encoding="utf-8"))
                f = d / "coletilla.mp3"
                coletillas.montar(d / "voz.wav", d / "musica.mp3", f)
                dur, gan = audio.medir(f, "cuna")
                self.alm.anadir(f, "cuna", p["texto"], dur, gan, {"frase": p["frase"], "voces": [p["voz"]], "fondo": p["genero"], "subtitulos": [
                    [coletillas.ANTES, max(coletillas.ANTES + 1, dur - coletillas.DESPUES), p["texto"], p["voz"]]]}, pid=f"cuna-{d.name}", estado="reserva")
                log.info("Coletilla de %s: %s", p["voz"], p["texto"])
            except Exception as e:
                log.warning("Coletilla %s descartada: %r", d.name, e)
            shutil.rmtree(d, ignore_errors=True)

    def _cancion_anterior(self, b: dict) -> dict | None:
        """La última canción antes de este bloque: la del bloque anterior o, si no hay, la de la cola o la emisión."""
        previos = self._bloques("WHERE n<? AND estado IN ('escrito','musicado','locutado') "
                                "AND json_extract(plan,'$.molde')<>'peticion' ORDER BY n DESC LIMIT 1", b["n"])
        if previos:
            x = previos[0]["guion"]["canciones"][-1]
            return {"titulo": x["titulo"], "letra": x["letra"], "estilo": x["estilo"]}
        # Con la cola vacía suenan repeticiones al azar: no se sabe qué habrá justo antes.
        p = self.alm.ultima_cancion() if self.alm.cola() else None
        return p and {"titulo": p["titulo"], "letra": json.loads(p["info"]).get("letra", ""),
                      "estilo": json.loads(p["info"]).get("estilo", "")}

    def _escribir_bloque(self, m: guionista.Modelo, b: dict):
        plan = b["plan"]
        nota = plan["noticia"]
        material = ""
        if nota:
            material = guionista.resumen(m, nota)
        if pet := plan.get("peticion"):
            x = guionista.peticion(m, pet)
            if not x:
                self.peticiones.poner(pet["id"], "rechazada")
                raise ValueError("la petición no es apta")
            pet |= {"tema_en": x["tema"] or self.azar.choice(programador.TEMAS), "idioma": x["idioma"], "estilo": x["estilo"]}
            if x["charla"] and not pet["genero"]:
                pet["genero"] = "@charla"
            if pet["genero"] == "@charla":
                plan["generos"], plan["temas"], plan["duraciones"] = [], [], []
                if x["tema"]:
                    # Lo pedido puede tener unos días y estar en cualquier medio.
                    todas = noticias.descargar(
                        {**{m: u for m, (u, _) in noticias.FUENTES.items()}, **ajustes.medios(self.cfg.datos), **noticias.MAS_FUENTES},
                        horas=24 * 14, por_medio=200)
                    nota = guionista.escoger(m, f"{x['tema']} ({pet['tema']})", noticias.buscar(x["tema"], todas))
                    quien = self.cfg.contacto_wikipedia
                    if not nota and (x := guionista.escoger(m, f"{x['tema']} ({pet['tema']})", enciclopedia.buscar(x["tema"], quien), False)):
                        nota = enciclopedia.leer(x, quien)
                    if nota:
                        log.info("petición: encaja «%s»", nota["titulo"])
                        plan["noticia"], material = nota, guionista.resumen(m, nota)
        titulos = self.alm.titulos(60) + [c["titulo"] for x in self._en("escrito", "musicado", "locutado")
                                         for c in x["guion"]["canciones"]]
        generos = {g["nombre"]: g for g in programador.GENEROS + ajustes.estilos(self.cfg.datos)}
        canciones = []
        for nombre, tema, dur in zip(plan["generos"], plan["temas"], plan["duraciones"]):
            propio = tema == "del bloque"
            if propio:
                animo = "energy and a lot of humor" if programador.movido(generos[nombre]) else "tenderness and a bit of irony"
                tema = pet["tema_en"] if pet else (f"someone ordinary living something inspired by this, with {animo}: "
                                                + (plan["asunto"] or nota["titulo"]))
            genero = generos[nombre]
            if genero.get("propio"):
                genero = {**genero, "estilo": guionista.vestir(m, genero["estilo"])}
            if pet and pet["estilo"] and not pet["genero"]:
                genero = {**genero, "nombre": "on request", "estilo": pet["estilo"], "instrumental": False}
            x = guionista.cancion(m, genero, tema, titulos, pet["idioma"] if pet and propio else "en")
            titulos.insert(0, x["titulo"])
            canciones.append({**x, "duracion": dur, "actual": propio and bool(nota)})
        # Las peticiones se cuelan en la cola: no se sabe detrás de qué.
        ant = None if pet else self._cancion_anterior(b)
        turnos = guionista.charla(m, plan, material, ant, canciones, self.azar)
        b["guion"] = {"canciones": canciones, "turnos": turnos, "material": material, "anterior": ant and ant["titulo"]}

    def _ruta(self, b: dict, nombre: str):
        return self.taller / b["id"] / nombre

    def musicar(self):
        bloques = self._turno("escrito")
        if not bloques:
            return
        c = self.cfg

        def faltan():
            return [{"salida": str(self._ruta(b, f"cancion{i}.mp3")), "estilo": x["estilo"], "letra": x["letra"],
                     "duracion": x["duracion"], "idioma": x.get("idioma", "en")} for b in bloques for i, x in enumerate(b["guion"]["canciones"])
                    if not self._ruta(b, f"cancion{i}.json").exists()]

        for intento in range(2):
            trabajos = faltan() + ([] if intento else self._trabajos_coletilla(coletillas.trabajo_musica, "musica.mp3"))
            if not trabajos:
                break
            f = self.taller / "ace.json"
            t = time.perf_counter()
            self._trabajar(trabajos, f, [c.ace / ".venv/Scripts/python.exe", c.trabajos / "ace.py", f], c.ace,
                           c.datos / "logs/ace.log", 150 + 90 * len(trabajos), self.parar)
            log.info("Música: %d de %d canciones en %.0f s", len(trabajos) - len(faltan()), len(trabajos),
                     time.perf_counter() - t)
            if self.cortada:
                return
        for b in bloques:
            buenas = []
            for i, x in enumerate(b["guion"]["canciones"]):
                try:
                    f = self._ruta(b, f"cancion{i}.mp3")
                    x["duracion_real"], x["ganancia"] = audio.medir(f, "cancion")
                    if x["duracion_real"] < 40:
                        raise ValueError("demasiado corta")
                    x["archivo"] = f.name
                    buenas.append(x)
                except Exception as e:
                    log.warning("Canción «%s»: %r", x["titulo"], e)
            # La charla presenta la primera: sin ella no hay bloque.
            if not b["guion"]["canciones"] and b["plan"]["generos"] or b["guion"]["canciones"] and "archivo" not in b["guion"]["canciones"][0]:
                self._falla(b, "sin la primera canción")
                continue
            b["guion"]["canciones"] = buenas
            self._guarda(b, "musicado")

    def locutar(self):
        bloques = self._turno("musicado")
        if not bloques:
            return
        c, trabajos = self.cfg, []
        anterior = self.alm.ultima_cancion()
        anterior = anterior and anterior["titulo"]
        for b in bloques:
            g = b["guion"]
            # Si lo que suena antes ya no es lo que se comentaba, fuera el comentario.
            if b["plan"]["molde"] != "peticion" and g["anterior"] != anterior:
                resto = [t for t in g["turnos"] if t["parte"] != "salida"]
                if len(resto) != len(g["turnos"]):
                    log.info("Bloque %s: sin comentar la canción anterior, que ya no es «%s»", b["id"], g["anterior"])
                    g["turnos"], g["anterior"] = resto, anterior
                    self._guarda(b, "musicado")
                    self._ruta(b, "charla.json").unlink(missing_ok=True)
            if b["plan"]["molde"] != "peticion":
                anterior = g["canciones"][-1]["titulo"]
            if not self._ruta(b, "charla.json").exists():
                trabajos.append({"salida": str(self._ruta(b, "charla.wav")), "turnos": g["turnos"],
                                 "idioma": "en", "tomas": 3, "rango": 1.08})
        charlas = len(trabajos)
        trabajos += self._trabajos_coletilla(coletillas.trabajo_voz, "voz.wav")
        if trabajos:
            f = self.taller / "libra.json"
            t = time.perf_counter()
            self._trabajar(trabajos, f, [c.libra_python, c.trabajos / "libra.py", c.libra_modelo, f], c.datos,
                           c.datos / "logs/libra.log", 90 + 90 * len(trabajos), self.parar, {"HF_HUB_OFFLINE": "1"})
            if self.cortada:
                return
            log.info("Voz: %d charlas en %.0f s", charlas, time.perf_counter() - t)
        for b in bloques:
            try:
                b["guion"]["charla_medida"] = audio.medir(self._ruta(b, "charla.wav"), "locucion")
                if not self._ruta(b, "charla.json").exists():
                    raise ValueError("incompleta")
                self._guarda(b, "locutado")
            except Exception as e:
                self._falla(b, f"voz: {e!r}")

    def publicar(self):
        for b in self._turno("locutado"):
            g, nota = b["guion"], b["plan"]["noticia"]
            subs = lambda f: json.loads(f.read_text(encoding="utf-8")).get("subtitulos", [])  # noqa: E731
            fuentes = [{"medio": nota["medio"], "titulo": nota["titulo"], "url": nota["url"]}] if nota else []
            caduca = nota["fecha"] + 60 * 3600 if nota and not b["plan"].get("peticion") else None
            dur, gan = g["charla_medida"]
            voces = list(dict.fromkeys(t["voz"] for t in g["turnos"]))
            nombres = [v.title() for v in voces]
            quien = nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} & {nombres[-1]}"
            titulo = f"{quien}: a listener's request" if b["plan"].get("peticion") and not nota else f"{quien}: {nota['titulo']}" if nota else (
                f"{quien}: {b['plan']['asunto']}" if b["plan"]["asunto"] else f"{quien}, between songs")
            f = self._ruta(b, "charla.wav")
            self.alm.anadir(audio.a_mp3(f), "locucion", titulo, dur, gan, {
                "subtitulos": subs(f.with_suffix(".json")), "voces": voces, "fuentes": fuentes, "bloque": b["id"],
                "turnos": g["turnos"], "material": g["material"],
                "peticion": b["plan"]["molde"] == "peticion"}, caduca, pid=f"{b['id']}-charla")
            for i, x in enumerate(g["canciones"]):
                f = self._ruta(b, x["archivo"])
                info = {"subtitulos": subs(f.with_suffix(".json")), "letra": "" if x["letra"] == "[Instrumental]" else x["letra"], "estilo": x["estilo"],
                        "genero": x["genero"], "bloque": b["id"], "peticion": b["plan"]["molde"] == "peticion"}
                if x["actual"]:  # muy pegada a la actualidad: solo se repite unos días
                    info["repetible_hasta"] = time.time() + 5 * 86400
                self.alm.anadir(f, "cancion", x["titulo"], x["duracion_real"], x["ganancia"], info,
                                pid=f"{b['id']}-c{i}")
            if b["plan"]["molde"] == "peticion":
                self.alm.adelantar([f"{b['id']}-charla"] + [f"{b['id']}-c{i}" for i in range(len(g["canciones"]))])
            self._guarda(b, "publicado")
            log.info("Bloque %s en la cola", b["id"])
        self._publicar_coletillas()
        self.recoger()

    def recoger(self):
        """Borra las copias de trabajo de lo publicado o fallido y, si no se cabe en el tope, el audio más viejo."""
        vivos = {b["id"] for b in self._en("planeado", "escrito", "musicado", "locutado")}
        conocidos = {f["id"] for f in self.db.execute("SELECT id FROM bloques")}
        for d in self.taller.iterdir() if self.taller.exists() else ():
            if d.is_dir() and d.name in conocidos and d.name not in vivos:
                shutil.rmtree(d, ignore_errors=True)
        n, bytes_ = self.alm.limpiar(ajustes.leer(self.cfg.datos)["tope_gb"] * 10**9)
        if n:
            log.info("Espacio: borrado el audio de %d piezas (%.0f MB)", n, bytes_ / 1e6)

    # -- Bucle
    def minutos(self) -> float:
        return sum(p["duracion"] for p in self.alm.cola()) / 60

    def atender(self):
        """Las peticiones, de una en una y por orden de llegada, de principio a fin."""
        def a_medias():
            return any(b["plan"]["molde"] == "peticion" for b in self._en("planeado", "escrito", "musicado", "locutado"))
        self.cortada, self.urgente = False, True
        try:
            while (medias := a_medias()) or self.peticiones.siguiente():
                log.info("Petición a medias" if medias else "Hay una petición: va antes que lo demás")
                self.escribir(0 if medias else 1)
                self.musicar()
                self.locutar()
                self.publicar()
        finally:
            self.urgente = False

    def lote(self, cuantos: int, molde: str | None = None):
        self.con_molde = bool(molde)
        self._fase(lambda: self.escribir(cuantos, molde), lambda: self.escribir(0))
        self._fase(self.musicar, self.musicar)
        self._fase(self.locutar, self.locutar)
        self.publicar()

    def _fase(self, hacer, seguir):
        """Una fase del lote; las peticiones que lleguen se hacen enteras antes de seguir con ella."""
        if not self.con_molde:
            self.atender()
        hacer()
        while self.cortada:
            self.atender()
            seguir()

    def a_medias(self) -> bool:
        return bool(self._en("planeado", "escrito", "musicado", "locutado"))

    def producir(self):
        espera = 15
        try:
            self.recoger()
        except Exception:
            log.exception("No se ha podido limpiar")
        while not self.parar.is_set():
            try:
                if self.a_medias():
                    log.info("Sigo con lo que quedó a medias")
                    self.lote(0)
                elif self.peticiones.siguiente():
                    self.con_molde = False
                    self.atender()
                elif self.minutos() < self.cfg.cola_minima:
                    t = time.perf_counter()
                    log.info("Quedan %.0f minutos en cola: preparo un lote", self.minutos())
                    # Si no hay ni qué repetir, un solo bloque, para que suene algo cuanto antes.
                    self.lote(self.cfg.bloques_por_lote if self.alm.hay_algo() else 1)
                    log.info("Lote listo en %.1f minutos; %.0f en cola", (time.perf_counter() - t) / 60, self.minutos())
                espera = 15
            except InterruptedError:
                break
            except Exception:
                espera = min(espera * 2, 600)
                log.exception("Fallo al producir; vuelvo a probar en %d s", espera)
            self.parar.wait(espera)
