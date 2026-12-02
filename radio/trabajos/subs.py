"""Subtítulos: listas de [inicio, fin, texto, quién]. Sin dependencias: lo usan los trabajos en sus propios entornos."""
import re

ETIQUETA = re.compile(r"<[^<>]+>\s*")
LRC = re.compile(r"^\[(\d+):(\d+(?:\.\d+)?)\](.*)$")


def partir(texto: str, maximo: int = 84) -> list[str]:
    """Trozos que caben en pantalla, cortando por frases, comas o espacios, en ese orden."""
    texto = " ".join(ETIQUETA.sub("", texto).split())
    trozos: list[str] = []
    for frase in re.split(r"(?<=[.!?…])\s+", texto):
        while len(frase) > maximo:
            corte = max((m.end() for m in re.finditer(r"[,;:]\s", frase[:maximo])), default=0)
            if corte < maximo // 3:
                corte = frase.rfind(" ", 0, maximo) + 1 or maximo
            trozos.append(frase[:corte].strip())
            frase = frase[corte:]
        if frase.strip():
            trozos.append(frase.strip())
    return trozos


def de_turno(texto: str, inicio: float, fin: float, quien: str = "") -> list[list]:
    """Reparte un turno de voz entre sus trozos, en proporción a lo que ocupan."""
    trozos = partir(texto)
    total = sum(len(t) + 6 for t in trozos) or 1
    salida, t = [], inicio
    for trozo in trozos:
        dur = (fin - inicio) * (len(trozo) + 6) / total
        salida.append([round(t, 2), round(t + dur, 2), trozo, quien])
        t += dur
    return salida


def de_lrc(lrc: str, duracion: float, maximo: float = 9.0) -> list[list]:
    """Versos con su tiempo. Las etiquetas de sección ([Chorus]…) cierran el verso anterior y no se enseñan."""
    marcas = []
    for linea in lrc.splitlines():
        if m := LRC.match(linea.strip()):
            texto = m[3].strip()
            marcas.append((int(m[1]) * 60 + float(m[2]), "" if re.fullmatch(r"\[.*\]", texto) else texto))
    marcas.sort(key=lambda x: x[0])
    grupos: list[tuple[float, list[str]]] = []  # las líneas con la misma marca se reparten el hueco
    for t, texto in marcas:
        if grupos and grupos[-1][0] == t:
            grupos[-1][1].append(texto)
        else:
            grupos.append((t, [texto]))
    versos = []
    for i, (t, textos) in enumerate(grupos):
        textos = [x for x in textos if x]
        fin = grupos[i + 1][0] if i + 1 < len(grupos) else duracion
        paso = (fin - t) / max(len(textos), 1)
        versos += [[t + k * paso, t + (k + 1) * paso, x, len(textos)] for k, x in enumerate(textos) if paso > 0]
    if not versos:
        return []
    tipico = sorted(v[1] - v[0] for v in versos)[len(versos) // 2]
    # El alineador da la introducción al primer verso (o grupo): se deja pegado a donde acaba.
    n = versos[0][3]
    fin, largo = versos[n - 1][1], 1.3 * tipico
    if versos[0][1] - versos[0][0] > largo:
        for k in range(n):
            versos[k][0], versos[k][1] = fin - (n - k) * largo, fin - (n - k - 1) * largo
    tope = min(maximo, max(2.2 * tipico, 3.0))
    return [[round(a, 2), round(min(b, a + tope), 2), x, ""] for a, b, x, _ in versos]
