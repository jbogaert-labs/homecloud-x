# Tools: the API in one place

All routes of /tools, with input, limits and error codes. The explanation per tool is in
[`tools.md`](tools.md), the manual in [`handleiding/tools.md`](handleiding/tools.md). Errors have
the shape `{"detail": {"code", "message"}}`; the web app translates `code`.

## General

- **Login:** every route needs a session. Changing shortcuts and the translation settings is for
  administrators only.
- **Size limit up front** (`app/bodylimit.py`): under `/api/v1/tools/` the server refuses a body
  that is too large right away with 413 `too_large`, before the upload (PDF 501 MB, convert
  201 MB, audio and video convert 4 GB, OCR 51 MB, translate 3 MB, the rest 1 MB).
- **Heavy tools** (PDF, convert, favicon, collage, animation, photo information, archives, OCR): at
  most 1 per user and 2 on the server at once (`pdf_tools.SLOTS`; in `.env`: `TOOLS_SLOTS_TOTAL`,
  `TOOLS_SLOTS_PER_USER`), otherwise 429 `rate_limited` right away. Visible in `/metrics`
  (`platform_tools_running`, `platform_tools_slots_total`, `platform_tools_slots_per_user`, `platform_tools_runs_total{kind}`, `platform_tools_seconds{kind}`, `platform_tools_pdf_op_seconds{op}`, `platform_tools_translate_total{kind}`, `platform_tools_translate_chars_total{kind}`, `platform_tools_translate_errors_total{kind,code}`, `platform_tools_convert_total{format}`,
  `platform_tools_refused_total`).
- **Worker processes:** PDF and convert run in a process of their own with a memory limit; a broken
  file brings down at most that process. `app/tmpclean.py` cleans up temporary folders.
- **Source:** an upload (`file`/`files`) or a file from Files (`id`/`ids`), with the normal read
  permissions. Saving next to the original needs write permission in that folder (otherwise it
  goes into your own home folder).

## Routes

| Route | Input | Response | Error codes (besides the general ones) |
|-------|-------|----------|----------------------------------------|
| `GET /api/v1/tools/shortcuts` | | `{items, can_edit}` | |
| `PUT /api/v1/tools/shortcuts` | `{items: [{name, url, description}]}`, at most 50, http(s) only | `{items, can_edit}` | 403 (not an administrator), 422 |
| `POST /api/v1/tools/qr` | `{text}` (1 to 2000 characters) | SVG | 422 |
| `POST /api/v1/tools/pdf/{op}` | multipart: `files` and/or `ids` (at most 100, 500 MB together), `opts` (JSON), `save` | PDF, zip or `201 {nodes}`; `info`/`inspect` return JSON | `pdf_unreadable`, `pdf_password`, `pdf_pages`, `pdf_too_many`, `pdf_image`, `pdf_ocr`, `pdf_ocr_locked`, `pdf_ocr_pages`, `pdf_no_images`, `pdf_no_bookmarks`, `pdf_no_attachments`, `pdf_no_text`, `pdf_redact_none`, `pdf_redact_many`, `pdf_timeout` (504) |
| `GET/PUT /api/v1/tools/pdf-sequences` | `{items: [{name, steps: [{tool, op, opts}]}]}`: your own saved sequences, at most 50 | the same | 422 |
| `POST /api/v1/tools/convert/image` | multipart: `file` or `id` (200 MB), `opts` (JSON), `mode` download/copy/replace, `logo` (an image, 20 MB, with `opts.logo`) | image or `201 NodeOut` | `convert_unreadable`, `convert_too_big`, `convert_failed`, `convert_ext`, `convert_logo` |
| `POST /api/v1/tools/convert/info` | multipart: `file` or `id` | `{format, width, height, mode, frames, icc, icc_name, bits, alpha, dpi, exif, gps, place}` | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/convert/favicon` | multipart: `file` or `id` (200 MB), `opts` (`fit` pad/crop, `background` #rrggbb, `name`), `save` (with `id`) | zip or `201 NodeOut` ("<name> favicon.zip") | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/convert/collage` | multipart: `files` and/or `ids` (2 to 20, 200 MB together), `opts` (`layout` row/column/grid, `size`, `gap`, `cols`, `background`, `format` jpg/png/webp, `radius` (rounded corners, 0 to 50 % of the short side), `caption` (at most 200 characters), `order` (indexes into first the uploads, then the ids)), `save` (only with `ids`) | JPG, PNG or WebP, or `201 NodeOut` next to the first | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/convert/animate` | multipart: `files` and/or `ids` (2 to 100, 200 MB together), `opts` (`size` 50 to 1000, `delay` ms per frame 20 to 10000, `loop` true/false, `direction` forward/reverse/bounce, `background`, `format` gif/webp, `colors` (2 to 256, GIF only: fewer colours, smaller), `fade` (0 to 5 crossfade frames), `order` as for collage; all frames together at most 40 megapixels), `save` (only with `ids`) | GIF or WebP (`animatie.<ext>`), or `201 NodeOut` next to the first | `convert_unreadable`, `convert_too_big` |
| `POST /api/v1/tools/ocr` | multipart: `file` or `id` (50 MB) | `{text, words}` | `pdf_ocr`, `pdf_image` |
| `GET/PUT /api/v1/tools/translate/config` | LibreTranslate address and key (admin) | | |
| `POST /api/v1/tools/translate` | `{text, source, target}` (20,000 characters) | `{text, detected}` | 503 `translate_off`, `translate_unreachable`; 502 `translate_failed` |
| `POST /api/v1/tools/translate/file` | multipart: `file` or `id` (2 MB), `source`, `target` | the translated file | `translate_format` and those above |
| `POST /api/v1/tools/archive/pack` | `{ids, name, format}` | `201 NodeOut` | `too_many`, `album`, 413 `archive_too_big`, `no_room` |
| `POST /api/v1/tools/archive/extract` | `{id}` | `201 NodeOut` (the new folder) | `archive_unreadable`, `archive_too_many`, `archive_empty`, 413 |
| `POST /api/v1/tools/media/convert` | multipart: `file` or `id` (4 GB), `opts` (JSON: `target` mp4/mov/mkv/webm/gif/mp3/m4a/aac/ogg/opus/flac/wav, `video`, `audio`, `height` 0 or 144 to 2160, `quality` hoog/normaal/klein, `audio_k` 32 to 320, `fps` 0 to 60, `start_s`, `end_s`, `speed` 0.5/1/1.5/2, `mono`, `normalize`), `mode` download/copy (copy: next to the original, only with `id`) | `202 JobOut` (`{id, name, target, state, percent, error, result, download}`); the media worker converts, at most 2 at once on the server and 10 unfinished per user | 403 `read_only`, 404, 413, 422 `not_a_file`, `convert_unreadable`, `convert_no_video`, `convert_no_audio`, 429 `rate_limited`, 503 `convert_no_worker` |
| `GET /api/v1/tools/media/jobs` | | your own `[JobOut]`, newest first (in memory: gone after a restart) | |
| `GET /api/v1/tools/media/jobs/{job_id}/download` | | the file (mode download, state done; ready for an hour) | 404 |
| `DELETE /api/v1/tools/media/jobs/{job_id}` | | 204: stop and remove | 404 |
| `GET /api/v1/tools/mac/vendor` | `?mac=` (a MAC address or its first half, 6 to 12 hex digits, with or without `:`, `-` or `.`) | `{prefix, vendor, address, block}`, `vendor` null when nobody owns the block; `local` for a locally administered address (random, private Wi-Fi). The IEEE lists are fetched on first use and again after 30 days | 422 `invalid_input`, 503 `mac_no_data` |

Converting documents uses the office route (`POST /api/v1/office/files/{id}/convert-to`).

## Examples with curl

Logging in gives an access token (valid for a quarter of an hour; with 2FA also `"code"`). Put it in
a variable and send it as `Authorization: Bearer`. `jq` takes the token from the response.

```sh
SERVER=http://192.0.2.10
TOKEN=$(curl -s "$SERVER/api/v1/auth/login" -H 'Content-Type: application/json' \
  -d '{"email": "you@example.org", "password": "..."}' | jq -r .access_token)
```

Merge two PDFs (the order is that of the `files`):

```sh
curl -s "$SERVER/api/v1/tools/pdf/merge" -H "Authorization: Bearer $TOKEN" \
  -F files=@part1.pdf -F files=@part2.pdf -o merged.pdf
```

A photo to WebP, at most 1600 px, without location data:

```sh
curl -s "$SERVER/api/v1/tools/convert/image" -H "Authorization: Bearer $TOKEN" \
  -F file=@photo.heic -F 'opts={"format": "webp", "max_side": 1600, "strip": "gps"}' -o photo.webp
```

A collage of two photos side by side, 600 px high:

```sh
curl -s "$SERVER/api/v1/tools/convert/collage" -H "Authorization: Bearer $TOKEN" \
  -F files=@a.jpg -F files=@b.jpg -F 'opts={"layout": "row", "size": 600}' -o collage.jpg
```

With a file from Files instead of an upload: `-F ids=<id>` (PDF, collage) or `-F id=<id>`
(convert). On an error the response is JSON (`-o` then writes that JSON; with `-f` curl stops with
an error code).

## PDF operations (`op`)

A range (`spec`): `1-3, 5, 8-` (8- to the end), `5-1` (backwards), `r` (everything reversed),
`even` and `oneven` (or `odd`). Empty is all pages.

A password (`password`) applies to the (first) PDF in every operation. The table follows `OPS` in
`app/routers/pdf_tools.py`; a test checks that every operation is in it.

| `op` | What | Options |
|------|------|---------|
| `merge` | all sources one after the other (PDFs and images mixed) | `interleave` (exactly two PDFs, fronts and backs alternating), `reverse` (default `true`: backs from last to first) |
| `insert` | the pages of the second PDF into the first | `after` (0 = at the front), `spec` (of the second) |
| `pages` | only these pages, in this order (also reordering) | `spec` |
| `remove` | remove these pages | `spec` |
| `split` | one PDF per page, per count, per range or per bookmark (zip) | `mode` each/every/ranges/bookmarks, `n`, `spec`, `level` 1 to 3 (error `pdf_no_bookmarks`) |
| `rotate` | rotate | `angle` 90/180/270 and `spec`, or `pages` (`{"3": 90}` per page) |
| `images` | images to one PDF | `size` a4/letter/fit, `margin` (mm), `landscape` |
| `to_images` | every page as an image (zip) | `format` png/jpg, `dpi`, `spec` |
| `compress` | smaller: every page again as JPEG | `dpi`, `quality`, `gray` (greyscale) |
| `unlock` | remove the password | `password` |
| `stamp` | page numbers or a watermark | `kind` numbers/text, `text` (`{n}`, `{total}`, `{date}`), `position`, `size`, `opacity`, `start`, `spec` |
| `text` | the text out as .txt | |
| `crop` | cut margins | `top`, `right`, `bottom`, `left` (mm), `spec` |
| `nup` | 2, 4, 6 or 9 pages per sheet, or a booklet | `n` 2/4/6/9, `booklet` (only with 2: order for a stapled booklet, padded to a multiple of four) |
| `scale` | every page to a size | `size` a4/letter, `landscape` |
| `blank` | remove (nearly) blank pages | `level` (%) |
| `add_blank` | insert blank pages | `spec` (after which, empty = after each), `count` 1 to 10; or `to_multiple` 2/4 (pad at the end to a multiple) |
| `ocr` | an invisible text layer over scans (via the media worker) | `layers` |
| `extract_images` | the images out (zip) | `spec` |
| `add_image` | an image (logo, signature) on the pages; the second source is the image | `position`, `width` (mm), `margin` (mm), `opacity`, `spec` |
| `flatten` | form fields and comments fixed into the page | |
| `redact` | redact (the page becomes an image) | `find`, `match_case`, `boxes`, `dpi` |
| `strip_meta` | remove the metadata | |
| `protect` | a password and/or permissions (AES-256) | `user_password` (to open), `owner_password` (without: a random one), `print`, `copy`, `modify`, `annotate`, `forms` (default `true`) |
| `metadata` | change title, author and so on (also in the XMP) | `title`, `author`, `subject`, `keywords`, `creator`, `producer`; omitted = leave, `""` = remove |
| `repair` | repair: rebuild; if that fails, the pages into a new PDF | |
| `sanitize` | clean up | `js` (default `true`), `files` (attachments, default `true`), `links`, `xmp` |
| `remove_annots` | remove all comments | `forms` (also the form fields) |
| `overlay` | the pages of the second PDF over or under those of the first (letterhead) | `mode` over/under, `repeat` cycle/first/once |
| `single_page` | all pages below each other on one long page | |
| `split_size` | into parts of at most this many MB (zip) | `max_mb` 0.1 to 500 (default 10) |
| `attach` | the other sources as attachments in the first PDF | (`names` is filled in by the route) |
| `attachments` | the attachments out, each its own file (error `pdf_no_attachments`) | |
| `bookmarks` | replace the bookmarks (an empty list: all gone) | `toc` (`[{title, level, page}]`) |
| `export` | to Word, Excel, CSV, HTML or Markdown (error `pdf_no_text` without a text layer: `ocr` first) | `format` docx/xlsx/csv/html/md |
| `recolor` | adjust colours (the pages become images) | `mode` invert/gray/bw/sepia/contrast, `dpi`, `threshold` (for bw, 1 to 254) |
| `scan` | make it look like a scan | `color`, `dpi`, `strength` licht/normaal/sterk |
| `remove_images` | remove all images, text and shapes stay (error `pdf_no_images`) | |
| `javascript` | all JavaScript in the PDF as text | |
| `sequence` | several operations after each other, on the first source | `steps`: `[{op, opts}]`, at most 10; not `merge`, `images`, `insert`, `overlay`, `attach`, `add_image`, `protect` or `unlock`; what gives no PDF (`text`, `export`, `to_images`, …) only last. `password` opens a protected PDF; the result has none |
| `info` | number of pages and whether it has a password (JSON) | |
| `inspect` | everything about the PDF (JSON) | |
| `thumbs` | page previews as data URLs (JSON) | `height` 40 to 200, `start`, `count` (the web app asks for 12 first, then the rest) |

## Convert options (`opts` of convert/image)

`format`, `quality`, `target_kb` (at most this many KB), `max_side` or `percent`, `size {w, h, fit: crop|pad|stretch}`, `rotate`,
`flip`, `straighten` (-45 to 45 degrees, with cropping), `crop {x, y, w, h}` or `aspect`, `auto` (auto enhance: contrast and colour cast), `warmth` (colour temperature, -100 cooler to 100 warmer), `gray`, `sepia`, `invert`, `blur` (0 to 10) and `pixelate` (0 to 20) in % of the short side, `brightness`, `contrast`, `sharpness`, `saturation` (0 grey to 300, 100 = unchanged), `denoise` (0 to 3), `vignette` (darker corners, 0 to 100), `gamma` (20 to 500 %, 100 = unchanged), `posterize` (1 to 7 bits per colour), `effect` (`emboss`, `contour`, `edges` or `sketch`), `keep_color {color, tolerance}` (keep one colour, the rest grey; tolerance 1 to 90 degrees),
`mark {text, position (also `tile`: repeated and slanted across the whole photo), size, opacity}`, `logo {position, size (% of the width, 5 to 80), opacity}` (with the file `logo`), `transparent {color, tolerance}` (one colour transparent, tolerance 0 to 100 %), `round`, `border {size, color}`, `strip` (`gps` or `all`), `shift_date` (minutes, + or -, at most 100 years: DateTime, DateTimeOriginal and DateTimeDigitized). Order in the worker:
orient (EXIF), crop, exact size or shrink, rotate, flip and straighten, adjust, transparent colour,
round, text on top, border, metadata. A test checks that every option is listed here.
