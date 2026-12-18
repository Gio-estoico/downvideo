# DownVideo: guide for AI agents

DownVideo turns an online video into a study folder: video + transcript (local
speech-to-text, NVIDIA Parakeet v3, GPU or CPU) + notes that **you**, the agent,
write. It works the same from any agent that can run shell commands (Claude Code,
Codex, Gemini CLI, Cursor, Aider...), and also as an MCP server.

Talk to the user in their language.

## Contract

- When stdout is not a terminal, every command prints **JSON Lines**: one JSON
  object per line. You can also force it with `--json`.
- The last line is always `{"event":"done", ...}` or `{"event":"error","code":N,"message":"..."}`.
- The `message` of an error already says the cause and the fix. Show it to the user as is.
- Exit codes:

  | Code | Meaning |
  |---|---|
  | 0 | ok |
  | 1 | error |
  | 2 | usage or bad input |
  | 3 | download failed |
  | 4 | transcription failed |
  | 130 | cancelled |

- Nothing is interactive when piped. Commands never wait for input.
- Relative paths hang from the base folder (`DOWNVIDEO_DIR`, see `downvideo config`).

Events emitted while working:

```
{"event":"info","title":"...","duration_s":754}                 as soon as metadata is known
{"event":"stage","stage":"scan|download|audio|model|model_download|transcribe"}
{"event":"progress","stage":"download|transcribe","percent":42,"text":"..."}
{"event":"embeds","page":"...","candidates":["...","..."]}      page holds several videos
{"event":"done", ...result...}
```

`<url>` can be the video itself or **any web page that embeds it** (lesson page,
blog post, landing). DownVideo scans the page for YouTube, Vimeo, Wistia, Loom,
Panda, Bunny or direct .mp4/.m3u8 players, uses the page as referer, and
reports `pagina` in `done`. If the page has several videos it takes the first
and emits `embeds`: to get another one, run `get` again with that candidate URL.
Pages behind a login can't be scanned: ask the user for the player link.

## Commands

```
downvideo info <url>                    title, duration, channel, chapters. No download (~3 s)
downvideo get <url> [<url>...]          download + transcribe (`downvideo <url>` works too)
    -n/--name "Folder"                  folder name (default: video title)
    -d/--dir PATH                       base folder for this run
    -a/--audio-only                     don't keep the .mp4 (faster)
    --quality 720                       max height (default: best)
    --container mp4|mkv|webm            video format (webm only if the source has it)
    --mute                              save the video without sound (still transcribed)
    --subtitles [es]                    also write a .srt named like the video;
                                        es = Spanish too (only from English videos)
    -f txt|srt|vtt|md  -l es  --referer https://site.com
downvideo file <path>                   transcribe a local video/audio
downvideo folder <path>                 transcribe every file that has no transcript yet
downvideo read <file-or-folder> [--start N --max N]   read a transcript (paged)
downvideo doctor                        health check (cuda/cpu, model, ffmpeg, yt-dlp, deno)
downvideo model                         pre-download the model (~700 MB, once)
downvideo update                        update yt-dlp (fixes most "YouTube stopped working")
downvideo config                        current settings (menu in a terminal)
downvideo config set carpeta|idioma|modelo <value>   remembered for next runs
downvideo connect [claude-desktop]      add the MCP server to Claude Desktop (or print the snippet)
downvideo mcp                           run as an MCP server over stdio
```

The `done` event of `get` gives:
- `carpeta`: the folder.
- `video`: the media file.
- `transcripcion`: the .txt file.
- `notas_sugeridas`: where to write the notes.
- `detalle.duracion_seg`, `detalle.dispositivo` and `segundos_total`.

## Workflow: "make notes of this video"

0. **First time on this machine:** run `downvideo doctor`. If `modelo_descargado` is
   false, run `downvideo model` (in the background if you can) before anything else.
   It downloads about 700 MB, and stdout stays silent while it does, so a short tool
   timeout would kill it halfway.
1. **Optional:** `downvideo info <url>`. Show the user the title and duration. If the
   video is longer than 30 minutes, give a time estimate: download time plus about
   1–2 minutes per hour of video on GPU, or 10–20 minutes per hour on CPU.
2. `downvideo get <url>`, adding `-n "<name>"` if the user gave a folder name. It
   blocks until done. For long videos, run it in the background if your harness
   allows, and read the events as they arrive.
3. `downvideo read "<transcripcion>"`. If `siguiente` is not null, call it again with
   `--start <siguiente>` until it is null.
4. If the folder contains PDF, Excel or Word files, read them too. They are
   supporting material for the notes.
5. Write the notes to `notas_sugeridas` (`<Folder>.md`), following the format below.
6. Report briefly: folder path, video duration, total time, cuda/cpu.

Several links: pass them all to a single `get` call. Each one gets its own folder.

## Notes format

Write in the video's language unless the user asks for another. **Take the lens
the content calls for:** summarize a finance video the way a financial analyst
would, a coding video the way an engineer would, a negotiation video the way a
consultant would. Name that lens in one line under the H1.

```markdown
# <Video title>

*Notes from the perspective of <the lens you chose>.*

**Source:** <link> · **Duration:** <MM:SS> · **Language:** <language of the transcript>
**Materials included:** <PDF/Excel/Word names, or "none">

## Executive summary
<3–5 lines: what it is about and what the viewer takes away.>

## Cheat sheet
<Ultra-condensed recap in short bullets, about half a page.>

## Walkthrough
<Every concept, in order. Use tables and > quotes where they help. Add the
timestamp to key points: (12:04)>

## Supporting material
<Real structure and data from the attached files. Leave the section out if there are none.>

## Action items
- [ ] <Only if the video asks the viewer to do something concrete.>

## Open questions
<Whatever was left unanswered or promised but not delivered.>
```

Rules:
- **Stay faithful to the sources.** No invented figures. A number that isn't in the
  transcript or the materials doesn't go in.
- **Timestamps:** every transcript line starts with `[MM:SS]`. Use them.
- **Proper names** are spelled by ear. Mark doubtful ones `[sic?]`.
- **Length scales with the video:** 10 minutes is about one page, one hour is
  three or four.
- **Drop empty sections.** Never write "N/A".
- **Never** save the notes as the `.txt` and never transcribe with `-f md` into the
  same folder: the notes are the `.md`.

## Troubleshooting

- Every YouTube link fails: `downvideo update`.
- `doctor` says `cpu` on a machine with an NVIDIA GPU: reinstall with the `gpu` extra
  (see README) and update the driver.
- Private embeds on course platforms: `--referer https://<course site>`.
- Languages outside the 25 European ones Parakeet supports: set a Whisper model with
  `-m onnx-community/whisper-large-v3-turbo`.
