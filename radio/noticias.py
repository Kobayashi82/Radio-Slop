"""Noticias por RSS y efemérides de Wikipedia."""
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger("radio.noticias")
FUENTES = {
    "Xataka": "https://www.xataka.com/feedburner.xml",
    "Vida Extra": "https://www.vidaextra.com/feedburner.xml",
    "3DJuegos": "https://www.3djuegos.com/feedburner.xml",
    "Eurogamer": "https://www.eurogamer.es/feed",
    "Hipertextual": "https://hipertextual.com/feed",
    "WWWhat's new": "https://wwwhatsnew.com/feed/",
}
CONTENIDO = "{http://purl.org/rss/1.0/modules/content/}encoded"
HORAS = 36
# Fuera antes de llegar al modelo: ofertas, sucesos, política y acusaciones.
VETO = re.compile(
    r"\b(ofertas?|rebaj\w+|descuento\w*|chollo\w*|black friday|cyber \w+|regalazo|barat[oa]s?|por menos de|euros|lidl|"
    r"muert\w+|mue?re\w*|fallec\w+|asesin\w+|suicid\w+|viola\w+|abus\w+|acos\w+|guerra|atentado|incendio|"
    r"contraband\w+|colad[oa]s? en|esp[ií]a\w*|sancion\w+|demanda\w*|despid\w+|despedid\w+|hackead\w+|robad?\w*|ee\.? ?uu|"
    r"capitolio|legislador\w*|comit[eé]|bajo juramento|lista negra|polémic\w+|deten\w+|juici\w+|condena\w*|denunci\w+|acusa\w*|fraude|estafa\w*|infidelidad|espionaje|"
    r"elecciones|congreso|senado|gobierno|presidente|trump|s[aá]nchez|horóscopo)\b", re.I)
# Y aunque el titular sea inocente: el texto va de acusaciones o tribunales.
GRAVE = re.compile(r"contraband\w+|bajo juramento|acusad?[oa]?s?|acusaci[oó]n\w*|seguridad nacional|lista negra|tribunal\w*|"
                   r"querella\w*|juzgado\w*|fiscal[ií]a?|v[ií]ctima\w*|asesin\w+|fallec\w+", re.I)
SOBRA = [
    re.compile(r"\{\"videoId.*?\}", re.S), re.compile(r"\bEn (?:Xataka|Vida ?Extra|3DJuegos)\s*\|.*", re.S),
    re.compile(r"- La noticia\b.*", re.S), re.compile(r"The post\b.*", re.S), re.compile(r"Imagen(?:es)? \|[^.]*"),
]
VACIAS = set("de la el los las un una y o a en que se con por para del al su sus es ha han lo más como sobre ya no".split())


def limpiar(t: str) -> str:
    # Los enlaces a otros artículos, en su propio párrafo, meten temas que no son de la noticia.
    t = re.sub(r"<p[^>]*>\s*(?:<strong>)?\s*En (?:Xataka|Vida ?Extra|3DJuegos)\b.*?</p>", " ", t, flags=re.S | re.I)
    t = re.sub(r"<(script|style|figure|aside).*?</\1>", " ", t, flags=re.S | re.I)
    t = re.sub(r"<div class=\"article-asset-(?:normal|summary|video|related).*?</div>", " ", t, flags=re.S)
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


def descargar() -> list[dict]:
    """Noticias recientes, de la más nueva a la más vieja, sin repetir asunto entre medios."""
    todas: list[dict] = []
    with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as c:
        for medio, url in FUENTES.items():
            try:
                r = c.get(url)
                r.raise_for_status()
                todas += leer(r.content, medio)
            except (httpx.HTTPError, ET.ParseError) as e:
                log.warning("%s: %r", medio, e)
    ahora = time.time()
    todas = sorted((n for n in todas if ahora - HORAS * 3600 < n["fecha"] <= ahora + 3600), key=lambda n: -n["fecha"])
    unicas: list[dict] = []
    for n in todas:
        if not any(parecidas(n["titulo"], u["titulo"]) for u in unicas):
            unicas.append(n)
    return unicas


def efemerides() -> list[dict]:
    hoy = datetime.now()
    url = f"https://es.wikipedia.org/api/rest_v1/feed/onthisday/events/{hoy:%m}/{hoy:%d}"
    try:
        r = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "RadioSlop/0.1"})
        r.raise_for_status()
        eventos = r.json()["events"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("efemérides: %r", e)
        return []
    salida = []
    for e in eventos:
        pag = (e.get("pages") or [{}])[0]
        texto = " ".join(p.get("extract", "") for p in e.get("pages", [])[:2])
        enlace = pag.get("content_urls", {}).get("desktop", {}).get("page", "")
        if e.get("text") and texto and enlace and not VETO.search(e["text"]):
            salida.append({"url": f"{enlace}#{e['year']}", "medio": "Wikipedia", "fecha": time.time(),
                           "titulo": f"Tal día como hoy, en {e['year']}: {e['text']}", "texto": texto[:2500]})
    return salida
