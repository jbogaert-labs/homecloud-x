"""PDF tools that came with the Stirling-PDF comparison (docs/tools.md), in the same own process
as work.py and imported only when one of them runs:

- form_fields: the fields of a form as JSON (name, type, value, options), for Fill in a form;
- form_fill (values: {name: text | true | false}, flatten): fill the fields in. pikepdf writes
  the values, pdfium then builds how every field looks (the same engine as the viewer in
  Chrome), so the result reads the same in every reader; `flatten` makes it part of the page;
- orientation: per page how far it has to turn to make its text upright (pages without text
  are listed as scans: the route asks the text recognition about those);
- rename: a copy of the PDF named after its title (the largest text on the first page with
  text, or else the title in the metadata);
- diff: two PDFs compared as images, page by page; what went is red, what came is green.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path

from app.pdftools import pike, work

MAX_FORM_FIELDS = 500
MAX_VALUE = 5000
MAX_OPTIONS = 200


def _kind(field) -> str:
    from pikepdf import form as F

    for cls, name in (
        (F.TextField, "text"),
        (F.CheckboxField, "checkbox"),
        (F.RadioButtonGroup, "radio"),
        (F.ChoiceField, "choice"),
        (F.SignatureField, "signature"),
    ):
        if isinstance(field, cls):
            return name
    return "other"


def _name(value: object) -> str:
    """A PDF name (/Yes) or string as plain text."""
    text = str(value) if value is not None else ""
    return text[1:] if text.startswith("/") else text


def _form(pdf):
    """The form of the PDF as pikepdf reads it; Fail pdf_no_form without fields."""
    import pikepdf
    from pikepdf import form as F

    acro = pdf.Root.get("/AcroForm")
    if not isinstance(acro, pikepdf.Dictionary) or not acro.get("/Fields"):
        raise work.Fail("pdf_no_form")
    try:
        return F.Form(pdf)
    except (pikepdf.PdfError, RuntimeError, ValueError, KeyError, AttributeError):
        raise work.Fail("pdf_no_form") from None


def form_fields(sources: list[str], opts: dict) -> dict:
    """The fields that Fill in a form can set: [{name, type, value, options, multiline,
    read_only, required, max_length, label, can_clear, editable}]; type is text, checkbox,
    radio or choice. Signature fields and buttons are counted in `skipped`."""
    from pikepdf import form as F

    try:
        pdf = pike._open(sources[0], opts.get("password"))
        form = _form(pdf)
    except work.Fail as e:
        return {"error": e.code}
    fields: list[dict] = []
    skipped = 0
    for name, field in form.items():
        if isinstance(field, F.MultipleFieldProxy):
            continue  # several fields with one name: pikepdf cannot tell them apart
        kind = _kind(field)
        if kind in ("signature", "other"):
            skipped += 1
            continue
        if len(fields) >= MAX_FORM_FIELDS:
            skipped += 1
            continue
        entry: dict = {
            "name": str(name)[:300],
            "type": kind,
            "read_only": bool(field.is_read_only),
            "required": bool(field.is_required),
        }
        try:
            label = field._field.alternate_name
        except (AttributeError, RuntimeError):
            label = ""
        entry["label"] = str(label or "")[:300]
        if kind == "text":
            entry["value"] = str(field.value or "")[:MAX_VALUE]
            entry["multiline"] = bool(field.is_multiline)
            entry["max_length"] = field.max_length
        elif kind == "checkbox":
            entry["value"] = bool(field.checked)
        elif kind == "radio":
            entry["options"] = [_name(o.on_value) for o in field.options][:MAX_OPTIONS]
            current = _name(field.value)
            entry["value"] = current if current in entry["options"] else ""
            entry["can_clear"] = bool(field.can_toggle_off)
        else:
            entry["options"] = [str(o.display_value) for o in field.options][:MAX_OPTIONS]
            entry["value"] = str(field.value or "")[:MAX_VALUE]
            entry["editable"] = bool(field.is_combobox and field.allow_edit)
        fields.append(entry)
    return {"pages": len(pdf.pages), "fields": fields, "skipped": skipped}


def _widgets(field) -> list:
    """The widget annotations of a field: its kids, or the field itself."""
    import pikepdf

    raw = field._field.obj
    kids = raw.get("/Kids")
    if isinstance(kids, pikepdf.Array):
        return [k for k in kids if isinstance(k, pikepdf.Dictionary)]
    return [raw]


def op_form_fill(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf
    import pypdfium2.raw as c
    from pikepdf import form as F

    values = opts.get("values")
    if not isinstance(values, dict) or not values or len(values) > MAX_FORM_FIELDS:
        raise ValueError("values")
    flatten = opts.get("flatten") is True
    pdf = pike._open(sources[0], opts.get("password"))
    form = _form(pdf)
    done = 0
    for name, field in form.items():
        if name not in values or isinstance(field, F.MultipleFieldProxy):
            continue
        value, kind = values[name], _kind(field)
        if kind == "text":
            if not isinstance(value, str) or len(value) > MAX_VALUE:
                raise ValueError("text")
            field.value = value
        elif kind == "checkbox":
            if not isinstance(value, bool):
                raise ValueError("checkbox")
            field.checked = value
        elif kind == "radio":
            names = {_name(o.on_value): o.on_value for o in field.options}
            if value in ("", None):
                # No option: only a group that allows it (a reader cannot do it otherwise either)
                if not field.can_toggle_off:
                    raise ValueError("radio")
                field._field.obj.V = pikepdf.Name.Off
                for widget in _widgets(field):
                    widget.AS = pikepdf.Name.Off
            elif isinstance(value, str) and value in names:
                field.value = names[value]
            else:
                raise ValueError("radio")
        elif kind == "choice":
            known = [str(o.display_value) for o in field.options]
            free = bool(field.is_combobox and field.allow_edit)
            if not isinstance(value, str) or len(value) > MAX_VALUE:
                raise ValueError("choice")
            if value and value not in known and not free:
                raise ValueError("choice")
            field.value = value
        else:
            continue
        if kind in ("text", "choice"):
            # How the field looks is built again below, from the new value
            for widget in _widgets(field):
                if "/AP" in widget:
                    del widget["/AP"]
        done += 1
    if not done:
        raise ValueError("no field of this form")
    filled = out / "filled.pdf"
    pdf.save(filled)
    pdf.close()
    # pdfium builds the looks of the fields (a page that loads with a form does that)
    doc = work._open(str(filled))
    try:
        doc.init_forms()
    except Exception:  # noqa: BLE001 - a form pdfium cannot start: the values are in anyway
        pass
    for i in range(len(doc)):
        page = doc[i]
        if flatten:
            c.FPDFPage_Flatten(page.raw, c.FLAT_NORMALDISPLAY)
        page.close()
    target = out / "out.pdf"
    work._save(doc, target)
    doc.close()
    filled.unlink()
    return [(target, "ingevuld")]


# --- which way is up ------------------------------------------------------------------------

ANGLE_CHARS = 1500


def _page_turn(page) -> int | None:
    """How far the page has to turn (clockwise: 0, 90, 180 or 270) to make its text upright,
    from the direction of its visible characters; None without text (a scan)."""
    import pypdfium2.raw as c

    if not work.has_text(page):
        return None
    votes = [0, 0, 0, 0]
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        step = max(1, count // ANGLE_CHARS)
        for k in range(0, count, step):
            if c.FPDFText_GetUnicode(textpage.raw, k) <= 32:
                continue
            angle = c.FPDFText_GetCharAngle(textpage.raw, k)
            if angle < 0:
                continue
            votes[round(math.degrees(angle) / 90) % 4] += 1
    finally:
        textpage.close()
    if not sum(votes):
        return None
    # The characters run at `best` (counter-clockwise, on the page before its own rotation);
    # the page shows upright when it is turned by the same amount clockwise
    best = max(range(4), key=lambda q: votes[q]) * 90
    return (best - page.get_rotation()) % 360


def orientation(sources: list[str], opts: dict) -> dict:
    """{"pages", "turns": {page (from 1): degrees clockwise}, "scans": [pages without text]}."""
    try:
        src = work._open(sources[0], opts.get("password"))
    except work.Fail as e:
        return {"error": e.code}
    turns: dict[str, int] = {}
    scans: list[int] = []
    for i in range(len(src)):
        page = src[i]
        turn = _page_turn(page)
        page.close()
        if turn is None:
            scans.append(i + 1)
        elif turn:
            turns[str(i + 1)] = turn
    return {"pages": len(src), "turns": turns, "scans": scans}


# --- a name from the title ------------------------------------------------------------------

TITLE_CHARS = 6000
TITLE_PAGES = 3
JUNK_TITLES = ("untitled", "naamloos", "document", "microsoft word", "powerpoint presentation")


def _text_title(page) -> str:
    """The largest text of the page: the first line in the biggest letters, with the lines of
    the same size right after it (a title over two lines)."""
    import ctypes

    import pypdfium2.raw as c

    textpage = page.get_textpage()
    try:
        chars = work._page_chars(textpage)[:TITLE_CHARS]
        lines: list[tuple[str, float]] = []
        letters: list[str] = []
        heights: list[float] = []

        def close() -> None:
            text = " ".join("".join(letters).split())
            if sum(ch.isalnum() for ch in text) >= 3 and heights:
                heights.sort()
                lines.append((text, heights[len(heights) // 2]))
            letters.clear()
            heights.clear()

        rect = c.FS_RECTF()
        for k, ch in enumerate(chars):
            if ch in "\r\n":
                close()
                continue
            if not ch.isspace() and c.FPDFText_GetLooseCharBox(textpage.raw, k, ctypes.byref(rect)):
                height = abs(rect.top - rect.bottom)
                # Other letters than the run so far: a new run (a heading right above text)
                if heights and not 0.85 <= height / max(heights[0], 0.01) <= 1.18:
                    close()
                heights.append(height)
            letters.append(ch)
        close()
    finally:
        textpage.close()
    if not lines:
        return ""
    biggest = max(h for _t, h in lines)
    first = next(k for k, (_t, h) in enumerate(lines) if h >= biggest * 0.9)
    parts = []
    for text, height in lines[first : first + 3]:
        if height < biggest * 0.9:
            break
        parts.append(text)
    return work._title(" ".join(parts))


def op_rename(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str, str]]:
    src = work._open(sources[0], opts.get("password"))
    title = ""
    for i in range(min(len(src), TITLE_PAGES)):
        page = src[i]
        if work.has_text(page):
            title = _text_title(page)
        page.close()
        if title:
            break
    if not title:
        meta = work._title(str(src.get_metadata_dict(skip_empty=True).get("Title") or ""))
        if meta and not meta.lower().startswith(JUNK_TITLES) and "." not in meta[-5:]:
            title = meta
    src.close()
    if not title:
        raise work.Fail("pdf_no_title")
    target = out / "out.pdf"
    shutil.copyfile(sources[0], target)
    return [(target, "", title)]


# --- two PDFs compared as images ------------------------------------------------------------

DIFF_PAGES = 300


def op_diff(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Compare two PDFs as you see them, page by page: the result shows the second PDF in
    grey, with what the first one had and the second has not in red, and what is new in
    green. `dpi` (50 to 150) is how fine it looks; pages that only one of them has are
    marked whole."""
    from PIL import Image, ImageChops, ImageFilter

    if len(sources) != 2:
        raise ValueError("two PDFs")
    dpi = max(50, min(150, int(opts.get("dpi", 100))))
    first = work._open(sources[0], opts.get("password"))
    second = work._open(sources[1], opts.get("password"))
    total = max(len(first), len(second))
    if total > DIFF_PAGES:
        raise work.Fail("pdf_too_many")
    dest = work._new()
    changed = 0
    for i in range(total):
        sides = []
        for doc in (first, second):
            if i < len(doc):
                page = doc[i]
                sides.append(work._render(page, dpi / 72)[0].to_pil().convert("L"))
                page.close()
            else:
                sides.append(None)
        size = (
            max(s.width for s in sides if s is not None),
            max(s.height for s in sides if s is not None),
        )
        a, b = (
            Image.new("L", size, 255) if s is None else _on_canvas(s, size)  # a missing page
            for s in sides
        )
        # A little blur: two programs draw the same letter with slightly other edges
        soft_a, soft_b = (s.filter(ImageFilter.GaussianBlur(0.8)) for s in (a, b))
        gone = ImageChops.subtract(soft_b, soft_a).point(lambda v: 255 if v > 48 else 0)
        came = ImageChops.subtract(soft_a, soft_b).point(lambda v: 255 if v > 48 else 0)
        # A little thicker: a changed comma is also seen
        gone, came = (m.filter(ImageFilter.MaxFilter(3)) for m in (gone, came))
        if sides[0] is None or sides[1] is None or gone.getbbox() or came.getbbox():
            changed += 1
        base = Image.blend(b, Image.new("L", size, 255), 0.55).convert("RGB")
        base.paste((214, 39, 40), mask=gone)
        base.paste((30, 150, 70), mask=came)
        if sides[0] is None or sides[1] is None:
            tint = (30, 150, 70) if sides[0] is None else (214, 39, 40)
            base = Image.blend(base, Image.new("RGB", size, tint), 0.25)
        work._pil_page(dest, base, dpi, 90)
    target = out / "out.pdf"
    work._save(dest, target)
    label = "geen verschillen" if not changed else f"{changed} van {total} pagina's anders"
    return [(target, label)]


def _on_canvas(img, size: tuple[int, int]):
    from PIL import Image

    if img.size == size:
        return img
    canvas = Image.new("L", size, 255)
    canvas.paste(img, (0, 0))
    return canvas


# --- a skewed scan straight ------------------------------------------------------------------

DESKEW_DPI = 100


def op_deskew(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Straighten skewed scans. Per page the slant of the lines of text is measured on a small
    grey picture (app.ocr.deskew, the same measure the text recognition uses; up to 12 degrees),
    and the content of the page is turned back around its middle. Nothing becomes a picture: the
    scan, a text layer under it and the size of the page stay as they are. `spec` limits the
    pages; a page that is straight is left untouched."""
    import pypdfium2.raw as c

    from app.ocr import deskew

    src = work._open(sources[0], opts.get("password"))
    turned = 0
    for i in sorted(set(work.parse_spec(opts.get("spec"), len(src)))):
        page = src[i]
        bitmap, _ = work._render(page, DESKEW_DPI / 72, grayscale=True)
        angle = deskew.measure(bitmap.to_pil().convert("L"))
        if angle:
            # Counter-clockwise as you see the page, and so also in the space of the page (its own
            # /Rotate is a turn around the same middle): x' = cos*x - sin*y, y' = sin*x + cos*y
            x0, y0, x1, y1 = page.get_cropbox()
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            m = (cos, sin, -sin, cos, cx - cos * cx + sin * cy, cy - sin * cx - cos * cy)
            if not c.FPDFPage_TransFormWithClip(page.raw, c.FS_MATRIX(*m), None):
                raise work.Fail("pdf_unreadable")
            c.FPDFPage_TransformAnnots(page.raw, *m)
            turned += 1
        page.close()
    target = out / "out.pdf"
    work._save(src, target)
    return [(target, f"{turned} rechtgezet")]


OPS = {"form_fill": op_form_fill, "rename": op_rename, "diff": op_diff, "deskew": op_deskew}
ANSWERS = {"form_fields": form_fields, "orientation": orientation}
