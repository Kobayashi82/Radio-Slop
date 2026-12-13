<div align="center">

# 📻 Radio Slop

**A radio station made entirely by AI, on your own PC.**

Hosts who comment on the news, argue about nonsense and introduce songs. What they say, what plays<br>
and how it sounds is made by local models. You listen from a web page or its Android app.

[Español](README.md) · **English**

![Radio Slop playing, with live lyrics](docs/images/radio-slop.jpg)

</div>

## The station

Real songs play: the ones in your folders and similar ones it finds on YouTube, with some AI-made ones in between (the
share is set on the web page). The hosts speak English or Spanish, as you choose in the settings; the change shows from
the next block on. Requests can ask for a topic, some news, a new song, or a real song or artist, and your songs' lyrics
show up synced.

## Features

- **Script and lyrics:** Qwen4 35B A3B on [Strata](https://github.com/Niko1221/Strata), through Llama-Swap; without Llama-Swap, Bonsai 2.5 27B (llama.cpp)
- **Music:** [ACE Music v1 Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash) or, if you prefer speed, [ACE-Step 1.5](https://github.com/ACE-Step/ACE-Step-1.5)
- **Voices:** [Libra TTS](https://github.com/ekambrar100/Libra-TTS)
- **Synced lyrics of your songs:** RoFormer, Whisper and MMS (`letras/`)

Live with subtitles, lyrics, history, requests, votes and settings for topics, media and styles. The details (in Spanish) are in [how it works](docs/DISENO.md).

## Install

It's made for Windows and a 12 GB NVIDIA GPU: the station loads the models one at a time, so it doesn't need more. The models aren't in the repository and have to be downloaded separately: about 20 GB, plus their Python environments.

**1. Programs.** [uv](https://docs.astral.sh/uv/), [ffmpeg](https://ffmpeg.org/) on the PATH and [Node.js](https://nodejs.org/) on the PATH (yt-dlp uses it for YouTube). Then, in the repository folder:

```
uv sync
```

**2. Bonsai (script).** It needs PrismML's llama.cpp, not the regular one: the version pinned by their [Bonsai-demo](https://github.com/PrismML-Eng/Bonsai-demo) (`setup.ps1`, variable `$ReleaseTag`), downloaded from the [PrismML-Eng/llama.cpp releases](https://github.com/PrismML-Eng/llama.cpp/releases) in its CUDA build for Windows (`llama-<version>-bin-win-cuda-13.3-x64.zip` and `cudart-llama-bin-win-cuda-13.3-x64.zip`), unzipped into `bin\cuda` inside a folder for Bonsai. The model, `Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf` (5.9 GB), from [prism-ml on Hugging Face](https://huggingface.co/prism-ml), goes in `models\Bonsai 2.5 27B\` inside that same folder:

```
<bonsai>\bin\cuda\llama-server.exe
<bonsai>\models\Bonsai 2.5 27B\Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf
```

**3. ACE Music v1 Flash (music).** Download `acemusic-windows-amd64.zip` from its [releases](https://github.com/ACE-Music/ACE-Music-V1-Flash/releases) and extract `acemusic.exe` into a folder. In PowerShell, from that folder, install its environment and the models that suit your card (about 9 GB, plus 4 GB for the environment):

```powershell
$env:ACEMUSIC_RUNTIME_DIR = "$PWD\runtime"
.\acemusic.exe setup --models "$PWD\models"
.\acemusic.exe download --models "$PWD\models"
```

The station starts and closes it by itself. Its weights have [their own licence](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE): read it before opening the station to the public.

*With ACE-Step 1.5 instead* (it makes a song in a quarter of the time), install it following [its README](https://github.com/ACE-Step/ACE-Step-1.5), with its uv `.venv`. It uses the `acestep-v15-turbo` DiT and the `acestep-5Hz-lm-1.7B` LM (with the VAE and embedding that come with them, about 10 GB), in its `checkpoints` folder. The LM runs on ACE-Step's `vllm` engine, which on Windows needs triton-windows and flash-attn in its environment; without them, set the environment variable `RADIO_LM=pt` before starting the station (slower, but it works). And in `config.toml`, `musica = "acestep"`.

**4. Libra TTS (voices).** In the repository's `data\tts\`: a Python 3.11 environment in `data\tts\env-libra` with Libra installed following [its README](https://github.com/ekambrar100/Libra-TTS) (torch for CUDA), and the [Ekam/Libra-TTS](https://huggingface.co/Ekam/Libra-TTS) model (1 GB) in `data\tts\models\libra`:

```
uv venv --python 3.11 data\tts\env-libra
uvx --from huggingface_hub hf download Ekam/Libra-TTS --local-dir data\tts\models\libra
```

**5. Synced lyrics.** Those of your songs and those of ACE Music. In the `letras` folder, `uv sync` (installs torch for CUDA 13, about 3.5 GB). Its models download by themselves the first time they're needed: the RoFormer vocal separator in `data\letras\modelos` (600 MB), Whisper large-v3-turbo (1.6 GB) and torchaudio's MMS (1.2 GB) in the user cache.

**6. `config.toml`.** In the repository root, with the Bonsai and ACE Music paths and whatever you want to change from [radio/config.py](radio/config.py):

```toml
host = "0.0.0.0"                       # to listen from other computers at home
bonsai = 'D:\models\bonsai'            # the folder from step 2
acemusic = 'D:\models\ACE Music'      # the one from step 3
contacto_wikipedia = "you@mail"        # Wikipedia asks for a contact; without it, it isn't queried (the artist cards are lost)
```

The music folders are added from the web settings.

## Usage

`Radio Slop.vbs` starts it without windows and `Radio Slop - Close.vbs` closes it. Or by hand, in two terminals:

```
uv sync
uv run python -m radio emitir      # station and web
uv run python -m radio producir    # fills the queue
```

The web page is at http://127.0.0.1:8088. To see the queue, `uv run python -m radio cola`.

Requests have no per-person limit: think about it before publishing it on the internet.

## Android app

`android/compilar.ps1` builds it into `data/app/RadioSlop.apk` (JDK 17 and Android SDK 34, no Gradle), and the station serves it at `/app.apk`. It keeps playing with the screen off. At home it goes straight to the station, after checking it's the right one; outside it uses the public address, and if there's an access control like Authelia, you log in from the app itself.

If the station stops when the car's Bluetooth drops, it starts playing again when it reconnects.

If you publish the station behind that access control, set `proxy_con_acceso = true` to be able to vote and change settings from outside. Don't set it if the proxy lets anyone through.

## Tests

```
uv run python -m pytest
```
