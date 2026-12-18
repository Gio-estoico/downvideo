# DownVideo

Convertí cualquier video de internet en una carpeta de estudio: el video, su transcripción con marcas de tiempo, subtítulos y apuntes en Markdown escritos por tu IA.

La transcripción y la traducción corren en tu máquina. La transcripción usa **NVIDIA Parakeet TDT 0.6B v3** (vía [onnx-asr](https://github.com/istupakov/onnx-asr)): en GPU NVIDIA un video de una hora se transcribe en uno o dos minutos; sin GPU anda en CPU, más lento.

*English summary at the bottom.*

```
DownVideo/
└── Curso de Python/
    ├── Clase 1 - Intro [abc123].mp4      el video
    ├── Clase 1 - Intro [abc123].en.srt   subtítulos originales (opcional)
    ├── Clase 1 - Intro [abc123].es.srt   subtítulos en español (opcional)
    ├── Curso de Python.txt               la transcripción ([MM:SS] por línea)
    └── Curso de Python.md                los apuntes
```

## Instalación como comando de consola

Necesitás [uv](https://docs.astral.sh/uv/getting-started/installation/).

```
uv tool install "downvideo[gpu] @ git+https://github.com/Gio-estoico/downvideo"   # con GPU NVIDIA
uv tool install "downvideo[cpu] @ git+https://github.com/Gio-estoico/downvideo"   # sin GPU
downvideo model     # baja el modelo (~700 MB, una vez)
downvideo doctor    # revisa que todo esté bien
```

## Consola interactiva

Escribí `downvideo` sin nada más:

1. La primera vez te pregunta **en qué carpeta guardar** y la recuerda.
2. Pegás el link del video, o el de una página pública que lo tenga adentro.
3. Elegís **calidad** (con tamaño y tiempo estimado) o solo audio.
4. Elegís **formato** (MP4, MKV, o WEBM si el video ya viene así) y **con o sin audio**.
5. Elegís **subtítulos**: no, en el idioma del video, o en español.
6. Ponés el nombre de la carpeta. Enter en cada pregunta usa la opción por defecto.

El tiempo estimado se calcula con la velocidad de tu descarga anterior, así que aparece desde la segunda.

En la pregunta del link, escribí `c` para abrir la **configuración**: carpeta, idioma y modelo de transcripción.

## Uso con comandos

```
downvideo https://youtu.be/XXXX                   baja, transcribe y crea la carpeta con el título
downvideo get <link> -n "Curso Python" -a         nombre de carpeta, solo audio
downvideo get <link> --quality 720                calidad máxima
downvideo get <link> --container mkv --mute       formato MKV, video sin audio
downvideo get <link> --subtitles                  subtítulos en el idioma del video
downvideo get <link> --subtitles es               además, traducidos al español
downvideo info <link>                             título, duración y capítulos sin bajar nada
downvideo file clase.mp4 -f srt                   transcribir un archivo local a subtítulos
downvideo folder "Mis clases"                     transcribir todo lo pendiente de una carpeta
downvideo read "Curso Python"                     mostrar la transcripción
downvideo config set carpeta "D:\Videos"          guardar un ajuste (carpeta, idioma o modelo)
downvideo update                                  actualizar yt-dlp si YouTube falla
```

## Subtítulos y traducción

- Los subtítulos (`.srt`) llevan el mismo nombre que el video, así VLC y otros reproductores los cargan solos.
- La traducción es **solo de inglés a español**, con [opus-mt-en-es](https://huggingface.co/Helsinki-NLP/opus-mt-en-es) (Apache 2.0, conversión ONNX de [Xenova](https://huggingface.co/Xenova/opus-mt-en-es)). Baja unos 120 MB la primera vez y después funciona sin internet.
- Corre en CPU, así que en videos largos tarda varios minutos.
- Es traducción automática: conviene revisarla antes de publicar.

## Con cualquier agente de IA

DownVideo está pensado para que lo maneje una IA desde la terminal (Claude Code, Codex, Gemini CLI, Cursor…):

- Cuando la salida no va a una terminal (o con `--json`), imprime **JSON Lines**: un evento por línea, con `done` o `error` al final.
- Los códigos de salida son fijos: 0 ok, 1 error, 2 uso, 3 descarga, 4 transcripción, 130 cancelado.
- `downvideo guide` le explica al agente el flujo completo y el formato de apuntes.
- `downvideo mcp` levanta el servidor MCP para clientes que lo prefieran.

Decile a tu agente: *"corré `downvideo guide` y después haceme apuntes de este video: <link>"*.

## Usarlo desde Claude Desktop y otras IA

DownVideo incluye un servidor [MCP](https://modelcontextprotocol.io), así que cualquier cliente compatible puede manejarlo sin terminal.

```
downvideo connect claude-desktop    # agrega DownVideo a Claude Desktop (guarda una copia de la configuración)
downvideo connect                   # muestra el fragmento para otros clientes (Cursor, Claude Code, etc.)
```

Después de conectar, cerrá Claude Desktop del todo (ícono junto al reloj, **Salir**) y volvé a abrirlo. Pedile, por ejemplo:

> Bajá https://youtu.be/XXXX, transcribilo y guardame apuntes.

> ¿Qué videos ya tengo transcriptos? Resumime el último.

En reposo el servidor ocupa poca memoria (unos 80 MB en Windows): los modelos se cargan en un proceso aparte mientras transcribe y se liberan al terminar. La conexión vale para todos los chats de la app.

La IA puede consultar un video antes de bajarlo, elegir calidad y subtítulos, seguir el progreso, leer la transcripción y guardar los apuntes en la carpeta del video.

## Instalación como plugin de Claude Code

Necesitás [uv](https://docs.astral.sh/uv/getting-started/installation/) instalado.

```
/plugin marketplace add Gio-estoico/downvideo
/plugin install downvideo@downvideo
/downvideo:setup
```

`setup` crea el entorno de Python, detecta si tenés GPU NVIDIA y baja el modelo (~700 MB, una sola vez). Después reiniciá Claude Code y pegale un link a Claude:

> metelo en DownVideo: https://www.youtube.com/watch?v=...

Claude te propone un nombre de carpeta, baja el video, te muestra el título para que confirmes que es el correcto, transcribe y escribe los apuntes. Si dejás PDF, Excel o Word en la carpeta, los integra.

Funciona con lo que soporta [yt-dlp](https://github.com/yt-dlp/yt-dlp): YouTube, Vimeo, Loom, Google Drive, X y muchos sitios más.

## Configuración

La consola guarda carpeta, idioma y modelo (`c` en la consola o `downvideo config set`). Las variables de entorno tienen prioridad sobre lo guardado:

| Variable | Qué hace | Por defecto |
|---|---|---|
| `DOWNVIDEO_DIR` | carpeta base de los videos | `~/Documents/DownVideo` |
| `DOWNVIDEO_MODEL` | modelo de onnx-asr | `nemo-parakeet-tdt-0.6b-v3` |
| `DOWNVIDEO_PROTECTED` | carpetas donde nunca escribe (separadas por `;`) | ninguna |
| `DOWNVIDEO_FFMPEG` | ruta a ffmpeg | el del PATH o el incluido |
| `DOWNVIDEO_SETTINGS` | archivo de ajustes guardados | la carpeta de datos de tu usuario |

## Problemas comunes

Corré el diagnóstico: `downvideo doctor` (en Claude Code, `/downvideo:setup doctor`).

- **YouTube empieza a fallar con todos los links:** YouTube cambia seguido y yt-dlp se actualiza para seguirlo. Corré `downvideo update`.
- **Corre en CPU teniendo NVIDIA:** reinstalá con el extra `gpu` y actualizá el driver de la placa.
- **Tengo el link de la página, no del video:** pegalo igual. DownVideo busca el video que la página tiene adentro (YouTube, Vimeo, Wistia, Loom, Panda, Bunny o .mp4/.m3u8 directo). Si hay varios, te deja elegir.
- **Video privado de una plataforma de cursos:** reintentá con `--referer` y el dominio del sitio. Si la página pide login, no se puede leer: copiá el link del reproductor.
- **Idiomas:** Parakeet v3 cubre 25 idiomas europeos (español, inglés, portugués, francés, alemán, italiano, ruso, etc.). Para otros, elegí Whisper en la configuración.

## Desarrollo

```
uv sync --extra gpu        # o --extra cpu
uv run pytest              # pruebas sin internet ni modelos
uv run ruff check src tests
```

La estructura del código está descripta en [AGENTS.md](AGENTS.md).

## Probado en

- Windows 11 + NVIDIA RTX (CUDA vía los paquetes `nvidia-*` de pip, no hace falta instalar CUDA aparte).
- CPU: pensado para Windows, macOS y Linux; más lento.

## Créditos

La descarga de video es posible gracias a **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** (licencia [Unlicense](https://github.com/yt-dlp/yt-dlp/blob/master/LICENSE)): DownVideo lo usa para obtener los videos de todos los sitios que soporta. Todo el crédito de esa parte es de su equipo y sus colaboradores.

DownVideo también se apoya en:

| Proyecto | Para qué | Licencia |
|---|---|---|
| [FFmpeg](https://ffmpeg.org) vía [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) | audio y formatos de video | FFmpeg: LGPL/GPL · imageio-ffmpeg: BSD-2-Clause |
| [NVIDIA Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | modelo de transcripción | CC BY 4.0 |
| [onnx-asr](https://github.com/istupakov/onnx-asr) | ejecución de los modelos de voz | MIT |
| [Silero VAD](https://github.com/snakers4/silero-vad) | detección de voz | MIT |
| [opus-mt-en-es](https://huggingface.co/Helsinki-NLP/opus-mt-en-es) (conversión de [Xenova](https://huggingface.co/Xenova/opus-mt-en-es)) | traducción de subtítulos | Apache 2.0 |
| [Deno](https://deno.com) | lo necesita yt-dlp para YouTube | MIT |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | conexión con agentes de IA | MIT |
| [Rich](https://github.com/Textualize/rich) | interfaz de consola | MIT |

## Uso legal

Descargá solo contenido que tengas derecho a descargar. Respetá los términos de cada plataforma y los derechos de autor.

---

## English

DownVideo is a CLI, MCP server and Claude Code plugin that downloads a video (yt-dlp), transcribes it locally with NVIDIA Parakeet v3 (GPU or CPU), writes subtitles (with optional offline English to Spanish translation) and lets your AI agent write structured study notes.

CLI: `uv tool install "downvideo[gpu] @ git+https://github.com/Gio-estoico/downvideo"`, then run `downvideo`. Claude Code: `/plugin marketplace add Gio-estoico/downvideo`, `/plugin install downvideo@downvideo`, then `/downvideo:setup`. Requires [uv](https://docs.astral.sh/uv/).

Video downloading is powered by [yt-dlp](https://github.com/yt-dlp/yt-dlp); see the credits above.

MIT license.
