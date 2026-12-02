# Radio Slop

Emisora de radio generada en local por IA y que se escucha desde una web. Un modelo de lenguaje hace de locutor:
comenta noticias y curiosidades, y escribe la letra y el estilo de las canciones que suenan.

- **Guion y letras:** Bonsai 2.5 27B (llama.cpp)
- **Música:** ACE-Step 1.5
- **Voces:** [Libra TTS](https://github.com/ekambrar100/Libra-TTS) (en pruebas)

Ya funcionan la emisión y la web. La producción automática está en desarrollo: [cómo funciona](docs/DISENO.md).

## Usarla

Hacen falta [uv](https://docs.astral.sh/uv/) y ffmpeg en el PATH.

```
uv run python -m radio importar cancion.mp3 --tipo cancion --titulo "Neón perdido"
uv run python -m radio cola
uv run python -m radio emitir
```

La web queda en http://127.0.0.1:8088. Para cambiar el puerto u otros ajustes, crea `config.toml` con las claves de
[radio/config.py](radio/config.py), por ejemplo:

```toml
host = "0.0.0.0"
puerto = 8088
```

Pruebas: `uv run python -m pytest`
