"""Noticias por RSS."""
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger("radio.noticias")
POR_MEDIO = 7  # los que publican mucho no se comen a los demás
CONTENIDO = "{http://purl.org/rss/1.0/modules/content/}encoded"
HORAS = 36
# Fuera antes de llegar al modelo: compras y tragedias. Las polémicas de empresas y personajes públicos sí valen.
VETO = re.compile(
    r"\b(ofertas?|rebaj\w+|descuento\w*|chollo\w*|black friday|cyber \w+|regalazo|gangas?|barat[oa]s?|por menos de|al mejor precio|a precio de|"
    r"deals?|sale|save \$|off at|best \w+ (?:for|of|in)|review|hints?|wordle|walkthrough|how to|codes|dead|deaths?|dies|died|kill\w*|murder\w*|"
    r"rap(?:e|ed|ist)|sexual\w*|assault\w*|child(?:ren)? abuse|csam|war|missiles?|iran|ukrain\w+|russia\w*|shooting|terror\w*|bomb\w*|horoscope|"
    r"lidl|aldi|amazon (?:tiene|tira|vende|desploma)|mejores .* (?:de|del|para)|análisis de|guía|trucos?|códigos?|cómo (?:conseguir|hacer|ver)|dónde ver|horóscopo|receta|"
    r"muert\w+|mue?re\w*|fallec\w+|asesin\w+|suicid\w+|viola(?:ción|dor\w*|da)|abusos?|agresi\w+ sexual\w*|acos\w+ sexual|guerra|misil\w*|irán|"
    r"israel\w*|gaza|ucrania\w*|rusia|atentado\w*|terror(?:ismo|ista\w*)|bomba\w*|tiroteo\w*|elecciones|pederast\w+)\b", re.I)
# Y aunque el titular sea inocente: el texto va de una desgracia.
GRAVE = re.compile(r"\b(víctimas?|asesin\w+|suicid\w+|(?:abusos?|agresi\w+) sexual\w*|sobredosis|fallecid\w+|murieron|victims?|murder\w*|overdos\w+|killed)\b", re.I)
SOBRA = [re.compile(r"The post\b.*", re.S), re.compile(r"(?:Follow|Sign up|Subscribe to) .*", re.S), re.compile(r"More on .*", re.S),
         re.compile(r"\{\"videoId.*?\}", re.S), re.compile(r"\bEn (?:Xataka|Vida ?Extra|3DJuegos|Genbeta|Espinof|Applesfera|Trendencias|Motorpasión)\w*(?: \w+)?\s*\|.*", re.S),
         re.compile(r"- La noticia\b.*", re.S), re.compile(r"La entrada .{5,200} (?:se publicó|aparece|apareció) (?:primero )?en .*", re.S), re.compile(r"The post\b.*", re.S),
         re.compile(r"Imagen(?:es)? \|[^.]*")]
VACIAS = set("the an of to in on for and or is are was be it its with by from at as that this not has have will new says de la el los las un una unos unas y o a en que se con por para del al su sus es son ha han lo más como sobre ya no este esta esto ser nuevo nueva".split())


def limpiar(t: str) -> str:
    t = re.sub(r"<(script|style|figure|aside).*?</\1>", " ", t, flags=re.S | re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    for s in SOBRA:
        t = s.sub(" ", t)
    return " ".join(t.split())


def palabras(t: str) -> set[str]:
    return {p for p in re.findall(r"\w{2,}", t.lower()) if p not in VACIAS}


def parecidas(a: str, b: str) -> bool:
    x, y = palabras(a), palabras(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) > 0.5


def leer(xml: bytes, medio: str) -> list[dict]:
    salida = []
    for i in ET.fromstring(xml).findall(".//item"):
        titulo = " ".join(html.unescape(i.findtext("title") or "").split())
        url = (i.findtext("link") or "").strip()
        try:
            fecha = parsedate_to_datetime(i.findtext("pubDate") or "").timestamp()
        except (TypeError, ValueError):
            continue
        texto = limpiar(i.findtext(CONTENIDO) or i.findtext("description") or "")
        if titulo and url.startswith("http") and len(texto) > 600 and not VETO.search(titulo) and len(GRAVE.findall(texto)) < 2:
            salida.append({"url": url, "medio": medio, "titulo": titulo, "texto": texto[:4500], "fecha": fecha})
    return salida


def descargar(direcciones: dict[str, str], horas: float = HORAS, por_medio: int = POR_MEDIO) -> list[dict]:
    """Noticias recientes, de la más nueva a la más vieja, sin repetir asunto entre medios."""
    def uno(medio, url, c):
        try:
            r = c.get(url)
            r.raise_for_status()
            return sorted(leer(r.content, medio), key=lambda n: -n["fecha"])[:por_medio]
        except (httpx.HTTPError, httpx.InvalidURL, ET.ParseError, ValueError) as e:
            log.warning("%s: %r", medio, e)
            return []
    with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c, ThreadPoolExecutor(8) as p:
        todas = [n for l in p.map(lambda x: uno(*x, c), direcciones.items()) for n in l]
    ahora = time.time()
    todas = sorted((n for n in todas if ahora - horas * 3600 < n["fecha"] <= ahora + 3600), key=lambda n: -n["fecha"])
    unicas: list[dict] = []
    for n in todas:
        if not any(parecidas(n["titulo"], u["titulo"]) for u in unicas):
            unicas.append(n)
    return unicas


def buscar(tema: str, noticias: list[dict], cuantas: int = 6) -> list[dict]:
    """Las que más casan con lo que piden, de mejor a peor."""
    t = {p for p in palabras(tema) if p not in ("news", "latest", "about", "talk", "story", "happening", "what", "going", "noticias", "noticia", "último", "últimas", "hablad", "habla", "tema", "pasa", "pasado")}

    def puntos(n):
        titulo, texto = palabras(n["titulo"]), palabras(n["texto"])
        return sum(3 * (p in titulo) + (p in texto) for p in t)
    buenas = sorted(((puntos(n), n["fecha"], n) for n in noticias), key=lambda x: x[:2], reverse=True)
    return [n for p, _, n in buenas[:cuantas] if t and p >= max(4, 1.5 * len(t))]
