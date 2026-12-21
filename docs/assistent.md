# AI assistant (plugin `assistent`)

As of 8-12-2026 (sending the page via the API, route map, tools per question and per section,
knowledge base). The request: "local AI integration: a chatbot + integration in media where the AI
can see the screen and help live"; "all AI runs on one existing Ollama server (with Qwen), the same
model for everything, it must not be reloaded all the time".

A **plugin** (docs/plugins.md), **off by default**: Beheer → Plugins → AI assistant → Switch on. No
tables, no background task, no extra container. Off = no route, no JavaScript. One setting
`assistent` (in the `setting` table) remembers which model the assistant last saw loaded and how long
loading took (for the "Load model" button).

## What the user sees

- A button **top right in the bar, left of the bell**. A click opens the chat panel on the right,
  just below the bar; full screen on a phone. If a viewer is open (a modal dialog: the bar is then
  unusable), there is a round button bottom left in that viewer, and the panel opens there.
- **Load model**: if nothing is loaded on the AI server, the panel shows "No model is loaded" with the
  button **Load model (name)** and an estimated duration; while loading a **progress bar** (an
  estimate, see "Loading the model" below).
- The assistant **looks along** with the page **via the API**, not with a screenshot (that only comes
  along with "Send screen", below): with every question the web app sends the section and the
  address, the chosen tab, the open folder and the open file, an open dialog, what is selected (with
  ids), selected text, **the data the page loaded from the server** (the folder's content, the
  appointments, the tasks, with their ids) and the page's text. Can be switched off with the "Send
  page" tick (remembered on the device); then the model only gets the address. See "Sending the
  page".
- **Send screen** (tick, only if the model can see and on a computer with Chrome or Edge): with every
  question a screenshot of the platform's whole tab goes along automatically, without the panel. The
  browser asks once "share this tab"; after that it goes by itself until you untick or sharing stops
  in the browser. See "Sending the screen".
- **Send image** (only if the model can see): the open file (the server makes an image of it: the
  preview of a photo, pdf or document) or the current frame of a video (canvas in the browser). Also
  an image from your device (button, paste or drag).
- The answer comes **word by word**. While the question waits, it says why: "In the queue (place
  2)", "The GPU is reserved until 14:35", "Waiting for the AI server… 12 s".
- **Actions**: the model can search, look at folders, read text, look at a file, open a page, and
  (after **Allow**) create a folder, rename, move, copy, move to the bin, create a text file and add an
  appointment. Every change first shows a card with what will happen (with names, not ids) and the
  buttons Allow / Refuse.
- **Knowledge base**: for a question about how something works or where something is, the assistant
  searches the manual, the explanations, the plugins and your own notes (folder Kennisbank in My
  files), by keywords, without an extra model. See "Knowledge base".
- The conversation is kept **on this device** (localStorage, per user) until "New conversation".

## Backend: the existing Ollama server

Settings (Beheer → Plugins → AI assistant):

| Setting | Default | What |
|---|---|---|
| Ollama address | empty | the server, e.g. `http://192.168.1.60:11434`; the platform changes **nothing** on it |
| Model | empty | empty = the model Ollama has loaded now (`GET /api/ps`) |
| Load the model automatically on a question | off | on: a question loads the model itself when nothing is loaded (with the bar); off: only with the button |
| Keep loaded after loading (keep_alive) | empty | only when the assistant loads itself: e.g. `30m`, `24h`, `-1`; empty = the server's default (`OLLAMA_KEEP_ALIVE`) |
| Questions at once | 1 | how many questions go to the GPU at once |
| Maximum wait in the queue | 180 s | then "too busy" |
| Maximum wait for an answer | 180 s | time until the first word (and between two chunks) |
| Maximum per answer | 600 s | then aborted |
| Think first | off | for a model that can think (Qwen3): `think` on or off |
| Pause windows | empty | e.g. `20-35`: questions wait until the window is over |
| Folder with own notes (knowledge base) | `Kennisbank` | the folder in My files the knowledge base also searches (see "Knowledge base") |

Agreements with the server, so the model never has to be reloaded:

- **Never load another model.** The model is what `GET /api/ps` shows now. If a model other than the
  configured one is loaded, the assistant refuses ("other model loaded") instead of pushing it out. If
  nothing is loaded, only the "Load model" button (or a question, if "Load the model automatically" is
  on) loads **the same** model: see "Loading the model".
- **keep_alive never shorter.** Every request to Ollama resets the model's expiry (to its keep_alive
  or the server's default). The assistant passes the time the model still had according to
  `expires_at` (at least 5 minutes), or `-1` if it is loaded forever.
- **No `options`** (`num_ctx`, `num_gpu`, …): those reload the model. The assistant adapts to the
  context window the model was loaded with (`context_length` from `/api/ps`, otherwise 4096): older
  messages drop off, the system prompt and the last question stay.
- What the model can do comes from `POST /api/show` (`capabilities`: `vision`, `tools`, `thinking`);
  that loads nothing. If the model cannot see, the image buttons disappear; if it cannot use tools, it
  answers with text only.

### Loading the model

A button to load the model when it is not loaded, with a progress bar where possible
(`api/app/assistent_laden.py`, `web/src/assistent/progress.ts`).

- **Only if Ollama has nothing loaded** (`/api/ps` empty, asked again just before loading). If
  something else is loaded (an embedding model too), the button loads nothing ("other model loaded"):
  never a model next to or instead of another.
- **Which model**: the configured one; otherwise the model the assistant last saw loaded (the status
  remembers it in the `assistent` setting); otherwise the only language model on the server
  (`GET /api/tags`, embedding models do not count). If that yields nothing (several models and nothing
  ever seen), **an administrator** picks from the server's language models in the panel; a normal user
  then sees "no model has been chosen yet". After that the assistant remembers the choice. A model
  passed explicitly only counts for an administrator and only when no model is configured.
- **Not in a pause window**: then the GPU is reserved for something else; the button is disabled with
  "until 14:35".
- **Loading** = `POST /api/generate` with only the model (Ollama loads it and answers with
  `done_reason: "load"`); `keep_alive` only if the administrator filled in "Keep loaded after
  loading", otherwise the server's default. No `options`.
- **Progress**: Ollama reports no progress when loading. The bar is an **estimate**: the real loading
  time of last time (remembered), otherwise 3 s + the model's size at 250 MB/s. Up to the estimated
  time it moves evenly to 90 %, then ever slower to 99 %; full only when the model is really there.
  Below it "About 8 s left (estimated)" or "Taking longer than estimated…".
- **One load at a time** in the process: whoever presses the button or asks a question in the
  meantime follows the same load (a question shows the bar in the conversation and then continues).
  Loading continues on the server when the panel closes; reopen it and it follows the status.
- If it fails (model gone, too long, AI server gone), the error is shown in the box and the assistant
  remembers nothing.

### Shared GPU: queue and timeouts

The GPU is divided into time slots (e.g. :00-:15 AI report, :20-:35 upscaling, :45-:60 pentest) and
ClusterForge uses the same Ollama for its own assistant. Therefore:

- One queue for the whole platform (`app/assistent.py`, `Queue`): one question at a time by default,
  the rest waits in order and sees its place. After "Maximum wait in the queue": a clean error.
- Ollama also has a queue of its own (for questions from ClusterForge and the AI report). If it is full
  (503), "too busy"; if the first word does not come in time, "does not answer in time".
- Optional **pause windows**: in those minutes of the hour a question waits until the window is over
  (if that does not fit in the wait time, a message with the time right away).
- A **heartbeat**: as long as there is nothing to send, a `wait` line goes to the browser every 15 s,
  so Nginx Proxy Manager (default 60 s) does not drop the connection.
- The browser can always **Stop**: then the server aborts the request at Ollama too.

## Sending the page

Tested 8-12: "Send page" did not work. The model said it was on `/bestanden`, that the page does not
exist, and invented addresses like `/zoeken?q=...`. Causes: Ollama loads the model with a window of
**4096 tokens** by default (less than 24 GB VRAM; we never set `num_ctx` ourselves, that reloads the
model), the fifteen tools already cost ±1800 of that, and only about 900 characters of the page were
left; a tab counted as a selection; and there was no list of the real pages (Files is `/`, not
`/bestanden`). Now:

- **Data via the API** (`web/src/assistent/capture.ts`): `api.ts` reports every JSON response to a GET
  (`watchJson`); the assistant remembers the last one per page, without what the shell asks
  everywhere (notifications, menu, plugins; an address that turns up on three pages also counts as
  shell). Whoever had the assistant on briefly remembers the first responses at startup (the folder
  arrives before the assistant's chunk is there). Off = nobody looks along: one `if` per response. A
  response becomes **short lines** (`toLines`): a list as one line per item
  (`- id=n4 name=photo.jpg kind=file size=2.1 MB`), without previews, signatures, tokens or passwords,
  dates in the user's time.
- **Short ids** (`refs.ts`): a uuid costs a model about twenty tokens; everything going to the model
  gets `n1`, `n2`, ... and whatever the model asks gets the uuids back. Kept per conversation. A short
  id the web app does not know gives a clear error ("look it up first").
- **Route map** (`pages.ts`): this user's sections from `nav/apps.ts` (the same list as the menu:
  role, plugins, media) plus the pages without a menu item (Search, Bin, the Beheer tabs, ...). The
  model gets the names ("Sections") and navigates by name: `ga_naar("Agenda")`. An address is allowed
  too, but only if it is a route; `/bestanden` becomes Files (`/`), something unknown gives an error
  with the names that do exist.
- **Tools per question** (`assistent_tools.select`): the model always gets `huidige_pagina`, `ga_naar`
  and `zoeken`, plus the tools of the open section, of words in the question ("afspraak" → agenda,
  "hernoem" → changing files) and the ones it already used. The web app knows them all. Changing
  Files is a module of its own: only when the question asks for it.
- **What fits** (`app/assistent.py`): `budget()` calculates with the window from `/api/ps`
  (`context_length`), the answer (768 tokens, +1024 when thinking is on) and the tools;
  `system_room()` gives the system prompt almost everything on the first question, later up to 60 %;
  `system_prompt()` first shortens the page's text and data (the data get the most room: that is
  where the ids are), then the list of sections drops off; `fit()` drops old messages and shortens
  tool answers. A tool answer is at most `result_chars` (status: a quarter of the window, 1200 to
  8000 characters).
- **`huidige_pagina`**: the same page as a tool, with more room (e.g. after `ga_naar`, or when not
  everything fit in the system prompt). With "Send page" off the model only gets the address.

## Sending the screen

Requested 8-12 (Qwen 3.5 9B can see): an option to send a screenshot automatically, full screen within
the media app. A web page may only see the screen if the user shares it, so
(`web/src/assistent/screen.ts`):

- **Share once**: the tick (or the first question with the tick on) asks `getDisplayMedia` with
  `preferCurrentTab`: Chrome and Edge ask "share this tab". We only accept a tab (`displaySurface` =
  `browser`), never a window or the whole screen; otherwise a message and the tick goes off. The
  stream stays open until the tick goes off, the user presses "Stop sharing" in the browser's bar, or
  the assistant disappears (logging out, plugin off). The tick is remembered on the device, the
  sharing is not: after a reload the browser asks again.
- **Little work**: at most 10 frames per second and no larger than 1280 px; the browser only makes a
  frame when the page changes. Nothing goes anywhere except with a question.
- **The image**: with every question, and after `ga_naar` (the new page). The panel disappears
  briefly (100 to 400 ms) so the whole page is in it; we wait for a frame captured after the panel was
  gone (`requestVideoFrameCallback` with `captureTime`, and `ImageCapture.grabFrame()` asks for a new
  frame when the page is still), at most 1.5 s. JPEG, at most 1280 px.
- **Only the newest** goes to the model (`forServer` in `store.ts`): an old screenshot is past and
  only costs room. They are not kept on the device.
- Not on a phone or in the app (a web page cannot share a tab there); there "Send page" (the API)
  remains the way.

## Actions (tools)

The list is in one place: `api/app/assistent_tools.py`. The model gets name, explanation and
parameters; the web app also gets how to make the request. **The browser carries out the action**
with the user's session (`web/src/assistent/tools.ts`), so the assistant can never do more than the
user themselves, and everything is in the normal activity log.

| Tool | What | Confirmation |
|---|---|---|
| `huidige_pagina` | what is on the page now (web app, no request) | no |
| `zoeken` | `GET /api/v1/search` | no |
| `map_inhoud` | `GET /api/v1/files/{map_id}/children` (empty: the home folder) | no |
| `bestand_info` | `GET /api/v1/files/{id}` | no |
| `tekst_lezen` | `GET /api/v1/files/{id}/content` (at most 200 kB, text only) | no |
| `bekijk_bestand` | the image of a file goes to the model | no |
| `ga_naar` | open a section, by its name (or a folder or file) | no |
| `kennisbank` | `GET /api/v1/assistent/kennis?q=…`: search the knowledge base (see "Knowledge base") | no |
| `map_maken` | `POST /api/v1/files/{map_id}/folders` | **yes** |
| `hernoemen`, `verplaatsen` | `PATCH /api/v1/files/{id}` | **yes** |
| `kopieren` | `POST /api/v1/files/{id}/copy` | **yes** |
| `naar_prullenbak` | `DELETE /api/v1/files/{id}` (recoverable) | **yes** |
| `tekstbestand_maken` | `PUT /api/v1/files/{map_id}/upload` | **yes** |
| `agenda_overzicht`, `agenda_afspraken` | read the calendar (only when the agenda plugin is on) | no |
| `agenda_afspraak_maken` | `POST /api/v1/agenda/events` | **yes** |
| `taken_lijsten`, `taken_bekijken`, `taak_info` | task lists and tasks (plugin taken): view, list or search | no |
| `taak_maken` | `POST /api/v1/taken/tasks` | **yes** |
| `taak_afvinken` | `POST /api/v1/taken/tasks/{id}/done` (the confirmation shows the title) | **yes** |
| `weer_nu`, `weer_voorspelling` | the weather at the user's place (plugin weer) | no |
| `cameras`, `camera_tijdlijn` | the cameras you may see, recordings and motion (plugin camera) | no |
| `camera_beeld` | the live image (`GET /api/v1/camera/cameras/{id}/live.jpg`) goes to the model | no |
| `meldingen` | the bell's notifications | no |
| `meldingscentrum`, `meldingscentrum_problemen` | status board and problems (plugin meldingen) | no |
| `media_overzicht`, `media_zoeken`, `media_info` | libraries, continue watching, search, details (when media is on) | no |
| `film_online_zoeken`, `mijn_verzoeken`, `downloads` | look up at TMDB, requests and downloads (plugin mediabeheer) | no |
| `verzoek_doen` | `POST /api/v1/arr/requests` (an administrator approves) | **yes** |
| `systeemstatus`, `achtergrondtaken`, `plugins_overzicht`, `gebruikers`, `opslag` | admin: **only an administrator** gets them | no |

**Per section** (8-12, part 2): the tools are in modules (core, files, agenda, tasks, weather, camera,
notifications, media, admin). Per question the model gets the core, the module of the open section
(`APP_MODULE`, also the Beheer and Media pages) and the modules of words in the question (`KEYWORDS`:
"regen" → weather, "vink ... af" → tasks, "voordeur" → camera). A time word ("morgen") is the agenda,
unless the question is about something else ("het weer morgen"). The permissions are always the
user's: the browser makes the request with their session; a normal user does not even see admin,
media only when media is on. `pick` (per tool) says what of a large response goes to the model (the
forecast: 12 hours and 10 days, not 48 hours with icons); Unix seconds (cameras) become a readable
time.

Security:

- Every write action waits for a click on **Allow**; there is no "always allow". Refusing tells the
  model not to try again.
- Every id in a path must be a uuid and every other path parameter (a camera's id) a simple name
  (otherwise `../` could lead to another route); `ga_naar` only opens a path of the platform itself
  (not `/api`, no other address).
- Text from files or pages can contain instructions for the model (prompt injection). That is why
  reading is free but every change is confirmed, and the browser only runs the tools from this list.
- At most 8 rounds (question → tool → question) in a row; then the assistant asks how to continue.
- Responses are shortened for the model (no previews or signatures, long lists and texts shortened).

## Knowledge base

8-12: a knowledge base of our own, so the model does not have to guess how something works or where
it is ("do not invent menus"). Search works **by keywords (BM25), without an embedding model**
(decision: "Keywords, without a model"): an embedding model would make Ollama load a second model, and
that is not allowed. So nothing extra runs on the GPU; a search costs about a millisecond.

The `kennisbank` tool (always with the model, in the core) calls `GET /api/v1/assistent/kennis?q=…`.
The response is plain text, as long as a tool answer may be: the best four passages (at most two from
the same document), each with source and title, for a plugin whether it is on or off and for a note
the file's id (to read it fully with `tekst_lezen`). The last line says where the own notes are.

| Source | What | Who |
|---|---|---|
| Handleiding (manual) | `docs/aan-de-slag.md`, `docs/handleiding/`, the apps, playback, passkeys, each in English and Dutch (`<page>.nl.md`) | everyone |
| Uitleg (explanations) | the texts of "How does this work?" (plugin `uitleg`); the build puts them in `web/dist/kennis/uitleg.json` | everyone |
| Plugin | per plugin what it does and where to find it | everyone |
| Plugin: settings | label and explanation of every setting (never a value or secret) | administrator |
| Documentatie (documentation) | the other `docs/*.md` and `docs/runbooks/` | administrator |
| Notitie (note) | text and markdown files (`.md`, `.txt`) in the **Kennisbank** folder in My files, also in subfolders, up to 200 kB, at most 300 | only the owner |

- The fixed sources are read once per process and cut into passages of at most 900 characters (per
  heading); the notes on every question, with a small cache on content. A note is read with the user's
  permissions: only their own tree, nothing from the bin.
- Words are lightly stemmed (taak/taken, map/mappen, delen/deel) and stop words drop out.
- "Remember that ..." gives the model the tools to create a text file (with confirmation); if it puts
  it in the Kennisbank folder, the knowledge base finds it again later.
- The docs are in the image (`/srv/docs`, only the `.md` files: `Dockerfile`, `.dockerignore`).

## API

| Route | What |
|---|---|
| `GET /api/v1/assistent/status` | model, loaded, vision, tools, context window, queue, the tools for the web app, or an error; `loading` (a load in progress: model, seconds busy, estimated) and `load` (nothing loaded: the button's model, estimated duration, `missing`, choice list for an administrator, pause window) |
| `POST /api/v1/assistent/chat` | `{messages, context}` → NDJSON stream: `loading`, `queue`, `pause`, `wait`, `start`, `thinking`, `delta`, `tool_calls`, `done`, `error` |
| `GET /api/v1/assistent/kennis?q=…` | the knowledge base: plain text (see "Knowledge base") |
| `POST /api/v1/assistent/load` | `{model?}` → NDJSON stream: `loading` (every second), then `loaded` or `error`. Beforehand a normal error: `assistent_other_model` (409), `assistent_no_target` (409), `assistent_not_found` (404), `assistent_pause` (503) |

Not for a guest. Errors before the queue (no model, an image that cannot be read, a model without
vision) are a normal error (`assistent_*`, 422/503); after that they come in the stream.

A message can have images: `{"file_id": …}` (the server reads the file with the user's permissions
and makes a JPEG of at most 1280 px from it: the preview, otherwise the image itself) or `{"data": …}`
(a JPEG from the browser). At most the last 4 go along.

## Files

- `api/app/assistent.py`: Ollama (ps, show, chat), model choice, keep_alive, queue, pause windows,
  context window, heartbeat
- `api/app/assistent_tools.py`: the tools
- `api/app/assistent_laden.py`: loading the model (which model, estimate, one load, remembering)
- `api/app/assistent_kennis.py`: the knowledge base (sources, passages, BM25)
- `api/app/routers/assistent.py`: the four routes
- `web/src/assistent/`: button and panel (`Assistent.tsx`), page context (`context.ts`), the data the
  page loaded (`capture.ts`), short ids (`refs.ts`), the route map (`pages.ts`), Send screen
  (`screen.ts`), running tools (`tools.ts`), the stream (`stream.ts`), storage (`store.ts`),
  formatting (`Markdown.tsx`), the estimated loading progress (`progress.ts`); the button is in the
  top bar through `AssistentSlot` in `web/src/App.tsx`
- Tests: `api/tests/test_assistent.py` (with a fake Ollama), `api/tests/test_assistent_kennis.py`,
  `web/src/assistent/assistent.test.ts`

## When it does not work

- **"I cannot see the page"**: is "Send page" on in the panel? If the model's window is small (status
  `context`, default 4096), less of the page fits; the model can ask for more with `huidige_pagina`.
  The window is a setting of the AI server itself (`OLLAMA_CONTEXT_LENGTH`, managed outside the
  platform); the platform never changes it.
- **No "Send screen" tick**: the model cannot see, or the browser cannot share a tab (phone, app).
  **"Share this tab"**: another window or the whole screen was chosen in the browser's dialog; pick the
  platform's tab (Chrome, Edge).
- **"The AI server does not answer"**: Ollama must listen on the network (`OLLAMA_HOST=0.0.0.0`); if
  ClusterForge already reaches it from another machine, that is the case. Check the address.
- **"No model loaded"**: press "Load model" in the panel (or switch on "Load the model automatically on
  a question"). If the button is disabled, a pause window is running.
- **"Other model loaded"**: the assistant deliberately loads nothing next to or instead of another
  model; wait until it is gone, or configure that model.
- **No image buttons**: the loaded model cannot see (e.g. `qwen2.5` instead of a vision model like
  `qwen2.5vl` or `qwen3-vl`). The platform then loads no other model.
- **The knowledge base does not find a note**: is it in the Kennisbank folder (or the folder from the
  setting) in My files, as `.md` or `.txt`, smaller than 200 kB? A folder shared with you does not
  count: only your own files.
- **Slow**: the GPU is busy (AI report, upscaling, pentest, ClusterForge). Set pause windows or a
  shorter wait time.
