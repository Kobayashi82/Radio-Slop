"""Letra sincronizada palabra a palabra de una canción real.

1. Voz separada con un RoFormer (audio-separator), guardada para no repetirla.
2. Texto de LRCLIB (solo el texto: sus tiempos suelen ser de otra edición).
3. Alineado forzado CTC con MMS (torchaudio): sigue el texto en orden, sin derivar. Un comodín entre líneas
   absorbe intros, solos y coros que no están en el texto.
4. Cada línea lleva su puntuación del alineado, para saber cuáles son dudosas.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
DATOS = AQUI.parent / "data" / "letras"
VOCES = DATOS / "voces"
MODELOS = DATOS / "modelos"
CACHE_LRCLIB = DATOS / "lrclib"
SEPARADOR = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
LRCLIB = "https://lrclib.net/api"
UA = {"User-Agent": "RadioSlop/0.1"}
SR = 16000
TROZO_S = 30  # la voz pasa por MMS en trozos de 30 s (entera no cabe en memoria)
SOLAPE_S = 2


# ---------- utilidades ----------

def sha_audio(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cargar_16k(path: Path) -> np.ndarray:
    """Audio mono a 16 kHz con ffmpeg (el de imageio-ffmpeg no hace falta: ffmpeg está en el PATH)."""
    import subprocess

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


# ---------- voz ----------

_sep = None


def _mp3_en_wav(audio: Path) -> bool:
    """Un mp3 dentro de un RIFF/WAV (formato 0x55), con una etiqueta ID3 delante: ni libsndfile ni ffmpeg lo
    reconocen solos, pero ffmpeg lo lee si se le dice que es mp3 (salta hasta las tramas)."""
    with open(audio, "rb") as f:
        cab = f.read(10)
        salto = 0
        if cab[:3] == b"ID3":
            salto = 10 + ((cab[6] << 21) | (cab[7] << 14) | (cab[8] << 7) | cab[9])
            f.seek(salto)
            cab = f.read(10)
        if cab[:4] != b"RIFF":
            return False
        f.seek(salto + 20)
        return f.read(2) == b"\x55\x00"


def voz(audio: Path, sha: str) -> Path:
    """Pista de voz (FLAC) de la canción, separada una vez y guardada por sha."""
    out = VOCES / f"{sha}.flac"
    if out.exists():
        return out
    global _sep
    VOCES.mkdir(parents=True, exist_ok=True)
    if _sep is None:
        from audio_separator.separator import Separator

        _sep = Separator(model_file_dir=str(MODELOS), output_dir=str(VOCES), output_format="FLAC",
                         output_single_stem="Vocals", log_level=30, use_autocast=True,
                         mdxc_params={"segment_size": 256, "override_model_segment_size": False,
                                      "batch_size": 1, "overlap": 2, "pitch_shift": 0})
        _sep.load_model(model_filename=SEPARADOR)
    # Todo pasa antes por ffmpeg: el separador lee con libsndfile, que con un mp3 de tramas rotas a veces se rinde
    # y a veces se para en la trama rota sin quejarse (y la canción "dura" unos segundos); un .webm no lo lee.
    import subprocess

    entrada = VOCES / f"{sha}.origen.flac"
    forzar = ["-f", "mp3"] if _mp3_en_wav(audio) else []
    subprocess.run(["ffmpeg", "-v", "error", "-y", *forzar, "-i", str(audio), "-vn", str(entrada)], check=True)
    try:
        files = _sep.separate(str(entrada), {"Vocals": sha})
    finally:
        if entrada != audio:
            Path(entrada).unlink(missing_ok=True)
    hecho = VOCES / Path(files[0]).name
    if hecho != out:
        hecho.replace(out)
    return out


# ---------- LRCLIB ----------

def _get(url: str):
    p = CACHE_LRCLIB / f"{hashlib.sha1(url.encode()).hexdigest()}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    for intento in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
                d = json.load(r)
            break
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                d = None
                break
            if intento == 5:
                raise
        except (urllib.error.URLError, TimeoutError):
            if intento == 5:
                raise
        time.sleep(min(2 ** intento, 20))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def lrclib_id(i: int) -> dict | None:
    return _get(f"{LRCLIB}/get/{i}")


def lineas_texto(texto: str) -> list[str]:
    out = []
    for line in texto.splitlines():
        line = re.sub(r"^\s*[\[\(](verse|chorus|bridge|intro|outro|pre-chorus|hook|coro|estribillo)[^\]\)]*[\]\)]\s*$",
                      "", line, flags=re.I).strip()
        if re.search(r"\w", line):
            out.append(line)
    return out


# ---------- alineado ----------

_mms = None


def _modelo():
    global _mms
    if _mms is None:
        import torch
        from torchaudio.pipelines import MMS_FA

        model = MMS_FA.get_model(with_star=True).to("cuda" if torch.cuda.is_available() else "cpu").eval()
        _mms = (model, MMS_FA.get_dict(star="*"))
    return _mms


_uroman = None


def romanizar(palabra: str) -> str:
    """Palabra -> letras que conoce MMS (a-z y apóstrofo)."""
    global _uroman
    if any(ord(c) > 0x24F for c in palabra):  # fuera del latín: uroman
        if _uroman is None:
            import uroman

            _uroman = uroman.Uroman()
        palabra = _uroman.romanize_string(palabra)
    palabra = unicodedata.normalize("NFKD", palabra.casefold())
    palabra = palabra.replace("’", "'").replace("‘", "'")
    return "".join(c for c in palabra if "a" <= c <= "z" or c == "'")


def emisiones(voz16: np.ndarray):
    """Log-probabilidades de MMS (con comodín) para toda la voz, por trozos solapados."""
    import torch

    model, _ = _modelo()
    dev = next(model.parameters()).device
    paso, sol = TROZO_S * SR, SOLAPE_S * SR
    trozos, ratio = [], None
    with torch.inference_mode():
        for ini in range(0, len(voz16), paso):
            a, b = max(ini - sol, 0), min(ini + paso + sol, len(voz16))
            x = torch.from_numpy(voz16[a:b]).unsqueeze(0).to(dev)
            em, _ = model(x)
            em = em[0].float().cpu()
            ratio = (b - a) / em.shape[0]
            quita_ini = round((ini - a) / ratio)
            quita_fin = round((b - min(ini + paso, len(voz16))) / ratio)
            trozos.append(em[quita_ini:em.shape[0] - quita_fin])
    em = torch.cat(trozos)
    return em, len(voz16) / em.shape[0] / SR  # segundos por fotograma


COSTE_COMODIN = -2.0  # log-prob por fotograma del comodín: 0 lo hace gratis y el texto salta a otra repetición
MIN_MS_LETRA = 35  # una línea cantada más deprisa que esto por letra no se está cantando: fuera


def _width(text: str) -> int:
    return sum(2 if ord(c) >= 0x2E80 else 1 for c in text)


def palabras_de(line: str) -> list[str]:
    """Palabras de una línea; en japonés o chino (sin espacios), cada carácter con la puntuación que le sigue
    (y las palabras latinas que vayan dentro, enteras)."""
    if _width(line) > len(line):
        return [w for w in re.findall(r"\s*(?:[A-Za-z0-9'’]+|\w)[^\w\s]*", line) if w.strip()]
    return re.findall(r"\S+", line)


PAUSA_EN_LINEA = 0.03  # castigo (log) por fotograma de silencio dentro de una línea: la línea va seguida


FUERA_DE_ZONA = 8.0  # castigo (log) por fotograma de una letra fuera de la zona que da Whisper a su línea


def viterbi(em: np.ndarray, toks: list[int], fin_linea: list[bool], pausa: float,
            zonas: list[tuple[int, int] | None] | None = None) -> list[tuple[int, int, float]]:
    """Alineado propio. Estados: [hueco0, L1, P1, L2, P2, ...]: Lk = letra k; Pk = silencio tras ella. Si la letra
    acaba línea, Pk es un hueco libre (instrumental, partes que no están en el texto); si no, es un silencio
    dentro de la línea con castigo, para que la línea no se reparta por toda la canción.
    Devuelve (fotograma inicial, final, probabilidad media) de cada letra."""
    T, n = em.shape[0], len(toks)
    S = 2 * n + 1
    emis = np.empty((T, S), dtype=np.float32)
    emis[:, 0] = 0.0
    emis[:, 1::2] = em[:, toks]
    libre = np.array(fin_linea)
    emis[:, 2::2] = np.where(libre[None, :], 0.0, em[:, [0]] - pausa)
    for k, z in enumerate(zonas or []):
        if z is not None:
            emis[:z[0], 2 * k + 1] -= FUERA_DE_ZONA
            emis[z[1]:, 2 * k + 1] -= FUERA_DE_ZONA
    salto2 = np.zeros(S, dtype=bool)
    salto2[3::2] = True  # una letra puede venir directamente de la letra anterior
    NEG = np.float32(-1e30)
    prev = np.full(S, NEG, dtype=np.float32)
    prev[0], prev[1] = emis[0, 0], emis[0, 1]
    back = np.zeros((T, S), dtype=np.uint8)
    for t in range(1, T):
        p1 = np.concatenate(([NEG], prev[:-1]))
        p2 = np.where(salto2, np.concatenate(([NEG, NEG], prev[:-2])), NEG)
        best = prev.copy()
        ch = np.zeros(S, dtype=np.uint8)
        m = p1 > best
        best[m], ch[m] = p1[m], 1
        m = p2 > best
        best[m], ch[m] = p2[m], 2
        prev = best + emis[t]
        back[t] = ch
    s = S - 1 if prev[S - 1] >= prev[S - 2] else S - 2
    estado = np.empty(T, dtype=np.int32)
    for t in range(T - 1, -1, -1):
        estado[t] = s
        s -= int(back[t, s])
    out = []
    probs = np.exp(em)
    for k in range(n):
        fr = np.nonzero(estado == 2 * k + 1)[0]
        out.append((int(fr[0]), int(fr[-1]) + 1, float(probs[fr, toks[k]].mean())))
    return out


def alinear(voz16: np.ndarray, lineas: list[str], coste_comodin: float = COSTE_COMODIN, em=None,
            pausa: float | None = PAUSA_EN_LINEA, zonas: list[tuple[float, float] | None] | None = None,
            origen: list[str] | None = None) -> list[dict]:
    """Coloca cada palabra de cada línea. Devuelve líneas con start_ms/end_ms/text/words y 'score'.
    zonas: por línea, (inicio, fin) en segundos donde la oyó Whisper, o None."""
    import torch
    import torchaudio.functional as F

    model, dic = _modelo()
    if em is None:
        em = emisiones(voz16)
    em, seg = em
    estrella = dic["*"]
    em = em.clone()
    em[:, estrella] = coste_comodin
    tokens, quien = [estrella], [None]  # quién: (línea, palabra) de cada token; None = comodín
    palabras = []
    for li, line in enumerate(lineas):
        ws = palabras_de(line)
        palabras.append(ws)
        for wi, w in enumerate(ws):
            for c in romanizar(w):
                tokens.append(dic[c])
                quien.append((li, wi))
        tokens.append(estrella)
        quien.append(None)
    if len(tokens) * 1 > em.shape[0]:
        raise ValueError("más texto que audio")
    spans: dict[tuple[int, int], list[tuple[int, int, float]]] = {}
    if pausa is None:  # CTC normal de torchaudio (para comparar)
        ali, sc = F.forced_align(em.unsqueeze(0), torch.tensor([tokens], dtype=torch.int32), blank=0)
        tspans = F.merge_tokens(ali[0], sc[0].exp())
        assert len(tspans) == len(tokens)
        for q, ts in zip(quien, tspans):
            if q is not None:
                spans.setdefault(q, []).append((ts.start, ts.end, float(ts.score)))
    else:
        letras_tok = [(t, q) for t, q in zip(tokens, quien) if q is not None]
        fin_linea = [i == len(letras_tok) - 1 or letras_tok[i + 1][1][0] != q[0]
                     for i, (_, q) in enumerate(letras_tok)]
        zl = None
        if zonas:
            zl = [None if zonas[q[0]] is None else
                  (max(int((zonas[q[0]][0] - MARGEN_ZONA) / seg), 0), int((zonas[q[0]][1] + MARGEN_ZONA) / seg))
                  for _, q in letras_tok]
        tramos = viterbi(em.numpy(), [t for t, _ in letras_tok], fin_linea, pausa, zl)
        for (a, b, p), (_, q) in zip(tramos, letras_tok):
            spans.setdefault(q, []).append((a, b, p))
    out = []
    for li, ws in enumerate(palabras):
        words = []
        for wi, w in enumerate(ws):
            s = spans.get((li, wi))
            sep = "" if not wi or _width(w) > len(w) or w.startswith(" ") else " "
            if s:
                words.append({"start_ms": round(s[0][0] * seg * 1000), "end_ms": round(s[-1][1] * seg * 1000),
                              "text": sep + w, "_p": [x[2] for x in s]})
            else:
                words.append({"text": sep + w, "_p": []})
        _rellenar(words)
        ps = [p for w in words for p in w.pop("_p")]
        if not any("start_ms" in w for w in words):
            continue
        letras_n = sum(len(romanizar(w)) for w in ws)
        dur = words[-1]["end_ms"] - words[0]["start_ms"]
        if letras_n and dur < MIN_MS_LETRA * letras_n:
            continue  # apretada en un hueco: no se canta (créditos, otra versión...)
        out.append({"start_ms": words[0]["start_ms"], "end_ms": words[-1]["end_ms"],
                    "text": "".join(w["text"] for w in words).strip(), "words": words,
                    "score": round(float(np.mean(ps)) if ps else 0.0, 3),
                    "zona": zonas is not None and zonas[li] is not None,
                    "origen": origen[li] if origen else "texto"})
    return out


def _rellenar(words: list[dict]) -> None:
    """Palabras sin letras alineables (números, símbolos): reparto entre vecinas."""
    known = [i for i, w in enumerate(words) if "start_ms" in w]
    if not known:
        return
    for i, w in enumerate(words):
        if "start_ms" in w:
            continue
        a = max((k for k in known if k < i), default=None)
        b = min((k for k in known if k > i), default=None)
        t = words[a]["end_ms"] if a is not None else words[b]["start_ms"]
        w["start_ms"] = w["end_ms"] = t


# ---------- Whisper: dónde va cada línea, a grandes rasgos ----------

WHISPER = "large-v3-turbo"
TRANSCRIPCIONES = DATOS / "transcripciones"
MARGEN_ZONA = 1.5  # s de holgura alrededor de la zona de Whisper
MIN_PROB_TRANS = 0.4  # trozos transcritos con menos confianza media: fuera
FANTASMAS = re.compile(r"(thank you|thanks for watching|subtitles?|subtítulos|gracias por ver|amara\.org|"
                       r"ご視聴|字幕|おやすみなさい|♪)", re.I)
_whisper = None


_VACIAS = {
    "en": "the you and i to a it me my in is that of your on all we be love don't i'm what so no oh with this",
    "es": "que de la el y no me en te lo un una se mi por con es tu los las yo del si pero como más ya",
    "fr": "je de la le et tu les pas que un une est moi ne des toi en mon qui dans pour c'est",
    "it": "che di la il e non mi un una ti per è io sei con le lo ma come più",
    "pt": "que de não o a e eu um uma você me meu se do da em com mas é por",
    "de": "ich und die der du nicht das ist ein mich mir zu es sie wir dich so auf",
}
_VACIAS = {k: set(v.split()) for k, v in _VACIAS.items()}


def idioma_texto(lineas: list[str]) -> str | None:
    """Idioma de una letra, si está claro (para corregir a Whisper cuando lo detecta mal)."""
    t = " ".join(lineas)
    asia = len(re.findall(r"[぀-ヿ一-鿿가-힯]", t))
    if asia >= 0.3 * max(len(re.findall(r"\w", t)), 1):  # un "domo arigato" en una canción inglesa no la hace japonesa
        if re.search(r"[぀-ヿ]", t):
            return "ja"
        return "ko" if re.search(r"[가-힯]", t) else "zh"
    ws = re.findall(r"[\w']+", re.sub(r"[぀-ヿ一-鿿가-힯]+", " ", t).casefold())
    if len(ws) < 30:
        return None
    cuenta = sorted(((sum(w in v for w in ws), k) for k, v in _VACIAS.items()), reverse=True)
    (a, k), (b, _) = cuenta[0], cuenta[1]
    return k if a >= 0.15 * len(ws) and a >= 1.6 * b else None


def transcribir(voz_path: Path, sha: str, idioma: str | None = None) -> dict:
    """Transcripción libre de la voz, palabra a palabra (guardada por sha). idioma: no dejar que Whisper lo adivine."""
    out = TRANSCRIPCIONES / f"{sha}.json"
    if out.exists():
        d = json.loads(out.read_text(encoding="utf-8"))
        if not idioma or d["language"] == idioma:
            return d
    global _whisper
    if _whisper is None:
        import stable_whisper

        _whisper = stable_whisper.load_model(WHISPER, device="cuda")
    # sin encadenar trozos: si no, Whisper se queda en bucle repitiendo lo mismo toda la canción
    r = _whisper.transcribe(str(voz_path), verbose=None, condition_on_previous_text=False, language=idioma)
    words, last = [], ""
    for seg in r.segments:
        ws = [w for w in seg.words if w.word.strip()]
        if not ws:
            continue
        p = sum(w.probability for w in ws) / len(ws)
        text = "".join(w.word for w in ws).strip()
        if p < MIN_PROB_TRANS or FANTASMAS.search(text) or (text.casefold() == last and len(ws) <= 3):
            continue
        last = text.casefold()
        words += [{"start": round(w.start, 2), "end": round(w.end, 2), "text": w.word,
                   "p": round(w.probability, 3)} for w in ws]
    d = {"language": r.language, "words": words}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return d


def _letras_norm(s: str) -> str:
    """Para comparar: sin mayúsculas, acentos ni puntuación; katakana como hiragana y sin ゛ (タラ = だら)."""
    s = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in unicodedata.normalize("NFKC", s))
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))
    return re.sub(r"\W+", "", s)


def _palabras_trans(trans: dict) -> list[dict]:
    """Palabras de la transcripción normalizadas; en japonés o chino, una por carácter (tiempo repartido)."""
    out = []
    for w in trans["words"]:
        k = _letras_norm(w["text"])
        if not k:
            continue
        if _width(w["text"]) > len(w["text"]):
            orig = [c for c in w["text"] if _letras_norm(c)]
            if len(orig) != len(k):
                orig = list(k)
            for i, c in enumerate(k):
                d = (w["end"] - w["start"]) / len(k)
                out.append({"k": c, "start": w["start"] + d * i, "end": w["start"] + d * (i + 1), "p": w["p"],
                            "text": orig[i], "cjk": True})
        else:
            out.append({"k": k, "start": w["start"], "end": w["end"], "p": w["p"], "text": w["text"].strip()})
    return out


def _parecido(a: str, b: str) -> float:
    if a == b:
        return 1.0
    from difflib import SequenceMatcher

    return SequenceMatcher(None, a, b, autojunk=False).ratio()


SALTA_TEXTO = 0.6  # coste de una palabra del texto que no se encuentra en la transcripción
SALTA_TRANS = 0.15  # coste de una palabra transcrita que no está en el texto (repeticiones, coletillas): barato


def emparejar(tw: list[str], pw: list[dict]) -> list[int | None]:
    """Alineado óptimo (en orden) de las palabras del texto con las transcritas. Por palabra del texto, el índice
    de la transcrita que le toca, o None."""
    n, m = len(tw), len(pw)
    NEG = -1e9
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    B = [[0] * (m + 1) for _ in range(n + 1)]  # 0 diagonal, 1 salta texto, 2 salta transcripción
    for i in range(1, n + 1):
        D[i][0], B[i][0] = D[i - 1][0] - SALTA_TEXTO, 1
    for j in range(1, m + 1):
        D[0][j], B[0][j] = D[0][j - 1] - SALTA_TRANS, 2
    for i in range(1, n + 1):
        a, Di, Dp, Bi = tw[i - 1], D[i], D[i - 1], B[i]
        for j in range(1, m + 1):
            sim = _parecido(a, pw[j - 1]["k"])
            best, b = (Dp[j - 1] + 2 * sim - 1, 0) if sim >= 0.5 else (NEG, 0)
            x = Dp[j] - SALTA_TEXTO
            if x > best:
                best, b = x, 1
            x = Di[j - 1] - SALTA_TRANS
            if x > best:
                best, b = x, 2
            Di[j], Bi[j] = best, b
    out: list[int | None] = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        b = B[i][j]
        if b == 0:
            out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif b == 1:
            i -= 1
        else:
            j -= 1
    return out


MIN_PARTE = 0.4  # parte de las palabras de una línea que debe encontrarse para darle zona
EXTRA_MIN_PALABRAS = 4  # trozo transcrito que no está en el texto: desde cuántas palabras se añade como línea
EXTRA_MIN_PROB = 0.6


def zonas_whisper(lineas: list[str], trans: dict) -> tuple[list[str], list, list[str]]:
    """Empareja el texto con la transcripción. Devuelve las líneas (con las que solo oyó Whisper añadidas en su
    sitio), la zona de cada una en segundos (o None) y su origen ("texto" o "whisper")."""
    pw = _palabras_trans(trans)
    tw, dueño = [], []
    for li, line in enumerate(lineas):
        for w in palabras_de(line):
            k = _letras_norm(w)
            if k:
                tw.append(k)
                dueño.append(li)
    par = emparejar(tw, pw) if tw and pw else [None] * len(tw)
    usados: dict[int, list[int]] = {}
    for k, j in enumerate(par):
        if j is not None:
            usados.setdefault(dueño[k], []).append(j)
    total = [0] * len(lineas)
    for li in dueño:
        total[li] += 1
    zonas = []
    for li in range(len(lineas)):
        js = sorted(usados.get(li, []))
        if not js or len(js) < MIN_PARTE * max(total[li], 1):
            zonas.append(None)
            continue
        # el grueso, sin palabras sueltas lejos
        grupos, cur = [], [js[0]]
        for x, y in zip(js, js[1:]):
            if pw[y]["start"] - pw[x]["end"] > 2.5:
                grupos.append(cur)
                cur = []
            cur.append(y)
        grupos.append(cur)
        g = max(grupos, key=len)
        zonas.append((pw[g[0]]["start"], pw[g[-1]]["end"]) if len(g) >= MIN_PARTE * total[li] else None)
    # trozos oídos que no están en el texto: líneas nuevas
    usado = {j for j in par if j is not None}
    extras: list[tuple[float, float, str]] = []
    run: list[dict] = []

    def cierra() -> None:
        cjk = any(w.get("cjk") for w in run)
        if (len(run) >= EXTRA_MIN_PALABRAS * (2 if cjk else 1)
                and sum(w["p"] for w in run) / len(run) >= EXTRA_MIN_PROB):
            extras.append((run[0]["start"], run[-1]["end"], ("" if cjk else " ").join(w["text"] for w in run)))
        run.clear()

    for j, w in enumerate(pw):
        if j in usado or (run and w["start"] - run[-1]["end"] > 1.2):
            cierra()
        if j not in usado:
            run.append(w)
            if re.search(r"[.!?。！？]$", w["text"]):
                cierra()
    cierra()
    ocupado = [z for z in zonas if z is not None]
    extras = [e for e in extras if not any(e[0] < z[1] and z[0] < e[1] for z in ocupado)]
    # meterlas en orden: tras la última línea con zona que empieza antes
    filas = [(lineas[i], zonas[i], "texto") for i in range(len(lineas))]
    for e in sorted(extras):
        pos = 0
        for i, (_, z, _) in enumerate(filas):
            if z is not None and z[0] <= e[0]:
                pos = i + 1
        filas.insert(pos, (e[2], (e[0], e[1]), "whisper"))
    return [f[0] for f in filas], [f[1] for f in filas], [f[2] for f in filas]


# ---------- limpieza final ----------

MIN_VOZ = 0.4  # parte del tiempo con voz bajo una línea que Whisper no oyó; menos: no se canta, fuera
MAX_LINEA_MS = 7000  # líneas más largas se parten (para leerlas)
MAX_LINEA_ANCHO = 46  # ancho en caracteres latinos (uno japonés o chino cuenta dos)
_PUNT = tuple("、。，,.!?！？;；:")


def actividad_voz(voz16: np.ndarray):
    """Función (inicio_s, fin_s) -> parte del tiempo con voz (en décimas de segundo, 20 dB bajo el p90)."""
    n = len(voz16) // 1600
    rms = np.sqrt((voz16[:n * 1600].reshape(n, 1600) ** 2).mean(axis=1))
    db = 20 * np.log10(rms + 1e-6)
    hay = db > np.percentile(db, 90) - 20

    def parte(a: float, b: float) -> float:
        x = hay[int(a * 10):max(int(b * 10), int(a * 10) + 1)]
        return float(x.mean()) if len(x) else 0.0
    return parte


def _linea(words: list[dict], base: dict) -> dict:
    return base | {"start_ms": words[0]["start_ms"], "end_ms": words[-1]["end_ms"],
                   "text": "".join(w["text"] for w in words).strip(), "words": words}


def partir(line: dict) -> list[dict]:
    """Una línea demasiado larga (en tiempo o ancho) -> varias, cortando por la mejor pausa cerca de la mitad."""
    words = line["words"]
    text = "".join(w["text"] for w in words)
    if len(words) < 4 or (words[-1]["start_ms"] - words[0]["start_ms"] <= MAX_LINEA_MS
                          and _width(text.strip()) <= MAX_LINEA_ANCHO):
        return [line]
    total, acc, mejor, nota = _width(text), 0, 1, float("-inf")
    for i in range(1, len(words)):
        acc += _width(words[i - 1]["text"])
        if i < 2 or i > len(words) - 2:
            continue
        hueco = words[i]["start_ms"] - words[i - 1]["end_ms"]
        n = (min(hueco, 1500) + 400 * words[i - 1]["text"].rstrip().endswith(_PUNT)
             - 1500 * abs(acc / total - 0.5))
        if n > nota:
            mejor, nota = i, n
    base = {k: v for k, v in line.items() if k not in ("start_ms", "end_ms", "text", "words")}
    a, b = words[:mejor], [dict(w) for w in words[mejor:]]
    b[0]["text"] = b[0]["text"].lstrip()
    return partir(_linea(a, base)) + partir(_linea(b, base))


def limpiar(lines: list[dict], voz16: np.ndarray) -> list[dict]:
    """Fuera las líneas que nadie canta (sin zona de Whisper y casi sin voz debajo); partidas las largas."""
    parte = actividad_voz(voz16)
    texto = [l for l in lines if l.get("origen") != "whisper"]
    out = []
    for l in lines:
        if not l.get("zona") and parte(l["start_ms"] / 1000, l["end_ms"] / 1000) < MIN_VOZ:
            continue
        if l.get("origen") == "whisper" and any(l["start_ms"] < t["end_ms"] and t["start_ms"] < l["end_ms"]
                                                for t in texto):
            continue  # lo mismo que una línea del texto, escrito de otra forma
        out += partir(l)
    return out
