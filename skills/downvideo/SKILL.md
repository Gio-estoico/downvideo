---
name: downvideo
description: "Turns an online video into a study folder: downloads it, transcribes it locally (Parakeet, GPU or CPU) and writes complete Markdown notes, folding in any PDF, Excel or Word left in the folder. Use when the user pastes a video link and asks for notes, a summary, minutes, study notes, a transcript, or says 'put it in DownVideo' / 'metelo en DownVideo'. Also for transcribing local video or audio files."
---

# DownVideo

Talk to the user in their language. Keep updates short.

## What it produces

One folder per video inside the DownVideo base folder:

```
<Folder>/
    <video title> [id].mp4     the video
    <Folder>.txt               the transcript, one [MM:SS] timestamp per line
    <Folder>.md                the notes you write
```

## Before you start

The DownVideo MCP tools (`transcribir_link`, `job_estado`, …) must be available. If they are not, tell the user to run `/downvideo:setup` and restart Claude Code, then stop.

## Step 1: start the job right away

Don't ask anything first.

- If the user gave a folder name ("bajalo en Curso de Python"), pass it as `carpeta`. Remove characters Windows rejects in folder names: `\ / : * ? " < > |`. If you changed it, say so.
- If they didn't, leave `carpeta` empty. The server creates a folder named after the video title and names the transcript the same way.

```
transcribir_link(url=<link or bare YouTube/Vimeo ID>, carpeta=<name or "">,
                 formato="txt", guardar_video=true)
```

Always use `formato="txt"`. With `md`, the transcript would take the name of the notes file and be overwritten.

Change other options only when asked:
- `guardar_video=false`: audio only, faster, no .mp4.
- `idioma`: ISO code ("es", "en"). With Parakeet it only filters noise from other alphabets.
- `referer`: private embeds on course platforms. Use the site's domain.

## Step 2: confirm it's the right video

Call `job_estado(job_id)` after about 5 seconds. As soon as `titulo` appears, show it to the user together with `duracion_video_seg` as MM:SS. If they say it's the wrong video, call `job_cancelar(job_id)` and start again with the right link.

Don't wait for a reply. Keep going unless they stop you.

If the video is longer than 30 minutes, say roughly how long it will take: download time plus about 1–2 minutes per hour of video on GPU, or 10–20 minutes per hour on CPU.

## Step 3: wait

Check `job_estado` about every 30 seconds, not in a tight loop. When `progreso` changes, report it in one short line. Never invent percentages.

If `progreso` says it is downloading the model, warn that this happens only the first time (about 700 MB).

If `estado` is `error`, show the `error` text as is. It already explains the cause and the fix. Offer to retry only when the fix is something you can do yourself, such as adding `referer` or using another link.

## Step 4: gather the sources

When `estado` is `listo`:
- The transcript path is `resultado.transcripcion.salida`.
- The duration is `resultado.transcripcion.duracion_seg`.
- The folder is `resultado.descarga.carpeta`.

**Transcript:** call `leer_transcripcion(ruta)`. If `siguiente` is not null, call it again with `desde=siguiente` until it is null. For very long videos, write the notes section by section as you read.

**Materials:** list the folder. Read every PDF, Excel or Word file you find with the matching skill (`pdf`, `xlsx`, `docx`). If there are none, continue without them.

## Step 5: write the notes

Create `<Folder>.md` in the same folder, in the video's language unless the user asks for another.

**Take the lens the content calls for.** Summarize a finance video the way a financial analyst would, a coding video the way an engineer would, a negotiation video the way a consultant would. Name that lens in one line under the H1.

```markdown
# <Video title>

*Notes from the perspective of <the lens you chose>.*

**Source:** <link> · **Duration:** <MM:SS> · **Language:** <language of the transcript>
**Materials included:** <names of the PDF/Excel/Word files, or "none">

## Executive summary
<3–5 lines: what it's about and what the viewer takes away.>

## Cheat sheet
<Ultra-condensed recap in short bullets, about half a page.>

## Walkthrough
<Every concept, in order. Use tables and > quotes where they help. Add the
timestamp from the transcript to key points: (12:04)>

## Supporting material
<Real structure and data from the PDF/Excel files. Leave the whole section out
if there were no materials.>

## Action items
- [ ] <Only if the video asks the viewer to do something concrete.>

## Open questions
<Whatever was left unanswered or promised but not delivered.>
```

Rules:
- **Stay faithful to the sources.** No invented figures. A number that isn't in the transcript or the materials doesn't go in.
- **Timestamps come from the transcript**: every line starts with `[MM:SS]`. Use them in the walkthrough.
- **Proper names:** speech recognition spells them by ear. Mark doubtful ones `[sic?]`.
- **Length scales with the video:** 10 minutes is about one page, one hour is three or four.
- **Drop empty sections.** Never leave a heading with "N/A".

## Step 6: close

Report briefly: the folder path, the video duration, how long the process took (`transcurrido_seg`), and whether it ran on `cuda` or `cpu` (`resultado.transcripcion.dispositivo`).

## Several links at once

Start **every** job first; they run in parallel and the transcriptions queue up on the GPU. Then follow them all with `jobs_listar()`. Write one `.md` per video. If the user wants an overview of the set, write it separately as `_general.md` in the base folder.

## Local files

To transcribe a video or audio already on disk, use `transcribir_archivo(ruta)`. For a whole folder, use `transcribir_carpeta(carpeta)`, which skips files that already have a transcript. Then continue from Step 3.

## Problems

Call `diagnostico()` and read its `avisos` (warnings) back to the user. The most common fix when YouTube starts failing on every link is updating yt-dlp: `/downvideo:setup update`.
