# Cómo funciona Radio Slop

El código decide y el modelo de lenguaje escribe. Nada de lo que suena se genera en directo: se emite solo lo que ya
está terminado en disco.

## Piezas del programa

| Parte | Qué hace | Estado |
|---|---|---|
| Emisor | Encadena piezas con fundidos y las reparte en MP3 a todos los oyentes a la vez | Hecho |
| Web | Directo siempre en marcha con mute, subtítulos a tiempo, fuentes e historial | Hecho |
| Trabajos de voz y canciones | Generan audio y tiempos de cada frase o verso (`radio/trabajos/`) | Hecho |
| Programador | Rellena la parrilla: géneros, secciones, voces y duraciones | En pruebas |
| Productor | Usa la GPU por turnos: textos, voces y canciones | En pruebas |
| Noticias | Lee RSS, filtra por tema y descarta lo repetido | En pruebas |

## Producción

Los modelos no caben juntos en una GPU de 12 GB, así que se trabaja por lotes de unos 20 minutos de radio:

1. Bonsai escribe guiones, letras, títulos, estilos y la dirección de cada voz, y se cierra.
2. El motor de voz genera las locuciones y se cierra.
3. ACE-Step genera las canciones (de 1:30 a 2:00) y se cierra.

Cada pieza avanza por estados (`planeada`, `escrita`, `revisada`, `generada`, `lista`, `emitida`). Al volver de una
parada, sigue desde el estado en que quedó. La presentación y su canción van juntas: si una falla, se descartan las dos.

## Emisión

- **Nunca silencio:** con la cola vacía repite canciones ya emitidas, sin repetir las últimas. Una pieza que no se
  puede leer se descarta y se pasa a la siguiente.
- **Sin oyentes:** pasados 30 segundos se queda en pausa donde está y sigue cuando entra alguien.
- **Parar y volver:** una canción continúa casi donde estaba; una locución empieza de nuevo.
- **Volumen:** cada pieza se mide al entrar en la cola y se iguala (canciones a -16 LUFS, voces a -15).
- **Noticias:** tienen fecha de caducidad y, pasada, no suenan.

## Archivos

Todo lo generado está en `data/`, que no se sube a Git:

```
data/cola/                       lo terminado y aún no emitido
data/emision/2026-12-02/
  151530_locucion_saludo/        audio e info.json
  151609_cancion_neon-perdido/   la hora es la de emisión
data/radio.db                    orden, historial y posición
```

## Reglas del contenido

- Reparto: Maya lleva el programa; Sam y Jon salen en secciones y diálogos.
- Temas: IA, videojuegos y sus estudios, y tecnología. Las polémicas de empresas y personajes públicos, con humor;
  las acusaciones se cuentan como tales. Fuera ofertas, tragedias y burlas a gente corriente.
- Los datos salen solo de la fuente, que se cita y se enlaza en la web.
- La web avisa de que voces, textos y música son de IA.
