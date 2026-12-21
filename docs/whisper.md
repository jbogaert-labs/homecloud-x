# Automatic subtitles with Whisper

Idea from Jonas (30-11-2026): create subtitles locally with Whisper on the RTX 3060 Ti, within
the GPU window (:20-:35). Same setup as the AI upscaling (`infra/upscaler/README.md`).

## Components

| Where | What |
|------|-----|
| `api/app/arr/whisper.py` | settings (`arr_settings` → `whisper`), token (sha256 only), sharing the card with the upscaler, "automatic" |
| `api/app/routers/arr_whisper.py` | queue for admins, settings, and the API of the subtitler (`/api/v1/whisper`) |
| `api/migrations/versions/0025_whisper.py` | table `arr_whisper` (the queue) |
| `infra/ondertitelaar/` | the container: whisper.cpp with CUDA, ffmpeg, `ondertitelaar.py` (standard library only) |
| `web/src/admin/WhisperBlock.tsx` | /beheer → Media → Automatic subtitles |
| `web/src/media/WhisperButton.tsx` | button **Create subtitles** on the page of a movie or episode (admins) |

## How it works

1. An admin queues a video (button), or the app does it itself with **Automatic**: every 30
   minutes at most 5 movies/episodes **without a subtitle in the target language** (Dutch by
   default; without target language: without any subtitle), newest first, and not when the audio
   is already in that language. If sources search (OpenSubtitles, plugin Extra subtitle sources),
   only once those searched and found nothing. With **Translate first** the platform first
   translates a subtitle in another language if there is one, without the card
   (`docs/ondertitels.md`). Each video once.
2. The subtitler asks for work every minute (`claim`). The app only gives work when it is on, the
   window is open (`seconds_left`) and the upscaler is not using the card (an upscale job
   `running` that reported in the last 3 minutes). Conversely the upscaler gets no work while a
   Whisper job is busy. One job at a time; a job that was already running goes first (resume).
3. ffmpeg extracts only the audio from the video (directly via `/source`, with the token), mono
   16 kHz. The audio goes through `whisper-cli` on the GPU in pieces of 5 minutes. For each piece:
   enough time left in the window (previous piece × 1.5) and enough free video memory? Otherwise
   stop until the next window.
4. After the first piece the language is fixed (`detected`), so the whole movie stays in one
   language.
5. Done: the pieces joined (times shifted, renumbered, noise like "♪" or "[Music]" and duplicate
   lines removed) and sent as `PUT /result?lang=<language>` to the app. That puts
   `<name>.<language>.whisper.srt` next to the video, as the owner of the video (like
   OpenSubtitles). The scanner links it to the video (`whisper` in the name is an unknown word and
   does not count for the language) and the player shows it.

## Limits

- Whisper itself only translates to English. To another target language (Dutch) the platform
  then translates the result with the translation engine of Tools → Translate (task
  `ondertitels.vertalen`, `api/app/arr/subfill.py`): `<name>.nl.whisper.srt`.
- A `.whisper.srt` counts as a subtitle in that language: the sources no longer search for that
  language afterwards.
- The model comes from huggingface.co (`WHISPER_MODEL_URL`); with `WHISPER_MODEL_SHA256` the
  subtitler verifies it.
- Single node without card: everything keeps working; without subtitler the queue just stays.

## Cluster (ClusterForge)

No change to the ClusterForge template needed: migration 0025 runs with the normal update, and
the subtitler is (like the upscaler) a separate container on platformnode2 that talks to the VIP
with `PLATFORM_URL`.
