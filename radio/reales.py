"""Canciones reales para la emisora Mix: las de las carpetas del usuario y las de YouTube.

La letra sincronizada la saca el subproyecto letras/ (data/letras/hechas/<sha>.json); aquí solo se lee.
"""
import hashlib
import json
import logging
import os
import random
import re
import subprocess
import unicodedata
from pathlib import Path

from .audio import SIN_VENTANA
from .config import Config

log = logging.getLogger("radio.reales")
EXTENSIONES = {".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".webm"}
MIN_S, MAX_S = 90, 480  # duraciones aceptables
MAX_YT = 240  # las de YouTube que no se han pedido: las largas retrasaban las peticiones


# ---------- biblioteca ----------

def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


VARIOS = re.compile(r"(?i)varios|various( artists)?|va|varios artistas|compilation")
INDICE_V = 2  # sube cuando cambia cómo se leen las etiquetas: se vuelven a leer


def etiquetas(p: Path) -> dict:
    """Título, artista, álbum y duración con ffprobe."""
    r = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(p)],
                       capture_output=True, timeout=60, creationflags=SIN_VENTANA)
    f = json.loads(r.stdout or b"{}").get("format", {})
    tags = {k.casefold(): v for k, v in f.get("tags", {}).items()}
    titulo, artista = tags.get("title") or p.stem, tags.get("artist") or tags.get("album_artist") or ""
    if VARIOS.fullmatch(artista.strip()):  # recopilatorio: el artista de verdad va en el título
        artista = ""
    if not artista and " - " in titulo:
        artista, titulo = (s.strip() for s in titulo.split(" - ", 1))
    return {"title": titulo.strip(), "artist": artista.strip(), "album": tags.get("album", "").strip(),
            "genre": tags.get("genre", "").strip(), "duration_ms": round(float(f.get("duration") or 0) * 1000)}


class Biblioteca:
    """Índice de las carpetas de música (por ruta, con sha y etiquetas), guardado en datos/biblioteca.json."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.f = cfg.datos / "biblioteca.json"
        try:
            self.d: dict = json.loads(self.f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.d = {}

    def actualizar(self, carpetas: list[str]) -> list[dict]:
        """Lee lo nuevo o cambiado (aprovechando el índice del lote de letras) y devuelve todas las canciones."""
        try:
            del_lote = json.loads((self.cfg.letras_datos / "indice.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            del_lote = {}
        vistas, cambios = {}, 0
        for c in carpetas:
            for raiz, dirs, files in os.walk(c):
                dirs[:] = [x for x in dirs if x.casefold() != "charts"]
                for n in files:
                    p = Path(raiz) / n
                    if p.suffix.casefold() not in EXTENSIONES:
                        continue
                    try:
                        st = p.stat()
                        e = self.d.get(str(p)) or del_lote.get(str(p))
                        if not e or e["mtime"] != st.st_mtime or e["size"] != st.st_size or e.get("v") != INDICE_V:
                            e = {"mtime": st.st_mtime, "size": st.st_size,
                                 "sha": e["sha"] if e and e["mtime"] == st.st_mtime and e["size"] == st.st_size else _sha(p),
                                 **etiquetas(p), "v": INDICE_V}
                            cambios += 1
                    except (OSError, ValueError, subprocess.SubprocessError) as ex:
                        log.warning("Biblioteca: %s: %r", p, ex)
                        continue
                    vistas[str(p)] = e
        if cambios or set(vistas) != set(self.d):
            self.d = vistas
            self.f.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.f.with_suffix(".tmp")
            tmp.write_text(json.dumps(vistas, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.f)
            log.info("Biblioteca: %d canciones (%d leídas)", len(vistas), cambios)
        return [{"ruta": r, **e} for r, e in vistas.items()]


def norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))
    return re.sub(r"\W+", "", s)


def misma(artista: str, titulo: str) -> str:
    """La misma canción aunque sea otro archivo: sin "(Radio Edit)", "[Remastered]" ni " - Live"."""
    return norm(artista) + "|" + norm(re.sub(r"\s*[(\[].*?[)\]]|\s+-\s+.*$", "", titulo) or titulo)


def elegir_de_biblioteca(canciones: list[dict], recientes: set[str], azar: random.Random,
                         artistas_recientes: list[str] = (), gustan: set[str] = frozenset(), no: set[str] = frozenset()) -> dict | None:
    """Una que no haya sonado hace poco, mejor de un artista que no acabe de sonar. Las que gustan salen el triple; las
    que no gustan, nunca."""
    aptas = [c for c in canciones if c["sha"] not in recientes | no and MIN_S * 1000 <= c["duration_ms"] <= MAX_S * 1000]
    if not aptas:
        return None
    otras = [c for c in aptas if norm(c["artist"]) not in {norm(a) for a in artistas_recientes[:3]}] or aptas
    return azar.choices(otras, [3 if c["sha"] in gustan else 1 for c in otras])[0]


# ---------- YouTube ----------

def _ydl(**extra):
    import yt_dlp

    return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True,
                             "js_runtimes": {"node": {}}, **extra})


def buscar_youtube(consulta: str, n: int = 5) -> list[dict]:
    with _ydl(extract_flat=True) as y:
        r = y.extract_info(f"ytsearch{n}:{consulta}", download=False)
    return [{"id": e["id"], "titulo": e.get("title") or "", "canal": e.get("channel") or e.get("uploader") or "",
             "duracion": e.get("duration") or 0} for e in r.get("entries", []) if e.get("id")]


RUIDO = re.compile(r"\b(live|en vivo|directo|cover|karaoke|remix|sped up|slowed|reverb|8d|nightcore|instrumental|"
                   r"lyrics?|letra|tutorial|reaction|1 hour|10 hours)\b", re.I)


def encontrar(artista: str, titulo: str, maximo: int = MAX_S) -> dict | None:
    """El vídeo de YouTube que es esa canción: el título lleva el de la canción, el artista va en el título o el canal,
    dura lo normal (hasta «maximo» segundos) y no es una versión (directo, cover, karaoke...) salvo que se pida."""
    pedido_raro = RUIDO.search(titulo)
    for r in buscar_youtube(f"{artista} {titulo}" if artista else titulo):
        t, canal = norm(r["titulo"]), norm(r["canal"])
        if not (MIN_S <= r["duracion"] <= maximo) or norm(titulo) not in t:
            continue
        if artista and norm(artista) not in t and norm(artista) not in canal:
            continue
        if RUIDO.search(r["titulo"]) and not pedido_raro:
            continue
        return r
    return None


def _palabras(s: str) -> list[str]:
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", s.replace("'", "").replace("’", ""))


def lleva_verso(letra: str, verso: str, umbral: float = 0.75) -> bool:
    """Si la letra contiene ese verso, aunque el oyente lo recuerde con alguna palabra cambiada."""
    import difflib

    v, l = _palabras(verso), _palabras(letra)
    if len(v) < 3 or not l:
        return False
    if " ".join(v) in " ".join(l):
        return True
    if len(set(v) & set(l)) < umbral * len(set(v)):  # filtro rápido: ni siquiera tiene sus palabras
        return False
    n = len(v)
    for i in range(max(1, len(l) - n + 1)):
        trozo = l[i:i + n + 2]
        if difflib.SequenceMatcher(None, v, trozo, autojunk=False).ratio() >= umbral:
            return True
    return False


def candidatas_youtube(verso: str) -> list[tuple[str, str]]:
    """«Artista - Título» de lo que devuelve YouTube al buscar el verso (luego se comprueba con la letra)."""
    salida = []
    for r in buscar_youtube(f"{verso} lyrics", 6):
        t = re.sub(r"[\(\[].*?[\)\]]", "", r["titulo"]).replace("–", "-").replace("—", "-")
        if " - " in t:
            a, tit = (x.strip(" \"'|") for x in t.split(" - ", 1))
            tit = re.split(r"\s[|/]\s|\s(?:ft|feat)\.?\s", tit, maxsplit=1, flags=re.I)[0].strip()
            tit = re.sub(r"\s+(?:lyrics?|letra|subtitulad[oa]|sub(?:s|titles)?\b|traducida|official|video|audio)\b.*$", "", tit, flags=re.I).strip()
            if a and tit:
                salida.append((a, tit))
    return salida


def bajar_youtube(vid: str, carpeta: Path) -> Path:
    """Solo el audio (Opus/WebM). Devuelve el archivo; si ya estaba, no lo baja otra vez."""
    carpeta.mkdir(parents=True, exist_ok=True)
    hecho = next(carpeta.glob(f"{vid}.*"), None)
    if hecho and hecho.suffix != ".part":
        return hecho
    with _ydl(format="bestaudio", outtmpl=str(carpeta / "%(id)s.%(ext)s"), noplaylist=True) as y:
        i = y.extract_info(f"https://www.youtube.com/watch?v={vid}", download=True)
    return carpeta / f"{vid}.{i['ext']}"


# ---------- letra y archivo listo para emitir ----------

def letra_hecha(cfg: Config, sha: str) -> dict | None:
    try:
        return json.loads((cfg.letras_datos / "hechas" / f"{sha}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def texto_de(letra: dict | None) -> str:
    """La letra en texto plano (para los locutores)."""
    if not letra or not letra.get("lines"):
        return "[Instrumental]" if letra and letra.get("source") == "instrumental" else ""
    return "\n".join(l["text"] for l in letra["lines"])


def subtitulos(letra: dict | None) -> list[list]:
    """Las líneas como subtítulos de la radio: [inicio, fin, texto, quién]."""
    if not letra:
        return []
    return [[l["start_ms"] / 1000, max(l["end_ms"], l["start_ms"] + 300) / 1000, l["text"], ""] for l in letra["lines"]]


def a_mp3(origen: Path, salida: Path, bitrate: int = 192):
    """Cualquier audio a MP3 estéreo a 44,1 kHz, como las canciones de ACE (el volumen lo iguala la radio)."""
    salida.parent.mkdir(parents=True, exist_ok=True)
    tmp = salida.with_suffix(".tmp.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(origen), "-vn", "-ac", "2", "-ar", "44100",
                    "-b:a", f"{bitrate}k", str(tmp)], check=True, timeout=600, capture_output=True,
                   creationflags=SIN_VENTANA)
    tmp.replace(salida)


def letra_lrclib(cfg: Config, artista: str, titulo: str, duracion_s: float) -> str:
    """Solo el texto de LRCLIB (para que los locutores sepan de qué va), con la misma caché que el lote de letras."""
    import urllib.parse

    import httpx

    def get(url):
        p = cfg.letras_datos / "lrclib" / f"{hashlib.sha1(url.encode()).hexdigest()}.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        r = httpx.get(url, headers={"User-Agent": "RadioSlop/0.1"}, timeout=20)
        if r.status_code in (400, 404):
            d = None
        else:
            r.raise_for_status()
            d = r.json()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return d
    try:
        hit = get("https://lrclib.net/api/get?" + urllib.parse.urlencode(
            {"track_name": titulo, "artist_name": artista, "album_name": "", "duration": round(duracion_s)}))
        if not (isinstance(hit, dict) and hit.get("plainLyrics")):
            found = get("https://lrclib.net/api/search?" + urllib.parse.urlencode({"track_name": titulo, "artist_name": artista})) or []
            hit = next((h for h in found if h.get("plainLyrics") and norm(h.get("artistName", "")) == norm(artista)), None)
        if hit and hit.get("instrumental"):
            return "[Instrumental]"
        return "\n".join(l.strip() for l in (hit or {}).get("plainLyrics", "").splitlines() if l.strip())
    except (httpx.HTTPError, ValueError) as e:
        log.warning("LRCLIB %s - %s: %r", artista, titulo, e)
        return ""


# ---------- Lo descubierto que gusta ----------

def guardar_descubierta(audio: Path, carpeta: Path, artista: str, titulo: str, subtitulos: list) -> Path | None:
    """Una canción de YouTube con voto a favor pasa a la biblioteca: mp3 con sus etiquetas y, si la hay, su letra (.lrc)."""
    nombre = re.sub(r'[<>:"/\|?*\x00-\x1f]+', "", f"{artista} - {titulo}").strip(" .")[:150]
    destino = Path(carpeta) / f"{nombre}.mp3"
    if not nombre or destino.exists() or not Path(audio).exists():
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(audio), "-map", "0:a", "-c", "copy", "-map_metadata", "-1",
                    "-metadata", f"title={titulo}", "-metadata", f"artist={artista}", "-id3v2_version", "3", str(tmp)],
                   check=True, timeout=120, creationflags=SIN_VENTANA)
    tmp.replace(destino)
    lineas = [f"[{int(s[0] // 60):02d}:{s[0] % 60:05.2f}]{s[2]}" for s in subtitulos if len(s) > 2 and s[2]]
    if lineas:
        destino.with_suffix(".lrc").write_text("\n".join([f"[ar:{artista}]", f"[ti:{titulo}]", *lineas]) + "\n", encoding="utf-8")
    log.info("Guardada en la biblioteca: %s", destino)
    return destino
