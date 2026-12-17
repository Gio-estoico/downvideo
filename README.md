# DownVideo

Convertí cualquier video de internet en una carpeta de estudio: el video, su transcripción con marcas de tiempo y apuntes en Markdown escritos por Claude.

Todo corre en tu máquina. La transcripción usa **NVIDIA Parakeet TDT 0.6B v3** (vía [onnx-asr](https://github.com/istupakov/onnx-asr)): en GPU NVIDIA un video de una hora se transcribe en uno o dos minutos; sin GPU anda en CPU, más lento.

*English summary at the bottom.*

```
DownVideo/
└── Curso de Python/
    ├── Clase 1 - Intro [abc123].mp4   el video
    ├── Curso de Python.txt             la transcripción ([MM:SS] por línea)
    └── Curso de Python.md              los apuntes
```

## Instalación como comando de consola

Necesitás [uv](https://docs.astral.sh/uv/getting-started/installation/).

```
uv tool install "downvideo[gpu] @ git+https://github.com/Gio-estoico/downvideo"   # con GPU NVIDIA
uv tool install "downvideo[cpu] @ git+https://github.com/Gio-estoico/downvideo"   # sin GPU
downvideo model     # baja el modelo (~700 MB, una vez)
downvideo doctor    # revisa que todo esté bien
```

## Uso desde la consola

```
downvideo https://youtu.be/XXXX                 baja, transcribe y crea la carpeta con el título
downvideo                                       modo interactivo: te pide el link
downvideo get <link> -n "Curso Python" -a       nombre de carpeta, solo audio
downvideo info <link>                           título, duración y capítulos sin bajar nada
downvideo file clase.mp4                        transcribir un archivo local
downvideo folder "Mis clases"                   transcribir todo lo pendiente de una carpeta
downvideo read "Curso Python"                   mostrar la transcripción
downvideo update                                actualizar yt-dlp si YouTube falla
```

### Con cualquier agente de IA

DownVideo está pensado para que lo maneje una IA desde la terminal (Claude Code, Codex, Gemini CLI, Cursor…):

- Cuando la salida no va a una terminal (o con `--json`), imprime **JSON Lines**: un evento por línea, con `done` o `error` al final.
- Los códigos de salida son fijos: 0 ok, 2 uso, 3 descarga, 4 transcripción.
- `downvideo guide` le explica al agente el flujo completo y el formato de apuntes.
- `AGENTS.md` en la raíz del repo, para agentes que trabajan sobre el código.
- `downvideo mcp` levanta el servidor MCP para clientes que lo prefieran.

Decile a tu agente: *"corré `downvideo guide` y después haceme apuntes de este video: <link>"*.

## Instalación como plugin de Claude Code

Necesitás [uv](https://docs.astral.sh/uv/getting-started/installation/) instalado.

```
/plugin marketplace add Gio-estoico/downvideo
/plugin install downvideo@downvideo
/downvideo:setup
```

`setup` crea el entorno de Python, detecta si tenés GPU NVIDIA y baja el modelo (~700 MB, una sola vez). Después reiniciá Claude Code.

## Uso

Pegale un link a Claude:

> metelo en DownVideo: https://www.youtube.com/watch?v=...

Claude te propone un nombre de carpeta, baja el video, te muestra el título para que confirmes que es el correcto, transcribe y escribe los apuntes. Si dejás PDF, Excel o Word en la carpeta, los integra.

Funciona con todo lo que soporta [yt-dlp](https://github.com/yt-dlp/yt-dlp): YouTube, Vimeo, Loom, Google Drive, X, y miles de sitios más.

## Configuración (opcional)

Variables de entorno:

| Variable | Qué hace | Default |
|---|---|---|
| `DOWNVIDEO_DIR` | carpeta base de los videos | `~/Documents/DownVideo` |
| `DOWNVIDEO_MODEL` | modelo de onnx-asr | `nemo-parakeet-tdt-0.6b-v3` |
| `DOWNVIDEO_PROTECTED` | carpetas donde nunca escribe (separadas por `;`) | ninguna |
| `DOWNVIDEO_FFMPEG` | ruta a ffmpeg | el del PATH o el incluido |

## Problemas comunes

Corré el diagnóstico: `/downvideo:setup doctor`, o desde la carpeta del plugin `uv run downvideo doctor`.

- **YouTube empieza a fallar con todos los links:** YouTube cambia seguido y yt-dlp se actualiza para seguirlo. Corré `uv run downvideo update`.
- **Corre en CPU teniendo NVIDIA:** reinstalá con `scripts/install.ps1 -Gpu` (o `install.sh --gpu`) y actualizá el driver de la placa.
- **Tengo el link de la página, no del video:** pegalo igual. DownVideo busca el video que la página tiene adentro (YouTube, Vimeo, Wistia, Loom, Panda, Bunny o .mp4/.m3u8 directo). Si hay varios, te deja elegir.
- **Video privado de una plataforma de cursos:** pedile a Claude que reintente con el `referer` del sitio. Si la página pide login, no se puede leer: copiá el link del reproductor.
- **Idiomas:** Parakeet v3 cubre 25 idiomas europeos (español, inglés, portugués, francés, alemán, italiano, ruso, etc.). Para otros, configurá un modelo Whisper: `DOWNVIDEO_MODEL=onnx-community/whisper-large-v3-turbo`.

## Probado en

- Windows 11 + NVIDIA RTX (CUDA vía los paquetes `nvidia-*` de pip, no hace falta instalar CUDA aparte).
- CPU: funciona en Windows, macOS y Linux; más lento.

## Uso legal

Descargá solo contenido que tengas derecho a descargar. Respetá los términos de cada plataforma y los derechos de autor.

---

## English

DownVideo is a Claude Code plugin + MCP server that downloads a video (yt-dlp), transcribes it locally with NVIDIA Parakeet v3 (GPU or CPU) and lets Claude write structured study notes.

Install: `/plugin marketplace add Gio-estoico/downvideo`, `/plugin install downvideo@downvideo`, then `/downvideo:setup` and restart Claude Code. Requires [uv](https://docs.astral.sh/uv/). Then paste a link and ask Claude for notes.

MIT license.
