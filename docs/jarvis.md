# Jarvis: the AI assistant with speech

Jonas 13-12: "extend the AI assistant into Jarvis with speech recognition", "as a new main tab,
with integration in our own apps". OpenJarvis was the inspiration; everything is built
ourselves, except the two speech engines (whisper.cpp, which the subtitler already uses, and
Piper).

## What it does

- **Main tab Jarvis** (`/jarvis`): a sphere that shows what Jarvis is doing, what you said and
  what he answered, the button *Speak*, hands-free on/off and read aloud on/off.
- **Microphone button in the bar** (left of the assistant): hands-free on/off, on every page. The
  ring shows whether Jarvis sleeps, listens, thinks or talks.
- **Wake word**: say "Jarvis" (or "Hey Jarvis, ...") and ask your question, also in one breath.
  After an answer Jarvis keeps listening for `opvolgen_s` seconds without the name. "Stop",
  "thanks" or "that's all" puts him to sleep.
- **Confirm with your voice**: when the model asks for a change (create a folder, tick off a
  task), Jarvis reads out what he will do and asks "Shall I do that?". "Yes"/"go ahead" or
  "no"/"don't"/"cancel" (Dutch or English). Not understood twice: the buttons in the panel stay.
- **Dutch and English**: whisper hears the language; the model answers in that language and the
  voice adapts (by default `nl_BE-nathalie-medium` and `en_GB-alan-medium`).
- **Android app (0.8.0)**: tab Jarvis (microphone only for the own pages), shortcut, tile in
  *Media auto*, and the assistant button or the voice button of a headset opens Jarvis listening
  right away (when the app is chosen as assistant).

## How it works

```
browser: microphone ─ VAD (vad.ts) ─ WAV chunks ─▶ POST /api/v1/jarvis/stt ─▶ speech service (whisper.cpp)
                                                         ◀── text + language ──┘
         wake word (words.ts) ─▶ assistant (bridge.ts) ─▶ POST /api/v1/assistent/chat {stem: "nl"}
                                                         ─▶ Ollama (CT 151, the same model)
         sentence by sentence ─▶ POST /api/v1/jarvis/tts ─▶ speech service (Piper) ─▶ play
                       (no voice: speechSynthesis of the browser or the phone)
```

- **Wake word without model**: the browser detects speech with its own VAD (energy above an
  adaptive noise floor; a TV in the background becomes the floor after one clipped chunk) and
  only sends chunks of at most 4 s to the speech service, with the name as hint. The name must be
  at the front (after at most a greeting), with a few known misspellings (Jervis, Charvis). Busy:
  the chunk is dropped (429), the next one comes.
- **The conversation is the assistant's** (docs/assistent.md): the same tools, the same
  confirmations, the same model. With `stem` the model gets one extra line: short, spoken
  language, no formatting, in the language of the question. Jarvis never loads another model,
  sends no `options` and changes nothing about keep_alive.
- **No graphics card**: the speech service runs on the CPU. The RTX 3060 Ti stays with the
  subtitler, the upscaler and the AI report (windows); the UHD 630 and the 3080 Ti never.
- **Nothing stored**: no tables, no audio or text on disk, and the log does not say what was
  said. Only the app talks to the speech service (token); the browser never directly.
- **Off = zero cost**: no routes, no JavaScript (own chunk), no button, and
  `Permissions-Policy: microphone=()` (on: `microphone=(self)`, the camera stays closed).

## Setup

1. Start the speech service: infra/spraak/README.md (one container, ±1 GB memory, 4 cores).
2. Admin → Plugins: *AI assistant* on (Jarvis builds on it), then *Jarvis (speech)* on, with the
   address and token of the speech service.
3. The Jarvis tab: tick *Listen for "Jarvis"* (the browser asks for the microphone).

| Option | Default | What |
|---|---|---|
| `url`, `token` | | The speech service |
| `naam` | Jarvis | Name and wake word (also two words) |
| `talen` | nl,en | The first is the default when in doubt |
| `stem_server` | on | Off: the voice of the browser or phone |
| `stem_nl`, `stem_en` | nathalie, alan | Piper voices |
| `opvolgen_s` | 8 | Keep talking after an answer without the name |

## Limits

- Hands-free only listens in an open tab (or the app in the foreground); a browser does not
  always let a background page keep the microphone.
- While reading aloud Jarvis does not listen (otherwise he hears himself); tap the sphere or the
  button to interrupt him.
- The wake word costs ±0.5-1 s of CPU time on the speech service per speech chunk; in a noisy room
  better turn hands-free off and use *Speak*.
