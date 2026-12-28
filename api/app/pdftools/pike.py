"""De PDF-bewerkingen die de structuur van de PDF aanpassen (Stirling-achtig, 7-12): met pikepdf
(qpdf), in hetzelfde eigen proces als work.py. pypdfium2 kan geen wachtwoord zetten, geen
metadata schrijven en geen objecten weghalen; pikepdf wel.

- protect (user_password, owner_password, print, copy, modify, annotate, forms): een wachtwoord
  erop (AES-256) en/of rechten (afdrukken, kopiëren, wijzigen, opmerkingen, formulieren);
- metadata (title, author, subject, keywords, creator, producer): wijzigen; None = laten zoals
  het is, "" = weghalen; ook in de XMP;
- repair: openen met herstel en opnieuw schrijven (qpdf herbouwt de xref); lukt dat niet, dan de
  pagina's via pdfium naar een nieuw document;
- sanitize (js, files, links, xmp): JavaScript, bijlagen, links en/of metadata eruit;
- remove_annots (forms): alle opmerkingen weg (forms true: ook de formuliervelden);
- overlay (mode over | under, repeat cycle | first | once): de pagina's van de tweede PDF over
  (of onder) die van de eerste, bijv. briefpapier;
- single_page: alle pagina's onder elkaar op één lange pagina;
- split_size (max_mb): in delen van hooguit zoveel MB;
- attach (names): de andere bronnen als bijlage in de eerste PDF (names: de bestandsnamen, de
  route vult ze in);
- attachments: de bijlagen eruit halen (elk een eigen bestand);
- bookmarks (toc: [{title, level, page}]): de bladwijzers vervangen (een lege lijst: alle weg);
- shrink (not an op of its own: Compress with mode images): the images in the PDF smaller, the
  text, the vectors and the layer of text recognition stay;
- unlock_forms: the fields of a form can be filled in again (read-only off);
- remove_signatures: the certificate signatures go, the rest of the form stays;
- remove_attachments (remove: names, or all of them);
- sections (cols, rows, spec): every page cut into a grid of pages;
- add_outline: a bookmark per merged file (Merge with toc).
"""

from __future__ import annotations

import io
import math
import re
from pathlib import Path

MAX_TEXT = 1000
MAX_PASSWORD = 128
# Acrobat en de meeste lezers: hooguit 200 inch (14.400 pt) per zijde
MAX_SIDE = 14_400.0


def _fail(code: str):
    from app.pdftools.work import Fail

    return Fail(code)


def _open(path: str, password: str | None = None):
    import pikepdf

    from app.pdftools.work import MAX_PAGES

    if password is not None and not isinstance(password, str):
        raise ValueError("password")
    try:
        pdf = pikepdf.open(path, password=password or "", attempt_recovery=True)
    except pikepdf.PasswordError:
        raise _fail("pdf_password") from None
    except (pikepdf.PdfError, OSError):
        raise _fail("pdf_unreadable") from None
    if len(pdf.pages) > MAX_PAGES:
        pdf.close()
        raise _fail("pdf_too_many")
    return pdf


def _text(opts: dict, key: str) -> str | None:
    v = opts.get(key)
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > MAX_TEXT:
        raise ValueError(key)
    return v


def _flag(opts: dict, key: str, default: bool) -> bool:
    v = opts.get(key, default)
    if not isinstance(v, bool):
        raise ValueError(key)
    return v


def _save(pdf, target: Path, **kw) -> None:
    pdf.save(target, **kw)
    pdf.close()


def op_protect(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    user = _text(opts, "user_password") or ""
    owner = _text(opts, "owner_password") or ""
    if len(user) > MAX_PASSWORD or len(owner) > MAX_PASSWORD:
        raise ValueError("password")
    perms = {k: _flag(opts, k, True) for k in ("print", "copy", "modify", "annotate", "forms")}
    if not user and not owner:
        raise ValueError("geen wachtwoord")
    pdf = _open(sources[0], opts.get("password"))
    allow = pikepdf.Permissions(
        accessibility=True,
        extract=perms["copy"],
        modify_annotation=perms["annotate"],
        modify_assembly=perms["modify"],
        modify_form=perms["forms"],
        modify_other=perms["modify"],
        print_lowres=perms["print"],
        print_highres=perms["print"],
    )
    target = out / "out.pdf"
    # Zonder eigenaarswachtwoord: een willekeurig (anders kan iedereen de rechten eraf halen)
    if not owner:
        import secrets

        owner = secrets.token_urlsafe(24)
    _save(pdf, target, encryption=pikepdf.Encryption(user=user, owner=owner, R=6, allow=allow))
    return [(target, "")]


# docinfo-sleutel -> XMP-sleutel
META = {
    "title": ("/Title", "dc:title"),
    "author": ("/Author", "dc:creator"),
    "subject": ("/Subject", "dc:description"),
    "keywords": ("/Keywords", "pdf:Keywords"),
    "creator": ("/Creator", "xmp:CreatorTool"),
    "producer": ("/Producer", "pdf:Producer"),
}


CUSTOM_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,59}")
MAX_CUSTOM = 20
DATES = {"created": ("/CreationDate", "xmp:CreateDate"), "modified": ("/ModDate", "xmp:ModifyDate")}


def _pdf_date(value: str) -> tuple[str, str]:
    """An ISO date or date and time ("2026-12-28", "2026-12-28T15:22") as a PDF date string
    and as the ISO form for the XMP; without a time zone it is written without one."""
    from datetime import datetime

    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        raise ValueError("date") from None
    text = moment.strftime("D:%Y%m%d%H%M%S")
    offset = moment.utcoffset()
    if offset is not None:
        minutes = round(offset.total_seconds() / 60)
        sign = "+" if minutes >= 0 else "-"
        text += f"{sign}{abs(minutes) // 60:02d}'{abs(minutes) % 60:02d}'" if minutes else "Z"
    return text, moment.isoformat(timespec="seconds")


def op_metadata(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Change the metadata: the six fields of META, `created` and `modified` (an ISO date, with
    or without a time) and `custom` ({name: text}, fields of your own in the document info).
    None leaves a field as it is, "" removes it."""
    import pikepdf

    changes = {k: _text(opts, k) for k in META}
    dates = {k: _text(opts, k) for k in DATES}
    custom = opts.get("custom") or {}
    if not isinstance(custom, dict) or len(custom) > MAX_CUSTOM:
        raise ValueError("custom")
    taken = {info_key for info_key, _ in (*META.values(), *DATES.values())} | {"/Trapped"}
    for key, value in custom.items():
        ok = isinstance(key, str) and CUSTOM_KEY.fullmatch(key) and f"/{key}" not in taken
        if not ok or not isinstance(value, str) or len(value) > MAX_TEXT:
            raise ValueError("custom")
    stamps = {k: _pdf_date(v) for k, v in dates.items() if v}
    pdf = _open(sources[0], opts.get("password"))
    has_xmp = "/Metadata" in pdf.Root
    for key, value in changes.items():
        if value is None:
            continue
        info_key, xmp_key = META[key]
        if value:
            pdf.docinfo[info_key] = pikepdf.String(value)
        elif info_key in pdf.docinfo:
            del pdf.docinfo[info_key]
    for key, value in dates.items():
        if value is None:
            continue
        info_key = DATES[key][0]
        if value:
            pdf.docinfo[info_key] = pikepdf.String(stamps[key][0])
        elif info_key in pdf.docinfo:
            del pdf.docinfo[info_key]
    for key, value in custom.items():
        if value:
            pdf.docinfo[f"/{key}"] = pikepdf.String(value)
        elif f"/{key}" in pdf.docinfo:
            del pdf.docinfo[f"/{key}"]
    if has_xmp:
        # De XMP volgt de docinfo (anders tonen sommige lezers de oude titel)
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            for key, value in changes.items():
                if value is None:
                    continue
                xmp_key = META[key][1]
                if value:
                    meta[xmp_key] = [value] if xmp_key == "dc:creator" else value
                elif xmp_key in meta:
                    del meta[xmp_key]
            for key, value in dates.items():
                if value is None:
                    continue
                xmp_key = DATES[key][1]
                if value:
                    meta[xmp_key] = stamps[key][1]
                elif xmp_key in meta:
                    del meta[xmp_key]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_repair(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    target = out / "out.pdf"
    try:
        pdf = _open(sources[0], opts.get("password"))
        _save(pdf, target, fix_metadata_version=True)
        return [(target, "")]
    except Exception as e:  # noqa: BLE001 - dan via pdfium
        if getattr(e, "code", "") == "pdf_password":
            raise
    from app.pdftools import work

    src = work._open(sources[0], opts.get("password"))
    dest = work._new()
    dest.import_pages(src)
    work._save(dest, target)
    return [(target, "")]


def _annots(page) -> list:
    return list(page.obj.get("/Annots") or [])


def _strip_js_action(obj) -> None:
    """Een /A of /AA met JavaScript weg uit een woordenboek (pagina, annotatie, veld)."""
    import pikepdf

    if "/AA" in obj:
        del obj["/AA"]
    action = obj.get("/A")
    if isinstance(action, pikepdf.Dictionary) and action.get("/S") == pikepdf.Name.JavaScript:
        del obj["/A"]


def op_sanitize(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    js = _flag(opts, "js", True)
    files = _flag(opts, "files", True)
    links = _flag(opts, "links", False)
    xmp = _flag(opts, "xmp", False)
    fonts = _flag(opts, "fonts", False)
    if not (js or files or links or xmp or fonts):
        raise ValueError("niets gekozen")
    pdf = _open(sources[0], opts.get("password"))
    root = pdf.Root
    if fonts:
        # The font programs themselves go; a reader then draws the text with a font of its own
        for obj in pdf.objects:
            if not isinstance(obj, pikepdf.Dictionary):
                continue
            if obj.get("/Type") == pikepdf.Name.FontDescriptor:
                for key in ("/FontFile", "/FontFile2", "/FontFile3"):
                    if key in obj:
                        del obj[key]
    names = root.get("/Names")
    if js:
        if isinstance(names, pikepdf.Dictionary) and "/JavaScript" in names:
            del names["/JavaScript"]
        if "/OpenAction" in root:
            action = root.OpenAction
            if (
                isinstance(action, pikepdf.Dictionary)
                and action.get("/S") == pikepdf.Name.JavaScript
            ):
                del root["/OpenAction"]
        if "/AA" in root:
            del root["/AA"]
        acro = root.get("/AcroForm")
        for field in (acro.get("/Fields") or []) if isinstance(acro, pikepdf.Dictionary) else []:
            if isinstance(field, pikepdf.Dictionary):
                _strip_js_action(field)
    if files:
        if isinstance(names, pikepdf.Dictionary) and "/EmbeddedFiles" in names:
            del names["/EmbeddedFiles"]
        if "/AF" in root:
            del root["/AF"]
    if xmp:
        if "/Metadata" in root:
            del root["/Metadata"]
        for key in list(pdf.docinfo.keys()):
            del pdf.docinfo[key]
    for page in pdf.pages:
        if js:
            _strip_js_action(page.obj)
        keep = []
        changed = False
        for annot in _annots(page):
            kind = annot.get("/Subtype") if isinstance(annot, pikepdf.Dictionary) else None
            if files and kind == pikepdf.Name.FileAttachment:
                changed = True
                continue
            if links and kind == pikepdf.Name.Link:
                changed = True
                continue
            if js and isinstance(annot, pikepdf.Dictionary):
                _strip_js_action(annot)
            keep.append(annot)
        if changed:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array(keep))
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_remove_annots(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    forms = _flag(opts, "forms", False)
    pdf = _open(sources[0], opts.get("password"))
    for page in pdf.pages:
        if "/Annots" not in page.obj:
            continue
        keep = [
            a
            for a in _annots(page)
            if not forms
            and isinstance(a, pikepdf.Dictionary)
            and a.get("/Subtype") == pikepdf.Name.Widget
        ]
        if keep:
            page.obj.Annots = pdf.make_indirect(pikepdf.Array(keep))
        else:
            del page.obj["/Annots"]
    if forms and "/AcroForm" in pdf.Root:
        del pdf.Root["/AcroForm"]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


MAX_LAYERS = 10


def op_overlay(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """The pages of the other PDFs over (or under) those of the first. With more than one
    layer file `order` says how their pages follow each other: sequence (file after file) or
    interleave (a page of each in turn). `repeat`: cycle, first or once."""
    if not 2 <= len(sources) <= MAX_LAYERS + 1:
        raise ValueError("twee PDF's")
    mode = opts.get("mode", "over")
    repeat = opts.get("repeat", "cycle")
    order = opts.get("order", "sequence")
    if mode not in ("over", "under") or repeat not in ("cycle", "first", "once"):
        raise ValueError("mode")
    if order not in ("sequence", "interleave"):
        raise ValueError("order")
    base = _open(sources[0], opts.get("password"))
    layers = [_open(path) for path in sources[1:]]
    if order == "interleave":
        longest = max(len(layer.pages) for layer in layers)
        pages = [layer.pages[k] for k in range(longest) for layer in layers if k < len(layer.pages)]
    else:
        pages = [page for layer in layers for page in layer.pages]
    count = len(pages)
    if not count:
        raise _fail("pdf_pages")
    for i, page in enumerate(base.pages):
        if repeat == "cycle":
            j = i % count
        elif repeat == "first":
            j = 0
        else:
            if i >= count:
                break
            j = i
        if mode == "over":
            page.add_overlay(pages[j])
        else:
            page.add_underlay(pages[j])
    target = out / "out.pdf"
    _save(base, target)
    for layer in layers:
        layer.close()
    return [(target, "")]


def op_single_page(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    src = _open(sources[0], opts.get("password"))
    sizes = []
    for page in src.pages:
        box = page.trimbox if "/TrimBox" in page.obj else page.mediabox
        w, h = float(box[2]) - float(box[0]), float(box[3]) - float(box[1])
        if int(page.obj.get("/Rotate", 0)) % 180:
            w, h = h, w
        sizes.append((w, h))
    width = max(w for w, _ in sizes)
    height = sum(h for _, h in sizes)
    scale = min(1.0, MAX_SIDE / height, MAX_SIDE / width)
    dest = pikepdf.new()
    sheet = dest.add_blank_page(page_size=(width * scale, height * scale))
    y = height * scale
    for page, (w, h) in zip(src.pages, sizes, strict=True):
        y -= h * scale
        x = (width - w) * scale / 2
        sheet.add_overlay(page, pikepdf.Rectangle(x, y, x + w * scale, y + h * scale))
    target = out / "out.pdf"
    _save(dest, target)
    src.close()
    return [(target, "")]


def _size(pdf) -> int:
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.tell()


def op_split_size(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Delen van hooguit max_mb (een pagina die alleen al groter is, wordt een eigen deel).
    Meten = het deel opslaan in het geheugen; dat gebeurt na elke pagina (hooguit MAX_PAGES)."""
    import pikepdf

    max_mb = opts.get("max_mb", 10)
    if isinstance(max_mb, bool) or not isinstance(max_mb, int | float) or not 0.1 <= max_mb <= 500:
        raise ValueError("max_mb")
    limit = int(max_mb * 1024 * 1024)
    src = _open(sources[0], opts.get("password"))
    count = len(src.pages)
    groups: list[list[int]] = []
    if _size(src) <= limit:
        groups = [list(range(count))]
    else:
        current: list[int] = []
        part = pikepdf.new()
        for i in range(count):
            part.pages.append(src.pages[i])
            if current and _size(part) > limit:
                groups.append(current)
                part.close()
                part = pikepdf.new()
                part.pages.append(src.pages[i])
                current = []
            current.append(i)
        groups.append(current)
        part.close()
    files = []
    for k, group in enumerate(groups, 1):
        dest = pikepdf.new()
        for i in group:
            dest.pages.append(src.pages[i])
        target = out / f"deel-{k}.pdf"
        _save(dest, target)
        first, last = group[0] + 1, group[-1] + 1
        files.append((target, f"p{first}" if first == last else f"p{first}-{last}"))
    src.close()
    return files


MAX_ATTACH = 50
MAX_TOC = 1000
MAX_LEVEL = 6


def _file_name(name: object, fallback: str) -> str:
    """Een veilige bestandsnaam (zonder map, zonder stuurtekens), hooguit 200 tekens."""
    if not isinstance(name, str):
        return fallback
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip().strip(".")
    return name[:200] or fallback


def op_attach(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    names = opts.get("names") or []
    if len(sources) < 2 or len(sources) > MAX_ATTACH + 1 or not isinstance(names, list):
        raise ValueError("bijlagen")
    pdf = _open(sources[0], opts.get("password"))
    used: set[str] = set(pdf.attachments.keys())
    for i, path in enumerate(sources[1:], 1):
        name = _file_name(names[i] if i < len(names) else None, f"bijlage-{i}")
        base, dot, ext = name.rpartition(".")
        k = 2
        while name in used:  # dezelfde naam twee keer: (2), (3), ...
            name = f"{base} ({k}).{ext}" if dot else f"{ext} ({k})"
            k += 1
        used.add(name)
        data = Path(path).read_bytes()
        pdf.attachments[name] = pikepdf.AttachedFileSpec(pdf, data, filename=name)
    if _flag(opts, "portfolio", False):
        # A portfolio: a reader opens on the list of files instead of on the first page
        pdf.Root.Collection = pikepdf.Dictionary(Type=pikepdf.Name.Collection, View=pikepdf.Name.D)
        pdf.Root.PageMode = pikepdf.Name.UseAttachments
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_remove_attachments(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Take attachments out of the PDF: the ones named in `remove`, or all of them."""
    import pikepdf

    wanted = opts.get("remove")
    if wanted is not None and (
        not isinstance(wanted, list)
        or len(wanted) > MAX_ATTACH * 4
        or not all(isinstance(n, str) for n in wanted)
    ):
        raise ValueError("remove")
    pdf = _open(sources[0], opts.get("password"))
    names = list(pdf.attachments.keys())
    gone = [n for n in names if not wanted or n in wanted]
    if not gone:
        raise _fail("pdf_no_attachments")
    for name in gone:
        del pdf.attachments[name]
    if len(gone) == len(names):
        if "/Collection" in pdf.Root:
            del pdf.Root["/Collection"]
        if pdf.Root.get("/PageMode") == pikepdf.Name.UseAttachments:
            del pdf.Root["/PageMode"]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_attachments(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    pdf = _open(sources[0], opts.get("password"))
    files = []
    for k, (key, spec) in enumerate(pdf.attachments.items(), 1):
        if k > MAX_ATTACH * 4:
            break
        name = _file_name(getattr(spec, "filename", None) or key, f"bijlage-{k}")
        stem, dot, ext = name.rpartition(".")
        if not dot or not ext.isalnum() or len(ext) > 10:
            stem, ext = name, "bin"
        target = out / f"bijlage-{k}.{ext.lower()}"
        target.write_bytes(spec.get_file().read_bytes())
        files.append((target, stem))
    pdf.close()
    if not files:
        raise _fail("pdf_no_attachments")
    return files


def op_bookmarks(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    import pikepdf

    toc = opts.get("toc")
    if not isinstance(toc, list) or len(toc) > MAX_TOC:
        raise ValueError("toc")
    pdf = _open(sources[0], opts.get("password"))
    count = len(pdf.pages)
    items: list[tuple[int, str, int]] = []
    previous = 0
    for entry in toc:
        if not isinstance(entry, dict):
            raise ValueError("toc")
        title, level, page = entry.get("title"), entry.get("level", 1), entry.get("page", 1)
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("title")
        if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= MAX_LEVEL:
            raise ValueError("level")
        if level > previous + 1:  # een niveau overslaan kan niet
            raise ValueError("level")
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= count:
            pdf.close()
            raise _fail("pdf_pages")
        items.append((level, title.strip(), page - 1))
        previous = level
    with pdf.open_outline() as outline:
        outline.root.clear()
        stack: list[list] = [outline.root]
        for level, title, index in items:
            item = pikepdf.OutlineItem(title, index)
            del stack[level:]
            stack[level - 1].append(item)
            stack.append(item.children)
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_remove_images(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Alle afbeeldingen eruit (Stirling "afbeeldingen verwijderen"): de Do-opdrachten naar een
    beeld-XObject en ingebedde beelden (BI/ID/EI) gaan uit de inhoud van elke pagina (en van
    formulieren erin); de tekst en de vormen blijven."""
    import pikepdf

    pdf = _open(sources[0], opts.get("password"))
    removed = 0

    def images_of(resources) -> set[str]:
        names: set[str] = set()
        xobjects = resources.get("/XObject") if resources is not None else None
        if xobjects is None:
            return names
        for key, obj in xobjects.items():
            if obj.get("/Subtype") == "/Image":
                names.add(str(key))
        return names

    def clean(holder, resources, depth=0) -> None:
        nonlocal removed
        if depth > 5:
            return
        names = images_of(resources)
        ops = pikepdf.parse_content_stream(holder)
        kept = []
        for operands, operator in ops:
            op = str(operator)
            if op == "INLINE IMAGE":
                removed += 1
                continue
            if op == "Do" and operands and str(operands[0]) in names:
                removed += 1
                continue
            kept.append((operands, operator))
        data = pikepdf.unparse_content_stream(kept)
        if isinstance(holder, pikepdf.Page):
            holder.obj.Contents = pdf.make_stream(data)
        else:
            holder.write(data)
        xobjects = resources.get("/XObject") if resources is not None else None
        if xobjects is not None:
            for key in list(xobjects.keys()):
                obj = xobjects[key]
                if obj.get("/Subtype") == "/Form":
                    clean(obj, obj.get("/Resources"), depth + 1)
                elif str(key) in names:
                    del xobjects[key]

    for page in pdf.pages:
        clean(page, page.obj.get("/Resources"))
    if not removed:
        pdf.close()
        raise _fail("pdf_no_images")
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def _js_text(obj) -> str:
    import pikepdf

    js = obj.get("/JS")
    if isinstance(js, pikepdf.Stream):
        return js.read_bytes().decode("latin-1", "replace")
    return str(js) if js is not None else ""


def op_javascript(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Alle JavaScript in de PDF als tekst (Stirling "JavaScript tonen"): van het document
    (Names/JavaScript), het openen (OpenAction), de pagina's (AA) en de knoppen/links."""
    import pikepdf

    pdf = _open(sources[0], opts.get("password"))
    found: list[tuple[str, str]] = []

    def action(where: str, act) -> None:
        for _ in range(20):  # een keten van Next-acties
            if not isinstance(act, pikepdf.Dictionary):
                return
            if act.get("/S") == "/JavaScript":
                found.append((where, _js_text(act)))
            act = act.get("/Next")

    names = pdf.Root.get("/Names")
    tree = names.get("/JavaScript") if names is not None else None
    if tree is not None:
        for name, act in pikepdf.NameTree(tree).items():
            action(f"Document: {name}", act)
    action("Bij openen", pdf.Root.get("/OpenAction"))
    aa = pdf.Root.get("/AA")
    if isinstance(aa, pikepdf.Dictionary):
        for key, act in aa.items():
            action(f"Document {key}", act)
    for n, page in enumerate(pdf.pages, 1):
        page_aa = page.obj.get("/AA")
        if isinstance(page_aa, pikepdf.Dictionary):
            for key, act in page_aa.items():
                action(f"Pagina {n} {key}", act)
        for annot in _annots(page):
            label = str(annot.get("/T", annot.get("/Subtype", "")))
            action(f"Pagina {n}, {label}", annot.get("/A"))
            annot_aa = annot.get("/AA")
            if isinstance(annot_aa, pikepdf.Dictionary):
                for key, act in annot_aa.items():
                    action(f"Pagina {n}, {label} {key}", act)
    pdf.close()
    target = out / "out.txt"
    if found:
        text = "\n\n".join(f"// {where}\n{code}" for where, code in found)
    else:
        text = "Geen JavaScript gevonden in deze PDF.\n"
    target.write_text(text, encoding="utf-8")
    return [(target, "")]


# --- forms and signatures -------------------------------------------------------------------

MAX_FIELDS = 5000
READ_ONLY = 1  # /Ff bit 1
# /F of a widget: ReadOnly (7), Locked (8), LockedContents (10)
WIDGET_LOCKS = 64 | 128 | 512


def _fields(pdf):
    """Every field of the form with its parent, the tree of /Kids walked; (field, parent)."""
    import pikepdf

    acro = pdf.Root.get("/AcroForm")
    top = acro.get("/Fields") if isinstance(acro, pikepdf.Dictionary) else None
    if not isinstance(top, pikepdf.Array):
        return
    seen: set[tuple[int, int]] = set()
    todo = [(field, None) for field in top]
    while todo:
        field, parent = todo.pop()
        if not isinstance(field, pikepdf.Dictionary) or field.objgen in seen:
            continue
        if field.objgen != (0, 0):
            seen.add(field.objgen)
        if len(seen) > MAX_FIELDS:
            raise _fail("pdf_too_many")
        yield field, parent
        kids = field.get("/Kids")
        if isinstance(kids, pikepdf.Array):
            todo.extend((kid, field) for kid in kids)


def op_unlock_forms(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """A form whose fields are read-only can be filled in again: the read-only bit of every
    field and the locks of its widgets go, and so does the lock that a signature put on the
    document (/Perms)."""
    pdf = _open(sources[0], opts.get("password"))
    found = 0
    for field, _parent in _fields(pdf):
        found += 1
        flags = field.get("/Ff")
        if flags is not None and int(flags) & READ_ONLY:
            field.Ff = int(flags) & ~READ_ONLY
        if "/Lock" in field:
            del field["/Lock"]
        shown = field.get("/F")
        if shown is not None and int(shown) & WIDGET_LOCKS:
            field.F = int(shown) & ~WIDGET_LOCKS
    if not found:
        raise _fail("pdf_no_form")
    if "/Perms" in pdf.Root:
        del pdf.Root["/Perms"]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


def op_remove_signatures(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Take the certificate signatures out: the signed signature fields and their widgets go,
    the pages and the other fields stay. The PDF is written anew, so the signed bytes are gone
    too."""
    import pikepdf

    pdf = _open(sources[0], opts.get("password"))
    gone: set[tuple[int, int]] = set()
    signed = []
    for field, parent in _fields(pdf):
        kind = field.get("/FT")
        if kind is None and parent is not None:
            kind = parent.get("/FT")
        if kind == pikepdf.Name.Sig and "/V" in field:
            signed.append((field, parent))
            gone.add(field.objgen)
            for kid in field.get("/Kids") or []:
                if isinstance(kid, pikepdf.Dictionary):
                    gone.add(kid.objgen)
    if not signed:
        raise _fail("pdf_no_signatures")
    gone.discard((0, 0))
    acro = pdf.Root.AcroForm
    for field, parent in signed:
        holder = parent.Kids if parent is not None else acro.Fields
        for k in reversed(range(len(holder))):
            item = holder[k]
            # A field written inside the list itself has no number of its own: its content
            # tells it apart from the other fields that are written like that
            if item.objgen == field.objgen and (field.objgen != (0, 0) or item == field):
                del holder[k]
    for page in pdf.pages:
        annots = page.obj.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        keep = [a for a in annots if not (isinstance(a, pikepdf.Dictionary) and a.objgen in gone)]
        if len(keep) != len(annots):
            if keep:
                page.obj.Annots = pdf.make_indirect(pikepdf.Array(keep))
            else:
                del page.obj["/Annots"]
    for key in ("/SigFlags",):
        if key in acro:
            del acro[key]
    if not len(acro.Fields):
        del pdf.Root["/AcroForm"]
    for key in ("/Perms", "/DSS"):
        if key in pdf.Root:
            del pdf.Root[key]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, "")]


# --- cut pages into a grid ------------------------------------------------------------------

MAX_GRID = 8


def op_sections(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    """Cut every page (or the pages of `spec`) into `cols` x `rows` equal parts, each a page of
    its own, from the top left, row by row, as you see the page: a poster over several sheets,
    or a scan of two pages next to each other. Nothing becomes an image."""
    from app.pdftools.work import MAX_PAGES, parse_spec

    cols, rows = int(opts.get("cols", 2)), int(opts.get("rows", 1))
    if not (1 <= cols <= MAX_GRID and 1 <= rows <= MAX_GRID) or cols * rows < 2:
        raise ValueError("grid")
    pdf = _open(sources[0], opts.get("password"))
    count = len(pdf.pages)
    cut = set(parse_spec(opts.get("spec"), count))
    if count + len(cut) * (cols * rows - 1) > MAX_PAGES:
        raise _fail("pdf_too_many")
    for i in range(count):
        page = pdf.pages[i]
        if i not in cut:
            pdf.pages.append(page)
            continue
        x0, y0, x1, y1 = (float(v) for v in page.cropbox)
        rot = int(page.obj.get("/Rotate", 0)) % 360
        for row in range(rows):
            for col in range(cols):
                # The part as you see it (u to the right, v down), then on the page itself
                u0, u1, v0, v1 = col / cols, (col + 1) / cols, row / rows, (row + 1) / rows
                if rot == 90:
                    px, py = (v0, v1), (u0, u1)
                elif rot == 180:
                    px, py = (1 - u1, 1 - u0), (v0, v1)
                elif rot == 270:
                    px, py = (1 - v1, 1 - v0), (1 - u1, 1 - u0)
                else:
                    px, py = (u0, u1), (1 - v1, 1 - v0)
                box = [
                    x0 + px[0] * (x1 - x0),
                    y0 + py[0] * (y1 - y0),
                    x0 + px[1] * (x1 - x0),
                    y0 + py[1] * (y1 - y0),
                ]
                pdf.pages.append(page)
                part = pdf.pages[-1]
                part.mediabox = box
                part.cropbox = box
                for key in ("/TrimBox", "/BleedBox", "/ArtBox", "/Annots"):
                    if key in part.obj:
                        del part.obj[key]
    del pdf.pages[0:count]
    target = out / "out.pdf"
    _save(pdf, target)
    return [(target, f"{cols} x {rows}")]


def add_outline(path: Path, items: list[tuple[str, int]]) -> None:
    """Give the PDF at `path` these bookmarks (title, page from 0), in place of what it had."""
    import pikepdf

    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_outline() as outline:
            outline.root.clear()
            for title, page in items:
                if 0 <= page < len(pdf.pages):
                    outline.root.append(pikepdf.OutlineItem(title[:MAX_TEXT], page))
        pdf.save(path)


# --- smaller, with the text kept ------------------------------------------------------------

MIN_IMAGE_BYTES = 2048
MIN_IMAGE_SIDE = 48
FLAT_COLORS = 256
FLAT_GREYS = 16


def _drawn_sizes(pdf) -> dict[tuple[int, int], tuple[float, float]]:
    """For every image that a page draws: the largest size it is drawn at, in points (the
    width and the height of the unit square under the matrix at its Do). Forms are followed."""
    import pikepdf

    sizes: dict[tuple[int, int], tuple[float, float]] = {}

    def walk(holder, resources, matrix, depth: int) -> None:
        xobjects = resources.get("/XObject") if isinstance(resources, pikepdf.Dictionary) else None
        if not isinstance(xobjects, pikepdf.Dictionary):
            return
        try:
            instructions = pikepdf.parse_content_stream(holder, "q Q cm Do")
        except (pikepdf.PdfError, RuntimeError):
            return
        stack = [matrix]
        for operands, operator in instructions:
            name = str(operator)
            if name == "q":
                stack.append(stack[-1])
            elif name == "Q":
                if len(stack) > 1:
                    stack.pop()
            elif name == "cm":
                try:
                    stack[-1] = pikepdf.Matrix(*(float(v) for v in operands)) @ stack[-1]
                except (TypeError, ValueError):
                    continue
            elif name == "Do" and operands:
                obj = xobjects.get(str(operands[0]))
                if not isinstance(obj, pikepdf.Stream):
                    continue
                kind, m = obj.get("/Subtype"), stack[-1]
                if kind == pikepdf.Name.Image:
                    w, h = math.hypot(m.a, m.b), math.hypot(m.c, m.d)
                    before = sizes.get(obj.objgen, (0.0, 0.0))
                    sizes[obj.objgen] = (max(before[0], w), max(before[1], h))
                elif kind == pikepdf.Name.Form and depth < 4:
                    inner = obj.get("/Matrix")
                    try:
                        m = pikepdf.Matrix(*(float(v) for v in inner)) @ m if inner else m
                    except (TypeError, ValueError):
                        continue
                    walk(obj, obj.get("/Resources") or resources, m, depth + 1)

    for page in pdf.pages:
        try:
            resources = page.resources
        except (AttributeError, KeyError, pikepdf.PdfError):
            resources = page.obj.get("/Resources")
        walk(page, resources, pikepdf.Matrix(), 0)
    return sizes


def _flat(img) -> bool:
    """A drawing or a screenshot (a few plain colours): JPEG would smear its edges, so it
    stays lossless. A grey scan also has at most 256 "colours"; that one is flat only with a
    handful of grey levels."""
    colors = img.getcolors(FLAT_COLORS)
    if colors is None:
        return False
    if img.mode == "L" or all(c[0] == c[1] == c[2] for _n, c in colors):
        return len(colors) <= FLAT_GREYS
    return True


def _smaller_image(obj, drawn: tuple[float, float], dpi: int, quality: int, gray: bool) -> bool:
    """Make one image of the PDF smaller if that can be done safely: fewer pixels when it has
    more than `dpi` at the size it is drawn, and JPEG at `quality` for photos and scans. Left
    as they are: masks, 1-bit images (JBIG2, fax), CMYK and palette images, images with a
    colour key or a matte, and whatever does not get smaller. True when the image changed."""
    import pikepdf
    from PIL import Image

    if obj.get("/ImageMask") or isinstance(obj.get("/Mask"), pikepdf.Array) or "/Decode" in obj:
        return False
    mask = obj.get("/SMask")
    if isinstance(mask, pikepdf.Stream) and "/Matte" in mask:
        return False  # colours mixed with a matte: the mask must keep the size of the image
    try:
        raw = len(obj.read_raw_bytes())
        image = pikepdf.PdfImage(obj)
        if (
            raw < MIN_IMAGE_BYTES
            or image.bits_per_component != 8
            or image.indexed
            or image.mode not in ("RGB", "L")
            or min(image.width, image.height) < MIN_IMAGE_SIDE
        ):
            return False
        img = image.as_pil_image()
        if img.mode not in ("RGB", "L"):
            return False
        width, height = img.size
        need_w, need_h = drawn[0] / 72 * dpi, drawn[1] / 72 * dpi
        scale = min(1.0, max(need_w / width, need_h / height))
        if scale > 0.85:
            scale = 1.0  # not worth the loss of sharpness
        flat = _flat(img)
        if gray and img.mode != "L":
            img = img.convert("L")
        if scale < 1:
            size = (max(1, round(width * scale)), max(1, round(height * scale)))
            img = img.resize(size, Image.Resampling.LANCZOS)
        elif flat and not (gray and image.mode != "L"):
            return False
        if flat:
            import zlib

            data = zlib.compress(img.tobytes(), 9)
            kind = pikepdf.Name.FlateDecode
        else:
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            kind = pikepdf.Name.DCTDecode
        if len(data) >= raw * 0.9:
            return False
        obj.write(data, filter=kind)
        obj.Width, obj.Height = img.size
        obj.BitsPerComponent = 8
        if img.mode != image.mode:
            obj.ColorSpace = pikepdf.Name.DeviceGray
        elif "/ColorSpace" not in obj:  # a JPEG 2000 says it itself; a JPEG does not
            obj.ColorSpace = pikepdf.Name.DeviceGray if img.mode == "L" else pikepdf.Name.DeviceRGB
        return True
    except MemoryError:
        return False
    except Exception:  # noqa: BLE001 - an image that pikepdf or Pillow cannot read stays
        return False


def shrink(source: str, target: Path, opts: dict, dpi: int, quality: int) -> int:
    """The PDF at `source` smaller at `target` with everything but the images untouched: text
    stays text (and can be searched and selected), vectors stay sharp, the layer of text
    recognition stays. Returns how many images changed."""
    import pikepdf

    gray = opts.get("gray") is True
    pdf = _open(source, opts.get("password"))
    changed = 0
    for objgen, drawn in _drawn_sizes(pdf).items():
        if _smaller_image(pdf.get_object(objgen), drawn, dpi, quality, gray):
            changed += 1
    pdf.save(target, object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True)
    pdf.close()
    return changed


OPS = {
    "remove_images": op_remove_images,
    "javascript": op_javascript,
    "attach": op_attach,
    "attachments": op_attachments,
    "bookmarks": op_bookmarks,
    "protect": op_protect,
    "metadata": op_metadata,
    "repair": op_repair,
    "sanitize": op_sanitize,
    "remove_annots": op_remove_annots,
    "overlay": op_overlay,
    "single_page": op_single_page,
    "split_size": op_split_size,
    "unlock_forms": op_unlock_forms,
    "remove_signatures": op_remove_signatures,
    "remove_attachments": op_remove_attachments,
    "sections": op_sections,
}
