# Loyalty cards (plugin `thuis-winkelkaarten`)

Page **/thuis/winkelkaarten** (menu **Home → Loyalty cards**): the cards of shops, with their
barcode or QR code, to show at the checkout. Off by default; it needs the plugin `thuis`.

## What it does

- **Adding**: scan the code with the camera, read it from a photo or screenshot, or type the
  number. The code type is kept, because another type does not scan at the checkout: EAN-13
  (including UPC-A), EAN-8, Code 128, Code 39, ITF, QR, Aztec, PDF417 and Data Matrix. Check digits
  and characters are checked, and the form shows the code before you save it.
- **At the checkout**: the code large on white, also in the dark theme, with the number below it.
  The screen stays on. The Android app also sets full brightness; a website cannot do that.
- **Finding**: search by shop or number, favourites and recently used. Those two are personal, also
  for a shared card.
- **Sharing**: per card, with the same sharing as vehicles and plants (`docs/thuis.md`), to look at
  or to edit together. A card is private until you share it.
- **With the shopping list** (plugin `boodschappen`, in the browser): the card of the shop is above
  the list. It is found by the name of the list, or you pick one (or none) for that list. The choice
  is personal.
- **No shop logos**: a card has a name and a colour. You can add your own photo; it is stored in
  **Files → Thuis → Winkelkaarten**.

Scanning in the browser needs HTTPS, like every use of the camera.

## Android app, without internet

The cards are stored on the phone, so the app shows them without a connection. What you add, change
or delete offline is visible at once and is sent when there is a connection, also when the app is
closed. Only changed fields are sent, so a change by someone else to another field stays. Your own
photos are on the phone too, but adding one needs a connection. Sharing opens the page of the card.

The button **Loyalty cards** is on the Media screen, also on the "no connection" screen, once the
plugin is on and the app has been online. **Put on home screen** on the page with the cards makes
an icon that opens them directly. Logging out removes the cards from the phone, and they are not in
the backup of Google.

## Export and backup

**More → Export cards** gives your own cards as JSON, and **Import cards** reads that file again; a
card you already have is skipped. It is not CSV, because a spreadsheet drops the zeros at the start
of a card number. Photos are in Files. The backup of the platform contains all cards, because they
are in the database.

## How

- A card is a `home_item` of kind `card` (`app/thuis/kinds.py`); favourites, last used and the card
  per shopping list are in the setting `winkelkaarten:<user>`. No migration.
- API: `api/app/routers/thuis_winkelkaarten.py` (see the docstring), rules per code type in
  `api/app/thuis/kaarten.py`.
- Web: `web/src/winkelkaarten/`. Codes are drawn with bwip-js (MIT) and read with the reader of the
  browser or @zxing/library (Apache-2.0), loaded only when needed.
- Android: `apps/android/.../kaarten/`, with ZXing core (Apache-2.0) and CameraX.
- The server, the web app and the Android app each have the rules per code type.
  `web/src/winkelkaarten/codes.fixture.json` has the cases all three are tested with. The tests read
  every code type back from what is shown.

## Off

Plugin off: the routes give 404 and the menu item is gone. Cards stay in the database, and cards
already on a phone stay usable there.
