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
# Medio: dirección y temas de los que suele hablar.
FUENTES = {
    "PC Gamer": ("https://www.pcgamer.com/rss/", "games"),
    "GamesRadar": ("https://www.gamesradar.com/rss/", "games"),
    "Rock Paper Shotgun": ("https://www.rockpapershotgun.com/feed", "games"),
    "Eurogamer": ("https://www.eurogamer.net/feed", "games"),
    "Siliconera": ("https://www.siliconera.com/feed/", "games"),
    "Destructoid": ("https://www.destructoid.com/feed/", "games"),
    "Aftermath": ("https://aftermath.site/rss", "games internet"),
    "Time Extension": ("https://www.timeextension.com/feeds/latest", "games"),
    "Retro Dodo": ("https://retrododo.com/feed/", "games"),
    "Futurism": ("https://futurism.com/feed", "ai tech science"),
    "MIT Technology Review": ("https://www.technologyreview.com/feed/", "ai tech science"),
    "The Register": ("https://www.theregister.com/headlines.atom", "ai tech security"),
    "Ars Technica": ("https://feeds.arstechnica.com/arstechnica/index", "ai tech science space"),
    "404 Media": ("https://www.404media.co/rss/", "ai tech internet security"),
    "Techdirt": ("https://www.techdirt.com/feed/", "tech internet"),
    "Tom's Hardware": ("https://www.tomshardware.com/feeds/all", "ai tech"),
    "TechRadar": ("https://www.techradar.com/feeds/articletype/news", "ai tech security"),
    "Krebs on Security": ("https://krebsonsecurity.com/feed/", "security"),
    "IEEE Spectrum": ("https://spectrum.ieee.org/feeds/feed.rss", "ai tech science"),
    "Hackaday": ("https://hackaday.com/feed/", "maker tech"),
    "Adafruit": ("https://blog.adafruit.com/feed/", "maker"),
    "Live Science": ("https://www.livescience.com/feeds/all", "science nature history"),
    "Big Think": ("https://bigthink.com/feed/", "science mind"),
    "Space.com": ("https://www.space.com/feeds/all", "space"),
    "EarthSky": ("https://earthsky.org/feed/", "space nature"),
    "NASASpaceflight": ("https://www.nasaspaceflight.com/feed/", "space"),
    "Cinemablend": ("https://www.cinemablend.com/feeds/all", "film"),
    "Den of Geek": ("https://www.denofgeek.com/feed/", "film games"),
    "NME": ("https://www.nme.com/feed", "music film"),
    "MusicRadar": ("https://www.musicradar.com/feeds/all", "music"),
    "Louder": ("https://www.loudersound.com/feeds/all", "music"),
    "Guitar World": ("https://www.guitarworld.com/feeds/all", "music"),
    "Literary Hub": ("https://lithub.com/feed/", "books"),
    "Open Culture": ("https://www.openculture.com/feed", "books art history"),
    "HistoryExtra": ("https://www.historyextra.com/feed/", "history"),
    "Colossal": ("https://www.thisiscolossal.com/feed/", "art"),
    "Dezeen": ("https://www.dezeen.com/feed/", "art"),
    "designboom": ("https://www.designboom.com/feed/", "art"),
    "Cool Hunting": ("https://coolhunting.com/feed/", "art curious"),
    "Digital Camera World": ("https://www.digitalcameraworld.com/feeds/all", "photo"),
    "The Drive": ("https://www.thedrive.com/feed", "cars"),
    "Defector": ("https://defector.com/feed", "sport internet"),
    "Cycling Weekly": ("https://www.cyclingweekly.com/feeds/all", "sport"),
    "Atlas Obscura": ("https://www.atlasobscura.com/feeds/latest", "curious history"),
    "Laughing Squid": ("https://laughingsquid.com/feed/", "curious internet"),
    "Neatorama": ("https://www.neatorama.com/feed/", "curious internet"),
    "Know Your Meme": ("https://knowyourmeme.com/newsfeed.rss", "internet"),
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
    t = {p for p in palabras(tema) if p not in ("news", "latest", "about", "talk", "story", "happening", "what", "going")}

    def puntos(n):
        titulo, texto = palabras(n["titulo"]), palabras(n["texto"])
        return sum(3 * (p in titulo) + (p in texto) for p in t)
    buenas = sorted(((puntos(n), n["fecha"], n) for n in noticias), key=lambda x: x[:2], reverse=True)
    return [n for p, _, n in buenas[:cuantas] if t and p >= max(4, 1.5 * len(t))]
