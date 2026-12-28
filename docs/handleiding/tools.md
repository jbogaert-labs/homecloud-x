# Manual: Tools

Under **Tools** in the main menu you find handy utilities, right inside the platform. You don't need
another website or app for them.

## Finding a tool

- **Search:** press `/` or click at the top and type a few letters, for example `pdf`, `qr` or `sha`.
  Only the matching tools stay. A typo is fine (`hiec` finds HEIC), but exact matches come first.
- **Favourites:** click the star on a tool (or next to the title when it is open). Your favourites
  then show at the top. Click again to remove it.
- **Recently used:** the last six tools you opened show below your favourites.

Your browser remembers favourites and recent tools. On another device or in a private window the
list is empty.

## What stays where?

Most tools (text, data, security, numbers, network) work entirely in your browser: what you type
does not go to the server. The server only does the heavy work: PDF tools, converting, translating
and the QR code. Your file then stays on your own platform and goes nowhere else.

## Choosing files

A tool that needs a file accepts it in three ways:

1. **Button:** pick a file on your computer or phone.
2. **Drag:** drag one or more files onto the box.
3. **Paste:** copy an image (for example a screenshot) and press Ctrl+V.

In the PDF tools you can also pick files from **Files**. You can download the result or save it
straight to Files, next to the original.

## The groups

| Group | Examples |
|-------|----------|
| Convert | images (HEIC to JPG, make smaller, exact size or a target size in KB, crop, black and white, sepia, invert colours, brightness and contrast, text or logo on top, remove location, shift the capture date), photo information (camera, date, place), favicon package for a website, collage, animated GIF from several photos, documents (Word to PDF and back), a saved e-mail (.eml) to PDF |
| PDF | merge (also interleaved, for double-sided scanning), insert pages, split (also per bookmark, with the title in the file name), pick or rotate pages (with small previews), compress, to images, extract images, logo or image on top, add a signature (draw with mouse or finger), watermark, page numbers, text recognition (OCR), crop, 2 to 9 per sheet or as a booklet, remove or insert blank pages (also pad to a multiple of four), flatten a form, redact (search words, or draw boxes on the page), wipe metadata, PDF info, compare two PDFs (the text, or as an image), auto-rotate pages, deskew a scan, fill in or unlock a form, text or a QR code on a page, cut pages into parts, rename after the title, remove signatures or attachments |
| Text | text from an image (OCR), numeronym, hide text, inspect characters (Unicode), compare lists, translate (also subtitles), text diff, count text, sort lines, letter case, NATO alphabet |
| Data and formats | JSON, compare JSON, format SQL, Markdown to HTML, CSV to JSON, JSON to YAML, TOML, XML, Base64, URL encode, MIME types |
| Security | create a password, password strength, hash, QR code (also for Wi-Fi), barcode (Code 128, EAN-13), both also as PNG, TOTP codes, read a JWT, UUID |
| Numbers, time and colour | calculator, percentage, check an IBAN, units, dates and week numbers, cron, timestamp, colour, colour contrast (WCAG), colours from an image |
| Network and system | IPv4 subnet, IPv6, MAC addresses, read a user agent, key codes, chmod, HTTP status codes, docker run to compose |

**Shortcuts** are links to other services your administrator added.

## Good to know

- **Picking, removing or rotating pages:** below the options are small previews of the pages. The
  range also accepts **even** or **odd** (for example rotate only the odd pages). Click a preview to
  put its number in the range, or (when rotating) to turn that one page a quarter turn.
- **Reordering pages:** in Pick pages click **Reorder by dragging** and drag the pages into the
  right order (or use the arrows). The cross drops a page.
- **Redact:** type words that must go, or drag a box over the page preview. Without a mouse, fill in
  left, top, width and height and click **Add box**.
- **Collage:** put the images in the right order in the list with the arrows.
- **Own preset:** in Convert images click **Save current settings as a preset**, give a name and
  click **Save**. The name then shows with the quick choices at the top (in this browser; the cross
  removes it).
- **Make faces or a licence plate unrecognisable:** in Convert images use **Blur** or **Pixelate**
  (as a percentage of the short side; 3 to 5 is usually enough). It applies to the whole photo: crop
  first if only one part must go.
- **Watermark across the whole photo:** type the text at **Text on top** and choose **Repeated across
  the whole photo** at **Position**: the text is then slanted and repeated, hard to cut away.
- **Back-and-forth animation:** choose **Back and forth** (like a boomerang) or **Reverse** at
  **Playback order**.
- **Split a PDF per bookmark:** choose **Per bookmark** in Split; each part gets the title of its
  bookmark in the name.
- **Remove a white background (logo):** in Convert images tick **Make one colour transparent**, pick
  the colour and a small tolerance (5 to 15 %), and choose PNG or WebP as format.
- **Dull or with a colour cast?** Tick **Auto enhance**: contrast and colours are corrected per photo.
- **An even smaller scan:** tick **In greyscale** in Make a PDF smaller.
- **Colour depth:** Photo information also shows the bits per channel and whether there is
  transparency.
- **"A bit busy"** is rare now: a tool that has to wait for another one of yours retries by itself
  after a moment.
- **Crooked photo:** in Convert images use **Straighten** in degrees (plus is clockwise). The edges
  are cropped so no empty corners appear.
- **Look first:** the **Preview** button next to Convert shows the first image small, with all
  settings, without saving anything.
- **Collage with rounded corners or a caption:** fill in **Rounded corners** (in percent) and type a
  **Caption**; it goes in a strip at the bottom.
- **Favicon for Android:** the package now also has a maskable icon; Android crops it round or as a
  drop without cutting anything off your logo.
- **Warmer or cooler:** in Convert images use **Colour temperature** (plus is warmer and yellower,
  minus is cooler and bluer).
- **Smaller GIF:** in Animation set **Number of colours** lower (e.g. 32); WebP is usually smaller
  still. A collage can now also be **WebP**.
- **Keep the text from a photo:** after Text recognition there is a **Download as .txt** button.
- **Print size:** Photo information shows the resolution (dpi) and how large the photo prints at
  it, when the file contains it.
- **Dull or too bright colours:** in Convert images use **Saturation** (0 is black and white, 100
  stays the same, higher is brighter). **Reduce noise** (1 to 3) removes grain from a dark photo, and
  **Vignette** darkens the corners so the eye goes to the centre.
- **Soft transitions:** in Animation **Crossfade** (1 to 5 in-between frames) blends each frame into
  the next instead of jumping.
- **Make one colour stand out:** in Convert images use **Keep one colour**: pick the colour (e.g. the
  red of a coat) and the rest of the photo turns black and white.
- **Effects:** **Effect** gives emboss, contour, edges or a pencil sketch. **Posterize** makes flat
  colours like a poster, and **Gamma** above 100 lightens dark shadows without blowing out the sky.
- **Printing a booklet:** in **Per sheet or booklet** choose 2 per sheet and tick **As booklet**.
  Print double-sided (flip on the short edge), fold the stack in half and staple it. 6 or 9 per
  sheet is now possible too.
- **Even page count:** **Insert blank pages** can pad at the end to an even number or a multiple of
  four.
- **Date in a stamp:** in page numbers or a watermark `{date}` becomes today's date.
- **Colour profile:** Photo information shows the colour profile (e.g. sRGB or Display P3).
- **Picked from Files?** Then collage, animation and favicon package can also **Save to Files**
  straight away, next to the original.
- **A smaller PDF that stays searchable:** Make a PDF smaller now shrinks the images and leaves
  the text alone (**Shrink the images (text stays text)**), so a scan with text recognition stays
  searchable. **Every page as one image** is still there for drawings, and with **At most** you
  say how big the file may be.
- **A stack of documents in one scan:** put a white sheet between them and choose **At every blank
  page (divider sheet)** in Split. **In a number of equal parts** cuts a PDF in, say, three.
- **Pages on their side or upside down:** **Auto-rotate pages** puts them upright, scans too.
  **Deskew a scan** turns a scan that went in askew back by a few degrees, without making it
  blurry.
- **Ready-made orders:** in Pick pages choose at **Order** for example **Back to front** or
  **Without the first page**; **Every page several times** makes copies.
- **Every second page:** a range also takes a formula: `2n` is every second page, `2n-1` the odd
  ones, `3n+1` pages 4, 7, 10 and so on.
- **Filling in a form:** **Fill in a form** shows the fields of the PDF; tick the box to fix them
  afterwards. For a form without fields use **Text on a page**: click where the text goes and
  type. **Unlock a form** makes read-only fields fillable again.
- **A signature without drawing:** in Sign choose **Or type your name** and pick a handwriting.
- **Cropping:** **Remove the white edge automatically**, or drag a box around what has to stay.
- **A poster over several sheets, or a scan of two pages side by side:** **Cut pages into parts**.
- **Comparing as an image:** in Compare PDFs choose **As you see them (image)**: you get a PDF with
  what went in red and what is new in green.
- **Redacting more precisely:** **Whole words only**, **Regular expressions** (for example for a
  national number), whole pages, and the colour of the box.
- **Page numbers and watermark:** colour, font, bold, leading zeros and the file name
  (`{filename}`); a watermark can be slanted or go **Repeat over the whole page**.
- **Comic books:** Images to PDF also takes a comic book (CBZ, CBR, CB7, CBT); PDF to images can
  give a **Comic book (CBZ)**, or **One TIFF with all pages**.
- **QR code on a page:** **Add a QR code** puts a link or text as a QR code on the pages.
- **A proper file name:** **Rename after the title** gives the PDF the name of the title on its
  first page.
- **Sharing a sequence:** **Export sequence** saves a PDF sequence as a small file; **Import a
  sequence** reads it in again, also on another server.
- **An e-mail as PDF:** save the mail as `.eml` in your mail program and open it in **E-books and
  documents**; choose **PDF (print)**. Images on the internet are not fetched.

## From Files

On an image in **Files** choose **Recognise text…** (right-click or the three dots) to pull out the
text, or **Photo information…** for camera, date and place. With one image there is also **Favicon
package…**, with 2 to 20 images **Collage…**. PDFs, images and documents also have **PDF tools…**,
**Convert…** and **Convert documents…**.

## Archives

Zip, 7z, rar and tar are extracted in **Files**: right-click (or the three dots) the archive and
choose **Extract** (into a new folder next to it) or **Extract to…** (you pick the folder). If the
archive holds only one folder at the top, that folder goes straight into the chosen folder, without
an extra folder around it.

To pack: select files or folders and then **Pack as zip**, or **Pack as…** for your own name. The
extension of that name picks the format: `.zip`, `.7z`, `.tar` or `.tar.gz`. Creating a rar is not
possible (that format is not free).

## When something fails

- **"A bit busy; try again shortly":** you already have a heavy job running (PDF, convert or
  archive), or the server is busy with two others. Wait until it is done.
- **Text recognition (PDF or image) does not work:** the media worker must be on, with OCR. Ask your
  administrator.
- **Translating does not work:** the administrator sets up the translation service under Tools →
  Translate → Settings.
- **Converting documents does not work:** office must be on for that.
