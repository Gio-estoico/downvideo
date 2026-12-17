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

Don't ask anything first. (If you want to check the video before downloading, `info_video(url)` returns title, duration and chapters in a few seconds.)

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
- The link can be a web page that embeds the video: the server finds the player itself (first one if there are several) and uses the page as referer.

## Step 2: confirm it's the right video

Call `job_estado(job_id)` after about 5 seconds. As soon as `titulo` appears, show it to the user together with `duracion_video_seg` as MM:SS. If they say it's the wrong video, call `job_cancelar(job_id)` and start again with the right link.

Don't wait for a reply. Keep going unless they stop you.

If the video is longer than 30 minutes, say roughly how long it will take: download time plus about 1–2 minutes per hour of video on GPU, or 10–20 minutes per hour on CPU.

## Step 3: wait

Check `job_estado` about every 30 seconds, not in a tight loop. When `etapa` or `progreso` changes, report it in one short line. Never invent percentages.

If `etapa` is `model_download`, warn that this happens only the first time (about 700 MB).

If `estado` is `error`, show the `error` text as is. It already explains the cause and the fix. Offer to retry only when the fix is something you can do yourself, such as adding `referer` or using another link.

## Step 4: gather the sources

When `estado` is `listo`:
- The transcript path is `resultado.transcripcion`.
- The duration is `resultado.detalle.duracion_seg`.
- The folder is `resultado.carpeta`.

**Transcript:** call `leer_transcripcion(ruta)`. If `siguiente` is not null, call it again with `desde=siguiente` until it is null. For very long videos, write the notes section by section as you read.

**Materials:** list the folder. Read every PDF, Excel or Word file you find with the matching skill (`pdf`, `xlsx`, `docx`). If there are none, continue without them.

## Step 5: write the notes

Create `<Folder>.md` in the same folder (`resultado.notas_sugeridas`).

Follow the **"Notes format"** section of `src/downvideo/GUIDE.md` in the plugin root (two levels above this skill's directory). Read it before writing. In short:
- Name the lens you write from.
- Then: summary, cheat sheet, walkthrough with `(MM:SS)` timestamps, material from the attached files, action items, open questions.
- Stay faithful to the sources and drop empty sections.
## Step 6: close

Report briefly: the folder path, the video duration, how long the process took (`transcurrido_seg`), and whether it ran on `cuda` or `cpu` (`resultado.detalle.dispositivo`).

## Several links at once

Start **every** job first; they run in parallel and the transcriptions queue up on the GPU. Then follow them all with `jobs_listar()`. Write one `.md` per video. If the user wants an overview of the set, write it separately as `_general.md` in the base folder.

## Local files

To transcribe a video or audio already on disk, use `transcribir_archivo(ruta)`. For a whole folder, use `transcribir_carpeta(carpeta)`, which skips files that already have a transcript. Then continue from Step 3.

## Problems

Call `diagnostico()` and read its `avisos` (warnings) back to the user. The most common fix when YouTube starts failing on every link is updating yt-dlp: `/downvideo:setup update`.
