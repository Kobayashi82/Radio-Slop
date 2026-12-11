"""Decide qué lleva cada bloque: molde, géneros, temas y ángulo de la charla. Sin modelos."""
import random
import re

from .idiomas import en


def giro(idi, azar: random.Random) -> str:
    """Qué pasa en la charla, con los papeles repartidos al azar entre los dos locutores."""
    a, b = azar.sample([x.upper() for x in idi.LOCUTORES[:2]], 2)
    return azar.choices([x for x, _ in idi.GIROS], [w for _, w in idi.GIROS])[0].format(A=a, B=b)


def _g(nombre, estilo, peso=2, instrumental=False, activo=True):
    return {"activo": activo, "nombre": nombre, "estilo": estilo, "peso": peso, "instrumental": instrumental}


# El peso reparte dentro de cada familia (ver FAMILIAS).
GENEROS = [
    _g("slowcore", "slow ambient dream pop, slowcore, reverb-drenched clean electric guitar, soft brushed drums, warm bass, whispery "
       "androgynous male vocal, intimate, nocturnal", 4),
    _g("nordic indie", "atmospheric indie electronica, icelandic post-rock mood, fragile falsetto male vocal, soft synth pads, sparse piano, "
       "distant electronic beat, swelling strings, vast, cinematic", 4),
    _g("dream pop", "dream pop, shimmering synth arpeggio, slide guitar, drum machine, hazy low female vocal, nostalgic, spacey", 4),
    _g("bedroom pop", "lo-fi bedroom indie, jangly chorus guitar, simple drum machine, melodic bass, shy double-tracked male vocal, "
       "wistful, tape warmth", 4),
    _g("french electro pop", "french electro pop, pulsing analog synth bass, hypnotic arpeggios, four on the floor, airy female vocal, "
       "euphoric and melancholic", 4),
    _g("hypnotic electronica", "hypnotic downtempo electro, warm analog synths, steady mid-tempo beat, breathy half-spoken female vocal, "
       "sensual, summer night", 4),
    _g("night synthwave", "retro synthwave, french electro, analog bass, gated drums, vocoder backing, cool breathy female vocal, neon "
       "night drive", 3),
    _g("shoegaze", "shoegaze, wall of fuzzy guitars, buried ethereal female vocal, steady drums, dreamy, overwhelming", 2),
    _g("intimate folk", "intimate indie folk, fingerpicked acoustic guitar, soft male vocal, brushed drums, distant pedal steel, warm", 3),
    _g("psychedelic pop", "psychedelic pop, phased drums, fat synth bass, falsetto male vocal, groovy, sun-drenched", 3),
    _g("melancholic indie", "lo-fi indie rock, reverberated surf guitar, minimal drums, raw melancholic male vocal, lonely, slow build", 3),
    _g("trip hop", "trip hop, dusty drum break, deep bass, rhodes, smoky female vocal, rainy, cinematic", 2),
    _g("new wave", "80s new wave, chorus guitar, driving bass, gated drums, synth strings, cool male vocal, danceable, bittersweet, 130 bpm", 2),
    _g("baroque pop", "baroque art pop, pounding drums, harp, big reverb, dramatic soaring female vocal, anthemic", 1),
    _g("indie rock", "indie rock, driving electric guitars, tight punchy drums, energetic bass, cool male vocal, catchy shouted chorus, upbeat, 140 bpm", 2),
    _g("jangle pop", "jangle pop, bright fuzzy guitars, sweet female vocal, noisy chorus, nostalgic, sunny", 2),
    _g("electronic funk", "french touch nu-disco, funky guitar, filtered bass, robot vocoder and male vocal, late night dance floor", 2),
    _g("piano ballad", "piano ballad, close-miked male vocal, slow crescendo, strings, heartbreaking", 2),
    _g("classic rock", "70s classic rock, loud overdriven guitar riff, hammond organ, pounding drums, guitar solo, powerful soulful male vocal, road trip, 118 bpm", 2),
    _g("vocal jazz", "1950s vocal jazz, upright bass, brushed drums, piano, smoky female vocal, playful, vintage recording", 1),
    _g("60s pop", "early 60s girl group pop, strings, castanets, tambourine, sweet sad female vocal, echo chamber", 1),
    _g("90s alt rock", "90s alternative rock, crunchy distorted guitars, quiet verse and explosive chorus, hard-hitting drums, raspy female vocal, defiant", 2),
    _g("slow soul", "slow soul, hammond organ, gentle horns, intimate female vocal, vinyl warmth", 1),
    _g("happy ska", "third wave ska, horns, offbeat guitar, walking bass, gravelly male vocal, joyful", 1),
    _g("indie instrumental", "instrumental, dreamy lo-fi indie, slow reverb-soaked clean electric guitars, simple laid-back drums, warm bass, "
       "hazy, melancholic, late night, no vocals", 0.8, True),
    _g("electronic instrumental", "instrumental, melodic french electronica, warm analog synth arpeggios, steady soft kick, emotional rising "
       "chords, lush pads, nostalgic, uplifting, travelling, no vocals", 0.8, True),
    _g("hypnotic instrumental", "instrumental, hypnotic french electro, round pulsing bass, steady mid-tempo beat, minimal warm synths, sensual, "
       "dreamy, slow build, no vocals", 0.8, True),
    _g("meadow instrumental", "instrumental, calm ambient orchestral video game music, solo soft piano with long pauses, distant flute, "
       "warm string pad, harp, sparse, tender, wide open field at dawn, no drums, 60 bpm", 0.4, True),
    _g("lullaby instrumental", "instrumental, gentle lullaby, ocarina melody, music box, soft harp arpeggios, felt piano, reverb, nostalgic "
       "fantasy adventure, peaceful, slow waltz, no drums, 66 bpm", 0.4, True),
    _g("ambient instrumental", "instrumental, ambient post-rock, slow swelling guitars, soft synth pads, distant piano, floating, snow, "
       "no vocals, 70 bpm", 0.4, True),
] + [_g(n, e, 2, False, False) for n, e in [  # apagados mientras no se enciendan en la web
    ("lo-fi", "lo-fi chill, rhodes piano, vinyl crackle, soft drums, sleepy female vocal"),
    ("bossa nova", "bossa nova, nylon guitar, soft percussion, intimate female vocal"),
    ("house", "deep house, four on the floor, warm pads, female vocal"),
    ("hip hop", "boom bap hip hop, jazzy piano sample, deep bass, laid-back male rap vocal"),
    ("reggae", "roots reggae, offbeat guitar, organ, deep bass, warm male vocal"),
    ("flamenco fusion", "modern flamenco fusion, spanish guitar, palmas, passionate female vocal"),
    ("disco", "70s disco, string section, funky guitar, powerful female vocal"),
    ("rock", "hard-edged guitar rock, big distorted riffs, loud live drums, gritty male vocal, anthemic chorus, guitar solo, 130 bpm"),
    ("pop punk", "pop punk, fast power chords, energetic drums, snotty male vocal"),
    ("modern copla", "modern copla, orchestra, spanish guitar, passionate female vocal"),
    ("rumba", "modern catalan rumba, spanish guitar, palmas, hand percussion, joyful male vocal"),
    ("heavy metal", "heavy metal, twin guitars, double bass drums, powerful male vocal"),
    ("country folk", "country folk, acoustic guitar, banjo, harmonica, male vocal"),
    ("swing", "big band swing, brass, upright bass, charismatic male vocal"),
    ("post-punk", "post-punk, driving bass, icy guitars, deep male vocal, dark, danceable"),
    ("ambient vocal", "ambient, slow evolving pads, wordless ethereal female vocals, vast reverb"),
    ("reggaeton", "reggaeton, dembow beat, synth plucks, male vocal"),
]]
# Cómo se agrupan en los ajustes; lo que no está en ninguno es tranquilo.
MOVIDOS = {"new wave", "baroque pop", "indie rock", "jangle pop", "electronic funk", "classic rock", "90s alt rock", "happy ska", "60s pop",
           "vocal jazz", "shoegaze", "house", "hip hop", "reggae", "flamenco fusion", "disco", "pop punk", "heavy metal", "country folk", "swing",
           "post-punk", "reggaeton", "rumba", "modern copla", "psychedelic pop", "night synthwave", "rock"}
# Primero se elige la familia y luego el estilo: así lo que tiene muchos estilos parecidos no se come la emisión.
FAMILIAS = {
    "soñador": (2.5, {"slowcore", "nordic indie", "dream pop", "bedroom pop", "shoegaze", "ambient vocal", "lo-fi", "melancholic indie"}),
    "electrónica": (2.5, {"french electro pop", "hypnotic electronica", "night synthwave", "electronic funk", "house", "trip hop"}),
    "rock": (3, {"indie rock", "classic rock", "90s alt rock", "jangle pop", "new wave", "rock", "pop punk", "post-punk", "heavy metal"}),
    "raíz": (1.5, {"intimate folk", "piano ballad", "country folk"}),
    "retro": (2.5, {"slow soul", "vocal jazz", "60s pop", "baroque pop", "psychedelic pop", "disco", "swing", "bossa nova"}),
    "ritmos": (1.5, {"modern copla", "rumba", "happy ska", "hip hop", "reggae", "flamenco fusion", "reggaeton"}),
    "instrumental": (0.8, {g["nombre"] for g in GENEROS if g["instrumental"]}),
}
PROPIOS = 1.5  # peso de los estilos escritos a mano que no encajan en ninguna familia


def familia(g: dict) -> str:
    if g["instrumental"]:
        return "instrumental"
    if f := next((f for f, (_, n) in FAMILIAS.items() if g["nombre"] in n), None):
        return f
    # Uno propio: por lo que dice.
    t = g["estilo"].lower()
    claves = {"rock": r"\b(rock|punk|metal|grunge)\b", "electrónica": r"\b(electr\w+|synth\w*|house|techno|trance|edm)\b",
              "raíz": r"\b(folk|country|bluegrass)\b", "ritmos": r"\b(ska|reggae|hip ?hop|rap|latin|salsa|cumbia)\b",
              "retro": r"\b(soul|jazz|funk|disco|swing|blues)\b", "soñador": r"\b(dream\w*|lo-?fi|ambient|shoegaze)\b"}
    return next((f for f, r in claves.items() if re.search(r, t)), "propios")


def movido(g: dict) -> bool:
    """Pide letra y temas con energía, no intimistas."""
    return g["nombre"] in MOVIDOS or g["nombre"] == "on request" or familia(g) in ("rock", "ritmos")


def elegir_estilo(estilos: list[dict], usados: list[str], azar: random.Random) -> dict:
    """usados: nombres, del más nuevo al más viejo."""
    recientes = usados[:min(12, max(1, len(estilos) // 2))]
    # Que no vuelva un estilo cercano, ni suene la misma familia dos veces seguidas.
    por = {g["nombre"]: familia(g) for g in GENEROS + estilos}
    ultima = por.get(usados[0]) if usados else None
    libres = [g for g in estilos if g["nombre"] not in recientes] or estilos
    libres = [g for g in libres if familia(g) != ultima] or libres
    grupos: dict[str, list[dict]] = {}
    for g in libres:
        grupos.setdefault(familia(g), []).append(g)

    def peso(f):
        # Con uno o dos estilos encendidos, la familia sale menos; los votos la mueven.
        n = sum(familia(g) == f for g in estilos)
        votos = sum(g.get("gusto", 1) for g in grupos[f]) / len(grupos[f])
        return FAMILIAS.get(f, (PROPIOS,))[0] * min(1, (n + 1) / 4) * votos
    f = azar.choices(list(grupos), [peso(f) for f in grupos])[0]
    return azar.choices(grupos[f], [g["peso"] * g.get("gusto", 1) for g in grupos[f]])[0]


REAL = "@real"  # canción de verdad (carpetas del usuario o YouTube), en lugar de un estilo para ACE
MOLDES = {"noticia": 8, "debate": 5, "pensamiento": 1, "enlace": 0.4}


def elegir(opciones: list, usados: list, azar: random.Random, ventana: int):
    """Una opción que no esté entre las últimas usadas."""
    libres = [o for o in opciones if (o["nombre"] if isinstance(o, dict) else o) not in usados[:ventana]] or opciones
    return azar.choices(libres, [o.get("peso", 1) if isinstance(o, dict) else 1 for o in libres])[0]


def planear(pasado: list[dict], candidatas: list[dict], azar: random.Random, forzado: str | None = None,
            peticion: dict | None = None, temas_libres: list[str] | None = None, vivos_libres: list[str] | None = None,
            debates: list[str] | None = None, estilos: list[dict] | None = None, idi=en, reales: float = 0.0,
            noticias: bool = True, charlas: bool = True) -> dict:
    """pasado: planes anteriores, del más nuevo al más viejo. candidatas: noticias aptas y sin usar.
    reales: probabilidad de que cada canción sea una real: va como género REAL, sin tema.
    noticias, charlas: si se habla de noticias y de otros temas; sin ninguno, solo enlaces (comentar y presentar canciones)."""
    pesos = dict(MOLDES)
    if not candidatas or not noticias:
        pesos["noticia"] = 0
    if not charlas:
        pesos["debate"] = pesos["pensamiento"] = 0
    # Puede haber dos noticias seguidas; lo demás no se repite.
    if pasado and pasado[0]["molde"] in ("debate", "pensamiento", "enlace"):
        pesos[pasado[0]["molde"]] = 0
    if len(pasado) > 1 and pasado[0]["molde"] == pasado[1]["molde"] == "noticia":
        pesos["noticia"] = 0
    if not any(pesos.values()):  # solo quedan enlaces, y el anterior también lo era
        pesos["enlace"] = 1
    molde = forzado or azar.choices(list(pesos), list(pesos.values()))[0]
    if molde == "noticia" and not candidatas:
        molde = "debate" if charlas else "enlace"
    if peticion:
        molde = "peticion"
    generos = [g for p in pasado for g in p["generos"]]
    temas = [t for p in pasado for t in p["temas"]]
    plan = {"molde": molde, "noticia": None, "asunto": "", "generos": [], "temas": [], "duraciones": [], "peticion": peticion,
            "voces": list(idi.LOCUTORES[:1] if molde in ("pensamiento", "enlace") else idi.LOCUTORES),
            "giro": giro(idi, azar)}
    if molde == "noticia":
        plan["noticia"] = azar.choice(candidatas[:4])
    elif molde == "debate":
        plan["asunto"] = elegir(debates or idi.DEBATES, [p["asunto"] for p in pasado], azar, 14)
    con_tema = bool(peticion) or molde == "pensamiento" or molde in ("noticia", "debate") and azar.random() < 0.45
    # Se habla después de cada canción o, como mucho, cada dos.
    n = 1 if peticion else azar.choice([1, 2])
    if peticion and peticion["genero"] == "@charla":
        n = 0
    for i in range(n):
        if reales and not peticion and azar.random() < reales:
            plan["generos"].append(REAL)
            plan["temas"].append("")
            plan["duraciones"].append(0)
            continue
        # Como mucho una instrumental por bloque, y nunca la que se presenta.
        estilos = estilos or [g for g in GENEROS if g["activo"]]
        con_voz = [g for g in estilos if not g["instrumental"]] or [g for g in GENEROS if g["activo"] and not g["instrumental"]]
        inst = any(g["instrumental"] for g in estilos if g["nombre"] in plan["generos"])
        g = elegir_estilo(estilos if i and not inst else con_voz, generos, azar)
        if peticion and i == 0 and peticion["genero"]:
            g = next((x for x in GENEROS + estilos if x["nombre"] == peticion["genero"]), g)
        generos.insert(0, g["nombre"])
        plan["generos"].append(g["nombre"])
        t = "del bloque" if con_tema and i == 0 and molde != "pensamiento" else elegir(
            (vivos_libres or idi.TEMAS_VIVOS) if movido(g) else (temas_libres or idi.TEMAS), temas, azar, 20)
        temas.insert(0, t)
        plan["temas"].append(t)
        plan["duraciones"].append(azar.randint(115, 150))
    return plan
