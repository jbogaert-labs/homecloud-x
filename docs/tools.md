# Tools (/tools)

A **Tools** tab in the top bar, for everyone who is logged in (guests too). Goal: the functions of
IT-Tools, Stirling PDF and LibreTranslate built into the platform, so those containers can go.
Everything is built in-house, without extra libraries.

For users: [handleiding/tools.md](handleiding/tools.md).

**Tabs:** `/tools/converteren` (ConvertX-like), `/tools/it-tools` (IT-Tools-like) and
`/tools/pdf-tools` (Stirling-like); `/tools` opens the last tab used. Which tool lives where:
`tabOf()` in `web/src/tools/registry.ts`. The editors (Studio) are tools of their own plugin
(`isEditor()`); the tools of plugin `tools` are simply on `/tools`.

**Converting audio and video (ConvertX-like):** `/tools/media`, route
`app/routers/media_convert.py` (jobs in the background, in memory; at most 2 at a time), work in
the media worker as `Op.CONVERT` (`worker/ops/convert.py`, output = a file of the app on fd 4,
like synth). Targets mp4/mov/mkv/webm/gif and mp3/m4a/aac/ogg/opus/flac/wav; resolution, quality
(CRF), trimming, speed, mono, loudness. Right-click in Files: "Audio of video omzetten…" (the
result goes next to the original).

**PDF with pikepdf (Stirling-like):** `app/pdftools/pike.py` (in the work process of work.py): set
a password + permissions, change metadata, repair, sanitize (JavaScript, attachments, links,
XMP), remove annotations, overlay/underlay, one long page, split by size (split mode "size" in the
web app = by `split_size`).

## Contents

- [Part 1: helpers in the browser and shortcuts](#part-1-helpers-in-the-browser-and-shortcuts)
- [Part 2: PDF tools (Stirling-like)](#part-2-pdf-tools-stirling-like)
- [Part 3: Translate (LibreTranslate-like)](#part-3-translate-libretranslate-like)
- [Part 4: Converting images](#part-4-converting-images)
- [Part 5: Archives](#part-5-archives)
- [Part 6: Converting documents](#part-6-converting-documents)
- [Part 7: more from IT-Tools](#part-7-more-from-it-tools)
- [Part 8: more PDF operations (what else Stirling PDF could do)](#part-8-more-pdf-operations-what-else-stirling-pdf-could-do)
- [Sign](#sign)
- [Text from an image](#text-from-an-image)
- [Insert pages](#insert-pages)
- [Four more helpers from IT-Tools](#four-more-helpers-from-it-tools)
- [Calculation helpers](#calculation-helpers)
- [Markdown to HTML](#markdown-to-html)
- [Photo info](#photo-info)
- [Crop an image](#crop-an-image)
- [Colors from an image](#colors-from-an-image)
- [Editing photos](#editing-photos)
- [Exact size](#exact-size)
- [Search with a typo](#search-with-a-typo)
- [Size limit before upload](#size-limit-before-upload)
- [TOML and text helpers](#toml-and-text-helpers)
- [Text on photos](#text-on-photos)
- [PDF redaction](#pdf-redaction)
- [Strip PDF metadata](#strip-pdf-metadata)
- [Cropping with the keyboard](#cropping-with-the-keyboard)
- [Colors from an image: reading reduced](#colors-from-an-image-reading-reduced)
- [Barcode](#barcode)
- [Favicon package](#favicon-package)
- [Collage](#collage)
- [Duplex merge](#duplex-merge)
- [Animation](#animation)
- [Redacting with boxes](#redacting-with-boxes)
- [Video editing](#video-editing)
- [Drawing](#drawing)
- [Closing the gaps with Stirling PDF](#closing-the-gaps-with-stirling-pdf)
- [The other editors (plugins)](#the-other-editors-plugins)
- [All tools](#all-tools)

## Part 1: helpers in the browser and shortcuts

Everything runs in the browser: what you enter does not go to the server. Exception: the QR code
(the server makes the SVG with `segno`, which was already there for 2FA).

| Group | Tools |
|-------|-------|
| Text | regex, case (camelCase, slug, …), edit lines, text statistics, text diff, lorem ipsum |
| Data and formats | Base64 (also files), URL encode and parse, HTML entities, JSON, CSV ↔ JSON |
| Security | read JWT, hashes (MD5, SHA-1, SHA-256, SHA-512, HMAC), UUID v4/v7 and ULID, password, QR code (also Wi-Fi), barcode (Code 128, EAN-13) |
| Numbers, time and color | timestamp, number bases, color (hex/rgb/hsl and contrast), calculator, units, dates (difference, working days, week number), cron, Roman numerals |
| Network and system | IPv4 subnet, chmod, docker run → compose, IPv6 (short/long, type, ULA prefix), MAC addresses, HTTP status codes |

The star on a card (or next to a tool's title) adds a tool to **Favourites**, at the top of the
overview; below that **Recently used** (the last six). The browser keeps that (localStorage), not
the server: in a private window or on another device the list is empty.

Plus (part 7): TOTP codes and Basic auth (Security), text as bits, JSON → YAML, XML and MIME types
(Data), NATO alphabet (Text).

The hashes are our own code (`web/src/tools/lib/hash.ts`), not `crypto.subtle`: that only exists
on https, and on the LAN the platform also runs on plain http. Copying works without
`navigator.clipboard` for the same reason.

**Shortcuts**: at the top of /tools, to services that are not in the platform yet (another
container). An admin edits them with **Snelkoppelingen bewerken** (Edit shortcuts); they live in
the `setting` table, row `tools_shortcuts` (no migration).

API (`api/app/routers/tools.py`):

- `GET /api/v1/tools/shortcuts` → `{items, can_edit}`
- `PUT /api/v1/tools/shortcuts` `{items}` (admin; at most 50, only http(s))
- `POST /api/v1/tools/qr` `{text, ecc}` → `image/svg+xml`

A new tool: a line in `web/src/tools/registry.ts`, a component, and `tools.items.<id>` in
`web/src/i18n/areas/tools.{nl,en}.ts`.

## Part 2: PDF tools (Stirling-like)

Twelve operations in the **PDF** group on /tools (and many more in part 8 and in
[Closing the gaps with Stirling PDF](#closing-the-gaps-with-stirling-pdf)): merge (also with
images in between), split (per page, per count, per range, per bookmark with `level` 1 to 3, in
equal parts or at every blank page), pick or reorder pages, remove pages, rotate, compress, images
to PDF (A0 to A6, Letter, Legal or the size of the photo; also a comic book), PDF to images (PNG,
JPG, WebP, TIFF, GIF or BMP, or one comic book), page numbers, watermark, remove password and
extract the text.

- Sources: from your computer (upload) or from Files: pick PDFs or photos and then **PDF-tools…**
  in the action menu (`/tools/pdf-…?ids=`).
- Result: download, or (with files from Files) **Opslaan in Bestanden** (save to Files): next to
  the first file, with the operation in the name ("rapport (gedraaid).pdf"); the original stays.
- The work is done by `api/app/pdftools/work.py` in its own process (at most 2 GB memory, 10 min),
  with only pypdfium2 and Pillow, which were already there. At most 2 at a time, 1 per user
  (otherwise 429), 500 MB in total.
- Compress makes the images in the PDF smaller and leaves the text, the fonts and a text layer
  from text recognition as they are (`shrink()` in `app/pdftools/pike.py`). The other mode,
  *every page as an image*, re-encodes each page as one JPEG: smallest for drawings, but the text
  becomes image. With a target size the strength goes up step by step until the file fits. If it
  does not get smaller, the original comes back.
- A range of pages takes numbers and ranges (`1-3,5,8-`), `even` and `odd`, and a formula such as
  `2n`, `2n-1` or `3n+1`, as in Stirling PDF.

API: `POST /api/v1/tools/pdf/{op}` (multipart: `files`, `ids`, `opts` as JSON, `save`) and
`POST /api/v1/tools/pdf/info` (number of pages).

**Sequences** (PDF sequence, like the pipelines of Stirling PDF): set up a PDF tool and choose *Add to a
sequence*; its settings become a step. The page PDF sequence then runs the steps after each other on
one or more PDFs, or on every PDF in a folder. Results are saved next to the originals ("scan
(bewerkt).pdf"), and a second run of the same folder leaves those alone. One PDF per request, so you
see the progress and can stop. Operations that need a second file or a password are not available as
a step. Each user has their own list (setting `pdf_sequences:<user>`, no migration). A sequence
can be exported as a small JSON file and imported again, also on another server; a name that is
taken gets a number.

## Part 3: Translate (LibreTranslate-like)

Tool **Vertalen** (Translate, Text group): translate text with language detection and swapping,
and translate files keeping their structure: `.txt`, `.md` (code blocks stay), `.srt` and `.vtt`
(numbers and times stay; only the subtitles themselves). In Files: pick a text or subtitle →
**Vertalen…**; the result can go next to the original ("film.en.srt").

Documents (`.docx`, `.odt`) keep their own layout; a PDF comes back as a `.docx`, and a scan is read
with text recognition first.

The platform does the page and the files itself (`api/app/translate/`). The translating itself is done
by the own engine (plugin `vertalen-lokaal`, see [vertalen-lokaal.md](vertalen-lokaal.md)), or by a
server with the LibreTranslate API: an admin sets its address (and optionally the API key, stored
encrypted) via **Instellingen** (Settings) on the page; setting `tools_translate`, no migration.

**Other apps** (plugin `vertaal-api`, off by default): a program that can use a LibreTranslate server
can use this one instead. Enter the address `https://<server>/api/v1/tools/libretranslate` and, as the
API key, an app password (Account → Devices and app passwords). The Translate page shows the address.

| Route | |
|---|---|
| `GET /languages` | the languages and what each can be translated to; no key needed |
| `POST /translate` | `q` (a text, or a list of at most 500), `source` (or `auto`), `target`, `format` (`text` or `html`), `api_key`; at most 20,000 characters |
| `POST /detect` | `q`, `api_key` |
| `GET /frontend/settings`, `GET /health` | as LibreTranslate |

JSON or a form, and errors as `{"error": "..."}`, like LibreTranslate. At most 120 requests per minute
per user. With `format=html` the own engine translates the text between the tags, so a sentence with a
link or bold word in it is translated in pieces. Not available: `/translate_file`, `/suggest` and
`alternatives` (the list is empty).

```sh
curl -s "$SERVER/api/v1/tools/libretranslate/translate" -H 'Content-Type: application/json' \
  -d '{"q": "Goedemorgen", "source": "nl", "target": "en", "api_key": "<app password>"}'
```

API: `GET/PUT /api/v1/tools/translate/config`, `POST /api/v1/tools/translate`,
`POST /api/v1/tools/translate/file`.

## Part 4: Converting images

Tool **Afbeeldingen omzetten** (Convert images, Convert group): format (JPG, PNG, WebP, AVIF, GIF,
BMP, TIFF, ICO, PDF or the same), quality, longest side (only shrinking), rotate, mirror, and keep
metadata, remove only the location or remove everything. HEIC becomes JPG. The EXIF orientation is
always applied; the color profile stays. Presets: HEIC to JPG, smaller for WhatsApp, without
location, without metadata, for a website (WebP).

- Sources: from your computer (result as a download) or from Files: pick photos → **Omzetten…**
  (`/tools/image?ids=`, at most 500). Per file, with progress.
- With files from Files: **next to the original** (new name) or **as a new version** (only in the
  same format; the old one stays in the versions).
- The work is done by `api/app/convert/work.py` in its own process, like the PDF tools (same
  slots: at most 2 at a time).

API: `POST /api/v1/tools/convert/image` (multipart: `file` or `id`, `opts` as JSON, `mode`
download | copy | replace).

Audio and video conversion: see "Converting audio and video" at the top.

## Part 5: Archives

In Files, in the action menu:

- **Uitpakken** (Extract; on one zip, 7z, rar, tar, tar.gz, tgz, tar.bz2, tar.xz or tar.zst): into
  a new folder next to the archive, named after the archive ("vakantie.zip" → folder "vakantie";
  if that exists, "vakantie (1)"). Only regular files and folders; links and paths with ".." are
  dropped. At most 10,000 items and 20 GB extracted (and the quota). An archive with a password asks
  for it; the password is used once and not stored. A broken archive gives a message.
- **Uitpakken naar…** (Extract to…): the same, into a folder you pick (where you may write). If the
  archive has only one folder or file at the top, that goes straight in; otherwise a folder named
  after the archive.
- **Inpakken als zip** (Pack as zip; on a selection, next to **Downloaden als zip**): a zip file in
  Files, next to the first selected item. Text and documents are compressed; photos, video and
  other archives go in as they are.
- **Inpakken als…** (Pack as…): with your own name; the extension picks zip, 7z, tar or tar.gz. A
  7z with mostly photos and video goes without compression (much faster), otherwise LZMA2 at a low
  level.

The app reads zip and tar with Python's zipfile and tarfile; 7z, rar (also rar 5) and tar.zst with
libarchive, directly via ctypes (`api/app/libarchive.py`, no extra Python package; in the image via
the Debian package `libarchive-tools`). Only those formats are enabled: never all libarchive
formats, because some (mtree) read files from the server itself. Everything goes to temporary
names of our own: a name from the archive never lands on the server's disk.

A zip with a password (also AES) is read by libarchive; 7z and rar with a password by `unar` (Debian
package, in the image), because libarchive cannot decrypt those. Without `unar` they give the
message that the archive has a password.

API (`api/app/routers/archive_tools.py`): `POST /api/v1/tools/archive/extract {id, folder_id?, passwords?}`,
`POST /api/v1/tools/archive/pack {ids, name, format: zip|7z|tar|tar.gz}`.

## Part 6: Converting documents

Tool **Documenten omzetten** (Convert documents, Convert group) and **Documenten omzetten…** in the
Files action menu (documents, spreadsheets, presentations; at most 200 at a time). Per file, with
progress; the copy goes next to the original. What is possible (the office conversion,
`POST /api/v1/office/files/{id}/convert-to`, no new API):

| From | To |
|------|------|
| docx, doc, odt, rtf, docm, txt | pdf, docx, odt, rtf, txt |
| xlsx, xls, ods, xlsm, csv | pdf, xlsx, ods, csv |
| pptx, ppt, odp, pptm | pdf, pptx, odp |

Whatever cannot go to the chosen format (or already is in it) is skipped. The office server must be
on; the conversion limit (10 per 10 minutes per user) applies here too. Markdown and HTML to PDF is
something the office server cannot do: that stays open.

### E-books

Tool **E-books en documenten** (`/tools/ebook`) works in the browser (`web/src/tools/lib/ebook.ts` and
`mobi.ts`); the file does not go to the server. It reads EPUB, Kindle books (MOBI, AZW, AZW3), Word,
FB2, Markdown, HTML and text, and writes EPUB, MOBI, Word, FB2, Markdown, HTML, text and PDF (print).
Headings, bold and italic, lists, links and images come along; in Markdown and text only the
description of an image does. The book is rebuilt from its content, so colours, fonts and the page
layout of the original are gone.

- **MOBI** is MOBI 6, which every Kindle reads over a USB cable. Send to Kindle no longer accepts
  MOBI: use EPUB there. AZW3 is read, not written.
- A Kindle book **with copy protection** (DRM) is refused.
- A **saved e-mail** (`.eml`, `web/src/tools/lib/eml.ts`) is read too, and goes to PDF by default:
  the subject as the title, who it is from and to, the date, the body (the HTML part when the
  mail has one, else the plain text) and the names of the attachments. Images the mail carries
  along are shown; images on the internet are not fetched, and nothing of the mail is run.

## Part 7: more from IT-Tools

Sixteen more helpers, so the IT-Tools container can go (which tool is where:
[tools-containers.md](tools-containers.md)). Also in the browser, without libraries; the logic is
in `web/src/tools/lib/more.ts` (tested in `more.test.ts`), the screens in
`web/src/tools/dev/MoreTools.tsx`.

- **TOTP codes**: create a secret, the current code, the previous and the next (RFC 6238, SHA-1,
  6 digits, 30 s), and the `otpauth://` link. With our own HMAC (no `crypto.subtle`, so also on
  http).
- **Basic auth**: the header `Authorization: Basic …`.
- **Cron**: the next eight times a line fires (also `@daily` and names like `mon-fri`).
- **Dates**: difference in years/months/days and in totals, working days, ISO week number, adding
  days.
- **Units**: length, weight, temperature, data (kB and KiB), time, speed, area, volume.
- **Calculator**: `+ − × ÷ % ^`, parentheses, percentages (21%), functions and pi/e; without
  `eval`.
- **docker run → compose**: the common options (ports, volumes, environment, network, restart,
  GPU, …); whatever does not convert is listed as a comment at the bottom.
- **IPv6**, **MAC addresses**, **text as bits**, **JSON → YAML**, **XML**, **Roman numerals**,
  **NATO alphabet**, **HTTP status codes** and **MIME types**.

## Part 8: more PDF operations (what else Stirling PDF could do)

Eight more operations in the **PDF** group, the same way as part 2 (upload or from Files, download
or save next to the original). The work is in `api/app/pdftools/work.py`, tested in
`api/tests/tools/test_pdf_work.py`.

- **Text recognition (OCR)**: the recognition is done by the **media worker** (Op.OCR, the same as
  for the search index: 300 dpi, deskew, Dutch and English); only the worker starts the OCR engine.
  The router asks it per page and passes the words with their boxes to the work process, which
  puts an invisible text object over each box. The image stays exactly as it was (no
  re-compression), also on a rotated page. At most 100 pages at a time; a PDF with a password
  first via "Wachtwoord eraf". If the media worker is off, pdf_ocr.
- **Crop**: margins in mm per side, as you see the page (also when it is rotated); or
  automatically, the white around the content with a margin to keep; or a box you draw on the
  preview, the same for every page.
- **N-up or booklet**: 2, 4, 6 or 9 per sheet (2 and 6 per sheet = landscape sheet) or a grid of
  your own up to 8 by 8, on A0 to A6, Letter or Legal, with a thin line around every page if you
  want; or with 2 per sheet as a booklet (folding order, padded to a multiple of four).
- **Scale**: every page fitted and centerd on a paper size (A0 to A6, Letter, Legal) or a size of
  your own in mm, as vector (nothing becomes image); without a choice each sheet keeps the
  orientation of its page. With *keep the size* and a zoom (10 to 400 %) only the content gets
  smaller or bigger.
- **Remove blank pages**: render small and count the share of dark pixels (default ≤ 0.5 %). A
  page with text (three letters or more) always stays, unless you say text does not count; the
  removed pages can come along as a second PDF, to check.
- **Extract images**: JPEG and JPEG 2000 as they are in the PDF, the rest as PNG; a zip when there
  is more than one.
- **Add logo or signature**: an image (also PNG with transparency) at a position, with width,
  margin and opacity. The image comes from your computer, the PDF may come from Files.
- **Flatten form**: filled-in fields and annotations become part of the page.
- **PDF info**: metadata (title, author, producer, dates), PDF version, page sizes, fonts (embedded
  or not, of the first 50 pages), security and what is not allowed, form, signatures,
  attachments, tags and the outline, and a table per page (size, rotation, and how many texts,
  images and annotations; the first 200 pages). Read only; no file
  (`POST /api/v1/tools/pdf/inspect`).
- **Compare PDFs**: the text of two PDFs (from `/api/v1/tools/pdf/text`) per page side by side,
  compared in the browser (`web/src/tools/lib/pdfdiff.ts`); you only see the parts that differ.
  Formatting and images don't count. For those there is **Als beeld** (as an image, operation
  `diff`): the server renders both PDFs page by page and gives one PDF that shows the second in
  grey, with what was removed in red and what is new in green (at most 300 pages).

Wherever you pick a file, you can also **drag** it onto the button; with the PDF tools and Convert
images also **paste** (Ctrl+V, e.g. a screenshot). Whatever does not fit the tool is dropped.

Administration and problems: [runbooks/tools.md](runbooks/tools.md).

## Sign

Tool **Handtekening zetten** (Sign, `/tools/pdf-sign`): draw your signature in the box (mouse, pen
or finger), type your name and pick a style of writing (the browser draws it with a font of the
device), or pick an image. The web app crops the drawing and sends it as a PNG with a
transparent background to the same operation as "Logo of afbeelding erop" (`add_image`); by
default bottom right on the last page, 50 mm wide. No new API. This is a drawn signature (an
image), not a digital signature with a certificate.

## Text from an image

Tool **Tekst uit afbeelding** (`/tools/ocr-image`): pick, drag or paste a photo, scan or
screenshot; the server has the media worker recognize the text (`POST /api/v1/tools/ocr`, Op.OCR
with kind image, like the OCR of photos in the search index) and returns it to copy. Also from
Files with `?ids=<id>`. At most 50 MB; counts as a heavy tool (1 per user, 2 on the server).
Nothing is stored. Without media worker or without OCR: 422 pdf_ocr.

## Insert pages

Tool **Pagina's invoegen** (`/tools/pdf-insert`, operation `insert`): two PDFs, in order. The
pages of the second (`spec`, empty = all) go into the first after page `after` (0 = at the start,
larger than the document = at the end). A password applies to the first PDF. Result:
"<name> (aangevuld).pdf".

## Four more helpers from IT-Tools

In the browser, without libraries (`web/src/tools/lib/more2.ts`, `dev/MoreTools3.tsx`):
**JSON vergelijken** (compare JSON; paths like `$.a.b[2]`, added/removed/changed; key order does
not count), **SQL opmaken** (format SQL; clauses on their own line, keywords in upper case; strings
and comments stay), **User-agent lezen** (browser, engine, system, device) and **Toetscodes** (key
codes: `key`, `code`, `keyCode`, `location`, modifiers).

## Calculation helpers

In the browser (`lib/more2.ts`, `dev/MoreTools3.tsx`): **Wachtwoordsterkte** (password strength;
rough estimate in bits from the kinds of characters and the length, minus repetition, sequences
and known words; the time at 10 billion guesses per second), **Percentage** (X% of Y, X as % of Y,
change from X to Y), **IBAN controleren** (check IBAN; length per country, mod 97) and **Lijsten
vergelijken** (compare lists; only in A, only in B, in both, combined). Reading QR codes is not
built: the browser can only do it on Android and macOS (BarcodeDetector), and our own QR reader
would be too large.

## Markdown to HTML

Tool **Markdown naar HTML** (`/tools/markdown`): the HTML comes from our own small converter
(`lib/markdown.ts`: headings, emphasis, code, code blocks, nested lists, quotes, links, images,
rules and tables; all text escaped, links only http(s), mailto or relative), to copy or download as
.html. The preview is drawn by the Files viewer (`viewer/markdown.ts`, React elements): no
innerHTML anywhere.

## Photo info

Tool **Foto-informatie** (`/tools/image-info`): `POST /api/v1/tools/convert/info` (upload or `id`
from Files) reads, with Pillow in the worker, the format, dimensions, color mode, number of
frames, whether there is a color profile, the EXIF fields (camera, lens, date, exposure) and the
GPS location. The worker runs with 512 MB and counts as a heavy tool (`SLOTS`, kind `info`). The
browser cannot read HEIC, which is why it happens on the server. The location is shown as latitude
and longitude (to copy); **Locatie eruit** in Convert images removes it.

## Crop an image

In **Afbeeldingen omzetten** you pick **Bijsnijden** (crop): an aspect ratio in the center (1:1,
4:3, 3:2, 16:9 and portrait), for one or many images at once, or **Vrij** (free): drag a box over
the preview or fill in left, top, width and height in percent (only for one image; HEIC has no
preview, the percentages do work). The worker gets `aspect` or `crop` (`{x, y, w, h}` as fractions
from 0 to 1) and crops after applying EXIF orientation, before rotating and shrinking, as the
browser shows the preview.

## Colors from an image

Tool **Kleuren uit afbeelding** (`/tools/image-colors`): entirely in the browser. The image is put
on a canvas reduced (at most 200 px); `lib/palette.ts` counts the pixels in buckets of 4 bits per
channel, takes the largest buckets that are at least 48 apart (a shade counts towards the color it
resembles) and drops shades under 1%. Output: hex, rgb, share and a block of CSS variables. The
browser cannot read HEIC: convert first.

## Editing photos

In **Afbeeldingen omzetten**: **Zwart-wit** (black and white) and **Helderheid**, **Contrast** and
**Scherpte** (brightness, contrast, sharpness) in percent (0 to 300, 100 = as is). The worker uses
Pillow's `ImageEnhance` after cropping and shrinking; transparency (alpha) stays as it was.
Options `gray`, `brightness`, `contrast`, `sharpness`; also as the preset "Zwart-wit".

## Exact size

In **Afbeeldingen omzetten**, under **Formaat** you can pick, besides "Langste zijde", an exact
width and height: crop to fit (the center stays, `ImageOps.fit`), pad with white or transparent
(`ImageOps.pad`) or stretch. Option `size: {w, h, fit}`; `max_side` then does not count.

## Search with a typo

The search field on /tools uses `lib/fuzzy.ts`: every word must appear in the name, description,
keywords or id; a word of 4 letters or more may have one error (a different letter, one too many,
one too few or two swapped), against a word or its start. Exact hits first. Photo info is also in
the menu of an image in Files.

## Size limit before upload

FastAPI (python-multipart) first writes an upload completely and only then calls the route, so the
limits in the routes (PDF 500 MB, convert 200 MB, OCR 50 MB, translate 50 MB) did not stop a 50 GB
upload: the disk filled up first. `app/bodylimit.py` now refuses right away with 413 `too_large`
under `/api/v1/tools/`: on Content-Length, and without that header (chunked) by counting along.
Limit per route = the route's own + 1 MB; the rest (QR, shortcuts, archives) 1 MB.

## TOML and text helpers

- **TOML** (`/tools/toml`): TOML to JSON and back with our own reader and writer (`lib/toml.ts`,
  TOML 1.0: tables, `[[arrays of tables]]`, inline tables, all kinds of strings and numbers). Dates
  stay text; null is not possible in TOML. Errors name the line.
- **Numeronym** (`/tools/numeronym`), **Tekst verbergen** (obfuscate text, `/tools/obfuscate`) and
  **Tekens bekijken** (inspect characters, `/tools/chars`: per character the U+ code, UTF-8 bytes
  and category, also invisible characters such as U+200B), from `lib/text2.ts`.

## Text on photos

In **Afbeeldingen omzetten**: **Tekst erop** puts a watermark (e.g. "© 2026") on every selected
photo: position, font size in % of the short side and opacity. White with a dark outline, so it is
readable on any background; the font is Pillow's built-in one (`ImageFont.load_default(size)`), so
no font file is needed. Option `mark`.

## PDF redaction

Tool **Weglakken** (`/tools/pdf-redact`, Stirling: "Redact"): you type words or phrases (one per
line, at most 20); the worker (`op_redact`) finds them with pdfium, and every page with a hit is
rebuilt as an image (150 dpi) with black boxes. That way the text underneath is really gone, not
just covered; the other pages stay unchanged. The new document carries over no metadata. The API
also accepts `boxes` ([{page, x, y, w, h}] as fractions of the page as you see it, also on rotated
pages). Scanned PDFs without a text layer: OCR first. Errors: `pdf_redact_none` (nothing found),
`pdf_redact_many` (more than 500 hits).

More ways to say what goes: **whole words** only, each line as a **regular expression** (at most
200 characters; a pattern that is wrong or searches longer than 30 seconds gives
`pdf_redact_pattern`), **whole pages** (a range), and the **color** of the boxes.

## Strip PDF metadata

Tool **Metadata wissen** (`/tools/pdf-strip_meta`): the worker (`op_strip_meta`) puts the pages in
a new, empty document. Title, author, producer, dates and XMP live in /Info and the catalog, not on
the pages, so they don't come along; the outline and attachments don't either. Check with **PDF
info** (`inspect`).

## Cropping with the keyboard

The preview in **Vrij** cropping can be focused (Tab): the arrow keys move the box by 1% (with
Shift 10%), with Alt they make it larger or smaller. `nudge()` in `convert/CropBox.tsx`.

## Colors from an image: reading reduced

`createImageBitmap(file, { resizeWidth: 200 })` lets the browser decode the photo small right away,
instead of first all pixels of e.g. 48 MP (almost 200 MB RGBA) and then shrinking. If the browser
does not know that option, it falls back to a normal read.

## Barcode

Tools → Security → **Streepjescode** makes a Code 128 (letters, digits and punctuation, ASCII) or
an EAN-13 as SVG, entirely in the browser (`web/src/tools/lib/barcode.ts`, no library). Code 128
uses set B and switches to set C for runs of at least 4 digits (two digits per symbol). For EAN-13
you give 12 digits and the check digit is added, or 13 and it is verified. Height, bar width and
text below are adjustable; the quiet zone (10 modules) is always included. The output was compared
with python-barcode: 50 fixed texts and 10 EAN-13s in `barcode.fixture.json`. The test reads both
codes back; ours gives the text and is never longer. For a few "99" pairs in set C the code of
python-barcode 0.16 itself is unreadable; those texts are separate in the test.

## Favicon package

Tools → Convert → **Favicon-pakket** turns one image into a zip for a website: `favicon.ico` (16,
32 and 48 px in one file), PNGs of 16, 32, 48, 192 and 512 px, `apple-touch-icon.png` (180 px,
without transparency, on the chosen background), `maskable-512x512.png` (for Android: the logo
small in the safe zone on the background, so a round or drop-shaped mask cuts nothing off),
`site.webmanifest` and `favicon.html` with the lines for the `<head>` (also shown on screen after
creating). A non-square image is padded (transparent) or cropped in the center. The work is done by
the convert worker (`favicon()` in `app/convert/work.py`) in its own process, with the same limits
as converting; route `POST /api/v1/tools/convert/favicon`.

## Collage

Tools → Convert → **Collage** puts 2 to 20 images side by side (same height), stacked (same width)
or in a grid (each image fits in a square cell, the number of columns automatic or chosen), with
spacing and background color, as JPG or PNG. From your computer or from Files (`?ids=`). The work
is done by the convert worker (`collage()` in `app/convert/work.py`); the whole stays under 40
megapixels. Route `POST /api/v1/tools/convert/collage`.

## Duplex merge

A scanner without duplex scanning gives two PDFs: first all front sides, then (the stack turned
over) all back sides, often back to front. With **PDF samenvoegen** (merge) and exactly two PDFs
there is **Om en om (dubbelzijdig gescand)** (interleave): the result is front 1, back 1, front 2,
... By default the back sides are reversed; untick that if the scanner already gave them in the
right order. Whatever is left over (more fronts than backs) goes at the end. In the worker: `merge`
with `interleave` (`_interleave()` in `app/pdftools/work.py`).

## Animation

Tools → Convert → **Animatie (GIF)** turns 2 to 100 images into an animated GIF or WebP, in the
order of the list (the same list with arrows as for Collage). You pick the time per frame (20 ms
to 10 s), the size of the frame (50 to 1000 px; smaller images are centerd on the background
color) and whether it loops. The work is done by the convert worker (`animate()` in
`app/convert/work.py`); collage and animation share `_combine()` in the router (uploads and ids,
order, saving next to the first). Route `POST /api/v1/tools/convert/animate`.

## Redacting with boxes

In **PDF weglakken** you can draw boxes besides search words: pick a page, drag a box over the
preview with the mouse, and the box goes into the list below (where you also remove it). The
server draws the preview with `to_images` (60 dpi, JPG); the boxes go as `boxes` (`{page, x, y, w,
h}`, fractions from 0 to 1 of the page as you see it) to `redact`. Search words and boxes may be
combined; either one is enough.

Picked from Files (`?ids=`), collage and favicon package can also **Opslaan in Bestanden**: the
result goes next to the (first) original, as `collage.jpg` or `<name> favicon.zip`.

QR code and barcode can also be downloaded as **PNG**: the browser draws the SVG on a canvas, four
times as large (QR twice), without blurring.

Without a mouse: below the preview you fill in left, top, width and height (percent of the page)
and click **Vak toevoegen** (add box).

**Pagina's kiezen of herschikken** and **Pagina's weghalen** show small page previews (operation
`thumbs`, up to 300 pages); click one to append its number to the range.

With **Herschikken door te slepen** (reorder by dragging; in Pick pages, PDF up to 300 pages) all
pages are in a numbered list: drag a page to its new place, or use the arrows (without a mouse),
and the cross leaves a page out. The range follows automatically, consecutive pages as `a-b` (also
backwards, `5-3`): `orderToSpec()` in `PageThumbs.tsx`. Typing in the range yourself switches
dragging off.

The previews stay cached in the browser while the page is open (the last 4 files, per file, size
and password): going with a PDF from Files from Pick pages to remove or rotate shows them right
away, without a new request to the server.

**Logo erop** (add logo) in Convert images: pick a PNG, WebP or JPG (at most 20 MB; a PNG with a
transparent background works best), the position as for text, the width in percent of the photo
and the opacity. For a series of photos the same logo goes with every photo. In the worker
`_logo()`, after the text and before the border; a logo that cannot be read gives `convert_logo`.

**Opnamedatum verschuiven** (shift capture date) in Convert images: days, hours and minutes, also
negative, for a camera that was set to the wrong time. The worker shifts `DateTime`,
`DateTimeOriginal` and `DateTimeDigitized` (`_shift_dates()` in `app/convert/work.py`); a date that
cannot be read stays. With "Alles weg" for metadata the choice drops out, as there is no date any
more.

**Hooguit (KB)** (at most, KB) in Convert images: for JPG, WebP and AVIF the server looks for the
highest quality (up to the chosen one) that stays under the limit; if it does not fit at quality
20, the image is scaled to 80% and tried again, repeatedly.

**Kleurcontrast** (color contrast; Tools → Numbers): text color on background, with the ratio and
the WCAG 2.2 verdict (AA and AAA, normal and large text, buttons and borders). The verdict uses the
unrounded number.

**Kader** (border) in Convert images: a plain border in percent of the short side (so a series of
photos of different sizes looks the same), in a color of your choice.

**Rond (profielfoto)** (round, profile photo) in Convert images: the center as a circle, outside
transparent for PNG, WebP or AVIF (white for JPG), with a soft edge.

## Video editing

Tools → Convert → **Video monteren** (`/tools/video-edit`), or in Files right-click on a video
(mp4, m4v, mov, webm, mkv) or a project (`.fcproj`) → **Video monteren**. A video editor with a
timeline (cutting, tracks, titles, subtitles, exporting to mp4 and more) that runs entirely in the
browser: the server and its GPU do nothing.

- A **plugin** (`video-edit`, docs/plugins.md): install it first in Beheer → Plugins. The server
  then fetches the web build of FilmCraft (github.com/storytold/filmcraft, MIT or Apache-2.0), a
  pinned version with its sha256 (`api/app/plugins/catalog.py`), and serves it under
  `/editors/video/` with its own CSP (`api/app/routers/editors.py`). A new version is a deliberate
  change: version and sha256 together. Off: no card in Tools, no right-click, no route.
- The page talks to the editor via `postMessage` (`web/src/tools/video/bridge.ts`): what you open
  goes from Files to the editor: up to 512 MB as a message, larger (up to 4 GB) as a file as if
  from your PC (`hostless.injectFile`; the browser keeps a large Blob on disk, the editor reads
  video with WebCodecs in chunks); saving and exporting goes to Files, next to what you opened or
  in your home folder. Saving the project itself makes a new version of the `.fcproj` file.
- Needed: a recent browser on a computer with WebGPU or WebGL2. On the TV or a phone it makes no
  sense.

## Drawing

Tools → Convert → **Tekenen** (`/tools/vector-edit`), or in Files right-click on an svg, svgz,
eps, ai or `.vectorcraft` → **Tekenen**. A vector editor (pen, shapes, text, layers, artboards;
exporting to svg, pdf, png and more) that runs entirely in the browser.

- A **plugin** (`vector-edit`): the web build of VectorCraft (github.com/storytold/vectorcraft, MIT
  or Apache-2.0), a pinned version with its sha256, fetched by Beheer → Plugins (±69 MB download,
  ±200 MB unpacked; no longer in the image), under `/editors/vector/`.
- It has no messages like the video editor, but `window.vectorcraft`: the page sets
  `captureDownloads(true)`, so saving and exporting stay in the page, and checks every 2 seconds
  what is new or changed (`web/src/tools/vector/kept.ts`). A name that is already known (what you
  opened or saved before) is overwritten with a new version; a new name becomes a new file next to
  what you opened, or in your home folder.
- Loading the first time is large (±60 MB compressed); after that from the browser cache.

## Closing the gaps with Stirling PDF

A comparison with Stirling PDF 3.2 (58 tools) left a list of things the PDF tools could not do.
This is what closed it. The work is in `api/app/pdftools/` (`work.py` with pdfium, `pike.py`
with pikepdf, `extra.py` for the operations below that need both, `export.py`), tested in
`api/tests/tools/`.

New tools in the **PDF** group:

- **Pagina’s rechtop zetten** (Auto-rotate pages, `auto_rotate`): a page with text says itself
  how it stands (the direction of its characters); for a scan the text recognition looks, at most
  100 pages. Without the media worker the scans stay as they are.
- **Scheve scan rechtzetten** (Deskew a scan, `deskew`): the slant of the lines is measured on a
  small grey picture (the same measure the text recognition uses, up to 12 degrees) and the
  content of the page is turned back around its middle. Nothing becomes an image: the scan, a
  text layer and the page size stay.
- **Pagina’s in stukken knippen** (Cut pages into parts, `sections`): every page in equal parts
  (up to 8 by 8), each a page of its own: a poster over several sheets, or a scan of two pages
  next to each other.
- **Hernoemen naar de titel** (Rename after the title, `rename`): the largest text on the first
  pages, else the title in the metadata, becomes the file name. From Files the result is a copy
  with that name next to the original. A scan first needs text recognition (`pdf_no_title`).
- **Formulier invullen** (Fill in a form, `form_fields` and `form_fill`): the web app shows the
  fields (text, tick box, choice) with what they hold; you fill them in and can flatten the
  result. Signature fields and buttons are left alone.
- **Formulier ontgrendelen** (Unlock a form, `unlock_forms`): takes the read-only mark off the
  fields.
- **Handtekening verwijderen** (Remove signatures, `remove_signatures`): takes the certificate
  signatures out, the pages stay as they are.
- **Bijlagen verwijderen** (Remove attachments, `remove_attachments`): all embedded files, or
  only the names you give.
- **QR-code erop** (Add a QR code, `add_qr`): a link or text (at most 1000 characters) as a QR
  code on the pages, placed like a logo.
- **Tekst op de pagina** (Text on a page, `add_text`): click on the preview where the text goes
  and type it, as often as you need (at most 200 texts): for a form without fields. Size, color
  and font are yours to pick.

New in the existing tools:

- **Merge**: a bookmark per file, and sorting the list by name or by date before you merge.
- **Split**: in a number of equal parts, or at every blank page (the blank sheet a scanner gets
  between two documents; it drops out).
- **Pick or reorder pages**: ready-made orders (reverse, duplex scan, odd and even apart, without
  the first or the last page, every page several times). They are worked out on the server, so
  they also work as a step of a sequence.
- **Images to PDF**: all A sizes, Legal, and a comic book (CBZ, CBR, CB7, CBT) as source.
  **PDF to images**: also WebP, TIFF (one file with all pages if you want), GIF and BMP, in
  color, grey or black and white, or everything as one comic book (CBZ).
- **Page numbers and watermark**: color, font (Helvetica, Times, Courier), bold, a margin in mm,
  the middle of the left and right edge, numbers with leading zeros (`000123`), `{filename}` in
  the text, and a watermark at an angle or repeated over the whole page.
- **Logo or image**: turned by a number of degrees.
- **Change metadata**: the dates, and fields of your own. **Sanitize**: also embedded fonts.
- **Overlay**: up to 10 layer files, one after the other or alternating. **Attachments**: as a
  portfolio (a reader opens on the list of files).
- **Adjust colors**: brightness, contrast, saturation and each of red, green and blue, or two
  colors of your own for ink and paper.
- **PDF to Word or Excel**: also RTF, OpenDocument (ODT) and EPUB.
- **PDF sequence**: export and import of a sequence, and the new operations as steps.
- **E-books and documents** (Convert): a saved e-mail (`.eml`) to PDF or a document, see
  [E-books](#e-books).

Fixed along the way: **Images to PDF** and **Merge** refused HEIC photos that the file picker
offered, and **Remove blank pages** took out a page with one short line of text.

Not built, and why:

- **Editing the text of a PDF, annotating, an all-in-one page editor, drawing form fields and
  detecting them automatically**: that is an editor, and the PDF editor plugin (`pdf-edit`) is
  the place for it. An editor of our own is a product in itself.
- **A web page to PDF, and an e-mail with its exact layout**: needs a headless browser on the
  server, which is heavy and can be sent to addresses inside the network. The text of a mail
  does go to PDF, see above.
- **PDF/A, PDF/X, PDF/UA and the accessibility check**: need Ghostscript and veraPDF, which are
  not in the image; a conversion that only claims the standard is worse than none.
- **CMYK**, **PowerPoint and XML as export**, **SVG as source**: the libraries in the image
  (pdfium, pikepdf, Pillow) cannot do these properly. Writing **CBR** is not possible either: RAR
  can only be read.
- **Splitting at a QR code**: there is no QR reader on the server; a blank divider sheet does
  the same job.
- **Text recognition in more languages**: changes the image, its size check and the install
  tests, so it gets a change of its own.
- **Watched folders**: need a scheduled job with storage of its own; a sequence on a whole
  folder does the same by hand.
- **A step of a sequence with a password or a second file**: a sequence is stored, and a
  password does not belong in storage.
- **Signature requests to other people, signing through a QR code on a phone, a certificate kept
  on the server, JKS keystores**: signing is done with your own eID or key; see
  [ondertekenen.md](ondertekenen.md).
- **Splitting photos out of a scan, PDF to video, a desktop app, an MCP server**: outside what
  the PDF tools are for.

## The other editors (plugins)

Besides Video editing and Drawing there are thirteen editors from the same family
(github.com/storytold, MIT or Apache-2.0), each a **plugin with a download** (docs/plugins.md):
install it first in Beheer → Plugins. Everything runs in the browser; the server only serves the
files under `/editors/<kind>/` (`api/app/routers/editors.py`). The page is one component for all of
them (`web/src/tools/craft/`), the list is in `web/src/tools/editors.ts`.

- **With the bridge** (`?host=parent`, same messages as Video editing, with their own prefix):
  Word processor (WordCraft: docx, doc, odt, rtf), Spreadsheet (GridCraft: xlsx, xls, ods, csv),
  Presentations (DeckCraft: pptx, ppt) and PDF editor (PdfCraft). In Files right-click →
  **Bewerken in …**; saving gives a new version of that file, exports go as a new file next to it.
- **Standalone** (no bridge upstream): Photo editing (PhotoCraft), Layout (DesignCraft), Effects
  (EffectCraft), RAW development (LightCraft), Audio editing (SoundCraft), CAD drawing (CADCraft),
  UI design (FigCraft), Materials (MaterialCraft) and Texture painting (TextureCraft). The page
  watches the editor's window (`web/src/tools/craft/hostless.ts`): if the editor opens the file
  picker, you choose between your PC and Files; if it offers a download (save, export), you choose
  between Files (a folder of your choice; the same name in the same folder becomes a new version)
  and downloading to your PC.
- Office (OnlyOffice) stays the default for docx, xlsx and pptx; the editors are an alternative.

## All tools

Every tool with its address (`/tools/<id>`) and its English name, in the app's order. A test in the
web app (`src/tools/docs.test.ts`) checks that this list follows `TOOLS` in `registry.ts`.

| Id | Name | Group |
|----|------|-------|
| `image` | Convert images | Convert |
| `media` | Convert audio and video | Convert |
| `document` | Convert documents | Convert |
| `image-info` | Photo info | Convert |
| `favicon` | Favicon pack | Convert |
| `video-edit` | Edit video | Convert |
| `vector-edit` | Draw | Convert |
| `doc-edit` | Word processor | Convert |
| `sheet-edit` | Spreadsheet | Convert |
| `slides-edit` | Presentations | Convert |
| `diagram-edit` | Diagrams | Convert |
| `pdf-edit` | PDF editor | PDF |
| `photo-edit` | Photo editing | Convert |
| `layout-edit` | Layout | Convert |
| `effects-edit` | Effects | Convert |
| `raw-edit` | RAW development | Convert |
| `audio-edit` | Audio editing | Convert |
| `cad-edit` | CAD drawing | Convert |
| `ui-design` | UI design | Convert |
| `material-edit` | Materials | Convert |
| `texture-paint` | Texture painting | Convert |
| `animation` | Animation (GIF) | Convert |
| `collage` | Collage | Convert |
| `pdf-merge` | Merge PDFs | PDF |
| `pdf-insert` | Insert pages | PDF |
| `pdf-split` | Split a PDF | PDF |
| `pdf-pages` | Pick or reorder pages | PDF |
| `pdf-remove` | Remove pages | PDF |
| `pdf-rotate` | Rotate a PDF | PDF |
| `pdf-compress` | Make a PDF smaller | PDF |
| `pdf-images` | Images to PDF | PDF |
| `pdf-to_images` | PDF to images | PDF |
| `pdf-numbers` | Page numbers | PDF |
| `pdf-watermark` | Watermark | PDF |
| `pdf-unlock` | Remove password | PDF |
| `pdf-text` | Text from PDF | PDF |
| `pdf-ocr` | Text recognition (OCR) | PDF |
| `pdf-crop` | Crop | PDF |
| `pdf-nup` | Per sheet or booklet | PDF |
| `pdf-scale` | Scale to A4 | PDF |
| `pdf-blank` | Remove blank pages | PDF |
| `pdf-add_blank` | Insert blank pages | PDF |
| `pdf-extract_images` | Extract images | PDF |
| `pdf-add_image` | Add logo or image | PDF |
| `pdf-sign` | Sign | PDF |
| `pdf-flatten` | Flatten form | PDF |
| `pdf-redact` | Redact | PDF |
| `pdf-strip_meta` | Remove metadata | PDF |
| `pdf-protect` | Add password | PDF |
| `pdf-metadata` | Change metadata | PDF |
| `pdf-repair` | Repair PDF | PDF |
| `pdf-sanitize` | Sanitize PDF | PDF |
| `pdf-remove_annots` | Remove annotations | PDF |
| `pdf-overlay` | Overlay PDFs | PDF |
| `pdf-single_page` | One long page | PDF |
| `pdf-export` | PDF to Word or Excel | PDF |
| `pdf-recolor` | Adjust colors | PDF |
| `pdf-scan` | Scan effect | PDF |
| `pdf-remove_images` | Remove images | PDF |
| `pdf-javascript` | Show JavaScript | PDF |
| `pdf-bookmarks` | Edit bookmarks | PDF |
| `pdf-attach` | Add attachments | PDF |
| `pdf-attachments` | Extract attachments | PDF |
| `pdf-remove_attachments` | Remove attachments | PDF |
| `pdf-auto_rotate` | Auto-rotate pages | PDF |
| `pdf-deskew` | Deskew a scan | PDF |
| `pdf-sections` | Cut pages into parts | PDF |
| `pdf-rename` | Rename after the title | PDF |
| `pdf-unlock_forms` | Unlock a form | PDF |
| `pdf-remove_signatures` | Remove signatures | PDF |
| `pdf-form_fill` | Fill in a form | PDF |
| `pdf-add_qr` | Add a QR code | PDF |
| `pdf-add_text` | Text on a page | PDF |
| `pdf-inspect` | PDF info | PDF |
| `pdf-compare` | Compare PDFs | PDF |
| `pdf-sequence` | PDF sequence | PDF |
| `translate` | Translate | Text |
| `ocr-image` | Text from image | Text |
| `base64` | Base64 | Data and formats |
| `url` | URL encoding | Data and formats |
| `entities` | HTML entities | Data and formats |
| `json` | JSON | Data and formats |
| `csv` | CSV ↔ JSON | Data and formats |
| `jwt` | Read a JWT | Security |
| `regex` | Regular expression | Text |
| `case` | Letter case | Text |
| `lines` | Edit lines | Text |
| `stats` | Count text | Text |
| `diff` | Text diff | Text |
| `lorem` | Lorem ipsum | Text |
| `hash` | Hash | Security |
| `uuid` | UUID and ULID | Security |
| `password` | Password | Security |
| `qr` | QR code | Security |
| `barcode` | Barcode | Security |
| `time` | Timestamp | Numbers, time and color |
| `base` | Number bases | Numbers, time and color |
| `color` | Color | Numbers, time and color |
| `contrast` | Color contrast | Numbers, time and color |
| `image-colors` | Colors from image | Numbers, time and color |
| `subnet` | IPv4 subnet | Network and system |
| `chmod` | chmod | Network and system |
| `totp` | TOTP codes | Security |
| `basicauth` | Basic auth | Security |
| `bits` | Text as bits | Data and formats |
| `yaml` | JSON to YAML | Data and formats |
| `toml` | TOML | Data and formats |
| `markdown` | Markdown to HTML | Data and formats |
| `xml` | XML | Data and formats |
| `mime` | MIME types | Data and formats |
| `nato` | NATO alphabet | Text |
| `numeronym` | Numeronym | Text |
| `obfuscate` | Hide text | Text |
| `chars` | Inspect characters | Text |
| `calc` | Calculator | Numbers, time and color |
| `units` | Unit converter | Numbers, time and color |
| `dates` | Dates | Numbers, time and color |
| `cron` | Cron | Numbers, time and color |
| `roman` | Roman numerals | Numbers, time and color |
| `docker` | docker run to compose | Network and system |
| `ipv6` | IPv6 | Network and system |
| `mac` | MAC addresses | Network and system |
| `http` | HTTP status codes | Network and system |
| `jsondiff` | Compare JSON | Data and formats |
| `sql` | Format SQL | Data and formats |
| `useragent` | Read user agent | Network and system |
| `keycode` | Key codes | Network and system |
| `pwstrength` | Password strength | Security |
| `percent` | Percentage | Numbers, time and color |
| `iban` | Check IBAN | Numbers, time and color |
| `lists` | Compare lists | Text |
| `bcrypt` | Bcrypt | Security |
| `encrypt` | Encrypt text | Security |
| `rsa` | RSA key pair | Security |
| `bip39` | BIP39 mnemonic | Security |
| `data-convert` | Convert data formats | Data and formats |
| `base64-file` | Base64 and files | Data and formats |
| `list-convert` | List converter | Text |
| `url-parse` | URL parser | Network and system |
| `device` | Device info | Network and system |
| `meta-tags` | Meta tag generator | Network and system |
| `svg-placeholder` | SVG placeholder | Numbers, time and color |
| `camera` | Camera recorder | Convert |
| `git` | Git cheat sheet | Network and system |
| `regex-cheat` | Regex cheat sheet | Text |
| `random-port` | Random port | Network and system |
| `email-normalize` | Email normalizer | Text |
| `ipv4-convert` | IPv4 converter | Network and system |
| `ipv4-range` | IPv4 range to CIDR | Network and system |
| `eta` | Time left (ETA) | Numbers, time and color |
| `stopwatch` | Stopwatch | Numbers, time and color |
| `emoji` | Emoji search | Text |
| `ascii-art` | ASCII art | Text |
| `phone` | Phone number | Numbers, time and color |
| `html-editor` | HTML editor | Text |
| `benchmark` | Benchmark comparison | Numbers, time and color |
| `vcard-csv` | Contacts to CSV | Convert |
| `raster-svg` | Image to SVG | Convert |
| `ebook` | E-books and documents | Convert |
