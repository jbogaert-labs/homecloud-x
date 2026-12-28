"""Het werk van de PDF-tools (Stirling-achtig), in een eigen proces: een kapotte of kwaadaardige
PDF kan zo hooguit dit proces laten crashen, niet de server (zoals render.py).

    python -m app.pdftools.work < verzoek.json > antwoord.json

Verzoek: {"op", "sources": [pad, ...], "out": map, "opts": {...}, "memory_mb"}.
Antwoord: {"files": [{"path", "suffix"}]} of {"error": code} met een code uit ERRORS. Een
onverwachte fout eindigt met een exitcode en de melding op stderr.

Alleen pypdfium2 en Pillow (allebei al in de app voor de previews); geen ghostscript of qpdf. Dit
proces start zelf geen programma's (ook niet voor OCR: dat doet alleen de mediaworker).

Bewerkingen (opts tussen haakjes):
- merge: alle bronnen achter elkaar (PDF's en afbeeldingen door elkaar mag);
- pages (spec): alleen deze pagina's in deze volgorde, bijv. "3,1-2,5-" (ook om pagina's weg te
  halen of te herschikken; "-" achteraan = tot het einde; "r" = omgekeerd);
- remove (spec): deze pagina's weg;
- split (mode "each" | "ranges" | "every" | "bookmarks", spec, n, level): een PDF per pagina,
  per bereik, per n of per bladwijzer;
- rotate (angle 90/180/270, spec of leeg = alle);
- images (size "a4" | "letter" | "fit", margin mm, landscape): afbeeldingen naar één PDF;
- to_images (format "png" | "jpg", dpi, spec): elke pagina als afbeelding;
- compress (dpi, quality): elke pagina als JPEG opnieuw (tekst wordt beeld, niet meer te
  selecteren; groot verschil bij scans en foto's);
- unlock (password): het wachtwoord eraf;
- stamp (kind "numbers" | "text", text, position, size, opacity, start, spec): paginanummers
  ("{n}" en "{total}" in de tekst) of een watermerk;
- text: de tekst eruit als .txt;
- crop (top, right, bottom, left in mm, spec): marges eraf (snijden);
- nup (n 2 | 4, size): 2 of 4 pagina's per vel;
- scale (size "a4" | "letter", landscape): elke pagina geschaald naar dat formaat;
- blank (level %): (bijna) lege pagina's weg, bijv. de achterkanten van een scan;
- add_blank (spec, count 1..10): na deze pagina's (leeg = na elke) zoveel lege pagina's, even
  groot als de pagina ervoor;
- ocr (layers): een onzichtbare tekstlaag over gescande pagina's, zodat je kunt zoeken en
  kopiëren; het beeld blijft zoals het was. De woorden komen van de mediaworker (de router);
- extract_images: de afbeeldingen eruit (JPEG blijft JPEG);
- flatten: formuliervelden en opmerkingen vast in de pagina (niet meer te wijzigen);
- strip_meta: de metadata eraf (titel, auteur, programma, datums, XMP);
- redact (find, match_case, boxes, dpi): weglakken; de pagina's met iets zwarts worden een beeld,
  zodat de tekst eronder echt weg is;
- add_image (position, width mm, margin mm, opacity, spec): een afbeelding (logo, handtekening)
  op de pagina's; de tweede bron is de afbeelding (welke PDF is, ziet het werk zelf);
- info: aantal pagina's en of er een wachtwoord op zit (voor de web-app);
- protect, metadata, repair, sanitize, remove_annots, overlay, single_page, split_size: met
  pikepdf, zie pike.py;
- inspect: alles over de PDF als JSON (metadata, versie, pagina's en maten, lettertypen,
  beveiliging, formulier, handtekeningen, bijlagen, inhoudsopgave), zonder bestand.
"""

from __future__ import annotations

import json
import math
import re
import resource
import shutil
import sys
import time
from pathlib import Path

MAX_PAGES = 2000
MAX_DPI = 300
ERRORS = (
    "pdf_unreadable",
    "pdf_password",
    "pdf_pages",
    "pdf_too_many",
    "pdf_image",
    "pdf_ocr",
    "pdf_no_images",
    "pdf_no_bookmarks",
    "pdf_no_attachments",
    "pdf_no_text",
    "pdf_redact_none",
    "pdf_redact_many",
    "pdf_redact_pattern",
    "pdf_no_form",
    "pdf_no_signatures",
    "pdf_no_title",
    "pdf_qr_long",
)
MM = 72 / 25.4
A4 = (595.28, 841.89)
LETTER = (612.0, 792.0)
# The paper sizes of Scale, Per sheet and Images to PDF, in points (upright)
PAPER = {
    "a0": (2383.94, 3370.39),
    "a1": (1683.78, 2383.94),
    "a2": (1190.55, 1683.78),
    "a3": (841.89, 1190.55),
    "a4": A4,
    "a5": (419.53, 595.28),
    "a6": (297.64, 419.53),
    "letter": LETTER,
    "legal": (612.0, 1008.0),
}


class Fail(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- paginabereiken ---


# A formula for pages, as in Stirling-PDF: "2n" (2, 4, ...), "2n-1" (1, 3, ...), "3n+1" (4, 7, ...)
# or "1+3n"; n counts from 1
FORMULA = re.compile(r"^(?:(\d{1,5})\+)?(\d{0,4})n([+-]\d{1,5})?$")


def parse_spec(spec: str | None, count: int) -> list[int]:
    """ "1-3,5,7-" (vanaf 1, volgorde blijft, dubbel mag) naar indexen vanaf 0. Leeg = alle.
    "r" of "-r" achter een bereik keert het om ("5-1" kan ook). "even" en "oneven" (of "odd")
    zijn de even of oneven pagina's; a formula such as "3n" or "2n-1" gives every page a*n+b
    (n = 1, 2, 3, ...) that exists. Buiten het document: Fail."""
    spec = (spec or "").replace(" ", "")
    if not spec:
        return list(range(count))
    out: list[int] = []
    for part in spec.split(","):
        if not part:
            continue
        formula = FORMULA.match(part.lower())
        if formula:
            a = int(formula.group(2) or 1)
            b = int(formula.group(1) or 0) + int(formula.group(3) or 0)
            if a < 1:
                raise Fail("pdf_pages")
            out.extend(a * n + b - 1 for n in range(1, count + 1) if 1 <= a * n + b <= count)
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if part in ("r", "rev"):
            out.extend(reversed(range(count)))
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if part.lower() == "even":
            out.extend(range(1, count, 2))  # pagina 2, 4, ... (vanaf 0: 1, 3, ...)
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if part.lower() in ("oneven", "odd"):
            out.extend(range(0, count, 2))
            if len(out) > MAX_PAGES:
                raise Fail("pdf_pages")
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else count
            step = 1 if end >= start else -1
            pages = range(start, end + step, step)
        else:
            pages = range(int(part), int(part) + 1)
        if not (1 <= pages[0] <= count and 1 <= pages[-1] <= count):
            raise Fail("pdf_pages")
        out.extend(p - 1 for p in pages)
        # Na elk stuk: "r,r,r,..." of "1-2000,1-2000,..." mag het geheugen niet vullen
        if len(out) > MAX_PAGES:
            raise Fail("pdf_pages")
    if not out or len(out) > MAX_PAGES:
        raise Fail("pdf_pages")
    return out


def _ranges(spec: str, count: int) -> list[list[int]]:
    groups = [parse_spec(part, count) for part in spec.replace(" ", "").split(",") if part]
    if not groups:
        raise Fail("pdf_pages")
    return groups


# --- openen en bewaren ---


def _open(path: str, password: str | None = None):
    import pypdfium2 as pdfium

    if password and not isinstance(password, str):
        raise ValueError("password")  # een getal of lijst liet pdfium vallen (punt 85)
    try:
        doc = pdfium.PdfDocument(path, password=password or None)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise Fail("pdf_password") from None
        raise Fail("pdf_unreadable") from None
    if len(doc) > MAX_PAGES:
        doc.close()
        raise Fail("pdf_too_many")
    return doc


MAX_RENDER_PIXELS = 60_000_000  # A1 op 300 dpi; groter wordt kleiner getekend
MAX_RENDER_SIDE = 20_000


def _scale_for(page, scale: float) -> float:
    """De schaal, verkleind zodat de tekening onder MAX_RENDER_PIXELS en MAX_RENDER_SIDE blijft
    (een PDF kan een pagina van 5 m breed of 1 pt hoog hebben: dan niet de werker laten vallen)."""
    w, h = page.get_size()
    w, h = max(w, 1.0), max(h, 1.0)
    limit = min((MAX_RENDER_PIXELS / (w * h)) ** 0.5, MAX_RENDER_SIDE / max(w, h))
    return max(min(scale, limit), 1e-3)


def _render(page, scale: float, **kw):
    """page.render met de pixelgrens; geeft (bitmap, de echte schaal)."""
    real = _scale_for(page, scale)
    return page.render(scale=real, **kw), real


def _is_pdf(path: str) -> bool:
    with open(path, "rb") as f:
        return b"%PDF-" in f.read(1024)


def _save(doc, out: Path, flags: int = 0) -> None:
    with open(out, "wb") as f:
        doc.save(f, flags=flags)


def _new():
    import pypdfium2 as pdfium

    return pdfium.PdfDocument.new()


def _open_image(path: str):
    """An image as Pillow reads it, turned upright (EXIF). HEIC and HEIF (the photos of an iPhone)
    go through pillow-heif, as in Convert images."""
    from PIL import Image, ImageOps

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        img = ImageOps.exif_transpose(Image.open(path))
        img.load()
    except Exception:  # noqa: BLE001 - alles wat Pillow niet leest
        raise Fail("pdf_image") from None
    return img


def _image_page(dest, path: str, size: str = "fit", margin_mm: float = 0, landscape: bool = False):
    """Eén afbeelding als pagina achteraan in dest. fit: de pagina is de afbeelding (72 dpi);
    a4/letter: de afbeelding gecentreerd binnen de marge, staand of liggend."""
    from PIL import Image

    img = _open_image(path)
    if img.mode not in ("RGB", "L"):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", img.size, "white")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    if size == "fit":
        _pil_page(dest, img, 72.0, 90)
        return
    pw, ph = PAPER[size]
    if landscape:
        pw, ph = ph, pw
    w, h = img.size
    m = margin_mm * 72 / 25.4
    # Zoveel dpi dat de afbeelding net binnen de marge past; dan op een wit canvas van de pagina
    dpi = max(w / max(1.0, (pw - 2 * m)) * 72, h / max(1.0, (ph - 2 * m)) * 72)
    cw, ch = round(pw / 72 * dpi), round(ph / 72 * dpi)
    canvas = Image.new("RGB", (cw, ch), "white")
    canvas.paste(img.convert("RGB"), ((cw - w) // 2, (ch - h) // 2))
    _pil_page(dest, canvas, dpi, 90)


# --- de bewerkingen ---


def op_merge(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    if opts.get("interleave"):
        return _interleave(sources, out, opts)
    dest = _new()
    starts = []
    for path in sources:
        starts.append(len(dest))
        if _is_pdf(path):
            src = _open(path, opts.get("password"))
            dest.import_pages(src)
            src.close()
        else:
            _image_page(dest, path)
        if len(dest) > MAX_PAGES:
            raise Fail("pdf_too_many")
    target = out / "out.pdf"
    _save(dest, target)
    if opts.get("toc") is True:
        # A bookmark per source, with its name: the table of contents of the merged PDF
        from app.pdftools import pike

        dest.close()
        names = opts.get("names") if isinstance(opts.get("names"), list) else []
        titles = [
            _title(str(names[k]).rsplit(".", 1)[0]) if k < len(names) else ""
            for k in range(len(sources))
        ]
        pike.add_outline(target, [(t or f"{k + 1}", start) for k, (t, start) in
                                  enumerate(zip(titles, starts, strict=True))])  # fmt: skip
    return [(target, "")]


def _interleave(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Dubbelzijdig gescand: de eerste PDF heeft de voorkanten, de tweede de achterkanten
    (`reverse`, standaard aan: van achter naar voor gescand). Om en om; wat over is, komt
    achteraan."""
    reverse = opts.get("reverse", True)
    if len(sources) != 2 or not isinstance(reverse, bool) or not all(map(_is_pdf, sources)):
        raise ValueError("interleave")
    fronts = _open(sources[0], opts.get("password"))
    backs = _open(sources[1], opts.get("password"))
    if len(fronts) + len(backs) > MAX_PAGES:
        raise Fail("pdf_too_many")
    back_order = list(range(len(backs)))
    if reverse:
        back_order.reverse()
    dest = _new()
    for i in range(max(len(fronts), len(backs))):
        if i < len(fronts):
            dest.import_pages(fronts, [i])
        if i < len(back_order):
            dest.import_pages(backs, [back_order[i]])
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_add_blank(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    multiple = opts.get("to_multiple")
    if multiple is not None:
        # Achteraan aanvullen tot een veelvoud van 2 of 4 (dubbelzijdig, boekje; punt 169)
        if multiple not in (2, 4) or type(multiple) is not int:
            raise ValueError("to_multiple")
        extra = -len(src) % multiple
        dest = _new()
        dest.import_pages(src)
        width, height = src[len(src) - 1].get_size()
        for _ in range(extra):
            dest.new_page(width, height)
        target = out / "out.pdf"
        _save(dest, target)
        return [(target, f"+{extra}")]
    count = opts.get("count", 1)
    if type(count) is not int or not 1 <= count <= 10:
        raise ValueError("count")
    after = set(parse_spec(opts.get("spec"), len(src)))
    if len(src) + len(after) * count > MAX_PAGES:
        raise Fail("pdf_too_many")
    dest = _new()
    for i in range(len(src)):
        dest.import_pages(src, [i])
        if i in after:
            width, height = src[i].get_size()
            for _ in range(count):
                dest.new_page(width, height)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_insert(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """De pagina's van de tweede PDF (spec, leeg = alle) in de eerste, na pagina `after` (0 =
    vooraan; groter dan het document = achteraan). Een wachtwoord geldt voor de eerste."""
    if len(sources) != 2 or not all(_is_pdf(p) for p in sources):
        raise ValueError("bronnen")
    dest = _open(sources[0], opts.get("password"))
    src = _open(sources[1])
    after = max(0, min(len(dest), int(opts.get("after", len(dest)))))
    pages = parse_spec(opts.get("spec"), len(src))
    if len(dest) + len(pages) > MAX_PAGES:
        raise Fail("pdf_too_many")
    dest.import_pages(src, pages, after)
    src.close()
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


MAX_COPIES = 10


def page_order(order: str, count: int, copies: int = 2) -> list[int]:
    """A ready-made order of the pages (indexes from 0), for a document of any length:
    - reverse: from the last to the first;
    - duplex: a stack scanned on one side and then, turned over, on the other: the fronts in
      order, then the backs from the last to the first; they are put together again;
    - interleave: the same with the backs in order too (first half and second half in turns);
    - odd_even: the odd pages first, then the even ones;
    - remove_first, remove_last, remove_first_last: without that page (or both);
    - duplicate: every page `copies` times after each other."""
    half = -(-count // 2)
    if order == "reverse":
        pages = list(reversed(range(count)))
    elif order in ("duplex", "interleave"):
        pages = []
        for i in range(half):
            pages.append(i)
            back = count - 1 - i if order == "duplex" else half + i
            if half <= back < count:
                pages.append(back)
    elif order == "odd_even":
        pages = [*range(0, count, 2), *range(1, count, 2)]
    elif order == "remove_first":
        pages = list(range(1, count))
    elif order == "remove_last":
        pages = list(range(count - 1))
    elif order == "remove_first_last":
        pages = list(range(1, count - 1))
    elif order == "duplicate":
        if not 2 <= copies <= MAX_COPIES:
            raise ValueError("copies")
        pages = [i for i in range(count) for _ in range(copies)]
    else:
        raise ValueError("order")
    if not pages or len(pages) > MAX_PAGES:
        raise Fail("pdf_pages")
    return pages


def op_pages(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """The pages of `spec` in that order, or a ready-made `order` (page_order)."""
    src = _open(sources[0], opts.get("password"))
    if opts.get("order") not in (None, "", "custom"):
        order = page_order(str(opts["order"]), len(src), int(opts.get("copies", 2)))
    else:
        order = parse_spec(opts.get("spec"), len(src))
    dest = _new()
    dest.import_pages(src, order)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_remove(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    gone = set(parse_spec(opts.get("spec") or "0", len(src)) if opts.get("spec") else [])
    keep = [i for i in range(len(src)) if i not in gone]
    if not keep:
        raise Fail("pdf_pages")
    for i in sorted(gone, reverse=True):
        src.del_page(i)
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


MAX_TITLE = 80


def _title(text: str) -> str:
    """Een bladwijzer als stuk van een bestandsnaam: zonder stuurtekens en / \\ : * ? " < > |."""
    text = "".join(" " if ord(c) < 32 or c in '/\\:*?"<>|' else c for c in text)
    return " ".join(text.split())[:MAX_TITLE].strip()


def bookmark_groups(src, level: int = 1) -> list[tuple[list[int], str]]:
    """Per bladwijzer op `level` (1 = bovenste) de pagina's tot de volgende, met de titel.
    Pagina's vóór de eerste bladwijzer vormen een eigen deel zonder titel. Bladwijzers zonder
    geldige pagina tellen niet; twee op dezelfde pagina: de eerste wint."""
    count = len(src)
    marks: dict[int, str] = {}
    for bm in src.get_toc(max_depth=level):
        if bm.level != level - 1:
            continue
        dest = bm.get_dest()
        index = dest.get_index() if dest is not None else None
        if index is None or not 0 <= index < count or index in marks:
            continue
        marks[index] = _title(bm.get_title() or "")
    if not marks:
        raise Fail("pdf_no_bookmarks")
    starts = sorted(marks)
    if starts[0] > 0:
        starts.insert(0, 0)
        marks[0] = ""
    ends = [*starts[1:], count]
    return [(list(range(a, b)), marks[a]) for a, b in zip(starts, ends, strict=True)]


def op_split(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    count = len(src)
    mode = opts.get("mode", "each")
    titles: list[str] = []
    if mode == "bookmarks":
        level = int(opts.get("level", 1))
        if not 1 <= level <= 3:
            raise ValueError("level")
        parts = bookmark_groups(src, level)
        groups = [g for g, _ in parts]
        titles = [t for _, t in parts]
    elif mode == "ranges":
        groups = _ranges(opts.get("spec", ""), count)
    elif mode == "parts":
        # A fixed number of files, as equal as the pages allow (the first ones get the rest)
        parts_n = int(opts.get("n", 2))
        if not 2 <= parts_n <= 100:
            raise ValueError("n")
        parts_n = min(parts_n, count)
        size, rest = divmod(count, parts_n)
        groups, at = [], 0
        for k in range(parts_n):
            end = at + size + (1 if k < rest else 0)
            groups.append(list(range(at, end)))
            at = end
    elif mode == "blank":
        # A blank page is a divider sheet (as between the documents of one scan): it starts a
        # new file and is left out itself
        level = _blank_level(opts)
        ignore_text = opts.get("ignore_text") is True
        groups, run = [], []
        for i in range(count):
            page = src[i]
            blank = is_blank(page, level, ignore_text)
            page.close()
            if not blank:
                run.append(i)
            elif run:
                groups.append(run)
                run = []
        if run:
            groups.append(run)
        if not groups:
            raise Fail("pdf_pages")
    else:
        n = 1 if mode == "each" else max(1, int(opts.get("n", 1)))
        groups = [list(range(i, min(i + n, count))) for i in range(0, count, n)]
    files = []
    for k, group in enumerate(groups, 1):
        dest = _new()
        dest.import_pages(src, group)
        target = out / f"deel-{k}.pdf"
        _save(dest, target)
        dest.close()
        first, last = group[0] + 1, group[-1] + 1
        pages = f"p{first}" if first == last else f"p{first}-{last}"
        title = titles[k - 1] if titles else ""
        files.append((target, f"{k:02d} {title}" if title else pages))
    return files


def op_rotate(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Draaien: `angle` voor de pagina's in `spec`, of per pagina met `pages` ({"3": 90, ...},
    paginanummers vanaf 1; 0 laat een pagina staan). With `auto` an empty `pages` is fine:
    nothing had to turn."""
    src = _open(sources[0], opts.get("password"))
    per_page = opts.get("pages")
    if per_page is not None:
        if not isinstance(per_page, dict) or len(per_page) > MAX_PAGES:
            raise ValueError("pages")
        turns = {}
        for key, value in per_page.items():
            i, angle = int(key) - 1, int(value)
            if not 0 <= i < len(src) or angle not in (0, 90, 180, 270):
                raise ValueError("pagina")
            if angle:
                turns[i] = angle
        if not turns and opts.get("auto") is not True:
            raise ValueError("niets")
    else:
        angle = int(opts.get("angle", 90))
        if angle not in (90, 180, 270):
            raise ValueError("hoek")
        turns = {i: angle for i in set(parse_spec(opts.get("spec"), len(src)))}
    for i, angle in sorted(turns.items()):
        page = src[i]
        page.set_rotation((page.get_rotation() + angle) % 360)
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    # auto (Straighten pages): the route found the turns itself; say how many pages turned
    return [(target, f"{len(turns)} rechtgezet" if opts.get("auto") is True else "")]


MAX_COMIC_BYTES = 1024 * 1024 * 1024
COMIC_IMAGES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif")


def _archive(path: str) -> str | None:
    """Is this source an archive (a comic book)? "zip" (CBZ), "other" (CBR, CB7 or CBT: rar, 7z
    or tar) or None (an image)."""
    with open(path, "rb") as f:
        head = f.read(265)
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith((b"Rar!\x1a\x07", b"7z\xbc\xaf\x27\x1c")) or head[257:262] == b"ustar":
        return "other"
    return None


def _natural(name: str) -> list:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def _other_comic(path: str, place: Path, room: int) -> list[str]:
    """CBR, CB7 and CBT: unpacked by the archive reader of the app (libarchive), which never
    writes a name from the archive to the disk."""
    from app import archive_work

    try:
        members = archive_work.unpack(Path(path), place, MAX_COMIC_BYTES)
    except archive_work.Fail:
        raise Fail("pdf_image") from None
    images = [
        m
        for m in members
        if m.tmp is not None
        and m.parts[-1].lower().endswith(COMIC_IMAGES)
        and not m.parts[-1].startswith(".")
    ]
    if not images:
        raise Fail("pdf_image")
    if len(images) > room:
        raise Fail("pdf_too_many")
    return [str(m.tmp) for m in sorted(images, key=lambda m: _natural("/".join(m.parts)))]


def _comic_pages(path: str, out: Path, room: int, kind: str = "zip") -> list[str]:
    """The images of a comic book archive (CBZ: a zip of images; CBR, CB7 and CBT too), in the
    order of their names as a reader sorts them (page 2 before page 10). Unpacked next to the
    result; not more than `room` images and MAX_COMIC_BYTES together, so a zip bomb stops here."""
    import zipfile

    key = _natural
    place = out / f"comic{len(list(out.glob('comic*')))}"
    place.mkdir()
    if kind != "zip":
        return _other_comic(path, place, room)
    pages: list[str] = []
    try:
        with zipfile.ZipFile(path) as z:
            members = [
                m
                for m in z.infolist()
                if not m.is_dir()
                and m.filename.lower().endswith(COMIC_IMAGES)
                and not m.filename.rsplit("/", 1)[-1].startswith(".")
            ]
            if not members:
                raise Fail("pdf_image")
            if len(members) > room:
                raise Fail("pdf_too_many")
            if sum(m.file_size for m in members) > MAX_COMIC_BYTES:
                raise Fail("pdf_image")
            for m in sorted(members, key=lambda m: key(m.filename)):
                target = place / f"{len(list(place.iterdir()))}"
                left = MAX_COMIC_BYTES
                with z.open(m) as src, open(target, "wb") as dst:
                    while chunk := src.read(1024 * 1024):
                        left -= len(chunk)
                        if left < 0:
                            raise Fail("pdf_image")
                        dst.write(chunk)
                pages.append(str(target))
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise Fail("pdf_image") from None
    return pages


def op_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Images to PDF, a page per image. A source that is an archive (a comic book: CBZ, CBR, CB7
    or CBT) gives a page per image in it."""
    dest = _new()
    size = opts.get("size", "a4")
    if size != "fit" and size not in PAPER:
        raise ValueError("formaat")
    margin = max(0.0, min(50.0, float(opts.get("margin", 10))))
    for path in sources:
        kind = _archive(path)
        images = _comic_pages(path, out, MAX_PAGES - len(dest), kind) if kind else [path]
        for image in images:
            _image_page(dest, image, size, margin, bool(opts.get("landscape")))
            if len(dest) > MAX_PAGES:
                raise Fail("pdf_too_many")
        if kind:
            for folder in out.glob("comic*"):
                shutil.rmtree(folder, ignore_errors=True)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


IMAGE_FORMATS = {
    "png": ("PNG", {"optimize": True}),
    "jpg": ("JPEG", {"quality": 88, "optimize": True}),
    "webp": ("WEBP", {"quality": 85}),
    "tiff": ("TIFF", {"compression": "tiff_lzw"}),
    "gif": ("GIF", {}),
    "bmp": ("BMP", {}),
}
IMAGE_PAGES = 500


def _page_image(page, dpi: float, color: str):
    """The page as an image: in colour, grey, or black and white (1 bit)."""
    img = _render(page, dpi / 72)[0].to_pil()
    if color == "gray":
        return img.convert("L")
    if color == "bw":
        return img.convert("L").point(lambda v: 255 if v >= 160 else 0).convert("1")
    return img.convert("RGB")


def op_to_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Each page as an image (`format`: png, jpg, webp, tiff, gif or bmp; `color`: color, gray
    or bw). `one` gives a single file: a TIFF with all pages (`format` tiff) or a comic book
    (`archive`: cbz, a zip of the images in order)."""
    import zipfile

    fmt = opts.get("format", "png")
    if fmt not in IMAGE_FORMATS:
        fmt = "png"  # an unknown format was always PNG
    color = opts.get("color", "color")
    if color not in ("color", "gray", "bw"):
        raise ValueError("color")
    archive = opts.get("archive")
    if archive not in (None, "", "cbz"):
        raise ValueError("archive")
    one = opts.get("one") is True and fmt == "tiff" and not archive
    dpi = max(36, min(MAX_DPI, int(opts.get("dpi", 150))))
    kind, params = IMAGE_FORMATS[fmt]
    if fmt == "tiff" and color == "bw":
        params = {"compression": "group4"}
    src = _open(sources[0], opts.get("password"))
    order = parse_spec(opts.get("spec"), len(src))[:IMAGE_PAGES]
    if one:
        from PIL import TiffImagePlugin

        class Writer(TiffImagePlugin.AppendingTiffWriter):
            def close(self) -> None:  # closing twice (with, then the collector) is no error
                if not self.f.closed:
                    super().close()

        target = out / "out.tiff"
        with Writer(str(target), new=True) as tiff:
            for i in order:
                page = src[i]
                _page_image(page, dpi, color).save(tiff, "TIFF", dpi=(dpi, dpi), **params)
                tiff.newFrame()
                page.close()
        return [(target, "")]
    files = []
    digits = len(str(len(src)))
    for i in order:
        page = src[i]
        img = _page_image(page, dpi, color)
        page.close()
        if fmt == "jpg" and img.mode == "1":
            img = img.convert("L")
        target = out / f"p{i + 1}.{fmt}"
        img.save(target, kind, **params)
        files.append((target, f"p{i + 1}"))
    if archive:
        # A comic book reader sorts by name: the page numbers with leading zeros
        target = out / "out.cbz"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
            for n, (path, _suffix) in enumerate(files, 1):
                z.write(path, f"{n:0{max(3, digits)}d}.{fmt}")
                path.unlink()
        return [(target, "")]
    return files


def _raster(source: str, target: Path, opts: dict, dpi: int, quality: int) -> None:
    gray = opts.get("gray") is True
    src = _open(source, opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        bitmap, scale = _render(page, dpi / 72)
        # Grijs (punt 117): één kanaal in plaats van drie, voor scans van tekst nog kleiner
        img = bitmap.to_pil().convert("L" if gray else "RGB")
        page.close()
        _pil_page(dest, img, scale * 72, quality)
    _save(dest, target)
    dest.close()
    src.close()


# From mild to strong (dpi, quality): the steps towards a target size
COMPRESS_STEPS = ((200, 85), (150, 75), (120, 65), (100, 55), (72, 45), (50, 35))


def op_compress(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Make the PDF smaller. `mode` images (the default) makes the images in the PDF smaller
    and leaves text, vectors and the layer of text recognition as they are (pike.shrink);
    `mode` pages turns every page into one image, which is smallest for drawings but loses
    the text. With `target_kb` the strength goes up step by step until the file fits; without
    it `dpi` and `quality` say how strong. Never bigger than the original."""
    mode = opts.get("mode", "images")
    if mode not in ("images", "pages"):
        raise ValueError("mode")
    dpi = max(50, min(MAX_DPI, int(opts.get("dpi", 120))))
    quality = max(20, min(95, int(opts.get("quality", 70))))
    target_kb = opts.get("target_kb")
    steps: tuple[tuple[int, int], ...] = ((dpi, quality),)
    if target_kb is not None:
        if isinstance(target_kb, bool) or not isinstance(target_kb, int | float) or target_kb <= 0:
            raise ValueError("target_kb")
        steps = COMPRESS_STEPS
    original = Path(sources[0]).stat().st_size
    target = out / "out.pdf"
    trial = out / "trial.pdf"
    best = None
    for step_dpi, step_quality in steps:
        if mode == "pages":
            _raster(sources[0], trial, opts, step_dpi, step_quality)
        else:
            from app.pdftools import pike

            try:
                pike.shrink(sources[0], trial, opts, step_dpi, step_quality)
            except Exception as e:
                if type(e).__name__ == "Fail" and not isinstance(e, Fail):
                    raise Fail(e.code) from None
                raise
        size = trial.stat().st_size
        if best is None or size < best:
            best = size
            trial.replace(target)
        if target_kb is not None and best <= target_kb * 1024:
            break
    trial.unlink(missing_ok=True)
    if best is None or best >= original:
        # Niet kleiner geworden (al een kleine tekst-PDF): het origineel teruggeven
        target.write_bytes(Path(sources[0]).read_bytes())
    return [(target, "")]


def op_recolor(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Kleuren aanpassen (Stirling "kleuren vervangen"): mode invert (negatief, bv. donker
    lezen), gray (grijs), bw (zwart-wit met drempel), sepia of contrast (hoog contrast);
    adjust (`brightness`, `contrast`, `saturation` and the channels `red`, `green` and `blue`
    in percent, 100 = as it is) or custom (two colours of your own: `ink` for what is dark,
    `paper` for what is light). De
    pagina's worden beelden (dpi), zoals bij Stirling; tekst selecteren kan daarna niet meer."""
    from PIL import ImageEnhance, ImageOps

    mode = opts.get("mode", "invert")
    if mode not in ("invert", "gray", "bw", "sepia", "contrast", "adjust", "custom"):
        raise ValueError("mode")
    dpi = max(50, min(MAX_DPI, int(opts.get("dpi", 150))))
    threshold = max(1, min(254, int(opts.get("threshold", 160))))
    levels = [
        max(0.0, min(300.0, float(opts.get(k, 100)))) / 100
        for k in ("brightness", "contrast", "saturation")
    ]
    channels = [
        max(0.0, min(300.0, float(opts.get(k, 100)))) / 100 for k in ("red", "green", "blue")
    ]
    ink_color, paper_color = _rgb(opts.get("ink"), (0, 0, 0)), _rgb(opts.get("paper"), (255,) * 3)
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        bitmap, scale = _render(page, dpi / 72)
        img = bitmap.to_pil().convert("RGB")
        page.close()
        if mode == "adjust" and channels != [1, 1, 1]:
            from PIL import Image

            bands = [
                band.point(lambda v, gain=gain: min(255, round(v * gain)))
                for band, gain in zip(img.split(), channels, strict=True)
            ]
            img = Image.merge("RGB", bands)
        if mode == "invert":
            img = ImageOps.invert(img)
        elif mode == "gray":
            img = img.convert("L")
        elif mode == "bw":
            img = img.convert("L").point(lambda v: 255 if v >= threshold else 0)
        elif mode == "sepia":
            img = ImageOps.colorize(img.convert("L"), "#2b1d0e", "#f5e6c8")
        elif mode == "adjust":
            tools = (ImageEnhance.Brightness, ImageEnhance.Contrast, ImageEnhance.Color)
            for tool, level in zip(tools, levels, strict=True):
                if level != 1:
                    img = tool(img).enhance(level)
        elif mode == "custom":
            img = ImageOps.colorize(img.convert("L"), ink_color, paper_color)
        else:
            img = ImageOps.autocontrast(img.convert("L"), cutoff=2)
        _pil_page(dest, img, scale * 72, 85)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_scan(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Laat de PDF eruitzien als een scan (Stirling "fake scan"): grijs of kleur, licht scheef,
    wat korrel en vervaging, een grijzige achtergrond. Willekeur met een vaste seed per pagina."""
    import random

    from PIL import Image, ImageFilter

    color = opts.get("color") is True
    dpi = max(72, min(MAX_DPI, int(opts.get("dpi", 150))))
    strength = opts.get("strength", "normaal")
    if strength not in ("licht", "normaal", "sterk"):
        raise ValueError("strength")
    k = {"licht": 0.5, "normaal": 1.0, "sterk": 2.0}[strength]
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        rnd = random.Random(i + 1)
        page = src[i]
        bitmap, scale = _render(page, dpi / 72)
        img = bitmap.to_pil().convert("RGB" if color else "L")
        page.close()
        angle = rnd.uniform(-0.8, 0.8) * k
        fill = (245, 243, 238) if color else 242
        img = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=fill)
        img = img.filter(ImageFilter.GaussianBlur(0.4 * k))
        noise = Image.effect_noise(img.size, 12 * k).convert(img.mode)
        img = Image.blend(img, noise, 0.06 * k)
        # Een iets grijzige, ongelijke achtergrond: de bovenkant iets lichter dan de onderkant
        shade = Image.linear_gradient("L").resize(img.size).point(lambda v: 255 - int(v / (12 / k)))
        if img.mode == "RGB":
            shade = shade.convert("RGB")
        img = Image.composite(img, Image.new(img.mode, img.size, 0), shade.convert("L"))
        _pil_page(dest, img, scale * 72, 70)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def _pil_page(dest, img, dpi: float, quality: int | None = None) -> None:
    """Eén Pillow-beeld als pagina achteraan in dest: Pillow schrijft een PDF van één pagina
    (RGB als JPEG/DCT), die pdfium overneemt. Paginagrootte = pixels / dpi * 72."""
    import io

    import pypdfium2 as pdfium

    buf = io.BytesIO()
    params = {"resolution": float(dpi)}
    if quality is not None:
        params["quality"] = quality
    img.save(buf, "PDF", **params)
    src = pdfium.PdfDocument(buf.getvalue())
    dest.import_pages(src)
    src.close()


def op_unlock(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2.raw as c

    src = _open(sources[0], opts.get("password"))
    target = out / "out.pdf"
    _save(src, target, flags=c.FPDF_REMOVE_SECURITY)
    return [(target, "")]


POSITIONS = (
    "bottom-center",
    "bottom-right",
    "bottom-left",
    "top-center",
    "top-right",
    "top-left",
    "center",
    "middle-left",
    "middle-right",
)
STAMP_FONTS = {
    "helvetica": (b"Helvetica", b"Helvetica-Bold"),
    "times": (b"Times-Roman", b"Times-Bold"),
    "courier": (b"Courier", b"Courier-Bold"),
}
MAX_TILES = 200


def _rgb(value: object, default: tuple[int, int, int]) -> tuple[int, int, int]:
    """ "#rrggbb" as three numbers; nothing given: the default."""
    if value is None or value == "":
        return default
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("color")
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def _source_name(opts: dict) -> str:
    """The name of the first source without its extension (the router gives `names`)."""
    names = opts.get("names")
    if not isinstance(names, list) or not names or not isinstance(names[0], str):
        return ""
    name = names[0].rsplit("/", 1)[-1]
    return (name.rsplit(".", 1)[0] if "." in name[1:] else name)[:120]


def _spot(position: str, vw: float, vh: float, bw: float, bh: float, m: float):
    """The middle of a box of bw x bh at this position on a page of vw x vh (as you see it)."""
    if position == "center":
        return vw / 2, vh / 2
    vert, horiz = position.split("-")
    x = {"left": m + bw / 2, "center": vw / 2, "right": vw - m - bw / 2}[horiz]
    y = {"bottom": m + bh / 2, "middle": vh / 2, "top": vh - m - bh / 2}[vert]
    return x, y


def _tiles(vw: float, vh: float, tw: float, th: float, size: float, angle: float):
    """The middles of a repeated watermark: a grid that turns with the text and covers the
    whole page, every second row shifted half a step; not more than MAX_TILES."""
    cos, sin = math.cos(angle), math.sin(angle)
    step_x, step_y = tw + max(size * 2, 40.0), th + max(size * 2, 60.0)
    reach = math.hypot(vw, vh) / 2 + max(tw, th)
    while (2 * (reach // step_x) + 3) * (2 * (reach // step_y) + 3) > MAX_TILES * 2:
        step_x *= 1.25
        step_y *= 1.25
    nx, ny = int(reach // step_x) + 1, int(reach // step_y) + 1
    half_w = (abs(tw * cos) + abs(th * sin)) / 2
    half_h = (abs(tw * sin) + abs(th * cos)) / 2
    found = []
    for iy in range(-ny, ny + 1):
        for ix in range(-nx, nx + 1):
            u, v = ix * step_x + (step_x / 2 if iy % 2 else 0.0), iy * step_y
            x, y = vw / 2 + u * cos - v * sin, vh / 2 + u * sin + v * cos
            if -half_w < x < vw + half_w and -half_h < y < vh + half_h:
                found.append((x, y))
    return found[:MAX_TILES]


def op_stamp(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Page numbers (`kind` numbers) or a text over the pages (`kind` text, a watermark).
    `text` knows {n}, {total}, {date} and {filename}; `digits` fills {n} with zeros (000123,
    for Bates numbers). `position`, `margin` (mm), `size`, `opacity`, `color` (#rrggbb), `font`
    (helvetica, times, courier; `bold`), `rotation` (degrees, counter-clockwise; without it a
    watermark in the middle follows the diagonal) and `tile` (repeat over the whole page)."""
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    kind = opts.get("kind", "numbers")
    template = str(opts.get("text") or ("{n}" if kind == "numbers" else ""))[:200]
    if not template.strip():
        raise ValueError("tekst")
    position = opts.get("position") or ("bottom-center" if kind == "numbers" else "center")
    if position not in POSITIONS:
        raise ValueError("positie")
    size = max(6.0, min(200.0, float(opts.get("size", 11 if kind == "numbers" else 60))))
    opacity = max(0.05, min(1.0, float(opts.get("opacity", 1 if kind == "numbers" else 0.25))))
    start = int(opts.get("start", 1))
    digits = int(opts.get("digits", 1))
    if not 1 <= digits <= 12:
        raise ValueError("digits")
    margin = 28.0 if opts.get("margin") is None else max(0.0, min(200.0, float(opts["margin"])))
    if opts.get("margin") is not None:
        margin *= MM
    red, green, blue = _rgb(opts.get("color"), (90, 90, 90))
    family = opts.get("font", "helvetica")
    if family not in STAMP_FONTS:
        raise ValueError("font")
    tile = opts.get("tile") is True
    rotation = opts.get("rotation")
    if rotation is not None:
        rotation = max(-360.0, min(360.0, float(rotation)))
    name = _source_name(opts)
    src = _open(sources[0], opts.get("password"))
    total = len(src)
    which = set(parse_spec(opts.get("spec"), total))
    font = c.FPDFText_LoadStandardFont(src.raw, STAMP_FONTS[family][opts.get("bold") is True])
    alpha = round(opacity * 255)
    # {date}: de datum van vandaag, dd-mm-jjjj (punt 164)
    today = time.strftime("%d-%m-%Y")

    def text_object(text: str):
        obj = c.FPDFPageObj_CreateTextObj(src.raw, font, ctypes.c_float(size))
        wide = (text + "\x00").encode("utf-16-le")
        c.FPDFText_SetText(obj, ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR)))
        c.FPDFPageObj_SetFillColor(obj, red, green, blue, alpha)
        return obj

    for i in range(total):
        if i not in which:
            continue
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        rot = page.get_rotation() % 360
        # Zoals je de pagina ziet: bij een gedraaide pagina rekenen we in de gedraaide maat
        vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
        text = (
            template.replace("{n}", str(i + start).zfill(digits))
            .replace("{total}", str(total + start - 1))
            .replace("{date}", today)
            .replace("{filename}", name)
        )
        obj = text_object(text)
        # Breedte: ruwe schatting (Helvetica gemiddeld ~0,55 em); exact via de bounds
        left, bottom, right, top = (ctypes.c_float() for _ in range(4))
        c.FPDFPageObj_GetBounds(obj, *(ctypes.byref(v) for v in (left, bottom, right, top)))
        tw = (right.value - left.value) or len(text) * size * 0.55
        th = (top.value - bottom.value) or size
        mid_x, mid_y = left.value + tw / 2, bottom.value + th / 2
        if rotation is not None:
            angle = math.radians(rotation)
        else:
            diagonal = kind == "text" and (position == "center" or tile)
            angle = math.atan2(vh, vw) if diagonal else 0.0
        cos, sin = math.cos(angle), math.sin(angle)
        box_w, box_h = abs(tw * cos) + abs(th * sin), abs(tw * sin) + abs(th * cos)
        if tile:
            spots = _tiles(vw, vh, tw, th, size, angle)
        else:
            spots = [_spot(position, vw, vh, box_w, box_h, margin)]
        view = _view_to_page(rot, vw, vh, x0, y0)
        for n, (x, y) in enumerate(spots):
            if n:
                obj = text_object(text)
            # The middle of the text on (0, 0), turn, to its spot, then to the page itself
            m = pdfium.PdfMatrix().translate(-mid_x, -mid_y)
            m = m.multiply(pdfium.PdfMatrix(cos, sin, -sin, cos, x, y)).multiply(view)
            c.FPDFPageObj_Transform(obj, *m.get())
            c.FPDFPage_InsertObject(page.raw, obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


def op_text(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    src = _open(sources[0], opts.get("password"))
    parts = []
    for i in range(len(src)):
        page = src[i]
        tp = page.get_textpage()
        parts.append(tp.get_text_bounded().replace("\r\n", "\n"))
        tp.close()
        page.close()
    target = out / "out.txt"
    target.write_text("\n\f\n".join(parts), encoding="utf-8")
    return [(target, "")]


def _content_margins(page, extra: float) -> tuple[float, float, float, float] | None:
    """How much white there is around the content of the page as you see it: (top, right,
    bottom, left) in points, minus `extra` of margin to keep. None for an empty page."""
    from PIL import ImageOps

    bitmap, scale = _render(page, 60 / 72, may_draw_forms=True)
    img = bitmap.to_pil().convert("L")
    # Almost white is white: the tint of paper and the noise of a JPEG are not content
    box = ImageOps.invert(img).point(lambda v: 255 if v > 24 else 0).getbbox()
    if box is None:
        return None
    w, h = img.size
    left, upper, right, lower = box
    sides = (upper, w - right, h - lower, left)
    return tuple(max(0.0, side / scale - extra) for side in sides)  # type: ignore[return-value]


def op_crop(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Cut the edges off: `top`, `right`, `bottom` and `left` in mm, or `box` ({x, y, w, h} as
    parts of the page from 0 to 1, from the top left, as drawn on the preview), or `auto`: the
    white around the content goes, except `margin` mm. As you see the page (a turned page too)."""
    sides = ("top", "right", "bottom", "left")
    top, right, bottom, left = (max(0.0, min(500.0, float(opts.get(k, 0)))) * MM for k in sides)
    auto = opts.get("auto") is True
    margin = max(0.0, min(100.0, float(opts.get("margin", 0)))) * MM
    box = opts.get("box")
    if box is not None:
        bx, by, bw, bh = (float(box[k]) for k in ("x", "y", "w", "h"))
        if not (0 <= bx < 1 and 0 <= by < 1 and 0 < bw <= 1 and 0 < bh <= 1) or auto:
            raise ValueError("box")
    src = _open(sources[0], opts.get("password"))
    for i in sorted(set(parse_spec(opts.get("spec"), len(src)))):
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        # De marges gelden zoals je de pagina ziet: bij een gedraaide pagina schuiven ze mee
        rot = page.get_rotation()
        if auto:
            found = _content_margins(page, margin)
            if found is None:
                page.close()
                continue  # an empty page stays as it is
            top, right, bottom, left = found
        elif box is not None:
            vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
            top, left = by * vh, bx * vw
            right, bottom = max(0.0, vw - (bx + bw) * vw), max(0.0, vh - (by + bh) * vh)
        t_, r_, b_, l_ = {
            0: (top, right, bottom, left),
            90: (right, bottom, left, top),
            180: (bottom, left, top, right),
            270: (left, top, right, bottom),
        }[rot]
        box_ = (x0 + l_, y0 + b_, x1 - r_, y1 - t_)
        if box_[2] - box_[0] < 10 or box_[3] - box_[1] < 10:
            if auto:
                page.close()
                continue  # a speck: nothing to cut to
            raise Fail("pdf_pages")  # er blijft (bijna) niets over
        page.set_mediabox(*box_)
        page.set_cropbox(*box_)
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


def _paper(opts: dict, default_landscape: bool = False) -> tuple[float, float]:
    """The sheet: one of PAPER, or `size` custom with `width` and `height` in mm."""
    size = opts.get("size", "a4")
    if size == "custom":
        w, h = (max(20.0, min(5000.0, float(opts[k]))) * MM for k in ("width", "height"))
        return w, h
    if size not in PAPER:
        raise ValueError("formaat")
    w, h = PAPER[size]
    landscape = opts.get("landscape")
    if landscape is None:
        landscape = default_landscape
    return (h, w) if landscape else (w, h)


def _n_to_one(src, w: float, h: float, nx: int, ny: int):
    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    raw = c.FPDF_ImportNPagesToOne(src.raw, w, h, nx, ny)
    if not raw:
        raise Fail("pdf_unreadable")
    return pdfium.PdfDocument(raw)


NUP_GRID = {2: (2, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3)}


def booklet_order(count: int) -> list[int | None]:
    """Volgorde voor een geniet boekje (punt 162): aangevuld tot een viervoud met lege pagina's
    (None), per vel voorkant [laatste, eerste] en achterkant [tweede, voorlaatste]. Dubbelzijdig
    afdrukken (korte kant), dubbelvouwen en nieten geeft dan de juiste volgorde."""
    total = -(-count // 4) * 4
    order: list[int | None] = []
    for i in range(total // 4):
        for page in (total - 1 - 2 * i, 2 * i, 2 * i + 1, total - 2 - 2 * i):
            order.append(page if page < count else None)
    return order


MAX_GRID = 8


def _borders(doc, nx: int, ny: int, pages: int) -> None:
    """A thin line around every page on the sheets of an N-up (the cells that hold a page)."""
    import pypdfium2.raw as c

    done = 0
    for i in range(len(doc)):
        sheet = doc[i]
        w, h = sheet.get_size()
        cw, ch = w / nx, h / ny
        for k in range(min(nx * ny, pages - done)):
            col, row = k % nx, k // nx
            rect = c.FPDFPageObj_CreateNewRect(col * cw, h - (row + 1) * ch, cw, ch)
            c.FPDFPath_SetDrawMode(rect, c.FPDF_FILLMODE_NONE, 1)
            c.FPDFPageObj_SetStrokeColor(rect, 120, 120, 120, 255)
            c.FPDFPageObj_SetStrokeWidth(rect, 0.5)
            c.FPDFPage_InsertObject(sheet.raw, rect)
        done += nx * ny
        sheet.gen_content()
        sheet.close()


def op_nup(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """2, 4, 6 of 9 pagina's per vel (punt 163), of een boekje (`booklet`, 2 per vel, punt 162).
    Bij 2 en 6 standaard liggend, bij 4 en 9 staand. Or a grid of your own: `cols` and `rows`
    (1 to MAX_GRID each, as you see the sheet). `border` draws a line around every page."""
    booklet = opts.get("booklet", False)
    grid = opts.get("cols") is not None or opts.get("rows") is not None
    if grid:
        nx, ny = int(opts.get("cols", 1)), int(opts.get("rows", 1))
        if not (1 <= nx <= MAX_GRID and 1 <= ny <= MAX_GRID) or nx * ny < 2 or booklet:
            raise ValueError("grid")
        n = nx * ny
        w, h = _paper(opts, default_landscape=nx > ny)
    else:
        n = int(opts.get("n", 2))
        if n not in NUP_GRID:
            raise ValueError("n")
        w, h = _paper(opts, default_landscape=n in (2, 6))
        cols, rows = NUP_GRID[n]
        nx, ny = (cols, rows) if w > h else (rows, cols)
    if not isinstance(booklet, bool) or (booklet and n != 2):
        raise ValueError("booklet")
    src = _open(sources[0], opts.get("password"))
    if booklet:
        if len(src) + 3 > MAX_PAGES:
            raise Fail("pdf_too_many")
        width, height = src[0].get_size()
        ordered = _new()
        for page in booklet_order(len(src)):
            if page is None:
                ordered.new_page(width, height)
            else:
                ordered.import_pages(src, [page])
        src = ordered
    dest = _n_to_one(src, w, h, nx, ny)
    if opts.get("border") is True:
        _borders(dest, nx, ny, len(src))
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "boekje" if booklet else f"{n} per vel")]


def op_scale(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Elke pagina als geheel (vector, niets wordt beeld) passend en gecentreerd op het nieuwe
    formaat. pdfium's ImportNPagesToOne kopieert bij 1x1 alleen, dus zelf via een XObject."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    keep = opts.get("size") == "keep"
    pw, ph = (0.0, 0.0) if keep else _paper(opts)
    auto = opts.get("landscape") is None and opts.get("size") != "custom"
    # zoom: the content smaller or bigger than what fits (100), around the middle of the sheet
    zoom = max(10.0, min(400.0, float(opts.get("zoom", 100)))) / 100
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    for i in range(len(src)):
        page = src[i]
        rot = page.get_rotation()
        x0, y0, x1, y1 = page.get_cropbox()
        w, h = x1 - x0, y1 - y0
        vw, vh = (w, h) if rot in (0, 180) else (h, w)
        if keep:
            pw, ph = vw, vh
        # Zonder keuze volgt elk vel de stand van de pagina (liggend blijft liggend)
        tw, th = (pw, ph) if not auto or (vw > vh) == (pw > ph) else (ph, pw)
        k = min(tw / vw, th / vh) * zoom
        # Het XObject van pdfium staat al zoals je de pagina ziet: gedraaid en vanaf (0, 0)
        m = pdfium.PdfMatrix().scale(k, k).translate((tw - vw * k) / 2, (th - vh * k) / 2)
        new = dest.new_page(tw, th)
        xobj = c.FPDF_NewXObjectFromPage(dest.raw, src.raw, i)
        form = c.FPDF_NewFormObjectFromXObject(xobj)
        c.FPDFPageObj_Transform(form, *m.get())
        c.FPDFPage_InsertObject(new.raw, form)
        c.FPDF_CloseXObject(xobj)
        new.gen_content()
        new.close()
        page.close()
    target = out / "out.pdf"
    _save(dest, target)
    size = str(opts.get("size", "a4"))
    label = {"keep": f"{round(zoom * 100)} %", "custom": f"{round(pw / MM)} x {round(ph / MM)} mm"}
    return [(target, label.get(size, size.capitalize() if len(size) > 2 else size.upper()))]


def ink(img) -> float:
    """Het deel van de pixels (0..1) dat duidelijk niet wit is."""
    hist = img.convert("L").histogram()
    total = sum(hist) or 1
    return sum(hist[:200]) / total


BLANK_LETTERS = 3


def has_text(page) -> bool:
    """Is there text on the page? Visible text: any character. The invisible layer of text
    recognition (render mode 3) counts from BLANK_LETTERS letters or digits: a speck that was
    read as a dot is not text, a recognised word is."""
    import ctypes

    import pypdfium2.raw as c

    hidden = (c.FPDF_TEXTRENDERMODE_INVISIBLE, c.FPDF_TEXTRENDERMODE_CLIP)
    letters = 0
    textpage = page.get_textpage()
    try:
        for obj in page.get_objects(filter=[c.FPDF_PAGEOBJ_TEXT], max_depth=4):
            size = c.FPDFTextObj_GetText(obj.raw, textpage.raw, None, 0)
            if size <= 2:
                continue
            buf = (c.FPDF_WCHAR * (size // 2))()
            c.FPDFTextObj_GetText(obj.raw, textpage.raw, buf, size)
            text = ctypes.string_at(buf, size - 2).decode("utf-16-le", "replace")
            if c.FPDFTextObj_GetTextRenderMode(obj.raw) not in hidden:
                if text.strip():
                    return True
                continue
            letters += sum(ch.isalnum() for ch in text)
            if letters >= BLANK_LETTERS:
                return True
        return False
    finally:
        textpage.close()


def is_blank(page, level: float, ignore_text: bool = False) -> bool:
    """A page is blank when it has no text (has_text) and (almost) no ink: `level` is the share
    of the pixels (0..1) that may be dark. With ignore_text only the ink counts."""
    if not ignore_text and has_text(page):
        return False
    # Klein renderen is genoeg (en snel): een stofje of een vouw telt dan nauwelijks mee
    img = _render(page, 40 / 72, may_draw_forms=True)[0].to_pil()
    # Without the outer 3 %: the shadow of the edge of a scan is not content
    w, h = img.size
    dx, dy = round(w * 0.03), round(h * 0.03)
    if w - 2 * dx >= 8 and h - 2 * dy >= 8:
        img = img.crop((dx, dy, w - dx, h - dy))
    return ink(img) <= level


def _blank_level(opts: dict) -> float:
    return max(0.0, min(10.0, float(opts.get("level", 0.5)))) / 100


def op_blank(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Remove the blank pages. A page with text always stays (one short line is less ink than
    a stain on a scan), unless `ignore_text`; `removed` also gives the pages that went, as a
    second PDF, to check."""
    level = _blank_level(opts)
    ignore_text = opts.get("ignore_text") is True
    src = _open(sources[0], opts.get("password"))
    gone = []
    for i in range(len(src)):
        page = src[i]
        if is_blank(page, level, ignore_text):
            gone.append(i)
        page.close()
    if len(gone) == len(src):
        raise Fail("pdf_pages")
    files = []
    if gone and opts.get("removed") is True:
        removed = _new()
        removed.import_pages(src, gone)
        _save(removed, out / "removed.pdf")
        removed.close()
        files.append((out / "removed.pdf", "weggehaalde pagina's"))
    for i in reversed(gone):
        src.del_page(i)
    target = out / "out.pdf"
    _save(src, target)
    return [(target, f"{len(gone)} weg"), *files]


def _view_to_page(rot: int, vw: float, vh: float, x0: float, y0: float):
    """Van hoe je de pagina ziet (vanaf linksonder, met de draaiing) naar de coördinaten van de
    pagina zelf; zoals bij add_image."""
    import pypdfium2 as pdfium

    m = pdfium.PdfMatrix()
    if rot == 90:
        m = m.rotate(90, ccw=True).translate(vh, 0)
    elif rot == 180:
        m = m.rotate(180).translate(vw, vh)
    elif rot == 270:
        m = m.rotate(90).translate(0, vw)
    return m.translate(x0, y0)


def op_ocr(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """De tekstlaag over de pagina's. De herkenning zelf deed de mediaworker al (Op.OCR, via de
    router): opts["layers"] is per pagina (index vanaf 0, als tekst) de lijst [tekst, x, y, w, h],
    deel van de pagina zoals je hem ziet (y vanaf boven; app/ocr/store.placed). Elk woord wordt
    een onzichtbaar tekstobject over zijn vak: zoeken en kopiëren werkt, het beeld blijft."""
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    layers = opts.get("layers")
    if not isinstance(layers, dict):
        raise ValueError("layers")
    src = _open(sources[0], opts.get("password"))
    font = c.FPDFText_LoadStandardFont(src.raw, b"Helvetica")
    for key, words in layers.items():
        i = int(key)
        if not 0 <= i < len(src) or not isinstance(words, list):
            raise Fail("pdf_pages")
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        rot = page.get_rotation() % 360
        vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
        to_page = _view_to_page(rot, vw, vh, x0, y0)
        for word in words[:20_000]:
            text, x, y, w, h = str(word[0])[:200], *(float(v) for v in word[1:5])
            if not text.strip() or w <= 0 or h <= 0:
                continue
            bw, bh = w * vw, h * vh
            size = max(1.0, bh)
            obj = c.FPDFPageObj_CreateTextObj(src.raw, font, ctypes.c_float(size))
            wide = (text + "\x00").encode("utf-16-le")
            chars = ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR))
            c.FPDFText_SetText(obj, chars)
            c.FPDFTextObj_SetTextRenderMode(obj, c.FPDF_TEXTRENDERMODE_INVISIBLE)
            left, bottom, right, top = (ctypes.c_float() for _ in range(4))
            c.FPDFPageObj_GetBounds(obj, *(ctypes.byref(v) for v in (left, bottom, right, top)))
            natural = (right.value - left.value) or len(text) * size * 0.55
            m = (
                pdfium.PdfMatrix()
                .scale(bw / natural, 1)
                .translate(x * vw, vh - (y + h) * vh + bh * 0.2)
                .multiply(to_page)
            )
            c.FPDFPageObj_Transform(obj, *m.get())
            c.FPDFPage_InsertObject(page.raw, obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "OCR")]


def op_strip_meta(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Metadata eraf: de pagina's naar een nieuw, leeg document. Zo gaan titel, auteur,
    programma, datums en XMP niet mee (die staan in de catalogus en /Info, niet op de pagina's);
    ook de inhoudsopgave en bijlagen vallen weg."""
    src = _open(sources[0], opts.get("password"))
    dest = _new()
    dest.import_pages(src)
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def op_flatten(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2.raw as c

    src = _open(sources[0], opts.get("password"))
    try:
        src.init_forms()  # bij een formulier: zodat de ingevulde velden er ook in komen
    except Exception:  # noqa: BLE001 - dan zonder; de opmerkingen gaan er nog steeds in
        pass
    for i in range(len(src)):
        page = src[i]
        # pypdfium2 wil voor page.flatten() een formulier; pdfium zelf niet
        c.FPDFPage_Flatten(page.raw, c.FLAT_NORMALDISPLAY)
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


MAX_IMAGES = 500


def op_extract_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pypdfium2.raw as c

    src = _open(sources[0], opts.get("password"))
    files: list[tuple[Path, str]] = []
    for i in parse_spec(opts.get("spec"), len(src)):
        page = src[i]
        k = 0
        for obj in page.get_objects(filter=[c.FPDF_PAGEOBJ_IMAGE], max_depth=4):
            w, h = obj.get_px_size()
            if w * h < 64:  # stipjes en lijntjes overslaan
                continue
            k += 1
            base = out / f"p{i + 1}-{k}"
            try:
                obj.extract(str(base), fb_format="png")
            except Exception:  # noqa: BLE001 - een afbeelding die pdfium niet kan lezen: overslaan
                continue
            made = next(out.glob(f"p{i + 1}-{k}.*"), None)
            if made is not None:
                files.append((made, f"p{i + 1}-{k}"))
            if len(files) >= MAX_IMAGES:
                break
        page.close()
        if len(files) >= MAX_IMAGES:
            break
    if not files:
        raise Fail("pdf_no_images")
    return files


MAX_QR = 1000


def _qr_image(text: str):
    """A QR code of the text as an image (segno, which the app already has for 2FA)."""
    import io

    import segno
    from PIL import Image

    try:
        code = segno.make_qr(text, error="m")
    except (segno.DataOverflowError, ValueError):
        raise Fail("pdf_qr_long") from None
    buf = io.BytesIO()
    code.save(buf, kind="png", scale=12, border=2)
    buf.seek(0)
    return Image.open(buf)


def op_add_image(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """An image (a logo, a signature) on the pages: `position`, `width` and `margin` in mm,
    `opacity` and `rotation` (degrees, counter-clockwise). With `qr` (a text) the image is a
    QR code of that text, and the PDF is the only source."""
    import pypdfium2 as pdfium

    pdfs = [s for s in sources if _is_pdf(s)]
    images = [s for s in sources if not _is_pdf(s)]
    qr = opts.get("qr")
    if qr is not None:
        qr = str(qr).strip()
        if not qr or len(qr) > MAX_QR:
            raise Fail("pdf_qr_long") if qr else ValueError("qr")
        if len(pdfs) != 1 or images:
            raise ValueError("bronnen")
    elif len(pdfs) != 1 or len(images) != 1:
        raise ValueError("bronnen")
    position = opts.get("position") or "bottom-right"
    if position not in POSITIONS:
        raise ValueError("positie")
    width = max(5.0, min(500.0, float(opts.get("width", 40)))) * MM
    margin = max(0.0, min(100.0, float(opts.get("margin", 10)))) * MM
    opacity = max(0.05, min(1.0, float(opts.get("opacity", 1))))
    turn = math.radians(max(-360.0, min(360.0, float(opts.get("rotation", 0)))))
    img = (_qr_image(qr) if qr is not None else _open_image(images[0])).convert("RGBA")
    if opacity < 1:
        alpha = img.split()[-1].point(lambda v: round(v * opacity))
        img.putalpha(alpha)
    height = width * img.height / img.width
    src = _open(pdfs[0], opts.get("password"))
    bitmap = pdfium.PdfBitmap.from_pil(img)
    for i in sorted(set(parse_spec(opts.get("spec"), len(src)))):
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        rot = page.get_rotation()
        # Zoals je de pagina ziet: bij een gedraaide pagina rekenen we in de gedraaide maat
        vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
        if position == "center":
            x, y = (vw - width) / 2, (vh - height) / 2
        else:
            vert, horiz = position.split("-")
            x = {"left": margin, "center": (vw - width) / 2, "right": vw - margin - width}[horiz]
            y = margin if vert == "bottom" else vh - margin - height
        obj = pdfium.PdfImage.new(src)
        obj.set_bitmap(bitmap)
        # Around its own middle, then to its place
        m = pdfium.PdfMatrix().scale(width, height).translate(-width / 2, -height / 2)
        cos, sin = math.cos(turn), math.sin(turn)
        m = m.multiply(pdfium.PdfMatrix(cos, sin, -sin, cos, x + width / 2, y + height / 2))
        obj.set_matrix(m.multiply(_view_to_page(rot % 360, vw, vh, x0, y0)))
        page.insert_obj(obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


def op_add_qr(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """A QR code on the pages (add_image with `qr`): one PDF in, so it can be a step."""
    if opts.get("qr") is None:
        raise ValueError("qr")
    return op_add_image(sources, out, opts)


MAX_TEXTS = 200
MAX_TEXT_LINES = 50


def op_add_text(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Text anywhere on a page, for example to fill in a form that has no fields. `items`:
    [{page (from 1), x, y, text}], with x and y the top left corner of the text as a part of the
    page as you see it (0 to 1); a text can have more lines. `size` (points), `color` (#rrggbb),
    `font` (helvetica, times, courier) and `bold` count for all of them."""
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as c

    items = opts.get("items")
    if not isinstance(items, list) or not items or len(items) > MAX_TEXTS:
        raise ValueError("items")
    size = max(6.0, min(200.0, float(opts.get("size", 11))))
    red, green, blue = _rgb(opts.get("color"), (0, 0, 0))
    family = opts.get("font", "helvetica")
    if family not in STAMP_FONTS:
        raise ValueError("font")
    src = _open(sources[0], opts.get("password"))
    font = c.FPDFText_LoadStandardFont(src.raw, STAMP_FONTS[family][opts.get("bold") is True])
    per_page: dict[int, list[tuple[float, float, list[str]]]] = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("item")
        page_no = int(item.get("page", 1))
        if not 1 <= page_no <= len(src):
            raise Fail("pdf_pages")
        x, y = (max(0.0, min(1.0, float(item.get(k, 0)))) for k in ("x", "y"))
        lines = str(item.get("text") or "")[:5000].replace("\r", "").split("\n")[:MAX_TEXT_LINES]
        if not any(line.strip() for line in lines):
            raise ValueError("tekst")
        per_page.setdefault(page_no - 1, []).append((x, y, lines))
    for i, texts in sorted(per_page.items()):
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        rot = page.get_rotation() % 360
        vw, vh = (x1 - x0, y1 - y0) if rot in (0, 180) else (y1 - y0, x1 - x0)
        view = _view_to_page(rot, vw, vh, x0, y0)
        for x, y, lines in texts:
            for n, line in enumerate(lines):
                if not line.strip():
                    continue
                obj = c.FPDFPageObj_CreateTextObj(src.raw, font, ctypes.c_float(size))
                wide = (line + "\x00").encode("utf-16-le")
                c.FPDFText_SetText(
                    obj, ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR))
                )
                c.FPDFPageObj_SetFillColor(obj, red, green, blue, 255)
                # The baseline of line n: the top of the text is at y, a line is 1.2 times its size
                base = (1 - y) * vh - size * (0.85 + 1.2 * n)
                m = pdfium.PdfMatrix().translate(x * vw, base).multiply(view)
                c.FPDFPageObj_Transform(obj, *m.get())
                c.FPDFPage_InsertObject(page.raw, obj)
        page.gen_content()
        page.close()
    target = out / "out.pdf"
    _save(src, target)
    return [(target, "")]


MAX_FIND = 20
MAX_BOXES = 500


Rect = tuple[float, float, float, float]


MAX_PATTERN = 200
PATTERN_SECONDS = 30.0


def _page_chars(text) -> str:
    """The text of the page with one character per character of pdfium, so that a place in
    this string is a place on the page (get_text_range can leave characters out)."""
    import pypdfium2.raw as c

    chars = []
    for k in range(text.count_chars()):
        code = c.FPDFText_GetUnicode(text.raw, k)
        chars.append(chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else " ")
    return "".join(chars)


def _find_rects(
    page, terms: list[str], match_case: bool, whole: bool = False, patterns: list | None = None
) -> list[Rect]:
    """Waar de zoekwoorden op de pagina staan, in PDF-punten (links, onder, rechts, boven).
    `patterns`: compiled regular expressions instead of the words themselves."""
    text = page.get_textpage()
    found = []
    try:
        if patterns:
            chars = _page_chars(text)
            for pattern in patterns:
                for hit in pattern.finditer(chars):
                    if hit.end() == hit.start():
                        continue
                    for r in range(text.count_rects(hit.start(), hit.end() - hit.start())):
                        found.append(text.get_rect(r))
                    if len(found) > MAX_BOXES:
                        raise Fail("pdf_redact_many")
            return found
        for term in terms:
            searcher = text.search(term, match_case=match_case, match_whole_word=whole)
            while hit := searcher.get_next():
                index, count = hit
                for r in range(text.count_rects(index, count)):
                    found.append(text.get_rect(r))
                if len(found) > MAX_BOXES:
                    raise Fail("pdf_redact_many")
            searcher.close()
    finally:
        text.close()
    return found


def _alarm(seconds: float):
    """Stop a search that takes too long (a regular expression can run for ever): after
    `seconds` the work fails with pdf_redact_pattern. Returns how to switch it off again."""
    import signal

    def stop(_signum, _frame):
        raise Fail("pdf_redact_pattern")

    try:
        before = signal.signal(signal.SIGALRM, stop)
    except ValueError:
        return lambda: None  # not the main thread (a test): no clock
    signal.setitimer(signal.ITIMER_REAL, seconds)

    def off() -> None:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)

    return off


def _to_device(page, w: int, h: int, x: float, y: float) -> tuple[float, float]:
    import ctypes

    import pypdfium2.raw as c

    dx, dy = ctypes.c_int(), ctypes.c_int()
    c.FPDF_PageToDevice(page.raw, 0, 0, w, h, 0, x, y, ctypes.byref(dx), ctypes.byref(dy))
    return dx.value, dy.value


def op_redact(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Weglakken: op elke pagina met iets weg te lakken wordt de pagina een beeld met zwarte
    vakken, dus de tekst eronder is echt weg (niet alleen bedekt). Vakken komen van `boxes`
    ([{page (vanaf 1), x, y, w, h}] in delen van 0 tot 1 van de pagina zoals je ze ziet) en van
    `find` (woorden of zinnen; `match_case`, `whole_words`, or `regex`: each one a regular
    expression). `pages` (a page list) covers whole pages; `color` (#rrggbb) is the colour of
    the boxes. Andere pagina's blijven zoals ze waren."""
    from PIL import ImageDraw

    dpi = max(72, min(MAX_DPI, int(opts.get("dpi", 150))))
    terms = [str(t).strip() for t in (opts.get("find") or []) if str(t).strip()]
    boxes = opts.get("boxes") or []
    if len(terms) > MAX_FIND or len(boxes) > MAX_BOXES or not isinstance(boxes, list):
        raise ValueError("te veel")
    fill = _rgb(opts.get("color"), (0, 0, 0))
    match_case = bool(opts.get("match_case"))
    whole = opts.get("whole_words") is True
    patterns = None
    if opts.get("regex") is True and terms:
        if any(len(t) > MAX_PATTERN for t in terms):
            raise Fail("pdf_redact_pattern")
        try:
            patterns = [
                re.compile(rf"\b(?:{t})\b" if whole else t, 0 if match_case else re.IGNORECASE)
                for t in terms
            ]
        except (re.error, RecursionError, OverflowError):
            raise Fail("pdf_redact_pattern") from None
    src = _open(sources[0], opts.get("password"))
    per_page: dict[int, list[tuple[float, float, float, float]]] = {}
    for b in boxes:
        i = int(b["page"]) - 1
        x, y, w, h = (float(b[k]) for k in ("x", "y", "w", "h"))
        if not (0 <= i < len(src) and 0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
            raise ValueError("vak")
        per_page.setdefault(i, []).append((x, y, min(1.0, x + w), min(1.0, y + h)))
    if opts.get("pages"):
        for i in set(parse_spec(str(opts["pages"]), len(src))):
            per_page.setdefault(i, []).append((0.0, 0.0, 1.0, 1.0))
    found = 0
    dest = _new()
    off = _alarm(PATTERN_SECONDS) if patterns else None
    try:
        hits = [
            _find_rects(src[i], terms, match_case, whole, patterns) if terms else []
            for i in range(len(src))
        ]
    finally:
        if off:
            off()
    for i in range(len(src)):
        page = src[i]
        rects = hits[i]
        found += len(rects)
        if not rects and i not in per_page:
            page.close()
            dest.import_pages(src, [i])
            continue
        bitmap, scale = _render(page, dpi / 72)
        img = bitmap.to_pil().convert("RGB")
        w, h = img.size
        draw = ImageDraw.Draw(img)
        pad = max(1, round(scale))
        for left, bottom, right, top in rects:
            ax, ay = _to_device(page, w, h, left, bottom)
            bx, by = _to_device(page, w, h, right, top)
            draw.rectangle(
                (min(ax, bx) - pad, min(ay, by) - pad, max(ax, bx) + pad, max(ay, by) + pad),
                fill=fill,
            )
        for x0, y0, x1, y1 in per_page.get(i, []):
            draw.rectangle((x0 * w, y0 * h, x1 * w, y1 * h), fill=fill)
        page.close()
        _pil_page(dest, img, scale * 72, 85)
    if terms and not found and not per_page:
        raise Fail("pdf_redact_none")
    target = out / "out.pdf"
    _save(dest, target)
    return [(target, "")]


def info(sources: list[str], opts: dict) -> dict:
    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    return {"pages": len(src)}


PERMISSIONS = {  # de bits van /P (PDF 1.7, tabel 22), vanaf 1
    "print": 3,
    "modify": 4,
    "copy": 5,
    "annotate": 6,
    "fill_forms": 9,
    "assemble": 11,
    "print_high": 12,
}
FONT_PAGES = 50
MAX_FONTS = 100


def _font_name(font, getter) -> str:
    import ctypes

    n = getter(font, None, 0)
    if n <= 0:
        return ""
    buf = ctypes.create_string_buffer(n)
    getter(font, buf, n)
    return buf.value.decode("utf-8", "replace")


DETAIL_PAGES = 200


def inspect(sources: list[str], opts: dict) -> dict:
    """Alles wat pdfium over het document zegt, als JSON (voor de tool PDF-info)."""
    import pypdfium2.raw as c

    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    meta = {k: v for k, v in src.get_metadata_dict(skip_empty=True).items() if v}
    sizes: dict[str, int] = {}
    for i in range(len(src)):
        w, h = src.get_page_size(i)
        key = f"{round(w * 25.4 / 72)} × {round(h * 25.4 / 72)} mm"
        sizes[key] = sizes.get(key, 0) + 1
    fonts: dict[str, bool] = {}
    for i in range(min(len(src), FONT_PAGES)):
        page = src[i]
        for obj in page.get_objects(filter=[c.FPDF_PAGEOBJ_TEXT], max_depth=4):
            font = c.FPDFTextObj_GetFont(obj.raw)
            if not font:
                continue
            name = _font_name(font, c.FPDFFont_GetBaseFontName) or _font_name(
                font, c.FPDFFont_GetFamilyName
            )
            if name and name not in fonts and len(fonts) < MAX_FONTS:
                fonts[name] = bool(c.FPDFFont_GetIsEmbedded(font))
        page.close()
    # Per page (the first DETAIL_PAGES): its size, its turn and what is on it
    details = []
    for i in range(min(len(src), DETAIL_PAGES)):
        page = src[i]
        x0, y0, x1, y1 = page.get_cropbox()
        counts = {c.FPDF_PAGEOBJ_TEXT: 0, c.FPDF_PAGEOBJ_IMAGE: 0, c.FPDF_PAGEOBJ_PATH: 0}
        for obj in page.get_objects(max_depth=2):
            if obj.type in counts:
                counts[obj.type] += 1
        text = page.get_textpage()
        details.append(
            {
                "page": i + 1,
                "width": round((x1 - x0) * 25.4 / 72),
                "height": round((y1 - y0) * 25.4 / 72),
                "rotation": page.get_rotation() % 360,
                "characters": text.count_chars(),
                "images": counts[c.FPDF_PAGEOBJ_IMAGE],
                "drawings": counts[c.FPDF_PAGEOBJ_PATH],
                "annotations": c.FPDFPage_GetAnnotCount(page.raw),
            }
        )
        text.close()
        page.close()
    perms_raw = c.FPDF_GetDocPermissions(src.raw) & 0xFFFFFFFF
    encrypted = c.FPDF_GetSecurityHandlerRevision(src.raw) != -1
    formtype = src.get_formtype()
    toc = []
    # level telt vanaf 0 (pdfium); page vanaf 1, None zonder geldige bestemming
    for item in src.get_toc(max_depth=6):
        if len(toc) >= 1000:
            break
        dest = item.get_dest()
        index = dest.get_index() if dest is not None else None
        toc.append(
            {
                "title": str(item.get_title() or "")[:500],
                "level": item.level,
                "page": index + 1 if index is not None else None,
            }
        )
    return {
        "pages": len(src),
        "version": src.get_version(),
        "metadata": {k: str(v)[:500] for k, v in meta.items()},
        "page_sizes": [{"size": k, "count": n} for k, n in sizes.items()],
        "fonts": [{"name": k, "embedded": v} for k, v in sorted(fonts.items())],
        "fonts_partial": len(src) > FONT_PAGES,
        "encrypted": encrypted,
        "permissions": {k: bool(perms_raw & (1 << (bit - 1))) for k, bit in PERMISSIONS.items()}
        if encrypted
        else None,
        "form": {0: None, 1: "AcroForm", 2: "XFA", 3: "XFA"}.get(formtype),
        "signatures": c.FPDF_GetSignatureCount(src.raw),
        "attachments": src.count_attachments(),
        "tagged": bool(src.is_tagged()),
        "toc": toc,
        "page_details": details,
        "page_details_partial": len(src) > DETAIL_PAGES,
    }


OPS = {
    "merge": op_merge,
    "insert": op_insert,
    "pages": op_pages,
    "remove": op_remove,
    "split": op_split,
    "rotate": op_rotate,
    "images": op_images,
    "to_images": op_to_images,
    "compress": op_compress,
    "unlock": op_unlock,
    "stamp": op_stamp,
    "text": op_text,
    "crop": op_crop,
    "nup": op_nup,
    "scale": op_scale,
    "blank": op_blank,
    "add_blank": op_add_blank,
    "ocr": op_ocr,
    "extract_images": op_extract_images,
    "add_image": op_add_image,
    "add_qr": op_add_qr,
    "add_text": op_add_text,
    "flatten": op_flatten,
    "redact": op_redact,
    "strip_meta": op_strip_meta,
    "recolor": op_recolor,
    "scan": op_scan,
}


def _pike(name: str):
    """Een bewerking uit pike.py (pikepdf), pas geïmporteerd als hij nodig is."""

    def run(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
        from app.pdftools import pike

        # Als eigen proces is dit bestand __main__: de Fail van pike (uit app.pdftools.work) is
        # dan een andere klasse; omzetten naar deze, anders wordt elke fout pdf_unreadable
        try:
            return pike.OPS[name](sources, out, opts)
        except Exception as e:
            if type(e).__name__ == "Fail" and not isinstance(e, Fail):
                raise Fail(e.code) from None
            raise

    return run


for _name in (
    "protect", "metadata", "repair", "sanitize", "remove_annots", "overlay", "single_page",
    "split_size", "attach", "attachments", "bookmarks", "remove_images", "javascript",
    "unlock_forms", "remove_signatures", "remove_attachments", "sections",
):  # fmt: skip
    OPS[_name] = _pike(_name)


def _export(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """PDF naar Word, Excel, CSV, HTML of Markdown (export.py), pas geïmporteerd als nodig."""
    from app.pdftools import export

    try:
        return export.op_export(sources, out, opts)
    except Exception as e:
        if type(e).__name__ == "Fail" and not isinstance(e, Fail):
            raise Fail(e.code) from None
        raise


OPS["export"] = _export


def _extra(name: str):
    """An operation or an answer from extra.py, imported only when it is needed."""

    def run(sources: list[str], *rest):
        from app.pdftools import extra

        try:
            return (extra.OPS.get(name) or extra.ANSWERS[name])(sources, *rest)
        except Exception as e:
            if type(e).__name__ == "Fail" and not isinstance(e, Fail):
                raise Fail(e.code) from None
            raise

    return run


for _name in ("form_fill", "rename", "diff", "deskew"):
    OPS[_name] = _extra(_name)
# Without a file back: the answer itself, as JSON
ANSWERS = {
    "info": info,
    "inspect": inspect,
    "form_fields": _extra("form_fields"),
    "orientation": _extra("orientation"),
}


THUMB_PAGES = 300


def thumbs(sources: list[str], opts: dict) -> dict:
    """Kleine voorbeelden van de pagina's (hooguit THUMB_PAGES), als data-URL's (JPEG), voor het
    scherm "Pagina's kiezen of herschikken". `height` in pixels (40 tot 200, standaard 120).
    In stukken (backlog-tools punt 97): `start` (vanaf 0) en `count` (1 tot THUMB_PAGES); het
    antwoord zegt vanaf welke pagina (`start`)."""
    import base64
    import io

    try:
        src = _open(sources[0], opts.get("password"))
    except Fail as e:
        return {"error": e.code}
    try:
        height = max(40, min(200, int(opts.get("height") or 120)))
        start = max(0, min(THUMB_PAGES, int(opts.get("start") or 0)))
        count = max(1, min(THUMB_PAGES, int(opts.get("count") or THUMB_PAGES)))
    except (TypeError, ValueError):
        return {"error": "invalid_input"}
    out = []
    for i in range(start, min(len(src), THUMB_PAGES, start + count)):
        page = src[i]
        _w, h = page.get_size()
        img = _render(page, height / max(h, 1))[0].to_pil().convert("RGB")
        page.close()
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=70)
        out.append("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode())
    return {"pages": len(src), "start": start, "thumbs": out}


def run(request: dict) -> dict:
    op = request["op"]
    sources = [str(s) for s in request["sources"]]
    opts = request.get("opts") or {}
    try:
        # Zonder bestand terug: het antwoord zelf (info, inspect, thumbs)
        if op == "thumbs":
            return thumbs(sources, opts)
        if op in ANSWERS:
            return ANSWERS[op](sources, opts)
        files = OPS[op](sources, Path(request["out"]), opts)
    except Fail as e:
        return {"error": e.code}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        # Opties van het verkeerde type (een getal waar tekst hoort): de invoer, niet het bestand
        return {"error": "invalid_input"}
    made = []
    for path, suffix, *name in files:
        item = {"path": str(path), "suffix": suffix}
        if name:
            item["name"] = name[0]  # rename: the whole name of the result, not a suffix
        made.append(item)
    return {"files": made}


def main() -> None:
    request = json.loads(sys.stdin.read())
    memory = int(request.get("memory_mb", 2048)) * 1024 * 1024
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        resource.setrlimit(resource.RLIMIT_AS, (memory, hard))
    except (ValueError, OSError):
        pass
    sys.stdout.write(json.dumps(run(request)))


if __name__ == "__main__":
    main()
