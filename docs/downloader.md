# Downloader (plugin `downloader`)

Jonas 13-12: "a downloader plugin that can download everything (among others torrents, which we
already have), that we can have scanned by ClamAV (checkbox or not), and download to somewhere in
the cloud or somewhere on the PC". Replaces pyLoad (the separate container can go).

Built in and on by default. Off: no routes, no task, no menu item; the tables (0062) and whatever
was already downloaded stay.

## What it can do

- **Paste links** in Files → Downloader (`/downloader`): one per line, or just a piece of text (a
  mail, a forum post): the links are extracted, without duplicates, at most 500 at a time. Opening
  a link list (.txt) works too. All links of one go form a **package** with one destination and
  the same checkboxes (as in pyLoad).
- **Destination**: a folder in Files (the folder picker; also a shared folder with write
  permission), or **my PC**: the server downloads it and the browser fetches it when it is done
  (automatically when the page is open, otherwise with the button "Save to PC"). The server keeps
  those files for `bewaar_dagen` (default 7) days.
- **http(s)**: resume after a pause, a network error or a restart (Range with If-Range on the ETag
  or Last-Modified: if the file changed on the server, it starts over). If the server supports
  Range and the file is larger than 8 MB, in **parallel pieces** (option, default 4). The name
  comes from Content-Disposition or from the address. User and password can be in the address
  (`https://name:password@…`).
- **ftp and ftps** (`ftp://name:password@host/path`, anonymous without name): resume with REST (if
  the server cannot, from the start).
- **Videos from websites**: YouTube, Vimeo, Dailymotion, Twitch, TikTok, Instagram, VRT MAX, … go
  via the YouTube helper (`POST /video`, yt-dlp; needs `YOUTUBE=aan`). A plain link that turns out
  to be a web page instead of a file is also tried as a video afterwards. Per package: the video,
  or only the audio as mp3.
- **Torrents** (magnet links and addresses ending in `.torrent`): via Media → Torrents, with the
  qBittorrent of media management (the same way as "Add yourself"). As there, only for an admin
  and only to a folder in Files; the progress comes from the torrent and is also on the Torrents
  page.
- **ClamAV** (checkbox per package, only when the virus scan plugin is on): every file first goes
  through clamd, before it lands in Files or on the PC. Infected: thrown away, state "Infected"
  with the name of what ClamAV found, and a notification. Larger than the virus scan limit: not
  scanned (that is shown). A clean result is stored as with the normal virus scan (Files shows
  it). Torrents bypass this checkbox; with the virus scan on they are checked in the background
  afterwards like every new file.
- **Extract** (checkbox, only to Files and with the tools plugin on): zip, 7z, rar, tar… arrive
  extracted in a folder next to the archive (the Files tools, with the same limits). Of a
  multi-part archive only the first part.
- **Passwords of archives**: with *Extract* on, one password per line (at most 20). They are tried
  in turn on an archive that asks for one, and are stored encrypted. None fits: the archive itself
  stays in the folder and the download says so.
- **Download hours** (option of the administrator): outside those hours new packages wait and show
  until when. *Start now* lets one package through. A download that is running when the hours end
  is finished.
- **Click'n'Load**: see below.
- Pause, resume and retry per download or per package; a network error is retried
  automatically (5 times, waiting longer each time). Done or failed: a notification (bell, and
  with ntfy or mail there too).

## Options (Admin → Plugins → Downloader)

| Option | Default | |
|---|---|---|
| Downloads at once | 3 | for everyone together |
| Pieces per download | 4 | 1 = never in pieces |
| Speed limit (KB/s) | 0 | for all downloads together; 0 = none |
| Largest download (GB) | 0 | 0 = no limit |
| Keep files for the PC (days) | 7 | |
| Download from / until | empty | `hh:mm`, may pass midnight (23:00 to 07:00); empty = always |
| Also addresses in the own network | off | off: nothing from 192.168.…, localhost, … (not even after a redirect; also in the YouTube helper) |

## Click'n'Load

Sites with a Click'n'Load button send their links to a program on your own computer
(`127.0.0.1:9666`). The app runs on a server, so a small **user script** takes that place:

1. Install a user script manager in the browser, such as Violentmonkey or Tampermonkey.
2. Open Files → Downloader → *Click'n'Load* and install the script. It is made for the address of
   your own installation.
3. Press the button on a site. The downloader opens in a new tab with the links, the name and the
   passwords filled in; nothing starts until you press *Download*.

The script only looks at requests to `127.0.0.1:9666` and passes them on behind the `#` of the
address, which browsers do not send to a server. Encrypted link lists (`addcrypted2`) are
decrypted by the app; the key is read as text, script code of the site is never executed. If the
browser blocks the new tab, allow pop-ups for that site.

## How it works

- `app/downloader/links.py`: finding links and their kind (http, ftp, video, torrent).
- `app/downloader/fetch.py`: the downloading itself. Per link a work folder
  `downloader/werk/<id>/` with `plan.json` and a file per piece; at the end one file in `out/`.
- `app/downloader/service.py`: the queue (task `loop`, on one node at a time via app.singleton).
  At start whatever was still "busy" goes back into the queue (the pieces stay: resume). Pausing
  and removing happen in the database; the queue sees it within a second. Done: ClamAV, then
  `place_file` (permissions, quota and versions like an upload) or the folder `downloader/pc/`.
  Cleanup every 10 minutes: PC files after the retention time, packages done for 30 days, work
  folders without download.
- `app/routers/downloader.py`: the API (see the docstring). The file for the PC goes via a
  short-lived link with its own kind of token, like the Files download link.
- The own folder `downloader` is in `data_dirs` (Update platform prepares it with owner 10001). In
  the cluster it is on the shared data folder, so another node can resume.

## Rollout

- Migration 0062 (two new tables) and 0078 (two new columns).
- The image contains `unar`, for 7z and rar files with a password.
- Videos: rebuild the YouTube helper (new endpoint `/video`).
- Nothing new to open in the firewall: the server fetches itself (outgoing).

## What not (yet) (pyLoad does)

- Accounts at file hosters (premium) and captchas.
- DLC containers: they can only be opened with a key and an online service of JDownloader. Most
  sites that offer a DLC also have a Click'n'Load button.
- Joining the parts of a multi-part archive.
