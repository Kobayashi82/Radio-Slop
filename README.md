# Radio Slop

Emisora de radio generada en local por IA, que se escucha desde una web. Nina y Jon comentan noticias, discuten tonterías
y presentan canciones; todo lo que dicen, lo que suena y cómo suena lo hacen modelos en tu propio equipo.

- **Guion y letras:** Bonsai 2.5 27B (llama.cpp)
- **Música:** [ACE-Step 1.5](https://github.com/ACE-Step/ACE-Step-1.5)
- **Voces:** [Libra TTS](https://github.com/ekambrar100/Libra-TTS)

Todo está en inglés, web incluida: directo con subtítulos, letra, historial, peticiones, votos y ajustes de
temas, medios y estilos. Los detalles, en [cómo funciona](docs/DISENO.md).

## Usarla

Está hecha para Windows y una GPU NVIDIA de 12 GB. Hacen falta [uv](https://docs.astral.sh/uv/), ffmpeg en el PATH y los
tres modelos instalados. Sus rutas se ponen en `config.toml`, con las claves de [radio/config.py](radio/config.py):

```toml
host = "0.0.0.0"
bonsai = 'D:\modelos\bonsai'
ace = 'D:\modelos\ace-step'
```

`Radio Slop.vbs` la arranca sin ventanas y `Radio Slop - Close.vbs` la cierra. También a mano, en dos terminales:

```
uv sync
uv run python -m radio emitir      # emisora y web
uv run python -m radio producir    # llena la cola
```

La web queda en http://127.0.0.1:8088. Para ver la cola, `uv run python -m radio cola`.

Las peticiones no tienen límite por persona: piénsalo antes de publicarla en internet.

## App de Android

`android/compilar.ps1` la compila en `data/app/RadioSlop.apk` (JDK 17 y SDK de Android 34, sin Gradle), y la radio la sirve
en `/app.apk`. Suena con la pantalla apagada. En casa va directa a la radio, tras comprobar que es la suya; fuera usa la
dirección pública, y si hay un control de acceso como Authelia, se entra desde la propia app.

Si la radio se para al perder el Bluetooth del coche, vuelve a sonar al reconectarse.

Si publicas la radio detrás de ese control, pon `proxy_con_acceso = true` para poder votar y ajustar desde fuera. No lo
pongas si el proxy deja pasar a cualquiera.

Pruebas: `uv run python -m pytest`
