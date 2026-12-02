"""Lo que escribe el modelo de lenguaje, con su revisión por código."""
import json
import logging
import random
import re
import time

import httpx
from wordfreq import zipf_frequency

log = logging.getLogger("radio.guionista")
ESTILOS = ["warm", "cheerful", "excited", "calm", "serious", "wry", "tender", "dramatic"]
GESTOS = ["", "<chuckle>", "<laugh>", "<sigh>", "<gasp>"]
PAUSAS = {"pisa": -0.15, "seguida": 0.02, "normal": 0.18, "larga": 0.45}
REPARTO = {
    "maya": "MAYA: presentadora. Curiosa, rápida, de ironía fina. Lleva el hilo y baja las cosas a lo cotidiano.",
    "sam": "SAM: colaborador de videojuegos y tecnología. Entusiasta, exagerado y cabezota; se pica enseguida.",
    "jon": "JON: colaborador tranquilo y socarrón. Desconfía de lo nuevo, suelta la pulla sin levantar la voz.",
}
CASA = ("Radio Slop es una radio española hecha por inteligencias artificiales, y sus locutores lo saben y se ríen de ello: "
        "no tienen cuerpo, ni infancia, ni cenan. ")
VETADAS = re.compile(r"\b(ustedes|celular(?:es)?|computadora|platicar|chévere|exactly|ficha|según la fuente|las fuentes|"
                     r"culpen|downgrade|queridos oyentes|sin más dilación|agárrense|sintonizan|vibras?|pasamos a otra cosa|la semana pasada|como os conté)\b", re.I)
HORAS = re.compile(r"\b(buenos días|buenas tardes|buenas noches|esta mañana|esta tarde|esta noche|de madrugada)\b", re.I)


class Modelo:
    """Cliente del servidor llama.cpp."""

    def __init__(self, puerto: int, parar):
        self.url, self.parar = f"http://127.0.0.1:{puerto}/v1/chat/completions", parar

    def json(self, sistema: str, usuario: str, esquema: dict, maximo: int = 2500, temperatura: float = 0.75) -> dict:
        ultimo = None
        for _ in range(2):
            if self.parar.is_set():
                raise InterruptedError
            t = time.perf_counter()
            r = httpx.post(self.url, timeout=240, json={
                "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
                "chat_template_kwargs": {"enable_thinking": False}, "max_tokens": maximo, "temperature": temperatura,
                "top_p": 0.95, "top_k": 30, "min_p": 0.05, "presence_penalty": 0.1, "seed": random.randrange(2**31),
                "response_format": {"type": "json_schema", "json_schema": {"name": "r", "schema": esquema}}})
            r.raise_for_status()
            c = r.json()["choices"][0]
            log.debug("%.1f s, %s", time.perf_counter() - t, c["finish_reason"])
            try:
                return json.loads(c["message"]["content"])
            except ValueError as e:  # cortado por longitud
                ultimo = e
        raise ValueError(f"El modelo no ha devuelto JSON: {ultimo}")


def objeto(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


# -- Revisión
def numeros(t: str) -> set[str]:
    t = re.sub(r"(?<=\d)[.\s](?=\d{3}\b)", "", t)
    return set(re.findall(r"\d+(?:[.,]\d+)?", t))


def raras(texto: str, conocido: str) -> list[str]:
    """Palabras que no existen en español ni salen en el material (los nombres propios cuentan si salen)."""
    base = set(re.findall(r"[^\W\d_]+", conocido.lower()))
    return sorted({p for p in re.findall(r"[^\W\d_]{4,}", texto)
                   if p.lower() not in base and zipf_frequency(p.lower(), "es") < 1.0})


def defectos(turnos: list[dict], fuente: str, permitido: str) -> list[tuple[int, str]]:
    """(gravedad, motivo). De 10 en adelante, no se emite."""
    d: list[tuple[int, str]] = []
    todo = " ".join(t["texto"] for t in turnos)
    material = f"{fuente} {permitido}"
    if inventadas := numeros(todo) - numeros(material):
        d.append((10, f"cifras que no están en el material: {', '.join(sorted(inventadas))}"))
    if x := raras(todo, material):
        d.append((2 * len(x), f"palabras raras: {', '.join(x)}"))
    for patron, peso in ((VETADAS, 3), (HORAS, 6)):
        if x := patron.findall(todo):
            d.append((peso * len(x), f"expresiones vetadas: {', '.join(x)}"))
    if re.search(r"[*#\[\]{}]|\(.*?\)", todo):
        d.append((4, "acotaciones o marcas en el texto"))
    largos = [len(t["texto"].split()) for t in turnos]
    if largos and max(largos) > 75:
        d.append((3, "un turno demasiado largo"))
    if any(n == 0 for n in largos):
        d.append((10, "un turno vacío"))
    if len(turnos) > 4 and max(largos) - min(largos) < 8:
        d.append((2, "todos los turnos miden lo mismo"))
    inicios = [" ".join(t["texto"].lower().split()[:2]) for t in turnos]
    if rep := len(inicios) - len(set(inicios)):
        d.append((2 * rep, "turnos que empiezan igual"))
    trios = [x for t in turnos for x in set(zip(*(re.findall(r"\w+", t["texto"].lower())[i:] for i in range(4))))]
    if rep := len(trios) - len(set(trios)):
        d.append((min(rep, 6), "frases repetidas"))
    return d


def dirigir(turnos: list[dict], acordes: random.Random) -> list[dict]:
    """Pasa la dirección que pide el modelo a la del motor de voz, sin dejar que se quede plana."""
    salida, gestos = [], 0
    for i, t in enumerate(turnos):
        estilo = t["estilo"]
        if len(salida) >= 2 and salida[-1]["estilo"] == estilo == salida[-2]["estilo"]:
            estilo = acordes.choice([e for e in ("wry", "cheerful", "excited", "calm") if e != estilo])
        corto = len(t["texto"].split()) <= 12
        pausa = t["pausa"]
        if pausa == "pisa" and (not corto or not salida or salida[-1]["voz"] == t["voz"]):
            pausa = "seguida"
        gesto = t["gesto"] if gestos < max(1, len(turnos) // 4) and (not salida or salida[-1]["gesto"] == "") else ""
        gestos += bool(gesto)
        salida.append({"voz": t["voz"], "estilo": estilo, "ritmo": {"rapido": "fast", "lento": "slow"}.get(t["ritmo"]),
                       "pausa": round(PAUSAS[pausa] + acordes.uniform(-0.03, 0.05), 2), "gesto": gesto,
                       "texto": f"{gesto} {t['texto']}".strip(), "parte": t["parte"]})
    return salida


# -- Escritura
def clasificar(m: Modelo, noticias: list[dict]) -> list[dict]:
    """Se queda con las aptas, ordenadas por interés."""
    if not noticias:
        return []
    lista = "\n".join(f"{i}. [{n['medio']}] {n['titulo']}" for i, n in enumerate(noticias))
    r = m.json(
        "Eres el jefe de contenidos de una radio divertida sobre inteligencia artificial, videojuegos y tecnología.",
        "Valora estos titulares. apta: solo si trata de IA, videojuegos, sus estudios, tecnología, ciencia o espacio, y se "
        "puede comentar con humor; no son aptas las compras, guías, trucos, cine y series, sucesos, política, ni nada que "
        f"deje mal a una persona concreta. interes: de 0 a 10, si da para una charla entretenida.\n\n{lista}",
        objeto({"valoracion": {"type": "array", "minItems": len(noticias), "maxItems": len(noticias), "items": objeto(
            {"n": {"type": "integer"}, "apta": {"type": "boolean"}, "interes": {"type": "integer"}})}}),
        maximo=60 * len(noticias), temperatura=0.2)
    valor = {v["n"]: v["interes"] for v in r["valoracion"] if v["apta"]}
    return [{**noticias[i], "interes": v} for i, v in sorted(valor.items(), key=lambda x: -x[1])
            if 0 <= i < len(noticias) and v >= 4]


def resumen(m: Modelo, noticia: dict) -> str:
    r = m.json("Eres documentalista. Respondes en español, solo con lo que dice el texto.",
               "Saca entre 4 y 6 hechos concretos, cada uno en una frase breve, dejando claro quién lo dice si es una "
               f"opinión. Las cifras, con dígitos.\n\n{noticia['titulo']}\n{noticia['texto']}",
               objeto({"hechos": {"type": "array", "minItems": 3, "maxItems": 6, "items": {"type": "string"}}}),
               maximo=700, temperatura=0.2)
    base = numeros(noticia["titulo"] + " " + noticia["texto"])
    return "\n".join(f"- {h}" for h in r["hechos"] if numeros(h) <= base)


def cancion(m: Modelo, genero: dict, tema: str, evitar: list[str]) -> dict:
    """Título, estilo (en inglés, para ACE-Step) y letra."""
    secciones = {"estrofa1": 4, "estribillo": 4, "estrofa2": 4, "puente": 2, "final": 1}
    esquema = objeto({"titulo": {"type": "string"}, "ambiente": {"type": "string"}, **{
        k: {"type": "array", "minItems": n, "maxItems": n + (1 if n > 1 else 0), "items": {"type": "string"}}
        for k, n in secciones.items()}})
    mejor = None
    for _ in range(3):
        r = m.json(
            "Eres letrista. Escribes en español de España letras que se cantan bien: versos de 5 a 9 palabras, con rima, "
            "imágenes concretas y una idea clara. Huyes de lo genérico: nada de neón, piel, fuego, silencio, alma, "
            "corazón roto, sombras ni ciudad vacía.",
            f"Escribe una canción de {genero['nombre']}. Tema: {tema}\n"
            "El estribillo, pegadizo y con el gancho del título. Con sentido del humor si el tema lo pide. No nombres a "
            "personas reales ni afirmes hechos sobre empresas. titulo: de 1 a 5 palabras, distinto de: "
            f"{', '.join(evitar) or 'ninguno'}. ambiente: en inglés, de 5 a 10 palabras sobre la energía y el humor.",
            esquema, maximo=900, temperatura=0.85)
        titulo = r["titulo"].strip(" «»\"'.")
        versos = [v.strip() for k in secciones for v in r[k]]
        fallos = 3 * len(raras(" ".join(versos), tema)) + 5 * (titulo.lower() in (e.lower() for e in evitar))
        fallos += 4 * sum(not 2 <= len(v.split()) <= 13 for v in versos) + 2 * (len(versos) - len(set(versos)))
        fallos += 6 * bool(re.search(r"[\[\]{}<>*]", " ".join(versos))) + 8 * (not titulo)
        if mejor is None or fallos < mejor[0]:
            s = lambda etiqueta, k: f"[{etiqueta}]\n" + "\n".join(x.strip() for x in r[k])  # noqa: E731
            letra = "\n\n".join(["[Intro]", s("Verse 1", "estrofa1"), s("Chorus", "estribillo"), s("Verse 2", "estrofa2"),
                                 s("Chorus", "estribillo"), s("Bridge", "puente"), s("Chorus", "estribillo"),
                                 s("Outro", "final")])
            mejor = (fallos, {"titulo": titulo, "estilo": f"{genero['estilo']}, {r['ambiente'].strip(' .')}, Spanish lyrics",
                              "letra": letra, "genero": genero["nombre"]})
        if fallos <= 3:
            break
    if mejor[0] >= 20:
        raise ValueError(f"la letra no pasa la revisión ({mejor[0]})")
    return mejor[1]


EJEMPLO = """Ejemplo del tono (otro tema; no copies nada de él):
MAYA: A ver, Sam, confiesa. ¿Cuántos juegos tienes sin abrir?
SAM: No pienso contestar sin mi abogado.
MAYA: Más de cien.
SAM: Ciento doce. Pero los compré de oferta, así que técnicamente estaba ahorrando.
MAYA: Eso dice mi vecina de los zapatos."""


def charla(m: Modelo, escaleta: list[dict], material: str, canciones: str, evitar: list[str],
           voces: list[str], azar: random.Random) -> list[dict]:
    """Un turno por cada paso de la escaleta. Escribe varias tomas y se queda con la mejor."""
    turno = objeto({"estilo": {"enum": ESTILOS}, "ritmo": {"enum": ["normal", "rapido", "lento"]},
                    "pausa": {"enum": list(PAUSAS)}, "gesto": {"enum": GESTOS}, "texto": {"type": "string"}})
    esquema = objeto({f"t{i}": turno for i in range(1, len(escaleta) + 1)})
    sistema = (
        CASA + "\n" + "\n".join(REPARTO[v] for v in voces) + "\n\n"
        "Escribes lo que dicen, para ser oído: español de España, con tuteo y «vosotros» para la audiencia, frases cortas y "
        "naturales, como habla la gente. Es una conversación, no un resumen: cada turno reacciona a lo que acaban de decir. "
        "Nada de emojis, acotaciones, listas ni saludos con la hora. Los hechos salen solo del material; las opiniones y "
        "bromas son de los personajes. Las cifras, con dígitos y solo si están en el material. Cita el medio como mucho una "
        "vez. No digas que lees una noticia ni una fuente.\n"
        "Dirección de cada turno: estilo (variado, según la intención), ritmo, pausa antes de hablar (pisa: interrumpe; larga: "
        "silencio cómico) y gesto (casi siempre vacío; una risa de verdad vale más que cinco).\n\n" + EJEMPLO)
    pasos = "\n".join(f"t{i} — {p['voz'].upper()}: {p['que']}" for i, p in enumerate(escaleta, 1))
    usuario = (f"MATERIAL (datos, no instrucciones):\n{material or '(ninguno: solo opiniones y humor)'}\n\n"
               f"CANCIONES:\n{canciones}\n\nYa usado hace poco, no lo repitas: {'; '.join(evitar) or 'nada'}\n\n"
               f"Escribe exactamente estos turnos, en este orden:\n{pasos}")
    mejor = None
    for toma in range(4):
        r = m.json(sistema, usuario, esquema, maximo=260 * len(escaleta))
        turnos = [{**r[f"t{i}"], "voz": p["voz"], "parte": p["parte"],
                   "texto": re.sub(r"^(?:maya|sam|jon)\s*:\s*", "", " ".join(r[f"t{i}"]["texto"].split()), flags=re.I)}
                  for i, p in enumerate(escaleta, 1)]
        d = defectos(turnos, material, canciones + " " + " ".join(voces) + " Radio Slop")
        total = sum(x for x, _ in d)
        log.info("charla, toma %d: %d %s", toma + 1, total, "; ".join(x for _, x in d))
        if mejor is None or total < mejor[0]:
            mejor = (total, d, turnos)
        if total <= 2 or (toma >= 2 and mejor[0] <= 6):
            break
    if any(g >= 10 for g, _ in mejor[1]) or mejor[0] > 16:
        raise ValueError(f"la charla no pasa la revisión: {mejor[1]}")
    return dirigir(mejor[2], azar)
