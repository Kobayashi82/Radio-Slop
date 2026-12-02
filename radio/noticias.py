"""Noticias por RSS."""
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger("radio.noticias")
FUENTES = {
    "PC Gamer": "https://www.pcgamer.com/rss/",
    "The Register": "https://www.theregister.com/headlines.atom",
    "Futurism": "https://futurism.com/feed",
    "GamesRadar": "https://www.gamesradar.com/rss/",
    "Tom's Hardware": "https://www.tomshardware.com/feeds/all",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
    "404 Media": "https://www.404media.co/rss/",
    "Rock Paper Shotgun": "https://www.rockpapershotgun.com/feed",
    "Eurogamer": "https://www.eurogamer.net/feed",
    "Space.com": "https://www.space.com/feeds/all",
    "Live Science": "https://www.livescience.com/feeds/all",
    "Hackaday": "https://hackaday.com/feed/",
    "Open Culture": "https://www.openculture.com/feed",
    "Atlas Obscura": "https://www.atlasobscura.com/feeds/latest",
}
POR_MEDIO = 7  # los que publican mucho no se comen a los demás
# Solo para buscar lo que se pide.
MAS_FUENTES = {
    "Vida Extra": "https://www.vidaextra.com/feedburner.xml",
    "3DJuegos": "https://www.3djuegos.com/feedburner.xml",
    "Xataka": "https://www.xataka.com/feedburner.xml",
}
CONTENIDO = "{http://purl.org/rss/1.0/modules/content/}encoded"
HORAS = 36
# Fuera antes de llegar al modelo: compras y tragedias. Las polémicas de empresas y personajes públicos sí valen.
VETO = re.compile(
    r"\b(deals?|sale|discount\w*|off at|black friday|cyber (?:monday|week)|cheap\w*|save \$|\$\d+ off|best \w+ (?:for|of|in)|review|hints?|"
    r"wordle|walkthrough|how to|quote of the day|codes|"
    r"dead|deaths?|dies|died|kill\w*|murder\w*|suicid\w+|rap(?:e|ed|ist)|sexual\w*|assault\w*|child(?:ren)? abuse|csam|war|missiles?|iran|"
    r"israel\w*|gaza|ukrain\w+|russia\w*|shooting|terror\w*|bomb\w*|horoscope)\b", re.I)
# Y aunque el titular sea inocente: el texto va de una desgracia.
GRAVE = re.compile(r"\b(victims?|murder\w*|suicid\w+|sexual(?:ly)? (?:assault|abus)\w*|overdos\w+|killed)\b", re.I)
SOBRA = [re.compile(r"The post\b.*", re.S), re.compile(r"(?:Follow|Sign up|Subscribe to) .*", re.S), re.compile(r"More on .*", re.S)]
VACIAS = set("the a an of to in on for and or is are was be it its with by from at as that this but not has have will new says".split())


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


def descargar(sin: list[str] = (), horas: float = HORAS, por_medio: int = 0, mas: dict | None = None) -> list[dict]:
    """Noticias recientes, de la más nueva a la más vieja, sin repetir asunto entre medios."""
    todas: list[dict] = []
    with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
        for medio, url in {**FUENTES, **(mas or {})}.items():
            if medio in sin:
                continue
            try:
                r = c.get(url)
                r.raise_for_status()
                todas += sorted(leer(r.content, medio), key=lambda n: -n["fecha"])[:por_medio or POR_MEDIO]
            except (httpx.HTTPError, ET.ParseError) as e:
                log.warning("%s: %r", medio, e)
    ahora = time.time()
    todas = sorted((n for n in todas if ahora - horas * 3600 < n["fecha"] <= ahora + 3600), key=lambda n: -n["fecha"])
    unicas: list[dict] = []
    for n in todas:
        if not any(parecidas(n["titulo"], u["titulo"]) for u in unicas):
            unicas.append(n)
    return unicas


def buscar(tema: str, noticias: list[dict], cuantas: int = 6) -> list[dict]:
    """Las que más casan con lo que piden, de mejor a peor."""
    t = {p for p in palabras(tema) if p not in ("news", "latest", "about", "talk", "story", "happening", "what", "going")}

    def puntos(n):
        titulo, texto = palabras(n["titulo"]), palabras(n["texto"])
        return sum(3 * (p in titulo) + (p in texto) for p in t)
    buenas = sorted(((puntos(n), n["fecha"], n) for n in noticias), key=lambda x: x[:2], reverse=True)
    return [n for p, _, n in buenas[:cuantas] if t and p >= max(4, 1.5 * len(t))]
