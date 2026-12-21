# QR codes (plugin `qr-codes`)

State: 7-12-2026. Request from Jonas ("other things to move over"): a QR code generator in the
platform, so a separate QR app is no longer needed.

## What it does

Page **/qr** (menu **More → QR codes**):

| Kind | What it contains |
|---|---|
| Link | the link (without `https://` the page adds it) |
| Text | free text |
| Wifi | `WIFI:T:WPA;S:<name>;P:<password>;;` (WPA, WEP or open; hidden network) |
| Contact | vCard 3.0 (name, company, job title, mobile, phone, email, website, address, note) |
| Email | `mailto:` with subject and message |
| SMS | `SMSTO:<number>:<message>` |
| Phone | `tel:` |
| Location | `geo:<latitude>,<longitude>` (comma or point), with a name |
| Event | iCalendar `VEVENT` (title, start, end, location, description) |

Look: colour of the dots and of the three corners (eyes), background or transparent, dots square /
rounded / circles, corners square / rounded / round, margin (4 modules by default as the standard
asks), error correction (L/M/Q/H). A logo in the middle (PNG, JPG, SVG, WebP, at most 2 MB) sets
error correction to at least Q (H from 20% width) and clears the area beneath it. Too little
contrast gives a warning. The browser remembers the style (without the logo).

Save as **PNG** (256 to 4096 px) or **SVG**, to the computer or into a folder in Files (the same
dialog as in Tools).

## How

- Server: `POST /api/v1/qr-codes/matrix {text, ecc, boost}` → `{size, version, ecc, rows}`
  (`api/app/routers/qr_codes.py`, segno, which the app already has for 2FA). Only the modules;
  too long gives 422 `qr_too_long`. Not for guests.
- Browser: `web/src/qr/content.ts` (the content per kind) and `web/src/qr/render.ts` (the SVG with
  style, eyes and logo); the PNG draws a canvas from that SVG.
- The quick QR tool under **Tools → IT tools** (plugin `tools`) stays.

## Off

Plugin off: the route `/api/v1/qr-codes/*` is gone (404), and so are the menu item and the page.
Nothing is stored on the server.
