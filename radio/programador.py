"""Decide qué lleva cada bloque: molde, voces, géneros, temas y pasos de la charla. Sin modelos."""
import random

GENEROS = [{"nombre": n, "estilo": e} for n, e in [
    ("synth-pop de los 80", "80s synth-pop, bright arpeggios, gated drums, female vocal"),
    ("rumba flamenca", "modern rumba flamenca, spanish guitar, palmas, male vocal"),
    ("rock alternativo", "alternative rock, crunchy guitars, driving drums, male vocal"),
    ("indie pop", "indie pop, jangly guitars, handclaps, female vocal"),
    ("cumbia electrónica", "electro cumbia, accordion, synth bass, female vocal"),
    ("funk", "funk, slap bass, brass section, groovy drums, male vocal"),
    ("balada de piano", "piano ballad, strings, intimate female vocal"),
    ("punk pop", "pop punk, fast power chords, energetic drums, male vocal"),
    ("bossa nova", "bossa nova, nylon guitar, soft percussion, female vocal"),
    ("hip hop", "boom bap hip hop, jazzy piano sample, deep bass, male rap vocal"),
    ("house", "deep house, four on the floor, warm pads, female vocal"),
    ("country folk", "country folk, acoustic guitar, banjo, harmonica, male vocal"),
    ("reggae", "roots reggae, offbeat guitar, organ, deep bass, male vocal"),
    ("ska", "ska, upbeat horns, walking bass, energetic male vocal"),
    ("pasodoble rock", "pasodoble rock, spanish brass band, electric guitar, dramatic male vocal"),
    ("soul", "soul, hammond organ, horns, powerful female vocal"),
    ("música disco", "70s disco, string section, funky guitar, female vocal"),
    ("heavy metal", "heavy metal, twin guitars, double bass drums, powerful male vocal"),
    ("copla moderna", "modern copla, orchestra, spanish guitar, passionate female vocal"),
    ("lo-fi", "lo-fi chill beat, rhodes piano, vinyl crackle, soft female vocal"),
    ("swing", "big band swing, brass, upright bass, charismatic male vocal"),
    ("reguetón", "reggaeton, dembow beat, synth plucks, male vocal"),
    ("chiptune pop", "chiptune pop, 8-bit arpeggios, punchy drums, female vocal"),
    ("trip hop", "trip hop, downtempo drums, dark bass, breathy female vocal"),
]]
TEMAS_LIBRES = [
    "un router que se enamora de la lavadora", "el último trozo de tortilla de la nevera", "perder el autobús por un segundo",
    "un gato que manda en casa", "las pilas del mando, que nunca están", "un lunes que quería ser viernes",
    "la toalla que se queda en la playa", "bailar en la cocina mientras hierve la pasta", "un paraguas que odia la lluvia",
    "el vecino que aprende trompeta", "un robot aspirador que sueña con el mar", "hacer la maleta en cinco minutos",
    "un semáforo siempre en ámbar", "las plantas que sobreviven a nuestras vacaciones", "un café que se enfría esperando",
    "volver al pueblo en verano", "la contraseña que nadie recuerda", "un ascensor con miedo a las alturas",
    "el primer día sin abrigo", "un fantasma que no asusta a nadie", "la siesta más larga del mundo",
    "una llamada que se corta en lo mejor", "el calcetín que se escapó de la lavadora", "un satélite viejo que sigue saludando",
    "un partido perdido y unas risas", "el karaoke de un miércoles", "una bici con una rueda cuadrada",
    "la feria cuando apagan las luces", "un mapa que siempre lleva a casa", "dos desconocidos en una gasolinera",
]
DEBATES = [
    "si es peor un juego demasiado corto o uno demasiado largo", "si hay que leer los tutoriales o saltárselos",
    "si un asistente de voz debería poder llevarte la contraria", "si jugar en fácil es jugar de verdad",
    "si los mensajes de voz de cinco minutos deberían estar prohibidos", "si es mejor el mando o el teclado",
    "si una IA puede tener buen gusto musical", "si se puede pausar la vida como se pausa un juego",
    "si los remakes mejoran los recuerdos o los estropean", "si la nevera necesita estar conectada a internet",
    "si hay que terminar todos los juegos que se empiezan", "si una radio hecha por IA necesita vacaciones",
    "si es peor quedarse sin batería o sin cobertura", "si los jefes finales deberían avisar antes",
    "si los móviles plegables son el futuro o una manía", "si coleccionar logros es una afición o un segundo trabajo",
]
MOLDES = {"noticia": 5, "noticia_dos": 4, "efemeride": 2, "debate": 3, "breve": 1, "musical": 1}

CUERPO = {
    "dato": ["cuenta el dato principal como un cotilleo, sin rodeos", "suelta un dato que sorprenda",
             "explica con una comparación cotidiana por qué pasa"],
    "reaccion": ["no se lo cree y lo dice en muy pocas palabras", "interrumpe con una pregunta corta",
                 "lo entiende mal a propósito, para hacer gracia", "se ríe y tira del hilo"],
    "choque": ["le lleva la contraria con un argumento de sentido común", "defiende lo contrario, medio en broma",
               "exagera la postura del otro hasta el absurdo"],
    "cede": ["reconoce a regañadientes que el otro tiene algo de razón", "cambia de opinión, pero sin admitirlo",
             "remata con una broma que nace de lo hablado"],
    "detalle": ["añade otro detalle del material que cambia la conversación", "aclara qué no se sabe todavía"],
}

# Con qué ánimo se puede decir cada paso.
TONOS = {
    "dato": ["excited", "cheerful", "dramatic"], "reaccion": ["excited", "wry", "cheerful"],
    "choque": ["dramatic", "wry", "excited"], "cede": ["wry", "cheerful", "tender"], "detalle": ["calm", "wry", "cheerful"],
    "salida": ["cheerful", "wry", "tender"], "entrada": ["excited", "cheerful"], "cuerpo": ["cheerful", "wry", "excited", "dramatic"],
}


def elegir(opciones: list, usados: list, azar: random.Random, ventana: int):
    """Una opción que no esté entre las últimas usadas."""
    libres = [o for o in opciones if (o["nombre"] if isinstance(o, dict) else o) not in usados[:ventana]]
    return azar.choice(libres or opciones)


def planear(pasado: list[dict], candidatas: list[dict], efemerides: list[dict], azar: random.Random,
            forzado: str | None = None, peticion: dict | None = None) -> dict:
    """pasado: planes anteriores, del más nuevo al más viejo. candidatas: noticias aptas y sin usar."""
    pesos = dict(MOLDES)
    if not candidatas:
        pesos["noticia"] = pesos["noticia_dos"] = pesos["breve"] = 0
    if not efemerides:
        pesos["efemeride"] = 0
    for p in pasado[:1]:
        pesos[p["molde"]] = 0
    for p in pasado[:3]:
        if p["molde"] in ("musical", "efemeride"):
            pesos[p["molde"]] = 0
    if any(pesos.values()):
        molde = azar.choices(list(pesos), list(pesos.values()))[0]
    else:
        molde = "musical" if pasado and pasado[0]["molde"] == "debate" else "debate"
    if forzado:
        molde = forzado
    if peticion:
        molde = "peticion"
    generos = [g for p in pasado for g in p["generos"]]
    temas = [t for p in pasado for t in p["temas"]]
    plan = {"molde": molde, "noticia": None, "asunto": "", "generos": [], "temas": [], "peticion": peticion}
    if molde in ("noticia", "noticia_dos", "breve"):
        plan["noticia"] = azar.choice(candidatas[:4])
    elif molde == "efemeride":
        plan["noticia"] = azar.choice(efemerides[:4])
    elif molde == "debate":
        plan["asunto"] = elegir(DEBATES, [p["asunto"] for p in pasado], azar, 12)
    # Voces: Maya siempre; el acompañante, alternando con algo más de Sam.
    ultimo = next((v for p in pasado for v in p["voces"] if v != "maya"), "")
    otro = azar.choices(["sam", "jon"], [1 if ultimo == "sam" else 3, 1 if ultimo == "jon" else 2])[0]
    plan["voces"] = {"noticia": ["maya", otro], "efemeride": ["maya", otro], "debate": ["maya", "sam", "jon"],
                     "noticia_dos": ["maya", "sam", "jon"], "peticion": ["maya", otro]}.get(molde, ["maya"])
    # Canciones: la mitad de los bloques con tema llevan una sobre él.
    con_tema = bool(peticion) or molde in ("noticia", "noticia_dos", "debate") and (forzado or azar.random() < 0.65)
    n = 2 if molde in ("musical", "noticia", "noticia_dos", "debate", "peticion") else 1
    for i in range(n):
        g = elegir(GENEROS, generos, azar, 14)
        if peticion and i == 0 and peticion["genero"]:
            g = next(x for x in GENEROS if x["nombre"] == peticion["genero"])
        generos.insert(0, g["nombre"])
        plan["generos"].append(g["nombre"])
        t = "del bloque" if con_tema and i == 0 else elegir(TEMAS_LIBRES, temas, azar, 24)
        temas.insert(0, t)
        plan["temas"].append(t)
    plan["duraciones"] = [azar.randint(92, 120) for _ in range(n)]
    return plan


def escaleta(plan: dict, anterior: str | None, primera: str, azar: random.Random) -> list[dict]:
    """Los pasos de la charla: quién habla y qué hace, sin decir con qué palabras."""
    e: list[dict] = []
    voces, otros = plan["voces"], [v for v in plan["voces"] if v != "maya"]

    def paso(voz, que, parte="cuerpo"):
        tono = next((k for k, v in CUERPO.items() if any(que.startswith(x) for x in v)), parte)
        e.append({"voz": voz, "que": que, "parte": parte, "estilos": TONOS[tono]})

    if anterior:
        paso("maya", f"comenta la canción que acaba de sonar, «{anterior}»: un verso o una ocurrencia sobre su historia, "
                     "en una o dos frases", "salida")
        if otros and azar.random() < 0.6:
            paso(otros[0], "le responde con una broma muy corta sobre esa canción", "salida")
    molde = plan["molde"]
    if molde == "musical":
        paso("maya", "divaga un momento, con gracia, sobre ser una locutora que no existe")
    elif molde == "breve":
        paso("maya", "enlaza con el asunto como quien se acuerda de algo, sin anunciar una noticia")
        paso("maya", "lo cuenta en tres o cuatro frases, citando el medio")
        paso("maya", "da su opinión con una broma")
    elif molde == "peticion":
        quien = plan["peticion"]["apodo"] or "alguien que escucha"
        paso("maya", f"cuenta que ha llegado una petición de {quien}, y de qué va, con sus palabras y con cariño")
        paso(otros[0], azar.choice(CUERPO["reaccion"]))
        paso("maya", "opina sobre ese tema con una ocurrencia")
        paso(otros[0], azar.choice(CUERPO["choque"]))
        paso("maya", azar.choice(CUERPO["cede"]))
    elif molde == "efemeride":
        paso("maya", "enlaza con que hoy hace años de algo")
        paso(otros[0], azar.choice(CUERPO["reaccion"]))
        paso("maya", "cuenta qué pasó y en qué año, en dos o tres frases")
        paso(otros[0], azar.choice(CUERPO["choque"]))
        paso("maya", azar.choice(CUERPO["cede"]))
    elif molde == "debate":
        paso("maya", f"saca el tema: {plan['asunto']}; y pide que se mojen")
        a, b = azar.sample(otros, 2)
        paso(a, "toma partido con un ejemplo absurdo pero lógico")
        paso(b, "defiende justo lo contrario")
        paso("maya", "echa leña al fuego con una pregunta corta")
        paso(a, azar.choice(CUERPO["choque"]))
        paso(b, azar.choice(CUERPO["reaccion"]))
        paso(a, azar.choice(CUERPO["cede"]))
        paso("maya", "dicta sentencia de forma arbitraria")
    else:
        a = otros[0]
        paso("maya", f"enlaza de forma natural con el tema y se lo lanza a {a.title()}, sin anunciar que hay una noticia")
        paso(a, CUERPO["dato"][0] + ", citando el medio")
        paso("maya", azar.choice(CUERPO["reaccion"]))
        paso(a, azar.choice(CUERPO["dato"][1:]))
        if molde == "noticia_dos":
            b = otros[1]
            paso(b, "se mete sin que le llamen: " + azar.choice(CUERPO["choque"]))
            paso(a, "le contesta picado, en corto")
            paso("maya", azar.choice(CUERPO["detalle"]))
            paso(b, azar.choice(CUERPO["choque"]))
            paso(a, azar.choice(CUERPO["cede"]))
        else:
            paso("maya", azar.choice(CUERPO["choque"]))
            paso(a, azar.choice(CUERPO["detalle"]))
            paso("maya", azar.choice(CUERPO["reaccion"]))
            paso(a, azar.choice(CUERPO["cede"]))
    paso("maya", f"da paso a la canción «{primera}» en una frase, diciendo su título, sin contar la letra"
                 + (" y enlazándola con lo hablado" if plan["temas"][0] == "del bloque" else ""), "entrada")
    return [p for p in e if p["voz"] in voces]
