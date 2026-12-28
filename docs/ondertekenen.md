# Signing (plugin `ondertekenen`)

As of 7-12-2026. Request ("other things to move over"): replace LibreSign. Digital and
legally valid signing with the eID (smart card and eID middleware), a message with an install
link when the middleware is missing, drawing a signature "in a paint-like thing" as a PNG with a
high enough resolution, keeping it and choosing it when signing, and putting it freely on the
document or signing with the eID.

## What it does

Page **/ondertekenen** (menu **Files → Sign**, or right-click a PDF in Files → **Sign…**), with
three tabs:

| Tab | What |
|---|---|
| Sign (`?bestand=<id>`) | the PDF in the viewer; click on the page where the signature goes, dragging moves, the bottom right corner resizes (keys: arrows, + and −, Delete) |
| Signatures | draw a signature or load a photo/scan, save, see the saved ones and delete them |
| Verify (`?bestand=<id>`) | check the digital signatures in a PDF |

The result always lands as a **copy** next to the original: `<name> (signed).pdf` (in Dutch
`(ondertekend)`); the original stays as it was. Whoever only got that one file shared gets the
copy in their own home folder; with only read permission on the folder it fails (`read_only`),
like Office's "Save as" (`copy_target`).

### With the eID (legally valid)

A **PAdES signature** (ETSI EN 319 142) with the eID's signing certificate: a qualified electronic
signature (eIDAS art. 25.2: equivalent to a handwritten signature). With a timestamp (RFC 3161)
the level is PAdES B-T, without B-B. Visible (a box on the page with "Digitally signed by
<name>", the date and optionally your drawn signature above it) or invisible (only in the file).
Reason and location may be added.

How it goes (the private key never leaves the card, the server only sees the certificate):

1. The browser asks the card's signing certificate via **Web eID**.
2. `POST /api/v1/ondertekenen/eid/voorbereiden`: the server prepares the PDF with an empty
   signature field, fetches the certificate's chain (AIA, see Safety) and returns the hash of the
   data to sign (CMS signed attributes), with a token.
3. Web eID has the card sign that hash; the user enters their PIN in Web eID's window (not in the
   web page).
4. `POST /api/v1/ondertekenen/eid/afronden`: the server checks the signature against the
   certificate, asks for a timestamp and writes the signature into the PDF.

The hash algorithm follows the card: the current eID (ECC P-384) signs SHA-384, older cards (RSA)
SHA-256. ECDSA comes from the card as r||s and becomes DER for the CMS.

**Needed on the PC** (once): the government's eID software (middleware)
(<https://eid.belgium.be/nl/hoe-installeer-ik-de-eid-software>) and Web eID, the app and the
browser extension (<https://web-eid.eu/>). For the Belgian card Web eID uses the PKCS#11 module of
that middleware (`beidpkcs11`). If something is missing, the page shows a message with the two
download links:

| What the page sees | Message |
|---|---|
| no https (`isSecureContext`) | open the platform via https |
| no answer from the extension within 1 s | the Web eID extension is missing (or off for the site) |
| the extension answers, the app does not | the Web eID app is missing |
| outdated extension or app | update Web eID |
| the app cannot read the card (`ERR_WEBEID_NATIVE_FATAL`) | is the eID software (middleware) installed and is the card in the reader? |

A browser only sees whether the middleware is there once the app reads the card; that is why both
links are always in the message. The Web eID protocol is built ourselves
(`web/src/ondertekenen/webeid.ts`, the same messages as web-eid.js 2.2.0, MIT):
`window.postMessage` with `-ack`, `-success`, `-failure`, and only answers from the window itself
(`event.source`, `event.origin`).

### With your own certificate

A digital signature (PAdES, with the same timestamp, box, reason and location) with a **certificate
file**: a `.p12` or `.pfx` with its key, RSA or ECC, for example from your company. You choose the
file and type its password; the PDF is signed in one go (`POST /api/v1/ondertekenen/certificaat`,
`p12` as base64). The file and the password go to the server, are only used by the process that
signs and are never stored. Certificates in the file that belong to the chain go into the PDF.

A key as **PEM text** works too (`.pem`, as OpenSSL and many certificate services give it): the
key and its certificate in one file, or the certificate in a second file (`cert_file`, a `.crt`,
`.cer` or `.pem`). A key without its certificate gives `sign_pem_cert`. A Java keystore (JKS) is
not read: convert it to `.p12` with `keytool -importkeystore`.

This is not a qualified signature: how much it is worth depends on the certificate. A reader shows
it as trusted when it knows the issuer; with a certificate you made yourself, the other side has to
trust it once.

### Only a timestamp

Proof that a PDF existed exactly like this at this moment, without a signature of yours: a
document timestamp (RFC 3161, PAdES) from the timestamp service of the settings
(`POST /api/v1/ondertekenen/tijdstempel`). The result is a copy next to the file; signatures
that are already in the PDF stay valid. Without a timestamp service in the settings:
`sign_no_tsa`; when the service does not answer: `sign_tsa` (502). Verifying shows the
timestamp, by whom and when, and whether the document changed since.

### Only your signature on it (no digital signature)

Choose a saved signature and click on the page(s), as often as needed (for example an initial on
every page). The server puts the image as fixed content on the pages
(`POST /api/v1/ondertekenen/plaatsen`). This is what you see, not a digital signature: nobody can
verify who put it there; the page says so too.

### Drawing signatures

The drawing pad keeps strokes, not pixels: with mouse, pen (pressure sensitive) or finger;
thinner when you go fast, like ink. Colour black or blue, three widths, undo, clear. **Save**
redraws the strokes at **2400 pixels wide** (at most 1600 high), cropped to the ink, with a
transparent background and **600 dpi** in the PNG (pHYs): systems that refuse a signature of "72
dpi" or a few hundred pixels see a sharp image of ±10 cm. A **photo or scan** (PNG, JPG, WebP)
works too: the white paper becomes transparent, the ink stays, and the image goes to 2400 pixels
wide. The server refuses less than 600 pixels wide (`sign_image_small`).

The signatures are PNGs in **Files → Handtekeningen** (an ordinary folder: versions, trash and
backup like any file).

### Verifying

`POST /api/v1/ondertekenen/controleren`: per signature whether it is valid (the document is
unchanged and the signature belongs to the certificate), who signed, who issued the certificate,
the time, the timestamp, whether something changed afterwards (nothing, only fields or
signatures, comments, or the content) and whether the certificate is qualified (QcCompliance).
The result can be printed or saved as PDF as a **report** (the button under the result): the
name of the file, when it was checked, and per signature what the screen shows. The browser
makes it; nothing extra goes to the server.

Whether the certificate was not revoked at the time is not checked (no OCSP/CRL from the server);
a full check such as Adobe Reader or the eID viewer does that.

## API

| Method and path | What |
|---|---|
| `GET /api/v1/ondertekenen/handtekeningen` | `{folder_id, items: [{id, name, size}]}` |
| `POST /api/v1/ondertekenen/handtekeningen` | multipart `file` (PNG), `name` → node (201) |
| `POST /api/v1/ondertekenen/plaatsen` | `{file_id, image_id, places: [{page, x, y, w, h}], lang?}` → `{node}` (201) |
| `POST /api/v1/ondertekenen/eid/voorbereiden` | `{file_id, certificate, algorithms, image_id?, place?, reason?, location?, lang?}` → `{token, hash, hash_function, signer}` |
| `POST /api/v1/ondertekenen/eid/afronden` | `{token, signature}` → `{node, timestamp, warning?}` (201) |
| `POST /api/v1/ondertekenen/tijdstempel` | `{file_id, lang?}` → `{node, time, service}` (201) |
| `POST /api/v1/ondertekenen/controleren` | `{file_id}` → `{signatures: [...]}` |

A place is a part of the page as you see it (0..1, top left = 0,0); the server converts to the
PDF, also for rotated pages (`/Rotate` 90/180/270) and a CropBox. Error codes: `sign_not_pdf`,
`sign_pdf_encrypted`, `sign_pdf_locked` (certified without changes), `sign_invalid_page`,
`sign_image_invalid`, `sign_image_small`, `sign_timeout`, `sign_expired`, `eid_certificate`,
`eid_expired`, `eid_unsupported`, `eid_signature_invalid`, `sign_p12`, `sign_pem_cert`,
`sign_no_tsa`, `sign_tsa`.

## Settings (Admin → Plugins → Signing)

| Option | Default | What |
|---|---|---|
| `tsa_url` | `http://timestamp.digicert.com` | timestamp service (RFC 3161); empty = no timestamp (B-B). If it does not answer, signing still happens, without timestamp, with a warning |

## How it works and safety

- The PDF work (pyHanko 0.38.2, MIT, pure Python on `cryptography` and `asn1crypto`) runs in its
  own process (`python -m app.ondertekenen.work`, JSON in and out) with a memory limit (1.5 GB), a
  time limit (120 s) and at most two at once. The API never imports pyHanko: plugin off = zero
  cost.
- Between prepare and finish the prepared PDF is in `data_dir/ondertekenen/wacht/<token>/` (at
  most 15 minutes, only for whoever prepared it; old ones are cleaned up the next time).
  Finishing is only possible with a signature that matches that time's certificate and hash.
- The certificate chain (AIA caIssuers, at most 4 levels, 64 KB per certificate, 8 s) is only
  fetched from public IP addresses (no requests to the own network) and kept in
  `data_dir/ondertekenen/certs`.
- A PDF with a password or a certified PDF that allows no changes is refused. At most 100 MB per
  PDF, 10 MB per image.
- The core viewer now also draws form fields and visible signatures (`init_forms` in
  `app/render.py`), so you see the signature after signing.

## Tests

- `api/tests/test_ondertekenen.py`: saving and placing freely (also on rotated pages), signing
  with a fake card (ECC P-384 visible with image, RSA invisible with a local TSA and without),
  verifying, what is not allowed, plugin off.
- `web/src/ondertekenen/ondertekenen.test.ts`: the Web eID protocol (ack, time limits, errors,
  answers from another window), the PNG with dpi, the drawing pad and the places.
- `e2e/test_ondertekenen_web.py`: drawing and saving (2400 px, 600 dpi), loading a scan, placing
  freely, the message without extension, and signing with a fake Web eID extension plus
  verifying.

## Not (yet)

- PAdES B-LT/B-LTA (OCSP responses and CRLs in the PDF): possible later with an own trust list.
- Several signers in turn with an invitation by e-mail (like LibreSign flows): now each signs
  their copy; a next one signs the signed PDF.
- A certificate kept on the server to sign with, signing through a QR code on a phone, and a
  check for revocation when verifying: signing stays with your own card or key.
- Other cards than the Belgian eID work when Web eID knows them (e.g. the Estonian or Finnish
  eID), but are not tested.
