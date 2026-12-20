# Replacing separate containers with the platform

Goal (Jonas, 30/11): IT-Tools, Stirling PDF and LibreTranslate (and the like) as built-in
functions of the platform, so those containers can go. This is the state per container: what the
platform already does, what is still missing and when the container can go.

The containers themselves are not in this repository (they run next to the platform, in
ClusterForge). Jonas removes them himself, when the list below is right for him.

## IT-Tools

| IT-Tools | In the platform (/tools) |
|----------|--------------------------|
| Token, hash, bcrypt*, UUID/ULID, password, HMAC, password strength | Password, Hash (with HMAC), UUID and ULID, Password strength |
| Encrypt/decrypt text*, BIP39*, RSA keys* | no (see below) |
| OTP code generator, Basic auth | TOTP codes, Basic auth |
| JWT parser | Read JWT |
| Base64 (text and file), URL encode/parse, HTML entities | Base64, URL, HTML entities |
| JSON prettify/minify, JSON diff, JSON ↔ CSV, JSON → YAML, TOML ↔ JSON, XML formatter, SQL prettify, Markdown → HTML | JSON, Compare JSON, CSV ↔ JSON, JSON to YAML, TOML, XML, Format SQL, Markdown to HTML |
| Case converter, slugify, text statistics, diff, lorem ipsum, list converter | Case, Edit lines, Count text, Text difference (per line or per word), Lorem ipsum, Compare lists |
| Text to binary / unicode, NATO alphabet, Roman numerals, numeronym, string obfuscator, Unicode characters | Text as bits, NATO alphabet, Roman numerals, Numeronym, Hide text, View characters |
| Integer base converter, color converter, math evaluator, unit/temperature, percentage, IBAN validator | Number bases, Colour, Calculator, Units, Percentage, Check IBAN |
| Date-time converter, crontab, ETA/chronometer* | Timestamp, Dates, Cron |
| IPv4 subnet, IPv6 ULA, MAC generator, chmod, docker run → compose | IPv4 subnet, IPv6, MAC addresses, chmod, docker run to compose |
| HTTP status codes, MIME types, user-agent parser, keycode info | HTTP status codes, MIME types, Read user agent, Key codes |
| QR code (also Wi-Fi) | QR code (SVG and PNG); on top of that Barcode (Code 128, EAN-13) |
| Regex tester | Regular expression |

\* Not built, with reason: encryption, RSA and bcrypt need `crypto.subtle` (only on https; the
platform runs on http in the LAN) or an own implementation of something where a mistake does
real damage. Nobody here uses BIP39, ETA and the stopwatch. If Jonas says he misses one, it gets
added.

**Can go:** after the PR with part 7 of [tools.md](tools.md).

## Stirling PDF

| Stirling PDF | In the platform |
|--------------|-----------------|
| Merge, split, select/rearrange pages, remove pages, rotate | Merge PDFs, Split PDF, Choose or rearrange pages, Remove pages, Rotate PDF |
| Compress, images → PDF, PDF → images | Make PDF smaller, Images to PDF, PDF to images |
| Page numbers, watermark, remove password, extract text | Page numbers, Watermark, Remove password, Extract text |
| Office ↔ PDF | Convert documents (via the office server) |
| OCR, crop, multi-page layout, scale to page size, remove blank pages | Text recognition (OCR), Crop, Per sheet or booklet, Scale to A4, Remove blank pages (part 8) |
| Extract images, add image/stamp, flatten | Extract images, Logo or image on top, Flatten form (part 8) |
| Sign (drawn signature), add pages from another PDF | Add signature, Insert pages |
| OCR on an image (image → text) | Text from image (also from Files) |
| Compare, get info on PDF | Compare PDFs, PDF info |
| Redact (search words and boxes), remove metadata | Redact PDF (search words, drawn boxes or with numbers), Clear PDF metadata |
| Select pages with previews | Page previews when choosing and removing |
| Add password, sign with certificate (digital), change metadata (new values), repair | no: pypdfium2 cannot encrypt, sign or write metadata (clearing works) |

**Can go:** as soon as the stack up to and including the page previews is merged, unless Jonas
needs setting a password, digital signing or changing metadata (that would need an extra
library, such as pikepdf).

## LibreTranslate

The platform does the page, the files (txt, md, srt, vtt) and the settings itself, but the
translating itself still goes to a LibreTranslate server. **Can go:** only when the own
translation engine is there (OPUS-MT models in the platform; see part 3 of
[tools.md](tools.md)).

## State 30/11 late

Everything above is in the stack of PRs of the Tools thread (see `docs/backlog-tools.md`, rounds
1 to 6; the merge order is at the bottom of that file). After that merge:

| Container | Can go? | What is still missing |
|-----------|----------|----------------------|
| IT-Tools | yes | only what has an asterisk (encryption, RSA, bcrypt, BIP39, stopwatch) |
| Stirling PDF | yes, unless you need what is below | setting a password, digital signing, giving metadata new values |
| LibreTranslate | no | the own translation engine (OPUS-MT): the models cannot be fetched from the build environment |

Extras none of the three had: favicon pack, collage, photo information, colours from an image,
text on photos, exact size.
