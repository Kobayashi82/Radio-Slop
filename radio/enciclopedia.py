"""Wikipedia, para lo que se pide y no es noticia. Solo se usa si hay un contacto en config.toml, como pide su norma."""
import logging
import re
import time

import httpx

log = logging.getLogger("radio.enciclopedia")
_hasta = 0.0  # si nos rechazan, no se insiste en un rato


def _pide(wiki: str, contacto: str, **p) -> dict:
    global _hasta
    r = httpx.get(f"https://{wiki}/w/api.php", params={"format": "json", "formatversion": 2, "maxlag": 5, **p}, timeout=20,
                  headers={"User-Agent": f"RadioSlop/0.1 ({contacto})"})
    if r.status_code in (403, 429):
        _hasta = time.time() + 6 * 3600
    r.raise_for_status()
    return r.json()


def buscar(tema: str, contacto: str, wiki: str = "en.wikipedia.org", cuantos: int = 5) -> list[dict]:
    """Artículos que pueden ser, con un trozo de texto para elegir."""
    if not contacto or not tema or time.time() < _hasta:
        return []
    try:
        r = _pide(wiki, contacto, action="query", list="search", srsearch=tema[:200], srlimit=cuantos)["query"]["search"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("Wikipedia: %r", e)
        return []
    return [{"medio": "Wikipedia", "titulo": x["title"], "wiki": wiki, "texto": re.sub(r"<[^>]+>", "", x["snippet"]), "fecha": time.time(),
             "url": f"https://{wiki}/wiki/" + x["title"].replace(" ", "_").replace("?", "%3F")} for x in r]


def leer(articulo: dict, contacto: str) -> dict | None:
    """El artículo, con su texto."""
    try:
        p = _pide(articulo["wiki"], contacto, action="query", prop="extracts", explaintext=1, exsectionformat="plain", titles=articulo["titulo"],
                  redirects=1)["query"]["pages"][0]
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        log.warning("Wikipedia: %r", e)
        return None
    texto = re.split(r"\n(?:See also|References|Notes|Further reading|External links|Véase también|Referencias|Notas|Bibliografía|Enlaces externos)\n", p.get("extract", ""))[0]
    return {**articulo, "texto": texto[:6000]} if len(texto) > 300 else None


def _norm(s: str) -> str:
    import unicodedata
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))
    return re.sub(r"\W+", "", s)


def articulos(nombre: str, pista: str, contacto: str, wiki: str = "en.wikipedia.org") -> list[dict] | None:
    """Los artículos que se llaman así (con o sin aclaración: «Queen (band)»), con su texto. None si no se ha podido mirar
    (sin contacto, o Wikipedia nos ha pedido parar): así no se apunta como que no hay nada."""
    if not contacto or time.time() < _hasta:
        return None
    n = _norm(nombre)
    try:
        r = _pide(wiki, contacto, action="query", list="search", srsearch=f"{nombre} {pista}"[:200], srlimit=6)["query"]["search"]
        if not any(_norm(re.sub(r"\s*\([^)]*\)$", "", x["title"])) == n for x in r):  # con la pista no sale: solo el nombre
            r = _pide(wiki, contacto, action="query", list="search", srsearch=nombre[:200], srlimit=6)["query"]["search"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("Wikipedia: %r", e)
        return None
    salida = []
    for x in r:
        if _norm(re.sub(r"\s*\([^)]*\)$", "", x["title"])) == n and len(salida) < 3:
            if a := leer({"medio": "Wikipedia", "titulo": x["title"], "wiki": wiki, "texto": "", "fecha": time.time(),
                          "url": f"https://{wiki}/wiki/" + x["title"].replace(" ", "_").replace("?", "%3F")}, contacto):
                salida.append(a)
    return salida
