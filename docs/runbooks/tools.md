# Runbook: Tools (/tools)

What the functions behind the **Tools** tab need, which limits apply, and what to do when
something goes wrong. What each tool does is in [../tools.md](../tools.md).

Everything runs in the app's own container: no container is added, and there are no new
settings in `.env`. Only Translate needs an address (below).

## What runs where

| Tool | Where | Needed |
|------|------|-------|
| Helpers (text, data, hashes, …) | in the browser | nothing |
| QR code | app (`segno`) | nothing |
| PDF tools | own process per request (`app.pdftools.work`) | pypdfium2, Pillow (already in the app); OCR: the media worker |
| Convert images | own process per request (`app.convert.work`) | Pillow, pillow-heif |
| Archives | app, in a thread (zipfile, tarfile; 7z, rar and tar.zst with libarchive) | libarchive (in the image) |
| Convert documents | the office server | office on |
| Translate | a server with the LibreTranslate API | address (and optionally key) |

An "own process" gets at most 2 GB memory (`RLIMIT_AS`) and 10 minutes. A broken or malicious
PDF or image then only brings down that process, not the app.

## Limits

| What | Limit | Message |
|-----|-------|---------|
| PDF tools, converting and archives together | 2 at once on the server, 1 per user | 429 "Too busy" |
| PDF tools | 500 MB per request, 2000 pages | 413 / 422 |
| Convert images | 200 MB per file; pixels like the previews | 413 / 422 convert_too_big |
| Extract | 10,000 items, 20 GB, the quota, half of the free disk minus 2 GB | 422 / 413 |
| Pack | 50,000 items, 20 GB, half of the free disk minus 2 GB | 422 too_many / 413 |
| Convert documents | 10 per 10 minutes per user (office) | 429 |
| Translate | 20,000 characters per text, 2 MB per file | 413 / 422 |

Temporary files are in `<DATA_ROOT>/blobs/.tmp` (next to the storage) and are removed after each
request. Whatever stays behind after a crash is cleaned up by the app itself (see Temporary
files).

## Setting up Translate

1. Log in as admin and open **Tools → Translate → Settings**.
2. Fill in the address of the LibreTranslate server, as the app sees it. A name such as
   `http://libretranslate:5000` only works when it is in the same Docker network; otherwise use
   the LAN IP address, for example `http://192.168.1.x:5000`.
3. If the server has an API key, fill it in. The key is stored encrypted and cannot be seen
   afterwards; leaving it empty keeps the old one.

Stored in the table `setting`, row `tools_translate`. Removing it turns Translate off:

```sql
DELETE FROM setting WHERE key = 'tools_translate';
```

**"The translation server is not reachable":** test from the app's container, not from your PC.
The container name depends on your installation (single or ClusterForge):

```bash
docker exec -it <app-container> python -c "import urllib.request; print(urllib.request.urlopen('http://ADDRESS:5000/languages', timeout=5).read()[:200])"
```

## Problems

- **"Too busy; try again shortly" (429):** you already have a heavy operation running yourself,
  or two are already running (PDF, converting or archives). Wait a moment. If it keeps happening,
  check the app's logs for one that hangs; it stops by itself after 10 minutes.
- **"This took too long; try fewer pages" (pdf_timeout):** the PDF is too large for 10 minutes.
  Split it first, or choose fewer pages. With text recognition (OCR): choose only the pages you
  need (a few seconds per page).
- **"Text recognition failed" (pdf_ocr):** the media worker is off, unreachable or has no OCR (in
  /beheer you see the worker's capabilities). When it is busy (the search index goes first), you
  get "Too busy" (429): try again later.
- **Extract says "too large" while the quota is ample:** the server's disk is almost full.
  Extracting temporarily needs twice the space. Free up space, or extract on your PC.
- **Convert documents says office is off or unreachable:** see [office.md](office.md).
- **Shortcuts gone or broken:** they are in the table `setting`, row `tools_shortcuts`.
  `DELETE FROM setting WHERE key = 'tools_shortcuts';` empties the list.

## Security

- Everything behind `/api/v1/tools/` requires a login. What works with a file from Files checks
  the same permissions as Files (read for a copy, write for replacing).
- Names from an archive never become a path on disk: each file gets its own temporary name.
  Paths with `..`, links and devices are dropped.
- Only an admin can set the Translate address. The app only sends the text there, never a login
  or cookie.

## Temporary files

Each tool works in its own folder under `<data>/blobs/.tmp` and cleans it up itself. What a kill
(OOM, power loss) left behind is cleaned up by `app/tmpclean.py`: standalone everything at start,
in the cluster at start only what is older than 6 hours (the data folder is shared; another node
may still be busy), and on every node every hour what is older than 6 hours. If you still see a
lot there, look for the log line "oude tijdelijke bestanden opgeruimd".
