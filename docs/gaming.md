# Gaming (plugin `gaming`)

Request from Jonas (6-12): a Gaming tab that streams via the browser to Sunshine servers
(Moonlight). Jonas' choice (7-12): **Moonlight Web as a separate container**, not building the
Moonlight protocol ourselves. Jonas (8-12): Moonlight Web **embedded in media**, with mouse
Relative by default, the mouse locked on a click, a full screen button and H.265 when the browser
can do it.

## Structure

```
browser ──https── platform (tab Gaming: Moonlight Web embedded, address + status)
   │
   └──https (proxy) + WebRTC UDP 40000-40100── Moonlight Web (infra/gaming) ──Moonlight── Sunshine PC
```

- **Moonlight Web** ([moonlight-web-stream](https://github.com/MrCreativ3001/moonlight-web-stream),
  GPL-3.0, Rust): a separate container with a pinned version (`infra/gaming/compose.yaml`), not in
  the base image. Users, PCs and pairings are in its own `data.json` (volume).
- **Platform addition** (`infra/gaming/platform/`): `start.sh` puts `<script src=platform.js>`
  into `index.html` and `stream.html` of Moonlight Web at start (the image itself does not change)
  and then starts like the image. `platform.js`:
  - sets the defaults once per browser: mouse **Relative**, **full screen on the first click** in
    the stream (in Relative Moonlight Web then also locks the mouse) and **H.265** when the browser
    can receive it via WebRTC (otherwise H.264 stays). What you choose afterwards in Moonlight
    Web's settings stays (marker `platformDefaults` in its localStorage);
  - embedded: opens a game in the same frame (otherwise Moonlight Web opens it with
    `window.open` in a new tab). Quitting goes back to the list (Moonlight Web itself);
  - embedded: tells media that it is there (`{type: "platform-moonlight", page}`), nothing else.
- **Platform**: plugin `gaming` (off by default; category integration). Option *Address of
  Moonlight Web*; `frame_option` puts its origin in `frame-src` of the CSP as long as the plugin is
  on (`docs/inbedden.md`). `GET /api/v1/gaming` gives the address and whether it answers (one GET,
  3 s timeout, remembered for 30 s). The address may not contain a login (`plugins.origin_of`).
- **Tab Gaming** (`/gaming`, not for guests, `web/src/gaming/`): Moonlight Web in an iframe with
  `allow="fullscreen; pointer-lock; keyboard-map; gamepad; autoplay; microphone"` and a sandbox
  with `allow-pointer-lock` (never `allow-top-navigation`). Buttons **Full screen** (the frame),
  **Reload** and **In own window**.

## Keyboard, mouse and full screen

- Click in the picture: Moonlight Web puts its page in full screen and (Relative) locks the mouse.
  Media's Full screen button fills the whole frame; the first click in the picture then still
  locks the mouse.
- **Keyboard Lock** (Esc, Alt+Tab, Windows key to the game) is only possible for the top window.
  Moonlight Web 3.0.2 asks the parent for it itself when embedded (`postMessage` with
  `{type: "REQUEST_KEYBOARD_LOCK", keys}`). The page then does it for it
  (`navigator.keyboard.lock`), only for messages from its own frame with the origin of the
  configured address and only while the screen is full; on leaving full screen or the page it
  releases. Holding Esc leaves full screen (Chromium). Firefox and Safari do not know Keyboard
  Lock: there Esc leaves full screen right away.
- Controllers (Gamepad API) and Keyboard Lock need a secure connection (https).

## When media cannot embed Moonlight Web

`web/src/gaming/frame.ts` (`embedMode`) decides; the page then says why and shows **Play** in an
own window, as before:

- **http in an https page** (mixed content): the browser blocks the frame.
- **A different site than media** (other domain, other IP or other scheme): Moonlight Web keeps
  its login in the cookie `mlSession` with `SameSite=Strict`. In a frame on another site the
  browser does not send or keep it, so logging in never works there. Media and Moonlight Web must
  be on the same site, e.g. `https://media.<domain>` and `https://moonlight.<domain>` (same
  domain, port does not matter).

Hence the recommended setup: Moonlight Web behind the same proxy as media, with https on its own
subdomain (WebSockets on). The picture itself goes via WebRTC (UDP) directly to the container, not
via the proxy.

Without the addition (old container) the frame works too, but a game opens in a new tab; the page
then says the container must be updated (no message from `platform.js` within 3 s after loading).

## Login

Moonlight Web has its own users; the first login creates the admin. A single login via the
platform (header `X-Forwarded-User`) is only possible with a trusted proxy in front; not built.

## Codecs

Moonlight Web sends its preference (setting *Video Codec*) together with what the browser can play
to Sunshine. At the same bitrate H.265 gives a sharper picture than H.264. AV1 is only possible
when the gaming PC's GPU can encode AV1 (NVIDIA RTX 40 or newer, AMD RX 7000, Intel Arc); then
choose it yourself in Moonlight Web (or *Auto*). A 4K stream with the default 10 Mbit/s is blurry
in motion: raise the bitrate in Moonlight Web's settings (in the LAN e.g. 40-80 Mbit/s). A role
can impose codecs and a maximum bitrate (Moonlight Web, Admin).

## Installing

See `infra/gaming/README.md`. The container belongs on a machine in the LAN with TCP 8080 (for the
proxy) and UDP 40000-40100 open in the LAN. Away from home: TURN server or UDP to the outside (not
default).

## Tests

- `api/tests/test_gaming.py`: manifest, address (no login in it), status with cache, CSP.
- `web/src/gaming/frame.test.ts`: allow/sandbox, same site, why not embedded, messages.
- `e2e/test_gaming_ingebed.py`: a fake Moonlight Web with the real `platform.js`: defaults (once),
  game in the same frame, Keyboard Lock in full screen, the Full screen button, quitting, without
  the addition (new tab + message) and another site (not embedded).
- With the real Moonlight Web 3.0.2 (by hand, 8-12): `start.sh` puts the script in both pages,
  logging in within a frame on the same site works, the settings show Relative and full screen on
  the first click, a game opens in the frame.
