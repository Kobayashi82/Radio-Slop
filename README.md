<div align="center">

# 📻 Radio Slop

**Una emisora de radio hecha entera por IA, en tu propio PC.**

Locutores que comentan noticias, discuten tonterías y presentan canciones. Lo que dicen, lo que suena<br>
y cómo suena lo hacen modelos en local. Se oye desde una web o su app de Android.

**Español** · [English](README.en.md)

![Radio Slop sonando, con la letra en directo](docs/images/radio-slop.jpg)

</div>

## La emisora

Suenan canciones de verdad: las de tus carpetas y otras parecidas que busca en YouTube, con alguna hecha por IA entre
medias (el porcentaje se elige en la web). Los locutores hablan en inglés o en español, según elijas en los ajustes; el
cambio se nota a partir del siguiente bloque. Las peticiones pueden pedir un tema, una noticia, una canción nueva o una
canción o un artista de verdad, y la letra de tus canciones sale sincronizada.

## Qué hace

- **Guion y letras:** Qwen4 35B A3B en [Strata](https://github.com/Niko1221/Strata), a través de Llama-Swap; si no hay Llama-Swap, Bonsai 2.5 27B (llama.cpp)
- **Música:** [ACE Music v1 Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash) o, si prefieres más velocidad, [ACE-Step 1.5](https://github.com/ACE-Step/ACE-Step-1.5)
- **Voces:** [Libra TTS](https://github.com/ekambrar100/Libra-TTS)
- **Letra sincronizada:** RoFormer, Whisper y MMS (`letras/`)

Directo con subtítulos, letra, historial, peticiones, votos y ajustes de
temas, medios y estilos. Los detalles, en [cómo funciona](docs/DISENO.md).

## Instalarla

Está hecha para Windows y una GPU NVIDIA de 12 GB: la radio carga los modelos de uno en uno, así que no necesita más.
Los modelos no van en el repositorio y hay que bajarlos aparte: unos 20 GB, más sus entornos de Python.

**1. Programas.** [uv](https://docs.astral.sh/uv/), [ffmpeg](https://ffmpeg.org/) y
[Node.js](https://nodejs.org/) en el PATH (yt-dlp usa Node.js para YouTube). Luego, en la carpeta del repositorio:

```
uv sync
```

**2. Bonsai (guion).** Hace falta el llama.cpp de PrismML, no el normal: la versión que fija su
[Bonsai-demo](https://github.com/PrismML-Eng/Bonsai-demo) (`setup.ps1`, variable `$ReleaseTag`), bajada de las
[releases de PrismML-Eng/llama.cpp](https://github.com/PrismML-Eng/llama.cpp/releases) en su versión CUDA para Windows
(`llama-<versión>-bin-win-cuda-13.3-x64.zip` y `cudart-llama-bin-win-cuda-13.3-x64.zip`), descomprimida en `bin\cuda`
dentro de una carpeta para Bonsai. El modelo, `Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf` (5,9 GB), de
[prism-ml en Hugging Face](https://huggingface.co/prism-ml), en `models\Bonsai 2.5 27B\` dentro de esa misma carpeta:

```
<bonsai>\bin\cuda\llama-server.exe
<bonsai>\models\Bonsai 2.5 27B\Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf
```

**3. ACE Music v1 Flash (música).** Baja `acemusic-windows-amd64.zip` de sus
[releases](https://github.com/ACE-Music/ACE-Music-V1-Flash/releases) y descomprime `acemusic.exe` en una carpeta. En
PowerShell, desde esa carpeta, instala su entorno y los modelos que tocan a tu gráfica (unos 9 GB, más 4 GB de entorno):

```powershell
$env:ACEMUSIC_RUNTIME_DIR = "$PWD\runtime"
.\acemusic.exe setup --models "$PWD\models"
.\acemusic.exe download --models "$PWD\models"
```

La radio lo arranca y lo cierra sola. Sus pesos tienen [licencia propia](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE):
léela antes de abrir la radio al público.

*Con ACE-Step 1.5 en su lugar* (hace una canción en la cuarta parte de tiempo), instálalo según
[su README](https://github.com/ACE-Step/ACE-Step-1.5), con su `.venv`
de uv. Usa el DiT `acestep-v15-turbo` y el LM `acestep-5Hz-lm-1.7B` (con el VAE y el embedding que bajan con ellos,
unos 10 GB), en su carpeta `checkpoints`. El LM va con el motor `vllm` de ACE-Step, que en Windows necesita
triton-windows y flash-attn en su entorno; sin ellos, pon la variable de entorno `RADIO_LM=pt` antes de arrancar la radio
(va más lento, pero va). Y en `config.toml`, `musica = "acestep"`.

**4. Libra TTS (voces).** En `data\tts\` del repositorio: un entorno de Python 3.11 en `data\tts\env-libra` con Libra
instalado según [su README](https://github.com/ekambrar100/Libra-TTS) (torch para CUDA), y el modelo de
[Ekam/Libra-TTS](https://huggingface.co/Ekam/Libra-TTS) (1 GB) en `data\tts\models\libra`:

```
uv venv --python 3.11 data\tts\env-libra
uvx --from huggingface_hub hf download Ekam/Libra-TTS --local-dir data\tts\models\libra
```

**5. Letras sincronizadas.** Las de tus canciones y las de ACE Music. En la carpeta `letras`, `uv sync` (instala torch para CUDA 13, unos 3,5 GB).
Sus modelos se bajan solos la primera vez que hacen falta: el separador de voz RoFormer en `data\letras\modelos`
(600 MB), Whisper large-v3-turbo (1,6 GB) y MMS de torchaudio (1,2 GB) en la caché del usuario.

**6. `config.toml`.** En la raíz del repositorio, con las rutas de Bonsai y ACE Music y lo que quieras cambiar de
[radio/config.py](radio/config.py):

```toml
host = "0.0.0.0"                       # para oírla desde otros equipos de casa
bonsai = 'D:\modelos\bonsai'           # la carpeta del paso 2
acemusic = 'D:\modelos\ACE Music'     # la del paso 3
contacto_wikipedia = "tu@correo"       # Wikipedia pide un contacto; sin él no se consulta (se pierden las fichas de artistas)
```

Las carpetas de música se añaden desde los ajustes de la web.

## Usarla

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

## Pruebas

```
uv run python -m pytest
```
