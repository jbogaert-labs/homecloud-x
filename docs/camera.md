# Cameras (plugin `camera`)

As of 7-12-2026 (updated 22-12, recorder 1.3.0: smooth live view, masks, schedule, timelapse, webhook). Goal: replace motionEye with
our own camera plugin in media. Record RTSP and ONVIF cameras with motion detection and a timeline in
the web app. The video lives on a **separate local disk** (e.g. an SSD on a small arm64 board),
**not** in the SeaweedFS replication: copying video three times costs too much space. Retention per
camera.

## How it fits together

```
cameras ──RTSP──▶ camera recorder (separate, e.g. a CT on the Pi) ──▶ /data on the SSD
                         ▲  HTTP :8640, Bearer token
                         │
   web app ──▶ platform (plugin camera) ── relays: live image, timeline, video, management
```

- **The recorder** (`infra/camera/opnemer.py`): one Python file, standard library only, plus
  `ffmpeg`. Runs as a container (`infra/camera/Dockerfile`, `debian:bookworm-slim`, arm64 and
  amd64) or as a plain process (`infra/camera/camera-opnemer.service`). It keeps the camera settings
  (`config.json`), the recordings and the motion events (`events.db`, sqlite) itself.
- **The plugin** in the platform (`app/camera.py`, `app/routers/camera.py`, web `src/camera/`):
  stores nothing about cameras itself. It relays to the recorder with the address and token from
  **Beheer → Plugins → Cameras**, and turns motion into notifications (the bell, and through the
  hooks also ntfy and mail). Off = no routes, no task, no tab; the recorder just keeps recording.

No ready-made NVR (no Frigate, motionEye or ZoneMinder): only ffmpeg.

## Per camera

| Setting | What |
|---|---|
| Brand | sets the ONVIF port, says where to switch on ONVIF and RTSP, and gives example addresses |
| Stream to record | RTSP (or http) of the main stream; user and password separately |
| Stream for motion and live | the substream (smaller); empty = the main stream |
| ONVIF address | optional: the recorder looks up the stream addresses itself (and the substream) |
| Record | **only on motion** (default), **always**, or **never** (only live and notifications) |
| Keep | days (default 7) |
| Sensitivity | % of the image that must move (default 1 %) |
| Notify on motion | at most one per camera per 5 minutes |
| Visible to all users | otherwise administrators only; guests never |

Since recorder 1.3.0 also, below the other settings:

| Setting | What |
|---|---|
| Masks | paint cells of a 16×9 grid over the picture; they do not count as motion (a street, a tree) |
| Schedule | days and times, also past midnight. **Recording and notifications**: outside these times no recording and no motion detection. **Notifications only**: always records, but notifies only within these times |
| Timelapse | a picture every 5 to 3600 seconds, one video per day, with its own retention (default 90 days) |
| Webhook on motion | sends every motion to the webhook of the plugin settings |

An older recorder does not know these settings: the admin then hides them and says so.

## Live view, timelapse and webhook (recorder 1.3.0)

- **Smooth live view**: the camera's own video, unchanged, about one second behind. Next to the date
  you choose *Smooth* (the substream), *Smooth, high quality* (the main stream) or *One picture per
  second*; the choice is kept per device. There is no sound. All viewers of a camera share one ffmpeg
  and one extra connection to the camera, which stops 10 seconds after the last viewer. When the
  browser cannot play the video (often H.265) or it keeps breaking off, the pictures take over. The
  overview of all cameras keeps using pictures.
- **Timelapse**: below the recordings, pick a day to play, download or (administrator) delete. The
  picture comes from the recording when there is one and the interval is at least one segment (up to
  1280 wide), otherwise from the live picture (640 wide). The day's video (25 pictures per second,
  H.264) is made after midnight, in the time zone of the platform; the video of today is made while
  it plays. Timelapse videos do not count for the retention of the recordings and are not removed
  when the disk fills up. A picture per minute gives about one minute of video per day.
- **Webhook**: set the address, and a token if needed, in Beheer → Plugins → Cameras and switch on
  *Webhook on motion* per camera. *Try the webhook* sends a message with `"event": "test"`. Within a
  few seconds of every motion the platform sends a POST:

  ```json
  {"event": "motion", "camera": {"id": "front-door", "name": "Front door"}, "id": 812,
   "at": "2026-12-22T18:04:11+00:00", "path": "/camera?c=front-door&t=1798049051"}
  ```

  The token goes along as `Authorization: Bearer`. Unlike notifications there is no pause of 5
  minutes. A webhook that fails is logged and not sent again; motion from more than 10 minutes ago
  (the platform was down) is skipped.

## Brands: ONVIF port and stream addresses

Bugfix round 8/12 item 10: "Look up stream addresses" on port 80 of a Reolink gave "ONVIF: error
404". The web server answers there, but ONVIF is on **8000**. Picking a brand in the admin sets the
right port; once the IP is filled in, "Fill in example" fills in the main and substream
(`web/src/camera/brands.ts`).

| Brand | ONVIF | Main stream | Substream |
|---|---|---|---|
| Reolink | 8000 | `rtsp://IP:554/h264Preview_01_main` (4K/H.265: `h265Preview_01_main`) | `…/h264Preview_01_sub` |
| Hikvision (HiLook, Annke) | 80 | `rtsp://IP:554/Streaming/Channels/101` | `…/Channels/102` |
| Dahua (Amcrest) | 80 | `rtsp://IP:554/cam/realmonitor?channel=1&subtype=0` | `…&subtype=1` |
| TP-Link Tapo (VIGI) | 2020 | `rtsp://IP:554/stream1` | `…/stream2` |
| Axis | 80 | `rtsp://IP:554/axis-media/media.amp` | `…?resolution=640x360` |
| Foscam | 888 | `rtsp://IP:88/videoMain` (sometimes port 554) | `…/videoSub` |
| Uniview | 80 | `rtsp://IP:554/unicast/c1/s0/live` | `…/s1/live` |

- **Reolink**: on new firmware ONVIF and RTSP are off. Switch them on in the Reolink app (gear →
  More Features → Advanced Network Settings → Server Settings) or in Reolink Client (Device Settings
  → Network → Advanced → Server Settings).
- **Hikvision**: switch on ONVIF and create a separate ONVIF user (Configuration → Network →
  Advanced Settings → Integration Protocol).
- **Tapo**: a camera account in the Tapo app (Advanced Settings → Camera Account), not your
  TP-Link ID.

If there is no ONVIF on the given port (404, connection refused), the recorder (1.1) briefly tries
the ports of the other brands itself (80, 8000, 2020, 888, 8080, 8899). If one works, the admin puts
that port in the field ("ONVIF found on port …", then save). The error now says what is wrong: no
ONVIF on that port, nothing on that port, no answer from the camera, or wrong user/password (with
the port where ONVIF did answer). If the camera reports its manufacturer via ONVIF, the admin picks
the brand by itself.

## Unreachable: in the log, on the page and as a notification

Bugfix round 8/12 item 11: the log only showed "record gestopt (1)".

- **Recorder log**: on every stop the last ffmpeg error line, without password, with what it means,
  e.g. `voordeur: detect gestopt (1): method DESCRIBE failed: 401 Unauthorized (gebruiker of
  wachtwoord klopt niet); opnieuw over 4 s`. An ONVIF error at start also goes into the log
  (`start niet: …`). Meanings: 401/403 user or password, 404 path does not exist, connection refused
  (is RTSP on?), timeout/no route (unreachable), invalid data (no video at that address), connection
  dropped, 5xx (error in the camera).
- **/status** (1.1): per camera `down_since` (no image since, after `CAMERA_DOWN_AFTER_S`, default
  60 s) and `reason` (that meaning). The admin shows "Unreachable since … : reason", the page a grey
  label "Unreachable since 07:59" on the camera. A recorder 1.0 does not say so itself: then the last
  live image counts (older than 2 minutes = unreachable).
- **Notification**: when a camera (or the recorder itself) has been unreachable for **5 minutes**,
  administrators get one notification "Camera Front door unreachable since 08/12 07:59 (reason)"
  (kind `camera_offline`), and "reachable again" when it is back. Through the hooks it also arrives
  as a push notification (plugin ntfy) and on the central ntfy topic `media` (plugin ntfy-media,
  high; "reachable again" only if the problem was reported). The task checks every 30 s; the state is
  in setting `camera_events` (key `down`). A camera you switch off does not count.

## Managing recordings (recorder 1.2.0)

8-12: manage the recordings on the recorder from media. On `/camera`, below a camera's timeline,
the **Recordings** block:

- at the top what the camera's recordings take up, the retention and how much is free on the
  recorder's disk;
- the recordings of the chosen day: consecutive segments (at most 30 s apart) show as one recording
  with start, end, length and size. Per recording: **play** (in the player at the top), **download**
  (one mp4, with a name like `Garden 08-12-2026 14.58-15.10.mp4`) and **copy to Files** (pick a
  folder; task `camera.clip` puts the mp4 there and you get a notification with a link; through the
  Files shares the NAS sees it too);
- the administrator can also **pin** (the recorder does not clean it up: not on retention, not with
  "only on motion" and not when the disk fills up; blue in the timeline) and **delete** (after
  confirming; pinned segments and the segment still being written stay);
- **Pick your own range**: from/to on that day, with the same buttons;
- **All days**: per day the length, size and motion events, with View and (administrator) delete
  everything of that day.

A clip is at most one day; a single segment comes straight from disk, more segments are joined by
the recorder with ffmpeg without re-encoding (`-c copy`, almost no CPU on the Pi). With an older
recorder the block says it needs updating; the timeline keeps working.

**Rollout**: the recorder must be rebuilt (ClusterForge role `camera`, or on the Pi
`cd infra/camera && docker compose up -d --build`). Afterwards `GET /health` says the new version (now `"version": "1.3.0"`).

## How the recorder works

Two ffmpeg processes per camera, each restarted when it stops (wait 2 s to 60 s):

1. **record**: `-c:v copy` (no decoding, almost no CPU), segments of `CAMERA_SEGMENT_S` seconds
   (default 60) as `rec/<camera>/<YYYY-MM-DD>/<HHMMSS>.mp4` in UTC. Fragmented mp4: the running
   segment plays too, and a power cut costs at most that one segment. Audio becomes AAC (cameras
   often send G.711, which cannot go in mp4).
2. **watch**: the substream decoded at `CAMERA_DETECT_FPS` (default 3): a grey 160×90 image for
   motion detection, and `live/<camera>.jpg` (640 wide) for the live image.

**Motion**: the share of pixels that change by more than 25 (of 255) against the previous image.
Above the sensitivity for 2 images in a row = start; 10 s of nothing = end. More than 85 % of the
image changing at once is light (IR on, a cloud), not motion. The image for a motion event is the
one from the busiest moment.

**Cleanup** (every minute): older than the retention goes; with "only on motion" every segment
without motion (10 s margin before and after), 2 minutes after it is closed; and when the disk has
less than `CAMERA_MIN_FREE_GB` free, the oldest segments of all cameras. Never what is pinned (table
`pin` in `events.db`). A camera you remove: its recordings stay another 7 days.

**On a Raspberry Pi**: recording costs almost nothing; watching decodes. So use the substream for
motion and live (a Pi 4/5 easily does 4 to 8 cameras this way). H.265 cameras record fine, but not
every browser plays H.265: choose H.264 in the camera if possible.

## The interface for ClusterForge (role `camera`)

A CT (or host) that runs **only the recorder**. Nothing of the platform itself.

| | |
|---|---|
| Image | `docker build -t platform-camera infra/camera` (arm64 and amd64; builds on the Pi itself) |
| Without Docker | `apt install python3 ffmpeg`, `infra/camera/opnemer.py` + `camera-opnemer.service` |
| Port | `CAMERA_PORT` (default **8640**, TCP), LAN only |
| Network | `network_mode: host` (ONVIF discovery = multicast 239.255.255.250:3702) |
| Storage | `/data` in the container = a local folder on the SSD, owner uid **10001** |
| Health | `GET /health` without token → `{"ok": true, "version": "1.3.0"}` |
| Stop | SIGTERM; ffmpeg closes the running segment (`stop_grace_period: 20s`) |

Environment:

| Variable | Default | What |
|---|---|---|
| `CAMERA_TOKEN` | (required, ≥ 16 characters) | the same token as in Beheer → Plugins → Cameras |
| `CAMERA_DATA` | `/data` | recordings, images, `config.json`, `events.db` |
| `CAMERA_PORT` | `8640` | |
| `CAMERA_BIND` | `0.0.0.0` | |
| `CAMERA_SEGMENT_S` | `60` | length of one segment |
| `CAMERA_MIN_FREE_GB` | `20` | this much stays free on the disk |
| `CAMERA_DETECT_FPS` | `3` | frames per second for motion and live |
| `CAMERA_DOWN_AFTER_S` | `60` | this long without an image = unreachable in `/status` |

ClusterForge then sets in the platform (Beheer → Plugins → Cameras, or setting `plugins`,
`camera.options`): `recorder_url` = `http://<IP of the camera CT>:8640` and `token` = `CAMERA_TOKEN`.
The recorder does not need to reach the platform: only the platform talks to it. One recorder per
platform.

Example (`infra/camera/compose.yaml`):

```bash
cd infra/camera && cp .env.example .env   # CAMERA_TOKEN=$(openssl rand -hex 24), CAMERA_DATA_DIR=/srv/camera
mkdir -p /srv/camera && chown 10001:10001 /srv/camera
docker compose up -d --build
curl -s http://127.0.0.1:8640/health
```

### Recorder HTTP API

Everything except `/health` needs `Authorization: Bearer <CAMERA_TOKEN>`. Times are Unix seconds.

| Route | What |
|---|---|
| `GET /health` | is it alive? |
| `GET /config` | the cameras, without passwords (`has_password`) |
| `PUT /config` | `{"cameras": [...], "timezone": "Europe/Brussels"}` all at once; empty password = keep the old one; the platform adds the time zone (schedule, timelapse days) |
| `GET /status` | `now`, disk (`total`, `free`, `min_free`) and per camera: recording, watching, motion, bytes, first recording, last live image, `down_since` + `reason`, last errors |
| `GET /events?after=<id>&limit=` | new motion events (the plugin's task follows with this); 1.3: `quiet` = outside the schedule |
| `GET /cameras/<id>/live.jpg` | the last image |
| `GET /cameras/<id>/live.mp4?quality=sub\|main` | 1.3: endless fragmented mp4 of the stream, starting at a keyframe |
| `GET /cameras/<id>/timelapse` | 1.3: `days` with `day`, `images`, `bytes`, `ready` |
| `GET /cameras/<id>/timelapse/<day>.mp4` | 1.3: the video of that day; `DELETE /cameras/<id>/timelapse/<day>` removes it |
| `GET /cameras/<id>/timeline?from=&to=` | `segments` (name, start, end, size), `events` and (1.2) `pins`, at most 3 days |
| `GET /cameras/<id>/hours` | 1.2: per hour (UTC) `segments`, `seconds`, `bytes`, `events`; with total `bytes`, `pins` and `retention_days` |
| `GET /cameras/<id>/clip.mp4?from=&to=` | 1.2: a time range (at most a day) as one mp4; one segment directly (with Range), more joined with ffmpeg |
| `POST /cameras/<id>/pins` | 1.2: `{"from", "to", "note"}` pin; `DELETE /cameras/<id>/pins/<pin>` = unpin |
| `POST /cameras/<id>/delete` | 1.2: `{"from", "to"}` delete → `deleted`, `bytes`, `pinned` and `open` (kept), `events` |
| `GET /cameras/<id>/segments/<day>/<segment>.mp4` | a video segment (with Range) |
| `GET /cameras/<id>/events/<id>.jpg` | the image of a motion event |
| `POST /onvif/probe` | `{"host", "port", "username", "password"}` → `info`, profiles with stream addresses, and `port` (where ONVIF answered) |
| `GET /onvif/discover` | ONVIF cameras on the network (WS-Discovery) |

### Platform API

| Route | Who |
|---|---|
| `GET /api/v1/camera/cameras` | logged in: the cameras you may see (with `offline`, `offline_since`, `bytes`, `retention_days`) + a key for images (12 hours), the disk (`disk`) `manage` (recorder ≥ 1.2.0) and `stream` (≥ 1.3.0) |
| `GET /api/v1/camera/cameras/{id}/timeline?from=&to=`, `…/live.jpg`, `…/hours`, `…/timelapse` | same |
| `POST /api/v1/camera/cameras/{id}/copy` | same: `{"from", "to", "folder_id"}` → 202 `{"name"}`; task `camera.clip` puts the mp4 in that folder |
| `GET /api/v1/camera/media/{key}/{id}/live.jpg`, `…/live.mp4`, `…/timelapse/{day}.mp4`, `…/segments/{day}/{segment}`, `…/events/{id}.jpg`, `…/clip.mp4?from=&to=[&download=1]` | for `<img>`, `<video>` and `<a download>` |
| `GET/PUT /api/v1/admin/camera/config`, `GET …/status`, `POST …/onvif/probe`, `GET …/onvif/discover` | administrator |
| `POST /api/v1/admin/camera/cameras/{id}/pins`, `DELETE …/pins/{pin}`, `POST …/delete` | administrator: pin, unpin, delete |
| `DELETE /api/v1/admin/camera/cameras/{id}/timelapse/{day}`, `POST /api/v1/admin/camera/webhook/test` | administrator |

## Not (yet)

- No recognition of people or cars.
- The live view has no sound.
- One recorder per platform.
