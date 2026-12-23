# Playback: how the server chooses direct, remux or transcode

This document explains what happens between "Play" in the browser and the first frame, and why a
device gets direct, remux or transcode. For fixing a video that does not play on one device: see
[the runbook](../runbooks/media.md#a-video-does-not-play-on-one-device-playback-diagnosis).

## In short

1. The player measures what the browser can do: the **client profile**
   (`web/src/player/caps.ts`).
2. It sends that with `POST /api/v1/media/{node}/play` to the server.
3. The server puts the profile next to the **probe** of the file (container, codecs, keyframes)
   and chooses with fixed rules: **direct**, **remux** or **transcode**
   (`api/app/media/decide.py`).
4. The player picks the **engine** that matches the answer: the file, MSE/MMS or native HLS
   (`web/src/player/engine.ts`).
5. If it still does not play, the player falls back to MSE once and reports that to the server.

## 1. The client profile

The profile says per codec string (e.g. `avc1.640028`, `mp4a.40.2`, `ac-3`) whether the browser
can do it:

| Field | Meaning | Measured with |
|------|-----------|-------------|
| `mse` | in segments via MediaSource (or ManagedMediaSource) | `MediaSource.isTypeSupported` |
| `file` | as an ordinary file in `<video src>` | `canPlayType` |
| `smooth`, `power` | smooth and power-efficient | `navigator.mediaCapabilities.decodingInfo` |

Next to that: `engines` (`mse`, `mms`, `native_hls`), the containers that play as a file
(`file`), `track_switch` (can the browser switch audio track itself) and the largest size (`max`).

The server completes it with a **base profile** per kind of client (`web`, `ios-safari`,
`webos-5`, `android-exo`, `windows-webview2`) in `api/app/media/profile.py`: what the measurement
does not see comes from there; what the measurement does say wins.

### The rule for native HLS

`native_hls` is only on when the browser has **no** MSE or MMS (`caps.ts`), and the server also
only counts native HLS without MSE/MMS (`decide.plays`).

Why: Chrome on Android says `"maybe"` to `canPlayType("application/vnd.apple.mpegurl")` and
`"probably"` to AC-3/E-AC-3 as a file, but MSE does not play that audio. The server used to
reason "AC-3 can go via native HLS" and copied the audio in the remux. The player got a mime that
MSE refused, fell back to native HLS, and that did not play (2026-11-29, PR #17 of the archive
repo). With the rule Android Chrome gets a remux with AAC via MSE.

Only an old iPhone (iOS before 17.1, no MMS) still uses native HLS.

## 2. The decision (Choice 19)

`decide(probe, profile, choice, policy, budget)` walks the rules in this order. As soon as a rule
succeeds, that is the plan; the **reasons** say why it could not be better.

1. **No video** (music): MP3 direct, otherwise `audio` (FLAC or AAC in fMP4) via MSE, otherwise
   direct when the browser plays the file.
2. **Direct**, when everything matches:
   - container mp4/mov/m4v or webm, and it is in `file` of the profile;
   - the video codec plays as a file (and smoothly, within `max`, not interlaced, bitrate ok);
   - the audio codec plays as a file;
   - no subtitle that must be burned in;
   - the chosen audio track is the first, or the browser can switch itself (`track_switch`).
3. **Remux** (only the packaging changes to fMP4 segments, the picture stays):
   - the video codec fits in fMP4 (H.264, HEVC, AV1, VP9) and plays via MSE/MMS;
   - the keyframe index is ready and the jumps are not too long (≤ 20 s);
   - no subtitle to burn in;
   - the audio is **copied** when it fits in fMP4 (AAC, Opus, FLAC, AC-3, E-AC-3) and plays via
     MSE; otherwise **converted** to AAC 160k (or Opus 128k). Then `audio_codec` is in the
     reasons.
4. **Transcode** (re-encode the picture), when the policy allows it and there is budget. Too many
   at once: a lower step (`budget`) or 503 `media_busy`.

A refusal is an error with a code: 415 `media_unsupported`, 422 `media_hdr`,
403 `media_public_transcode`, 409 `media_probe_pending`, 503 `media_busy`.

### Common reasons

| Reason | Meaning |
|--------|-----------|
| `container` | the browser does not play this container as a file (e.g. MKV) |
| `video_codec` | the video codec does not play (or does not fit in fMP4) |
| `audio_codec` | the audio does not play as is: it is converted |
| `audio_track` | another audio track and the browser cannot switch itself |
| `subtitle_burn` | a picture subtitle (PGS, VobSub) must be burned in |
| `quality` | the viewer chose a lower quality |
| `not_smooth`, `bitrate`, `too_large` | the browser cannot handle it smoothly |
| `keyframes_missing`, `gop_too_long` | the seek points are not known (yet) or too far apart |

## 3. The engine in the browser

`engineKind` (`web/src/player/engine.ts`) chooses from the server's answer:

1. an address `file` or `audio`: **the file** (`<video src>`);
2. a `map.json` and MSE plays the mime: **MSE** (or MMS on Safari);
3. a `master.m3u8` and the browser knows HLS: **native HLS**;
4. otherwise: not playable (the player shows the error and the diagnosis).

MSE always goes before native HLS. The tests per browser are in `engine.test.ts`.

## 4. Falling back

- **Error with the file or native HLS** (`media_decode`): if the browser has MSE, the player asks
  once more, now without file and without native HLS (`withoutFile`), and plays the remux via MSE.
- **Silent or without picture** with direct play: after 3 s no decoded audio
  (`webkitAudioDecodedByteCount`) or no picture (`videoWidth` 0) counts as `media_decode`, with
  the same fallback. This way an .mp4 with AC-3 does play on Android, with AAC.

## 5. What you see on a problem

- **The i button** in the player (also on an error: "Info (diagnosis)") shows engine, mode,
  reasons, container, codecs, mime, what MSE and `canPlayType` say, fallback and error code. The
  lines can be copied.
- **The server log**, logger `uvicorn.error.afspelen`:
  - on every play: `afspelen node=… client="Chrome 142" base=web engines=mse,hls … -> remux (container)`;
  - on a fallback or failed start the player reports itself: `afspeelmelding node=… fallback
    engine=file mode=direct fout=media_decode videofout=4 ontbrak=audio op=3.2s`
    (`POST …/play-report`, only fixed words, at most 10 per minute per user).
  - as soon as the first frame is there: `afspeelmelding node=… started engine=mse mode=remux …
    eerste_beeld=1234ms` (the time from Play to the first frame; also in the i button).
- **/beheer → Media → Playback log** shows the same lines (the last 100).

No sid, token or file name in the log.

## 6. On the phone

- The screen stays on while playing (Screen Wake Lock).
- Full screen with a landscape video rotates to landscape.
- Lock screen and Android notification: title, cover, buttons and a time bar (Media Session).
- Double-tap left/right = 10 s back/forward, in the middle = full screen.
- Playback speed 0.5× to 2× via the `1×` button.
