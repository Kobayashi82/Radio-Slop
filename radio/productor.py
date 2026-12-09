"""Llena la cola: escribe, pone música y locuta bloques, por turnos en la GPU.

Cada bloque avanza por estados (planeado → escrito → musicado → locutado → publicado) y cada paso queda en disco: si se
para, al volver sigue por donde iba.

Productor lleva los bloques de una emisora; Director reparte la GPU entre todas: nunca hay dos modelos a la vez.
"""
import json
import logging
import random
import shutil
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import httpx

from . import ajustes, audio, coletillas, enciclopedia, gpu, guionista, noticias, programador, reales
from .almacen import Almacen
from .config import Config
from .peticiones import Peticiones
from .procesos import ejecutar, servidor

log = logging.getLogger("radio.productor")
ESPECIAL = 0.12  # Mix: de los bloques, los que son un especial de un artista (si no ha habido uno en los últimos 10)
ESQUEMA = """
CREATE TABLE IF NOT EXISTS bloques (
  n INTEGER PRIMARY KEY, id TEXT NOT NULL, estado TEXT NOT NULL, plan TEXT NOT NULL, guion TEXT NOT NULL DEFAULT '{}',
  creado REAL NOT NULL, fallo TEXT);
CREATE TABLE IF NOT EXISTS noticias (
  url TEXT PRIMARY KEY, titulo TEXT NOT NULL, usada REAL NOT NULL);
"""


class Productor:
    """Los bloques de una emisora."""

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
        self.hay_prisa = lambda: False  # ha llegado una petición a alguna emisora; lo pone el director
        self.real = getattr(cfg.i, "MUSICA_REAL", False)  # Mix: canciones de verdad además de las de ACE

    # -- Bloques en la base de datos
    def _bloques(self, sql: str, *args) -> list[dict]:
        return [{**dict(f), "plan": json.loads(f["plan"]), "guion": json.loads(f["guion"])}
                for f in self.db.execute(f"SELECT * FROM bloques {sql}", args)]

    def _en(self, *estados) -> list[dict]:
        return self._bloques(f"WHERE estado IN ({','.join('?' * len(estados))}) ORDER BY n", *estados)

    def _turno(self, estado: str) -> list[dict]:
        """Los bloques de los que se ocupa ahora cada fase."""
        return [b for b in self._en(estado) if not self.urgente or b["plan"]["molde"] == "peticion"]

    def _guarda(self, b: dict, estado: str, fallo: str | None = None):
        b["estado"] = estado
        self.db.execute("UPDATE bloques SET estado=?, plan=?, guion=?, fallo=? WHERE n=?", (
            estado, json.dumps(b["plan"], ensure_ascii=False), json.dumps(b["guion"], ensure_ascii=False), fallo, b["n"]))

    def _falla(self, b: dict, motivo: str):
        log.warning("Bloque %s descartado: %s", b["id"], motivo)
        self._guarda(b, "fallido", motivo)
        if pet := b["plan"].get("peticion"):
            self.peticiones.fallida(pet["id"])

    def _planear(self, candidatas, molde=None, idi=None) -> dict:
        pasado = [b["plan"] for b in self._bloques("WHERE estado<>'fallido' ORDER BY n DESC LIMIT 30")]
        pet = self.peticiones.siguiente() if self.urgente else None
        if pet:
            self.peticiones.poner(pet["id"], "usada")
            pet = {k: pet[k] for k in ("id", "tema", "genero", "apodo")}
        gusto = self.alm.gusto()
        estilos = [{**g, "gusto": gusto.get(g["nombre"], 1)} for g in ajustes.estilos(self.cfg)]
        usados = [t for p in pasado for t in p["temas"]] + [p["asunto"] for p in pasado]
        libres = [[x for x in l if x not in usados] for l in (self.temas, self.vivos, self.debates)]
        reales_ = 1 - ajustes.leer(self.cfg)["pct_ia"] / 100 if self.real else 0.0
        if self.real and self._mucha_ia(pasado, 100 * (1 - reales_)):
            reales_ = 1.0
        plan = programador.planear(pasado, candidatas, self.azar, molde, pet, *libres, estilos, idi or self.cfg.i, reales_)
        if self.real and not pet and not molde and (esp := self._especial(pasado, idi or self.cfg.i)):
            plan |= esp
        elif not pet and not molde and (res := self._resumen(idi or self.cfg.i)):
            plan |= res
        plan["habla"] = (idi or self.cfg.i).CODIGO  # Mix: si cambian los locutores antes de escribirlo, se pasa al nuevo
        bid = uuid.uuid4().hex[:8]
        n = self.db.execute("INSERT INTO bloques(id,estado,plan,creado) VALUES (?,'planeado',?,?)",
                            (bid, json.dumps(plan, ensure_ascii=False), time.time())).lastrowid
        if plan["noticia"]:
            self.db.execute("INSERT OR REPLACE INTO noticias VALUES (?,?,?)",
                            (plan["noticia"]["url"], plan["noticia"]["titulo"], time.time()))
        log.info("Bloque %s (%s): %s, %s%s", bid, self.cfg.idioma, plan["molde"], ", ".join(plan["generos"]) if not pet or pet["genero"] else f"«{pet['tema'][:70]}» (el estilo, según lo que pida)",
                 f", «{plan['noticia']['titulo'][:70]}»" if plan["noticia"] else "")
        return self._bloques("WHERE n=?", n)[0]

    # -- Fases
    def hay_que_escribir(self, cuantos: int) -> bool:
        return bool(cuantos > 0 or self._turno("planeado") or self._por_rehablar())

    def frescas(self, cuantos: int) -> list[dict]:
        return noticias.descargar(ajustes.medios(self.cfg)) if cuantos and not self.urgente else []

    def escribir(self, m: guionista.Modelo, cuantos: int, molde: str | None = None, frescas: list[dict] = ()) -> int:
        """Devuelve cuántos bloques nuevos han quedado sin hacer porque ha llegado una petición."""
        for b in self._por_rehablar():
            if self.hay_prisa():
                return cuantos
            self._rehablar(m, b)
        pendientes = self._turno("planeado")
        viejas = [(f["url"], f["titulo"]) for f in self.db.execute("SELECT * FROM noticias ORDER BY usada DESC LIMIT 300")]
        urls = {u for u, _ in viejas}

        def sin_usar(lista):
            return [x for x in lista if x["url"] not in urls
                    and not any(noticias.parecidas(x["titulo"], t) for _, t in viejas[:80])]

        i, candidatas, asuntos = self.cfg.i, [], ajustes.asuntos(self.cfg)
        if cuantos and not self.urgente:
            try:
                # Una muestra de todos los medios: si no, los que más publican ocuparían la lista.
                libres = sin_usar(frescas)
                candidatas = guionista.clasificar(m, self.azar.sample(libres, min(48, len(libres))), asuntos)
                viejos = [p for b in self._bloques("ORDER BY n DESC LIMIT 12") for p in b["plan"]["temas"] + [b["plan"]["asunto"]]]
                ejemplos, mios = self.azar.sample, [v for k, v in asuntos.items() if k.startswith("own")]
                self.temas = guionista.ocurrencias(m, i.SITUACIONES, ejemplos(i.TEMAS, 8), viejos)
                self.vivos = guionista.ocurrencias(m, i.SITUACIONES_VIVAS, ejemplos(i.TEMAS_VIVOS, 8), viejos)
                self.debates = guionista.ocurrencias(m, i.DISCUSIONES + (i.ALGUNAS_SOBRE.format(", ".join(mios)) if mios else ""), ejemplos(i.DEBATES, 6), viejos)
            except InterruptedError:
                raise
            except Exception as e:
                log.warning("No se pueden clasificar las noticias: %r", e)
            log.info("%d noticias aptas (%s)", len(candidatas), self.cfg.idioma)
        hechos = nuevos = 0
        for intento in range(cuantos * 2 + len(pendientes)):
            if self.hay_prisa():
                return max(0, cuantos - nuevos)
            if pendientes:
                b, nuevo = pendientes.pop(0), False
            elif hechos < cuantos and (not self.urgente or self.peticiones.siguiente()):
                b, nuevo = self._planear(candidatas, molde, m.i), True
                u = b["plan"]["noticia"] and b["plan"]["noticia"]["url"]
                candidatas = [x for x in candidatas if x["url"] != u]
            else:
                break
            try:
                t = time.perf_counter()
                self._escribir_bloque(m, b)
                self._guarda(b, "escrito")
                hechos += 1
                nuevos += nuevo
                log.info("Bloque %s escrito en %.0f s", b["id"], time.perf_counter() - t)
            except InterruptedError:
                raise
            except Exception as e:
                self._falla(b, f"texto: {e!r}")
        if cuantos and not self.urgente:
            self._idear_coletillas(m)
        return 0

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
            estilos = [g for g in ajustes.estilos(self.cfg) if not g.get("propio")] or programador.GENEROS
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
            if not ((d / "voz.wav").exists() and (d / "musica.mp3").exists()):
                continue  # el lote no ha tenido fases de música o de voz (sin bloques): con el siguiente
            try:
                p = json.loads((d / "plan.json").read_text(encoding="utf-8"))
                f = d / "coletilla.mp3"
                coletillas.montar(d / "voz.wav", d / "musica.mp3", f)
                dur, gan = audio.medir(f, "cuna")
                self.alm.anadir(f, "cuna", p["texto"], dur, gan, {"frase": p["frase"], "voces": [p["voz"]], "fondo": p["genero"], "idioma": p.get("idioma"), "subtitulos": [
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
            return {"titulo": x["titulo"], "letra": x["letra"], "estilo": x["estilo"],
                    **{k: x[k] for k in ("artista", "hechos") if x.get(k)}}
        # Con la cola vacía suenan repeticiones al azar: no se sabe qué habrá justo antes.
        p = self.alm.ultima_cancion() if self.alm.cola() else None
        info = p and json.loads(p["info"])
        return p and {"titulo": p["titulo"], "letra": info.get("letra", ""), "estilo": info.get("estilo", ""),
                      **({"artista": info["artista"]} if info.get("artista") else {})}

    def _escribir_bloque(self, m: guionista.Modelo, b: dict):
        plan = b["plan"]
        if plan.get("habla", m.i.CODIGO) != m.i.CODIGO:  # planeado antes de que los locutores cambiaran de idioma
            self._plan_al_idioma(m, plan)
            log.info("Bloque %s: planeado en «%s», se escribe en «%s»", b["id"], plan["habla"], m.i.CODIGO)
            plan["habla"] = m.i.CODIGO
        nota = plan["noticia"]
        material = ""
        if nota:
            nota["titulo"], material = guionista.resumen(m, nota)
        pedida = None
        if pet := plan.get("peticion"):
            # Mix: si piden que suene algo que existe (carpetas, YouTube), se pone esa. No pasa por el filtro de temas: ese
            # es para lo que escribe el modelo, y nombres como «Cigarettes After Sex» lo hacían saltar.
            if self.real and pet["genero"] in ("", None) and (pedida := self._peticion_real(m, pet["tema"])):
                x = {"tema": pet["tema"], "idioma": self.cfg.i.CODIGO, "charla": False, "estilo": ""}
            else:
                x = guionista.peticion(m, pet)
            if not x:
                self.peticiones.poner(pet["id"], "rechazada")
                raise ValueError("la petición no es apta")
            # Si eligió estilo en la web, manda ese: el que el modelo saca del texto suele ser inventado.
            elegido = ajustes.nombre(self.cfg, pet["genero"]) if pet["genero"] and pet["genero"] != "@charla" else ""
            pet |= {"tema_en": x["tema"] or self.azar.choice(self.cfg.i.TEMAS), "idioma": x["idioma"],
                    "estilo": "" if pet["genero"] else x["estilo"], "elegido": elegido,
                    # Con estilo elegido en la web, lo que diga el texto («moderna y animada») matiza ese estilo.
                    "matiz": x["estilo"] if elegido else "", "dedicatoria": x.get("dedicatoria", "")}
            if x["charla"] and not pet["genero"]:
                pet["genero"] = "@charla"
            if pedida:
                pet["real"] = self.cfg.i.dicha(pedida)
            if pet["genero"] == "@charla":
                plan["generos"], plan["temas"], plan["duraciones"] = [], [], []
                if x["tema"]:
                    # Lo pedido puede tener unos días y estar en cualquier medio.
                    todas = noticias.descargar(
                        {**{m: u for m, (u, _) in self.cfg.i.FUENTES.items()}, **ajustes.medios(self.cfg), **self.cfg.i.MAS_FUENTES},
                        horas=24 * 14, por_medio=200)
                    nota = guionista.escoger(m, f"{x['tema']} ({pet['tema']})", noticias.buscar(x["tema"], todas))
                    quien = self.cfg.contacto_wikipedia
                    if not nota and (x := guionista.escoger(m, f"{x['tema']} ({pet['tema']})", enciclopedia.buscar(x["tema"], quien, self.cfg.i.WIKI), False)):
                        nota = enciclopedia.leer(x, quien)
                    if nota:
                        log.info("petición: encaja «%s»", nota["titulo"])
                        plan["noticia"] = nota
                        nota["titulo"], material = guionista.resumen(m, nota)
        titulos = self.alm.titulos(60) + [c["titulo"] for x in self._en("escrito", "musicado", "locutado")
                                         for c in x["guion"]["canciones"]]
        generos = {g["nombre"]: g for g in programador.GENEROS + ajustes.estilos(self.cfg)}
        canciones = []
        for nombre, tema, dur in zip(plan["generos"], plan["temas"], plan["duraciones"]):
            if pedida and tema == "del bloque":
                titulos.insert(0, pedida["titulo"])
                canciones.append(pedida)
                continue
            if nombre == programador.REAL:
                if plan.get("favorita") and not canciones and (x := self._favorita(plan["favorita"])):
                    titulos.insert(0, x["titulo"])
                    canciones.append(x)
                    continue
                if x := self._cancion_real(m, canciones, plan.get("artista")):
                    titulos.insert(0, x["titulo"])
                    canciones.append(x)
                    continue
                # Sin ninguna a mano (ni carpetas ni YouTube): una de ACE.
                nombre = self.azar.choice([g["nombre"] for g in ajustes.estilos(self.cfg)])
                tema, dur = self.azar.choice(self.cfg.i.TEMAS), self.azar.randint(115, 150)
            propio = tema == "del bloque"
            if propio:
                idi = self.cfg.i
                tema = pet["tema_en"] if pet else (idi.INSPIRADA.format(idi.VIVA if programador.movido(generos[nombre]) else idi.TIERNA)
                                                   + (plan["asunto"] or nota["titulo"]))
            genero = generos[nombre]
            if genero.get("propio"):
                genero = {**genero, "estilo": guionista.vestir(m, genero["estilo"])}
            if pet and pet["estilo"] and not pet["genero"]:
                genero = {**genero, "nombre": "on request", "estilo": pet["estilo"], "instrumental": False}
            elif pet and propio and pet.get("matiz"):
                genero = {**genero, "estilo": f"{genero['estilo']}, {pet['matiz']}"}
            x = guionista.cancion(m, genero, tema, titulos, pet["idioma"] if pet and propio else self._lengua())
            titulos.insert(0, x["titulo"])
            canciones.append({**x, "duracion": dur, "actual": propio and bool(nota)})
        if self.real:
            self._fichas(m, canciones)
            if plan["molde"] == "especial":
                material = self._material_especial(plan, canciones)
        if plan["molde"] == "resumen":
            material = self._material_resumen(plan, canciones)
        # Las peticiones se cuelan en la cola: no se sabe detrás de qué.
        ant = None if pet else self._cancion_anterior(b)
        turnos = guionista.charla(m, plan, material, ant, canciones, self.azar)
        b["guion"] = {"canciones": canciones, "turnos": turnos, "material": material, "anterior": ant and ant["titulo"],
                      "habla": m.i.CODIGO}  # el de lo escrito: puede haber cambiado mientras

    def _ruta(self, b: dict, nombre: str):
        return self.taller / b["id"] / nombre

    def _lengua(self) -> str:
        """En qué idioma va una canción de IA: el de los locutores o, en Mix con locutores españoles, casi siempre en inglés."""
        i = self.cfg.i
        return i.CODIGO if self.azar.random() < getattr(i, "PROPIAS", 1.0) else i.CANCIONES

    # -- Mix: los locutores cambian de idioma
    def al_dia(self):
        """Si en la web se ha cambiado el idioma de los locutores, lo que aún no ha sonado se vuelve a escribir y a locutar
        en el nuevo; las canciones se quedan donde están. Las coletillas en el idioma viejo se tiran."""
        habla, antes = self.cfg.i.CODIGO, self.cfg.web.CODIGO  # lo de antes de este cambio, en inglés
        if habla == antes and not hasattr(self.cfg.web, "VOCES"):
            return
        n = 0
        for b in self._en("escrito", "musicado", "locutado"):
            if self._ya_sono(b):
                continue
            if b["guion"].get("habla", antes) != habla and not b["guion"].get("rehablar"):
                b["guion"]["rehablar"] = True
                for f in ("charla.wav", "charla.json"):
                    self._ruta(b, f).unlink(missing_ok=True)
                self._guarda(b, "escrito" if b["estado"] == "escrito" else "musicado")
                n += 1
        # Lo ya publicado: solo si su charla sigue esperando en la cola.
        cola = {p["id"] for p in self.alm.cola()}
        for b in self._bloques("WHERE estado='publicado' ORDER BY n DESC LIMIT 60"):
            if f"{b['id']}-charla" in cola and b["guion"].get("habla", antes) != habla:
                b["guion"] |= {"rehablar": True, "republicar": True}
                self._guarda(b, "musicado")
                n += 1
        for p in self.alm.en_reserva():
            if json.loads(p["info"]).get("idioma", antes) != habla:
                self.alm.descartar(p["id"])
        for d in self._coletillas():
            if json.loads((d / "plan.json").read_text(encoding="utf-8")).get("idioma") != habla:
                shutil.rmtree(d, ignore_errors=True)
        if n:
            log.info("Los locutores de %s ahora hablan «%s»: %d bloques vuelven a escribirse", self.cfg.idioma, habla, n)

    def _por_rehablar(self) -> list[dict]:
        return [b for b in self._turno("escrito") + self._turno("musicado") if b["guion"].get("rehablar") and not self._ya_sono(b)]

    def _ya_sono(self, b: dict) -> bool:
        """Lo que se rehacía para cambiarlo en la cola pero ya ha empezado a sonar (con la voz de antes): no se sigue."""
        if not b["guion"].get("republicar") or self.alm.en_cola(f"{b['id']}-charla"):
            return False
        for k in ("republicar", "rehablar"):
            b["guion"].pop(k, None)
        self._guarda(b, "publicado")
        log.info("Bloque %s: su charla ya ha sonado; no se rehace", b["id"])
        return True

    def _plan_al_idioma(self, m: guionista.Modelo, plan: dict, sin_asunto: bool = False):
        """Voces, enfoque y asunto del plan, en el idioma en que hablan ahora los locutores (el titular de la noticia lo
        rehace el resumen al escribir)."""
        i = self.cfg.i
        plan["voces"] = list(i.LOCUTORES[:len(plan["voces"])])
        plan["giro"] = programador.giro(i, self.azar)
        if sin_asunto:
            return
        if plan["molde"] == "especial":
            plan |= {"asunto": i.ESPECIAL.format(plan["artista"]), "giro": i.GIRO_ESPECIAL}
        elif plan["molde"] == "resumen":
            plan |= {"asunto": i.RESUMEN, "giro": i.GIRO_RESUMEN}
        elif plan.get("asunto"):
            plan["asunto"] = guionista.traducir(m, plan["asunto"])

    def _rehablar(self, m: guionista.Modelo, b: dict):
        """La charla de un bloque, otra vez y con los otros locutores, para las mismas canciones."""
        i, plan, g = self.cfg.i, b["plan"], b["guion"]
        try:
            self._plan_al_idioma(m, plan, sin_asunto=True)
            if pet := plan.get("peticion"):
                if pet.get("real") and (c := next((c for c in g["canciones"] if c.get("artista")), None)):
                    pet["real"] = i.dicha(c)
                if pet.get("elegido"):
                    pet["elegido"] = ajustes.nombre(self.cfg, pet["genero"])
            # El titular y los datos (o el asunto), también en el idioma nuevo: salen en la web y en lo que dicen.
            if nota := plan.get("noticia"):
                antes = nota["titulo"]
                nota["titulo"], g["material"] = guionista.resumen(m, nota)
                if nota["titulo"] == antes:  # el modelo a veces deja el titular como estaba
                    nota["titulo"] = guionista.traducir(m, antes)
            elif plan["molde"] == "especial":
                plan |= {"asunto": i.ESPECIAL.format(plan["artista"]), "giro": i.GIRO_ESPECIAL}
                g["material"] = self._material_especial(plan, g["canciones"])
            elif plan["molde"] == "resumen":
                plan |= {"asunto": i.RESUMEN, "giro": i.GIRO_RESUMEN}
                g["material"] = self._material_resumen(plan, g["canciones"])
            elif plan.get("asunto"):
                plan["asunto"] = guionista.traducir(m, plan["asunto"])
            plan["habla"] = i.CODIGO
            # Sin comentar la canción anterior: en medio de la cola ya no se sabe cuál será.
            g["turnos"] = guionista.charla(m, plan, g["material"], None, g["canciones"], self.azar)
            g["anterior"] = None
            log.info("Bloque %s: charla otra vez, en «%s»", b["id"], i.CODIGO)
        except InterruptedError:
            raise
        except Exception as e:
            # La de antes está en el otro idioma: no puede sonar como si fuera de este. Otra vez en el próximo lote y, si
            # tampoco sale, fuera la charla (las canciones ya publicadas se quedan en la cola).
            g["fallos"] = g.get("fallos", 0) + 1
            if g["fallos"] < 2:
                log.warning("Bloque %s: no se puede rehacer la charla (%r); lo intento en el próximo lote", b["id"], e)
                self._guarda(b, b["estado"])
                return
            if g.pop("republicar", None):
                log.warning("Bloque %s: no se puede rehacer la charla (%r); se quita de la cola", b["id"], e)
                self.alm.descartar(f"{b['id']}-charla")
                g.pop("rehablar", None)
                self._guarda(b, "publicado")
            else:
                self._falla(b, f"no se puede rehacer la charla en «{i.CODIGO}»: {e!r}")
            return
        g.pop("fallos", None)
        g["habla"] = i.CODIGO
        g.pop("rehablar", None)
        self._ruta(b, "charla.wav").parent.mkdir(parents=True, exist_ok=True)
        self._guarda(b, b["estado"])

    # -- Canciones reales (Mix)
    def _reales_recientes(self) -> tuple[set[str], set[str], list[str]]:
        """Claves (sha o yt:id), nombres normalizados y artistas de las reales de los últimos bloques."""
        claves, nombres, artistas = set(), set(), []
        for b in self._bloques("WHERE estado<>'fallido' ORDER BY n DESC LIMIT 200"):
            for c in b["guion"].get("canciones", []):
                if c.get("clave"):
                    claves.add(c["clave"])
                    nombres.add(reales.norm(c["artista"] + c["titulo"]))
                    artistas.append(c["artista"])
        return claves, nombres, artistas

    @staticmethod
    def _mucha_ia(pasado: list[dict], pct: float) -> bool:
        """Si en las últimas canciones planeadas (sin peticiones ni especiales) hay más de IA de lo pedido: al azar solo,
        salían rachas de cuatro o cinco seguidas."""
        g = [x for p in pasado if p["molde"] not in ("especial", "peticion") for x in p["generos"]][:12]
        return len(g) >= 4 and 100 * sum(x != programador.REAL for x in g) / len(g) > pct

    def _poco_youtube(self, pct: float) -> bool:
        """Si en las últimas reales (sin contar especiales ni peticiones, que van aparte) sale menos YouTube del pedido."""
        tipos = [c["fuente"]["tipo"] for b in self._bloques("WHERE estado<>'fallido' AND json_extract(plan,'$.molde') NOT IN "
                                                             "('especial','peticion') ORDER BY n DESC LIMIT 30")
                 for c in b["guion"].get("canciones", []) if c.get("fuente")][:20]
        return len(tipos) >= 5 and 100 * tipos.count("youtube") / len(tipos) < pct - 10

    def _cancion_real(self, m: guionista.Modelo, ya: list[dict], artista: str | None = None) -> dict | None:
        a = ajustes.leer(self.cfg)
        claves, nombres, artistas = self._reales_recientes()
        gustan, no = self.alm.votadas()
        claves |= {c["clave"] for c in ya if c.get("clave")} | self.alm.claves_recientes() | no
        lib = reales.Biblioteca(self.cfg).actualizar(a["carpetas"]) if a["carpetas"] else []
        # Otro archivo de una canción ya elegida, o que acaba de sonar (otra versión, un single y el disco), tampoco.
        vistas = {reales.misma(c["artista"], c["titulo"]) for c in ya if c.get("artista")}
        lib = [c for c in lib if reales.misma(c["artist"], c["title"]) not in vistas and reales.norm(c["artist"] + c["title"]) not in nombres]
        if artista:  # especial: solo de ese artista, de las carpetas
            suyas = [c for c in lib if reales.norm(c["artist"]) == reales.norm(artista)]
            if c := reales.elegir_de_biblioteca(suyas, claves, self.azar, [], set(gustan)):
                return self._completar(self._de_biblioteca(c))
        x = None
        if not lib or self.azar.random() * 100 < a["pct_youtube"] or self._poco_youtube(a["pct_youtube"]):
            x = self._buscar_youtube(m, lib, claves, nombres, list(gustan.values()))
        if not x and lib and (c := reales.elegir_de_biblioteca(lib, claves, self.azar, artistas, set(gustan))):
            x = self._de_biblioteca(c)
        return self._completar(x) if x else None

    # -- Mix: especiales, datos de Wikipedia y votos
    def _especial(self, pasado: list[dict], i) -> dict | None:
        """De vez en cuando, varias seguidas de un artista de las carpetas (mejor uno que guste) que no haya sonado hace poco."""
        if any(p["molde"] == "especial" for p in pasado[:10]) or self.azar.random() > ESPECIAL:
            return None
        a = ajustes.leer(self.cfg)
        lib = reales.Biblioteca(self.cfg).actualizar(a["carpetas"]) if a["carpetas"] else []
        gustan, no = self.alm.votadas()
        recientes = self.alm.claves_recientes() | no
        _, _, artistas = self._reales_recientes()
        evitar = {reales.norm(x) for x in artistas[:15]}
        por: dict[str, list[dict]] = {}
        for c in lib:
            n = reales.norm(c["artist"])
            if n and n not in evitar and not reales.VARIOS.fullmatch(c["artist"].strip()) and c["sha"] not in recientes \
                    and reales.MIN_S * 1000 <= c["duration_ms"] <= reales.MAX_S * 1000:
                por.setdefault(n, []).append(c)
        aptos = [v for v in por.values() if len({reales.misma(c["artist"], c["title"]) for c in v}) >= 3]
        if not aptos:
            return None
        favoritos = {reales.norm(x) for x in gustan.values()}
        elegido = self.azar.choices(aptos, [3 if reales.norm(v[0]["artist"]) in favoritos else 1 for v in aptos])[0]
        artista = elegido[0]["artist"]
        return {"molde": "especial", "artista": artista, "asunto": i.ESPECIAL.format(artista), "noticia": None,
                "generos": [programador.REAL] * 3, "temas": [""] * 3, "duraciones": [0] * 3,
                "voces": list(i.LOCUTORES), "giro": i.GIRO_ESPECIAL}

    def _resumen(self, i) -> dict | None:
        """Una vez por semana, si hay de qué: lo que más ha gustado estos días. En Mix vuelve a sonar la favorita, si está a mano."""
        hace = time.time() - 7 * 86400
        if self.db.execute("SELECT 1 FROM bloques WHERE json_extract(plan,'$.molde')='resumen' AND creado>?", (hace,)).fetchone():
            return None
        if self.db.execute("SELECT COUNT(*) FROM bloques WHERE creado<?", (hace,)).fetchone()[0] == 0:
            return None  # la emisora aún no lleva una semana
        gustadas = [{"titulo": p["titulo"], **{k: v for k, v in json.loads(p["info"]).items() if k in ("artista", "clave", "fuente")}}
                    for p in self.alm.gustadas(hace)]
        if len(gustadas) < 3:
            return None
        plan = {"molde": "resumen", "asunto": i.RESUMEN, "noticia": None, "voces": list(i.LOCUTORES), "giro": i.GIRO_RESUMEN,
                "gustadas": gustadas}
        if self.real and (fav := next((g for g in gustadas if g.get("clave")), None)):
            plan |= {"favorita": fav, "generos": [programador.REAL], "temas": [""], "duraciones": [0]}
        return plan

    def _favorita(self, fav: dict) -> dict | None:
        """La favorita de la semana, otra vez: de las carpetas (o de lo guardado de YouTube) si sigue ahí."""
        a = ajustes.leer(self.cfg)
        lib = reales.Biblioteca(self.cfg).actualizar(a["carpetas"]) if a["carpetas"] else []
        n = reales.norm(fav.get("artista", "") + fav["titulo"])
        c = next((c for c in lib if c["sha"] == fav["clave"]), None) or next((c for c in lib if reales.norm(c["artist"] + c["title"]) == n), None)
        return self._completar(self._de_biblioteca(c)) if c else None

    def _material_resumen(self, plan: dict, canciones: list[dict]) -> str:
        i = self.cfg.i
        lineas = [f"- {i.dicha(g) if g.get('artista') else i.NUESTRA.format(g['titulo'])}" for g in plan["gustadas"]]
        sigue = canciones[0] if canciones else None
        return (i.RESUMEN_HECHOS + "\n" + "\n".join(lineas)
                + ("\n" + i.RESUMEN_SUENA.format(i.dicha(sigue)) if sigue and plan.get("favorita") and sigue.get("artista") else ""))

    def _material_especial(self, plan: dict, canciones: list[dict]) -> str:
        i, suyas = self.cfg.i, [c for c in canciones if c.get("artista")]
        hechos = list(dict.fromkeys(h for c in suyas for h in c.get("hechos_artista", [])))
        lineas = [f"- {h}" for h in hechos] + [i.ESPECIAL_HECHOS.format(len(suyas), plan["artista"], ", ".join(f"\"{c['titulo']}\"" for c in suyas))]
        if any(c.get("gusta") for c in suyas):
            lineas.append(i.ESPECIAL_GUSTA)
        return "\n".join(lineas)

    def _fichas(self, m: guionista.Modelo, canciones: list[dict]):
        """A cada real, sus datos ciertos (Wikipedia) y si al oyente le gusta ella o su artista."""
        gustan, _ = self.alm.votadas()
        favoritos = {reales.norm(x) for x in gustan.values()}
        for c in canciones:
            if not c.get("artista"):
                continue
            c["gusta"] = "cancion" if c.get("clave") in gustan else "artista" if reales.norm(c["artista"]) in favoritos else None
            if "hechos" in c:
                continue
            try:
                cancion, artista = self._ficha(m, c)
            except InterruptedError:
                raise
            except Exception as e:
                log.warning("Datos de «%s - %s»: %r", c["artista"], c["titulo"], e)
                continue
            c["hechos"], c["hechos_artista"] = (cancion + artista)[:5], artista

    def _ficha(self, m: guionista.Modelo, c: dict) -> tuple[list[str], list[str]]:
        """Los datos de una canción y de su artista, de Wikipedia; se guardan, para no volver a preguntar."""
        f = self.cfg.datos / "fichas" / f"{reales.norm(c['artista'])[:80] or 'x'}.json"
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {"canciones": {}}
        quien, antes = self.cfg.contacto_wikipedia, json.dumps(d)

        def buscar(nombre, pista, que):
            arts = enciclopedia.articulos(nombre, pista, quien)
            if arts is None:  # no se ha podido mirar: otra vez será
                return None
            for a in arts:
                if (h := guionista.hechos_de(m, a["texto"], que)) is not None:
                    return h
            return []
        if "artista" not in d and (h := buscar(c["artista"], "band musician", f"the musician or band {c['artista']}")) is not None:
            d["artista"] = h
        k = reales.norm(c["titulo"])
        if k not in d["canciones"] and (h := buscar(c["titulo"], f"{c['artista']} song", f"the song \"{c['titulo']}\" by {c['artista']}")) is not None:
            d["canciones"][k] = h
        if json.dumps(d) != antes:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
            log.info("Datos de «%s - %s»: %d de la canción, %d del artista", c["artista"], c["titulo"],
                     len(d["canciones"].get(k, [])), len(d.get("artista", [])))
        return d["canciones"].get(k, []), d.get("artista", [])

    @staticmethod
    def _de_biblioteca(c: dict) -> dict:
        return {"titulo": c["title"], "artista": c["artist"], "album": c["album"], "estilo": c["genre"],
                "fuente": {"tipo": "biblioteca", "ruta": c["ruta"]}, "clave": c["sha"], "sha": c["sha"],
                "origen": c["ruta"], "duracion": round(c["duration_ms"] / 1000)}

    @staticmethod
    def _cancion_youtube(r: dict, artista: str, titulo: str) -> dict:
        return {"titulo": titulo, "artista": artista, "estilo": "", "fuente": {"tipo": "youtube", "id": r["id"]},
                "clave": f"yt:{r['id']}", "duracion": r["duracion"]}

    def _peticion_real(self, m: guionista.Modelo, texto: str) -> dict | None:
        """Si la petición pide que suene algo concreto: esa canción (o una del artista), de las carpetas o de YouTube."""
        try:
            artista, titulo, verso = guionista.cancion_pedida(m, texto)
        except Exception as e:
            log.warning("Petición: %r", e)
            return None
        a = ajustes.leer(self.cfg)
        lib = reales.Biblioteca(self.cfg).actualizar(a["carpetas"]) if a["carpetas"] else []
        if verso:
            log.info("Petición: buscan la que dice «%s» (¿%s - %s?)", verso, artista, titulo)
            return self._por_verso(m, verso, artista, titulo, lib)
        if not artista and not titulo:
            return None
        log.info("Petición: piden «%s - %s»", artista, titulo)
        n = reales.norm
        tengo = [c for c in lib if (not artista or n(artista) in n(c["artist"]) or n(c["artist"]) and n(c["artist"]) in n(artista))
                 and (not titulo or n(titulo) in n(c["title"]))]
        if tengo:
            claves = self.alm.claves_recientes(50)
            return self._completar(self._de_biblioteca(self.azar.choice([c for c in tengo if c["sha"] not in claves] or tengo)))
        ideas = [(artista, titulo)] if titulo else self.azar.sample(x := guionista.canciones_de(m, artista), len(x))
        for art, tit in ideas[:6]:
            try:
                if r := reales.encontrar(art, tit):
                    return self._completar(self._cancion_youtube(r, art, tit))
            except Exception as e:
                log.warning("YouTube «%s - %s»: %r", art, tit, e)
        log.info("Petición: no encuentro «%s - %s»", artista, titulo)
        return None

    def _por_verso(self, m: guionista.Modelo, verso: str, artista: str, titulo: str, lib: list[dict]) -> dict | None:
        """La canción que lleva ese verso: primero en las letras de las carpetas; si no, entre lo que propone el modelo
        y lo que da YouTube al buscarlo, comprobando con su letra de LRCLIB que de verdad lo lleva. Si no aparece, nada
        (la petición se hace como una canción nueva sobre eso)."""
        for c in lib:
            if (h := reales.letra_hecha(self.cfg, c["sha"])) and reales.lleva_verso(reales.texto_de(h), verso):
                log.info("Petición: el verso está en «%s - %s» (carpetas)", c["artist"], c["title"])
                return self._completar(self._de_biblioteca(c))
        ideas = [(artista, titulo)] if artista and titulo else []
        for buscar in (lambda: guionista.por_letra(m, verso), lambda: reales.candidatas_youtube(verso)):
            try:
                ideas += buscar()
            except Exception as e:
                log.warning("Petición, candidatas para «%s»: %r", verso, e)
        n, vistas = reales.norm, set()
        for i, (art, tit) in enumerate(ideas):
            if (clave := n(art + tit)) in vistas or len(vistas) >= 10:
                continue
            vistas.add(clave)
            letra = reales.letra_lrclib(self.cfg, art, tit, 0)
            # La que el modelo da por segura vale aunque LRCLIB no tenga su letra; las demás, solo si la letra lo confirma.
            if not (reales.lleva_verso(letra, verso) or (i == 0 and artista and titulo and not letra)):
                continue
            log.info("Petición: el verso está en «%s - %s»", art, tit)
            if suya := next((c for c in lib if n(art) in n(c["artist"]) and n(tit) == n(c["title"])), None):
                return self._completar(self._de_biblioteca(suya))
            try:
                if r := reales.encontrar(art, tit):
                    return self._completar(self._cancion_youtube(r, art, tit))
            except Exception as e:
                log.warning("YouTube «%s - %s»: %r", art, tit, e)
        log.info("Petición: no encuentro ninguna canción que diga «%s»", verso)
        return None

    def _completar(self, x: dict) -> dict:
        """La letra en texto (la sincronizada si ya está, si no la de LRCLIB) y lo común a todas las reales."""
        hecha = reales.letra_hecha(self.cfg, x["sha"]) if x.get("sha") else None
        x["letra"] = reales.texto_de(hecha) or reales.letra_lrclib(self.cfg, x["artista"], x["titulo"], x["duracion"])
        log.info("Canción real (%s): %s - %s%s", x["fuente"]["tipo"], x["artista"], x["titulo"], "" if x["letra"] else ", sin letra")
        return x | {"genero": programador.REAL, "idioma": self.cfg.i.CODIGO, "actual": False}

    def _buscar_youtube(self, m: guionista.Modelo, lib: list[dict], claves: set[str], nombres: set[str],
                    favoritos: list[str] = ()) -> dict | None:
        """Una que proponga el modelo a partir de los artistas del oyente (los de canciones que le gustan, primero) y que
        esté de verdad en YouTube."""
        suyos = list(dict.fromkeys(c["artist"] for c in lib if c["artist"]))
        fav = list(dict.fromkeys(a for a in favoritos if a))
        fav = self.azar.sample(fav, min(6, len(fav)))
        artistas = fav + self.azar.sample([a for a in suyos if a not in fav], min(12 - len(fav), len([a for a in suyos if a not in fav])))
        artistas = artistas or ["Cigarettes After Sex", "Low Roar", "Beach House"]
        estilos = [g["nombre"] for g in ajustes.estilos(self.cfg)][:10]
        recientes = [c for b in self._bloques("WHERE estado<>'fallido' ORDER BY n DESC LIMIT 20")
                     for c in b["guion"].get("canciones", []) if c.get("clave", "").startswith("yt:")]
        tengo = {reales.norm(c["artist"] + c["title"]) for c in lib}
        evitar = [f"{c['artista']} - {c['titulo']}" for c in recientes]
        buscadas = 0
        # Si todo lo que propone ya está en las carpetas o acaba de sonar, otra tanda, diciéndole qué no.
        for tanda in range(2):
            try:
                ideas = guionista.sugerencias(m, artistas, estilos, evitar)
            except Exception as e:
                log.warning("Sugerencias: %r", e)
                return None
            self.azar.shuffle(ideas)
            ya = [f"{a} - {t}" for a, t in ideas if reales.norm(a + t) in nombres | tengo]
            for artista, titulo in ideas:
                if reales.norm(artista + titulo) in nombres | tengo or buscadas >= 6:
                    continue
                buscadas += 1
                try:
                    r = reales.encontrar(artista, titulo, reales.MAX_YT)
                except Exception as e:
                    log.warning("YouTube «%s - %s»: %r", artista, titulo, e)
                    continue
                if r and f"yt:{r['id']}" not in claves:
                    return self._cancion_youtube(r, artista, titulo)
                log.info("YouTube: no encuentro «%s - %s» (o dura más de %d s)", artista, titulo, reales.MAX_YT)
            log.info("YouTube, tanda %d: %d propuestas, %d ya en las carpetas o recientes, %d buscadas sin suerte",
                     tanda + 1, len(ideas), len(ya), buscadas)
            evitar += ya
            if buscadas >= 6:
                break
        return None

    def preparar_reales(self, final: bool = False):
        """El MP3 de cada canción real (copiada o bajada) y, si ya hay letra sincronizada (o es la última pasada), sus
        subtítulos. Las que fallan se quedan sin MP3: musica_hecha las quita."""
        for b in self._turno("escrito"):
            cambio = False
            for i, x in enumerate(b["guion"]["canciones"]):
                mp3, js = self._ruta(b, f"cancion{i}.mp3"), self._ruta(b, f"cancion{i}.json")
                if x["genero"] != programador.REAL or js.exists():
                    continue
                try:
                    if not mp3.exists():
                        f = x["fuente"]
                        origen = Path(f["ruta"]) if f["tipo"] == "biblioteca" else reales.bajar_youtube(f["id"], self.cfg.datos / "youtube")
                        reales.a_mp3(origen, mp3)
                        if not x.get("sha"):
                            x["sha"], x["origen"], cambio = reales._sha(origen), str(origen), True
                    hecha = reales.letra_hecha(self.cfg, x["sha"])
                    if hecha or final:
                        js.write_text(json.dumps({"subtitulos": reales.subtitulos(hecha)}, ensure_ascii=False), encoding="utf-8")
                        if x["fuente"]["tipo"] == "youtube" and x.get("origen"):  # ya convertida y con letra: el original sobra
                            Path(x["origen"]).unlink(missing_ok=True)
                except Exception as e:
                    log.warning("Canción real «%s - %s»: %r", x["artista"], x["titulo"], e)
                    mp3.unlink(missing_ok=True)
            if cambio:
                self._guarda(b, "escrito")

    def trabajos_letras(self) -> list[dict]:
        """Las reales ya preparadas que aún no tienen letra sincronizada."""
        return [{"audio": x["origen"], "sha": x["sha"], "title": x["titulo"], "artist": x["artista"], "album": x.get("album", ""),
                 "duration_ms": x["duracion"] * 1000}
                for b in self._turno("escrito") for i, x in enumerate(b["guion"]["canciones"])
                if x["genero"] == programador.REAL and x.get("sha") and self._ruta(b, f"cancion{i}.mp3").exists()
                and not self._ruta(b, f"cancion{i}.json").exists() and not reales.letra_hecha(self.cfg, x["sha"])]

    def trabajos_musica(self, con_coletillas: bool) -> list[dict]:
        return [{"salida": str(self._ruta(b, f"cancion{i}.mp3")), "estilo": x["estilo"], "letra": x["letra"],
                 "duracion": x["duracion"], "idioma": x.get("idioma", self.cfg.i.CODIGO)} for b in self._turno("escrito") for i, x in enumerate(b["guion"]["canciones"])
                if x["genero"] != programador.REAL and not self._ruta(b, f"cancion{i}.json").exists()] + (
            self._trabajos_coletilla(coletillas.trabajo_musica, "musica.mp3") if con_coletillas else [])

    def musica_hecha(self):
        for b in self._turno("escrito"):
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

    def trabajos_voz(self) -> list[dict]:
        trabajos = []
        anterior = self.alm.ultima_cancion()
        anterior = anterior and anterior["titulo"]
        for b in self._turno("musicado"):
            g = b["guion"]
            if g.get("rehablar") or self._ya_sono(b):  # antes hay que escribirla otra vez, o ya no hace falta
                continue
            # Si lo que suena antes ya no es lo que se comentaba, fuera el comentario. Lo que vuelve a la cola ya está en ella.
            if g.get("republicar"):
                pass
            elif b["plan"]["molde"] != "peticion" and g["anterior"] != anterior:
                resto = [t for t in g["turnos"] if t["parte"] != "salida"]
                if len(resto) != len(g["turnos"]):
                    log.info("Bloque %s: sin comentar la canción anterior, que ya no es «%s»", b["id"], g["anterior"])
                    g["turnos"], g["anterior"] = resto, anterior
                    self._guarda(b, "musicado")
                    self._ruta(b, "charla.json").unlink(missing_ok=True)
            if b["plan"]["molde"] != "peticion" and not g.get("republicar"):
                anterior = g["canciones"][-1]["titulo"]
            if not self._ruta(b, "charla.json").exists():
                trabajos.append({"salida": str(self._ruta(b, "charla.wav")), "turnos": g["turnos"],
                                 "idioma": self.cfg.i.CODIGO, "tomas": 3, "rango": 1.08, "minimo": self.cfg.i.MINIMO})
        return trabajos + self._trabajos_coletilla(coletillas.trabajo_voz, "voz.wav")

    def voz_hecha(self):
        for b in self._turno("musicado"):
            if b["guion"].get("rehablar"):
                continue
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
            # Las charlas no dicen "hoy" ni "ayer": una noticia de dos o tres días sigue valiendo.
            caduca = nota["fecha"] + 4 * 24 * 3600 if nota and not b["plan"].get("peticion") else None
            dur, gan = g["charla_medida"]
            voces = list(dict.fromkeys(t["voz"] for t in g["turnos"]))
            nombres = [v.title() for v in voces]
            quien = nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} {self.cfg.i.Y} {nombres[-1]}"
            titulo = f"{quien}: {self.cfg.i.TITULO_PETICION}" if b["plan"].get("peticion") and not nota else f"{quien}: {nota['titulo']}" if nota else (
                f"{quien}: {b['plan']['asunto']}" if b["plan"]["asunto"] else f"{quien}, {self.cfg.i.TITULO_SUELTO}")
            f = self._ruta(b, "charla.wav")
            info = {"subtitulos": subs(f.with_suffix(".json")), "voces": voces, "fuentes": fuentes, "bloque": b["id"],
                    "turnos": g["turnos"], "material": g["material"], "peticion": b["plan"]["molde"] == "peticion",
                    "idioma": g.get("habla", self.cfg.i.CODIGO)}
            if g.pop("republicar", None):
                # Ya estaba en la cola, con sus canciones: solo cambia la voz, en el mismo sitio.
                if self.alm.reemplazar(f"{b['id']}-charla", audio.a_mp3(f), titulo, dur, gan, info):
                    log.info("Bloque %s: charla cambiada en la cola", b["id"])
                self._guarda(b, "publicado")
                continue
            self.alm.anadir(audio.a_mp3(f), "locucion", titulo, dur, gan, info, caduca, pid=f"{b['id']}-charla")
            for i, x in enumerate(g["canciones"]):
                f = self._ruta(b, x["archivo"])
                info = {"subtitulos": subs(f.with_suffix(".json")), "letra": "" if x["letra"] == "[Instrumental]" else x["letra"], "estilo": x["estilo"],
                        "genero": x["genero"], "bloque": b["id"], "peticion": b["plan"]["molde"] == "peticion"}
                if x.get("artista"):
                    info |= {"artista": x["artista"], "fuente": x["fuente"]["tipo"], "clave": x["clave"]}
                if x["actual"]:  # muy pegada a la actualidad: solo se repite unos días
                    info["repetible_hasta"] = time.time() + 5 * 86400
                self.alm.anadir(f, "cancion", x["titulo"], x["duracion_real"], x["ganancia"], info,
                                pid=f"{b['id']}-c{i}")
            if b["plan"]["molde"] == "peticion":
                self.alm.adelantar([f"{b['id']}-charla"] + [f"{b['id']}-c{i}" for i in range(len(g["canciones"]))])
            self._guarda(b, "publicado")
            log.info("Bloque %s en la cola (%s)", b["id"], self.cfg.idioma)
        self._publicar_coletillas()
        self.recoger()

    def recoger(self):
        """Borra las copias de trabajo de lo publicado o fallido."""
        bloques = self._en("planeado", "escrito", "musicado", "locutado")
        vivos = {b["id"] for b in bloques}
        conocidos = {f["id"] for f in self.db.execute("SELECT id FROM bloques")}
        for d in self.taller.iterdir() if self.taller.exists() else ():
            if d.is_dir() and d.name in conocidos and d.name not in vivos:
                shutil.rmtree(d, ignore_errors=True)
        # Lo bajado de YouTube se borra al convertirlo; lo que queda es de bloques que fallaron o se descartaron.
        yt = self.cfg.datos / "youtube"
        usados = {x["fuente"]["id"] for b in bloques for x in b["guion"].get("canciones", [])
                  if x.get("fuente", {}).get("tipo") == "youtube"}
        for f in yt.iterdir() if yt.exists() else ():
            try:
                if f.name.split(".")[0] not in usados and f.stat().st_mtime < time.time() - 3600:
                    f.unlink()
            except OSError:
                pass

    def minutos(self) -> float:
        return sum(p["duracion"] for p in self.alm.cola()) / 60

    def a_medias(self) -> bool:
        return bool(self._en("planeado", "escrito", "musicado", "locutado"))

    def peticion_a_medias(self) -> bool:
        return any(b["plan"]["molde"] == "peticion" for b in self._en("planeado", "escrito", "musicado", "locutado"))


class Director:
    """Hace trabajar a las emisoras con una sola GPU: cada modelo se carga una vez para todas."""

    def __init__(self, productores: list[Productor], parar: threading.Event | None = None):
        self.productores, self.parar = productores, parar or threading.Event()
        self.cfg = productores[0].cfg
        self.taller = productores[0].taller
        self.activos = list(productores)
        self.urgente = False  # haciendo solo una petición; lo demás espera
        self.cortada = False  # la fase se ha dejado a medias porque ha llegado una petición
        self.con_molde = False
        self.restan: dict[Productor, int] = {}
        self.gpu = gpu.Turnos(self.cfg.gpuswap, self.parar)
        for p in productores:
            p.hay_prisa = self.hay_prisa

    def hay_prisa(self) -> bool:
        """Ha llegado una petición mientras se hacía otra cosa, o GPU Swap necesita la GPU para algo más urgente."""
        if self.gpu.cortada():
            return True
        return not self.urgente and not self.con_molde and any(p.peticiones.siguiente() for p in self.productores)

    def _por_turno(self) -> list[Productor]:
        """Primero, la que menos tiene en cola."""
        return sorted(self.activos, key=lambda p: p.minutos())

    def _trabajar(self, trabajos: list[dict], f, *args):
        """Lanza un trabajo en la GPU; si llega una petición, se le pide que pare al acabar lo que tiene entre manos."""
        alto = f.with_suffix(".alto")
        f.parent.mkdir(parents=True, exist_ok=True)
        alto.unlink(missing_ok=True)
        f.write_text(json.dumps(trabajos, ensure_ascii=False), encoding="utf-8")

        cortada_gpu = False

        def vigilar():
            if self.gpu.cortada():
                raise gpu.GpuCortada  # la GPU hace falta ya: se mata el trabajo (lo hecho se queda)
            if not alto.exists() and self.hay_prisa():
                alto.touch()
        try:
            ejecutar(*args, vigilar=vigilar)
        except TimeoutError as e:
            log.warning("%s", e)
        except gpu.GpuCortada:
            cortada_gpu = True
        finally:
            self.cortada = alto.exists() or cortada_gpu
            alto.unlink(missing_ok=True)

    def _en_llama_swap(self) -> bool:
        c = self.cfg
        try:
            r = httpx.get(f"{c.llama_swap}/v1/models", timeout=3)
            return c.modelo_llm in {m["id"] for m in r.json()["data"]}
        except (httpx.HTTPError, ValueError, KeyError):
            return False

    def _recurso_llm(self, hay: bool) -> str:
        """Cómo llama GPU Swap al modelo que va a escribir: «qwen4» (Strata) o «bonsai» (el resto, y el propio)."""
        return "qwen4" if hay and "qwen4" in self.cfg.modelo_llm.lower() else "bonsai"

    @contextmanager
    def _llm(self, hay: bool):
        """El modelo compartido de Llama-Swap (Qwen4 en Strata); si Llama-Swap no está en marcha, un Bonsai propio."""
        c = self.cfg
        if hay:
            yield c.llama_swap, c.modelo_llm
            return
        log.info("Llama-Swap no está en marcha (o no tiene %s): uso un llama-server propio", c.modelo_llm)
        cmd = [c.bonsai / "bin/cuda/llama-server.exe", "-m", c.bonsai / c.bonsai_modelo, "--spec-type", "draft-mtp",
               "--spec-draft-n-min", "0", "--spec-draft-n-max", "3", "--spec-draft-p-min", "0", "--jinja", "-fa", "on",
               "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--parallel", "1", "-ngl", "99", "-c", "16384",
               "--host", "127.0.0.1", "--port", c.puerto_llm]
        with servidor(cmd, c.bonsai, c.datos / "logs/bonsai.log", f"http://127.0.0.1:{c.puerto_llm}/health", self.parar):
            yield c.puerto_llm, None

    # -- Fases
    def escribir(self, cuantos: dict[Productor, int], molde: str | None = None):
        ps = [p for p in self._por_turno() if p.hay_que_escribir(cuantos.get(p, 0))]
        if not ps:
            return
        frescas = {p: p.frescas(cuantos.get(p, 0)) for p in ps}
        self.restan = {}
        hay = self._en_llama_swap()
        with self.gpu.turno([self._recurso_llm(hay)], 120 * len(ps), "escribir"), self._llm(hay) as (base, modelo):
            for p in ps:
                n = cuantos.get(p, 0)
                if self.hay_prisa():
                    self.restan[p] = n
                    self.cortada = True
                    continue
                m = guionista.Modelo(base, self.parar, p.cfg.i, ajustes.leer(p.cfg)["tono"], modelo, self.gpu.cortada)
                try:
                    if r := p.escribir(m, n, molde, frescas[p]):
                        self.restan[p] = r
                except gpu.GpuCortada:  # a mitad de un bloque: se queda «planeado» y se sigue luego
                    self.restan[p] = n
                self.cortada = self.cortada or self.hay_prisa()

    def musicar(self):
        ps = [p for p in self._por_turno() if p._turno("escrito")]
        if not ps:
            return
        c = self.cfg
        for p in ps:
            p.preparar_reales()
        if trabajos := [x for p in ps for x in p.trabajos_letras()]:
            f = self.taller / "letras.json"
            t = time.perf_counter()
            with self.gpu.turno(["letras"], 60 * len(trabajos), "letras"):
                self._trabajar(trabajos, f, [c.letras / ".venv/Scripts/python.exe", c.letras / "trabajo.py", f],
                               c.letras, c.datos / "logs/letras.log", 120 + 120 * len(trabajos), self.parar)
            log.info("Letras: %d canciones reales en %.0f s", len(trabajos), time.perf_counter() - t)
            if self.cortada:
                return
        for p in ps:
            p.preparar_reales(final=True)
        for intento in range(2):
            trabajos = [x for p in ps for x in p.trabajos_musica(not intento)]
            if not trabajos:
                break
            f = self.taller / "ace.json"
            t = time.perf_counter()
            with self.gpu.turno(["acestep"], 45 + 15 * len(trabajos), "música"):
                self._trabajar(trabajos, f, [c.ace / ".venv/Scripts/python.exe", c.trabajos / "ace.py", f], c.ace,
                               c.datos / "logs/ace.log", 150 + 90 * len(trabajos), self.parar)
            log.info("Música: %d piezas en %.0f s", len(trabajos), time.perf_counter() - t)
            if self.cortada:
                return
        for p in ps:
            p.musica_hecha()

    def locutar(self):
        ps = [p for p in self._por_turno() if p._turno("musicado")]
        if not ps:
            return
        c = self.cfg
        if trabajos := [x for p in ps for x in p.trabajos_voz()]:
            f = self.taller / "libra.json"
            t = time.perf_counter()
            with self.gpu.turno(["libra"], 35 * len(trabajos), "voz"):
                self._trabajar(trabajos, f, [c.libra_python, c.trabajos / "libra.py", c.libra_modelo, f], c.datos,
                               c.datos / "logs/libra.log", 90 + 90 * len(trabajos), self.parar, {"HF_HUB_OFFLINE": "1"})
            if self.cortada:
                return
            log.info("Voz: %d piezas en %.0f s", len(trabajos), time.perf_counter() - t)
        for p in ps:
            p.voz_hecha()

    def publicar(self):
        for p in self._por_turno():
            p.publicar()
        self.recoger()

    def recoger(self):
        """El espacio es de todas: si se pasan del tope, cada una cede lo que le toca."""
        for p in self.productores:
            p.recoger()
        tope = ajustes.leer(self.cfg)["tope_gb"] * 10**9
        ocupa = {p: p.alm.ocupado() for p in self.productores}
        total = sum(ocupa.values())
        for p, b in ocupa.items():
            n, bytes_ = p.alm.limpiar(int(b * tope / total) if total > tope else tope)
            if n:
                log.info("Espacio (%s): borrado el audio de %d piezas (%.0f MB)", p.cfg.idioma, n, bytes_ / 1e6)

    # -- Bucle
    def _con_peticion(self) -> Productor | None:
        """La emisora con una petición a medias o, si no, la que tiene la más antigua."""
        if medias := [p for p in self.productores if p.peticion_a_medias()]:
            return medias[0]
        esperan = [(x["creada"], k) for k, p in enumerate(self.productores) if (x := p.peticiones.siguiente())]
        return self.productores[min(esperan)[1]] if esperan else None

    def atender(self):
        """Las peticiones, de una en una y por orden de llegada, de principio a fin."""
        self.cortada, self.urgente = False, True
        try:
            while p := self._con_peticion():
                medias = p.peticion_a_medias()
                log.info("Petición a medias" if medias else "Hay una petición: va antes que lo demás")
                p.al_dia()
                self.activos, p.urgente = [p], True
                self.escribir({} if medias else {p: 1})
                self.musicar()
                self.locutar()
                self.publicar()
                p.urgente = False
        finally:
            self.urgente, self.activos = False, list(self.productores)
            for p in self.productores:
                p.urgente = False

    def lote(self, cuantos: dict[Productor, int], molde: str | None = None):
        self.con_molde = bool(molde)
        self._fase(lambda: self.escribir(cuantos, molde), lambda: self.escribir(dict(self.restan)))
        self._fase(self.musicar, self.musicar)
        self._fase(self.locutar, self.locutar)
        self.publicar()
        self.gpu.suelto()

    def _fase(self, hacer, seguir):
        """Una fase del lote; las peticiones que lleguen se hacen enteras antes de seguir con ella."""
        if not self.con_molde:
            self.atender()
        self.al_dia()
        hacer()
        while self.cortada:
            resto = dict(self.restan)
            self.atender()
            self.restan = resto
            seguir()

    def al_dia(self):
        """Antes de cada fase: si han cambiado los locutores de Mix, que no se grabe nada en el idioma de antes."""
        for p in self.productores:
            p.al_dia()

    def reparto(self) -> dict[Productor, int]:
        """Cuántos bloques hacen falta en cada emisora. Solo van juntas si las dos andan cortas: si no, la que se oye esperaría el doble."""
        minutos = {p: p.minutos() for p in self.productores}
        # Mix empieza antes: sus lotes tardan más (bajar canciones y sacarles la letra).
        umbral = {p: self.cfg.cola_minima + (10 if p.real else 0) for p in self.productores}
        van = [p for p, m in minutos.items() if m < umbral[p]]
        if not van:
            return {}
        # Si no hay ni qué repetir, un solo bloque, para que suene algo cuanto antes.
        if vacias := [p for p in van if not p.alm.hay_algo()]:
            return {p: 1 for p in vacias}
        return {p: self.cfg.bloques_por_lote if len(van) == 1 else max(1, self.cfg.bloques_por_lote - 1) for p in van}

    def producir(self):
        espera = 15
        try:
            self.recoger()
        except Exception:
            log.exception("No se ha podido limpiar")
        while not self.parar.is_set():
            try:
                self.al_dia()
                if any(p.a_medias() for p in self.productores):
                    log.info("Sigo con lo que quedó a medias")
                    self.lote({})
                elif any(p.peticiones.siguiente() for p in self.productores):
                    self.con_molde = False
                    self.atender()
                elif cuantos := self.reparto():
                    t = time.perf_counter()
                    log.info("En cola: %s. Preparo un lote", ", ".join(f"{p.cfg.idioma} {p.minutos():.0f} min" for p in self.productores))
                    self.lote(cuantos)
                    log.info("Lote listo en %.1f minutos; en cola: %s", (time.perf_counter() - t) / 60,
                             ", ".join(f"{p.cfg.idioma} {p.minutos():.0f} min" for p in self.productores))
                espera = 15
            except gpu.GpuCortada:
                log.info("GPU: cortado por algo más urgente; sigo cuando vuelva a haber turno")
                espera = 5
            except InterruptedError:
                break
            except Exception:
                espera = min(espera * 2, 600)
                log.exception("Fallo al producir; vuelvo a probar en %d s", espera)
            self.parar.wait(espera)
