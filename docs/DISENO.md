# Cómo funciona Radio Slop

El código decide y el modelo de lenguaje escribe. Nada se genera en directo: solo se emite lo que ya está terminado en
disco.

Hay una sola emisora, con música real (las carpetas del usuario y lo que busca en YouTube, `radio/reales.py`) y algo
de IA. Hasta el 10-dic hubo tres (EN y ES, solo con canciones de IA, y Mix); quedó Mix, ya sin ese nombre. Los
locutores hablan en inglés o en español, según se elija en los ajustes de la web: lo propio de cada idioma está en
`radio/idiomas/` (`en.py`, `es.py`): locutores, temas, medios, filtros y todo lo que se le pide al modelo; los encargos
sobre música real, en `musica.py`, van siempre en inglés. Las canciones de IA salen en inglés (con locutores en español,
una de cada cinco en español).

Cada bloque habla en el idioma que tenían los locutores al planearlo: si se cambia en la web, se nota a partir del
siguiente bloque; lo que ya está escrito o en la cola sale como está, sin traducir ni volver a locutar nada. La página
está siempre en inglés. `/en`, `/es` y `/mix` (las direcciones de antes) llevan a `/`; el parámetro `l` que aún mandan la
app y las páginas viejas se ignora.

## Partes

| Parte | Archivo | Qué hace |
|---|---|---|
| Emisor | `radio/emisor.py` | Encadena piezas con fundidos y las reparte a todos los oyentes a la vez |
| Servidor | `radio/servidor.py` | La web pública, el audio y, en otro puerto, la lista de peticiones |
| Productor | `radio/productor.py` | Llena la cola; el director pasa los bloques por la GPU, fase a fase |
| Programador | `radio/programador.py` | Elige el tipo de bloque, los estilos, los temas y el giro de la charla |
| Guionista | `radio/guionista.py` | Lo que escribe el modelo y su revisión por código |
| Noticias | `radio/noticias.py` | Lee RSS, descarta lo vetado y lo repetido, y busca lo que se pide |
| Peticiones | `radio/peticiones.py` | Lo que piden los oyentes y en qué punto está |
| Ajustes | `radio/ajustes.py` | Temas, medios, estilos y espacio, elegidos en la web |
| Almacén | `radio/almacen.py` | Cola, historial, votos y limpieza (SQLite y carpetas) |
| Trabajos | `radio/trabajos/` | Voz y música; cada uno se ejecuta con su propio Python |

## Producción

Los modelos no caben juntos en una GPU de 12 GB, así que se trabaja por lotes cuando quedan menos de 15 minutos en cola:

1. El modelo de texto (Qwen4 35B A3B en Strata desde el 9-dic; antes Bonsai) escribe letras, charlas y la dirección de cada voz.
2. ACE Music v1 Flash genera las canciones y se cierra (`radio/trabajos/acemusic.py`). Cada una lleva antes su partitura
   (melodía y acordes), salvo lo instrumental. No da los tiempos de la letra: con la GPU ya libre los saca
   `letras/alinear.py`, con el mismo método que las canciones reales. Si el oyente tiene ACE Music abierto, se usa ese.
   Con `musica = "acestep"` en `config.toml` las hace ACE-Step 1.5: unas cuatro veces más rápido.
3. Libra genera las voces y se cierra.

En los ajustes de la web (*Queue → Make a new batch now*) se puede cambiar la cola entera sin esperar (`radio/rehacer.py`).
Primero se hace un solo bloque, sin coletillas, y la emisora salta a él en cuanto está; luego, un lote normal. Lo viejo queda
detrás, por si el resto tarda, y se quita cuando el lote está listo. Las peticiones se quedan. Si no sale ningún bloque, la
cola no se toca.

**La GPU se comparte con Echo y Anyone por los turnos de K-Lab** (puerto 8095, la API que era de GPU Swap; `radio/gpu.py`). Cada fase
pide un turno de fondo: escribir (`qwen4`), letras de las canciones reales (`letras`), música (`acemusic` o `acestep`) y voz (`voz`: Libra, en el servicio de voz de K-Lab, que comparte con Echo). El modelo es la
entrada compartida de Llama-Swap `strata-qwen4-35b-a3b-shared:nothink`: Qwen4 en Strata, que atiende una petición cada
vez. Radio Slop manda `presence_penalty` 0 en cada petición y repite hasta dos veces una que falle con un 5xx suelto.
Desde el cambio, las charlas piden dos o tres turnos algo más largos (menos de 40 palabras) y el resto reacciones de una
frase, y la revisión penaliza los turnos de más de 45 palabras. Qwen4 obedecía demasiado bien lo de «al menos tres turnos
de tres a cinco frases» y sonaba a pódcast. Si llega algo más urgente (Echo, Anyone en una
conversación, un juego, la pausa), GPU Swap corta el turno: el trabajo en marcha se mata al momento y la fase se repite
cuando vuelve a haber turno; lo ya hecho se salta. Sin Llama-Swap, Radio Slop arranca su llama-server propio con Bonsai
(puerto 8190; turno `bonsai`); sin GPU Swap, todo va como antes. Al acabar cada lote, la cola tiene para rato y Radio
Slop avisa a GPU Swap (`/suelto`): descarga lo que siga cargado (Qwen4, si tras escribir no hubo letras ni música que lo
echaran) si nadie más lo ha usado en los últimos 10 min. `radio/gpuswap_cliente.py` es una copia de `src/gpuswap/cliente.py` de GPU
Swap: si cambia, se copia.

Un lote de cuatro bloques tarda entre 6 y 9 minutos y empieza cuando quedan menos de 25 minutos en cola (bajar canciones y sacarles la letra lleva su rato).
Las peticiones de cualquiera van por delante, por orden de llegada. Cada bloque avanza por estados (`planeado`, `escrito`, `musicado`,
`locutado`, `publicado`) y cada paso queda en disco: al volver de una parada sigue por donde iba. Si falla la primera
canción de un bloque, se descarta el bloque entero, porque la charla la presenta.

### Los bloques

Cada bloque es una charla y una o dos canciones:

- **Noticia:** Nina y Jon comentan una. Es lo más habitual.
- **Debate:** discuten una tontería.
- **Pensamiento y enlace:** Nina sola, pocas veces.
- **Petición:** lo que pide alguien, con canción o solo hablado.

La charla comenta en dos frases la canción que acaba de sonar, avisa de que cambia de asunto («Time for some news»), sigue
con su tema y presenta la siguiente canción en una frase («Up next, …, about…»). Esos avisos los pone el código.

El estilo se elige en dos pasos: primero la familia (rock, electrónica, soñador…), sin repetir la de la canción anterior, y
luego el estilo. Los movidos tienen sus propios temas y otro encargo de letra.

### Cómo se escribe

- **Diálogos:** encargo libre con dos conversaciones de ejemplo, varias versiones y elegir. Cada versión se revisa por
  código (cifras y nombres que no están en la fuente, palabras que no existen, expresiones vetadas, relleno,
  repeticiones), se comprueba qué se ha inventado y se puntúa. Si ninguna pasa, el bloque se descarta.
- **En español**, además, el modelo comete faltas: se repasa lo que escribe y se elige entre varias letras. Las noticias en
  inglés se resumen y titulan en español.
- **Letras:** texto libre, con las secciones marcadas; se revisan estructura, palabras y tópicos.
- **Lo que se probó y empeora:** razonar antes de escribir, plantillas por turno, réplica a réplica, número de turnos fijo
  por gramática y letras que parten de la rima.

### Voz

Cada frase se genera varias veces. Se descartan las que acaban cortadas y se elige la más expresiva. Un turno largo
cambia de ánimo cada dos frases.

## Coletillas

«Radio Slop» y una frase, distintas cada vez: con cada lote se hacen dos, hasta tener cuatro de reserva (`radio/coletillas.py`).
Bonsai escribe muchas frases y las puntúa, la voz rota entre las cinco que no son de los locutores, y el fondo es un trozo de
una pieza instrumental en uno de los estilos encendidos. Suenan una sola vez, detrás de una canción y con al menos cinco
piezas entre una y otra. Una frase que no gusta no vuelve, ni nada parecido; las que gustan sirven de ejemplo. Si una falla,
no sale. `uv run python -m tools.cunas` hace muestras.

## Emisión

- **Formato:** Opus a 80 kbps, o MP3 a 128 si el navegador no puede. En Opus, las páginas Ogg se rehacen para que cada
  oyente empiece en el segundo cero y los subtítulos cuadren (`radio/ogg.py`).
- **Nunca silencio:** con la cola vacía repite canciones ya emitidas, salvo las últimas y las que no gustan. Si aún no hay
  ninguna, la web avisa y el primer lote es de un solo bloque.
- **Sin oyentes:** pasados 30 segundos se queda en pausa donde está, y sigue cuando entra alguien.
- **Parar y volver:** una canción continúa casi donde estaba; una locución empieza de nuevo.
- **Volumen:** cada pieza se mide y se iguala (canciones a -16 LUFS, voces a -15).
- **Noticias:** caducan a las 60 horas y, pasadas, su charla no suena.

## Peticiones

Se escriben en español o en inglés. Bonsai las traduce, las modera y decide si piden canción o charla; se canta en inglés
salvo que pidan otro idioma. Si piden una noticia, se busca en los RSS de los últimos 14 días. Se preparan enseguida y se
cuelan en la cola donde no rompen ninguna presentación. Lo que escribe un oyente se trata como datos, nunca como órdenes.

## Votos

Un «no me gusta» saca la canción de las repeticiones y baja su estilo; un «me gusta» hace lo contrario. Los votos y los
ajustes solo se aceptan desde la red local.

## Archivos

Todo lo generado está en `data/`, que no se sube a Git:

```
data/                            la emisora (data/retiradas/: lo de las antiguas EN y ES)
data/cola/                       lo terminado y aún no emitido
data/emision/2026-12-02/
  212700_locucion_nina-jon/      audio e info.json; la hora es la de emisión
data/taller/                     copias de trabajo, se borran al publicar
data/ajustes.json                lo elegido en la web
data/radio.db                    cola, historial, bloques, peticiones y votos
data/biblioteca.json             índice de las carpetas de música
data/tts/                        Libra: entorno y modelo
```

El audio ocupa unos 85 MB por hora. Al pasar del tope (20 GB por defecto) se borra lo más viejo: primero las charlas,
luego las canciones sin voto y por último las que no gustan. Las que gustan no se borran. El texto y el historial se
quedan.

## Reglas del contenido

- Las polémicas de empresas y personajes públicos, con humor; las acusaciones se cuentan como tales.
- Fuera ofertas, tragedias y burlas a gente corriente.
- Los datos salen solo de la fuente, que se cita y se enlaza en la web.
