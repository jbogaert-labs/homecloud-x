"""PDF naar een bewerkbaar formaat (Stirling-achtig, 7-12): Word (docx), Excel (xlsx), CSV, HTML
en Markdown, and also RTF, OpenDocument (odt) and an e-book (epub).

Eigen code: pdfium geeft per teken de letter, de maat, het gewicht en het vak; wij
maken daar regels van (een nieuwe regel van pdfium), koppen (groter dan de gewone tekst), vet, en
cellen (een groot gat tussen twee tekens). De Office-bestanden schrijven we zelf (OOXML, zip).

- format docx | html | md | rtf | odt: koppen, alinea's (regels die doorlopen worden één
  alinea), per pagina een pagina-einde (docx, rtf, odt) of een scheiding;
- format epub: the same headings and paragraphs as an e-book (EPUB 3), with the headings as its
  table of contents; an e-reader makes its own pages;
- format xlsx | csv: elke regel een rij, de stukken met een groot gat ertussen elk een cel;
  getallen ("1.234,56", "12.5", "-3") worden getallen. xlsx: één blad per pagina (tot 100).

Gescande PDF's zonder tekstlaag geven een leeg resultaat: eerst Tekstherkenning (OCR).
"""

from __future__ import annotations

import csv
import html
import io
import re
import statistics
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

FORMATS = ("docx", "xlsx", "csv", "html", "md", "rtf", "odt", "epub")
MAX_SHEETS = 100
# Een gat groter dan zoveel keer de gemiddelde tekenbreedte = een nieuwe cel
CELL_GAP = 1.6
HEADING = 1.25  # zoveel keer groter dan de gewone tekst = een kop


@dataclass
class Line:
    text: str = ""
    size: float = 0.0
    bold: bool = False
    cells: list[str] = field(default_factory=list)


def _fail(code: str):
    from app.pdftools.work import Fail

    return Fail(code)


def page_lines(page) -> list[Line]:
    """De regels van één pagina, met de grootste letter, of ze (bijna) helemaal vet is, en de
    cellen (stukken met een groot gat ertussen)."""
    import ctypes

    import pypdfium2.raw as c

    tp = page.get_textpage()
    raw = tp.raw
    count = c.FPDFText_CountChars(raw)
    lines: list[Line] = []
    chars: list[tuple[str, float, int, float, float]] = []  # letter, maat, gewicht, links, rechts

    def flush() -> None:
        text = "".join(ch for ch, *_ in chars).strip()
        if not text:
            chars.clear()
            return
        visible = [x for x in chars if not x[0].isspace()]
        sizes = [s for _, s, *_ in visible] or [0.0]
        bold = sum(1 for x in visible if x[2] >= 600) > 0.8 * max(1, len(visible))
        widths = [r - left for _, _, _, left, r in visible if r > left]
        avg = statistics.mean(widths) if widths else 0.0
        cells: list[str] = []
        current = ""
        right = None
        for ch, _s, _w, left, r in chars:
            if right is not None and avg and left - right > CELL_GAP * avg and current.strip():
                cells.append(current.strip())
                current = ""
            current += ch
            if not ch.isspace() and r > left:
                right = r
        if current.strip():
            cells.append(current.strip())
        lines.append(Line(text=re.sub(r"\s+", " ", text), size=max(sizes), bold=bold, cells=cells))
        chars.clear()

    left_ = ctypes.c_double()
    right_ = ctypes.c_double()
    bottom = ctypes.c_double()
    top = ctypes.c_double()
    for i in range(count):
        code = c.FPDFText_GetUnicode(raw, i)
        if code in (13, 10):  # \r\n van pdfium: een nieuwe regel
            if code == 10:
                flush()
            continue
        ch = chr(code) if 0 < code < 0x110000 else " "
        size = float(c.FPDFText_GetFontSize(raw, i))
        weight = int(c.FPDFText_GetFontWeight(raw, i))
        if c.FPDFText_GetCharBox(raw, i, left_, right_, bottom, top):
            box = (left_.value, right_.value)
        else:
            box = (0.0, 0.0)
        chars.append((ch, size, weight, *box))
    flush()
    tp.close()
    return lines


def read(path: str, password: str | None) -> list[list[Line]]:
    from app.pdftools.work import _open

    src = _open(path, password)
    pages = []
    for i in range(len(src)):
        page = src[i]
        pages.append(page_lines(page))
        page.close()
    src.close()
    return pages


def body_size(pages: list[list[Line]]) -> float:
    """De maat van de gewone tekst: de meest voorkomende (gewogen naar het aantal tekens)."""
    weight: dict[float, int] = {}
    for lines in pages:
        for line in lines:
            weight[round(line.size, 1)] = weight.get(round(line.size, 1), 0) + len(line.text)
    return max(weight, key=lambda k: weight[k]) if weight else 0.0


@dataclass
class Block:
    kind: str  # "h1", "h2", "p"
    text: str
    bold: bool = False


def blocks(lines: list[Line], body: float) -> list[Block]:
    """Koppen en alinea's: een regel die groter is dan de gewone tekst is een kop; gewone regels
    lopen door in één alinea tot een regel eindigt op . : ! ? of de volgende met een hoofdletter
    na een korte regel begint."""
    out: list[Block] = []
    longest = max((len(x.text) for x in lines), default=0)
    for line in lines:
        if body and line.size >= body * HEADING * 1.3:
            out.append(Block("h1", line.text))
            continue
        if body and (line.size >= body * HEADING or (line.bold and len(line.text) < 80)):
            out.append(Block("h2", line.text))
            continue
        prev = out[-1] if out else None
        if (
            prev is not None
            and prev.kind == "p"
            and not prev.text.endswith((".", ":", "!", "?"))
            and len(prev.text.rsplit("\n", 1)[-1]) >= 0.6 * longest
        ):
            joined = prev.text[:-1] if prev.text.endswith("-") else prev.text + " "
            prev.text = joined + line.text
        else:
            out.append(Block("p", line.text, line.bold))
    return out


NUMBER = re.compile(r"^-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?$|^-?\d+(\.\d+)?$")


def as_number(cell: str) -> float | None:
    s = cell.replace(" ", "").replace(" ", "").removeprefix("€").removesuffix("€")
    if not s or not NUMBER.match(s):
        return None
    if "," in s:  # Europees: 1.234,56
        s = s.replace(".", "").replace(",", ".")
    elif re.match(r"^-?\d{1,3}(\.\d{3})+$", s):  # 1.234 = duizendtal
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


# --- Word ---

DOCX_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
DOCX_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _xml_text(s: str) -> str:
    # Stuurtekens mogen niet in XML
    return escape("".join(ch for ch in s if ch in "\t\n" or ord(ch) >= 32))


def _para(text: str, size_pt: float | None = None, bold: bool = False, page_break=False) -> str:
    ppr = "<w:pPr><w:pageBreakBefore/></w:pPr>" if page_break else ""
    rpr = ""
    if bold or size_pt:
        rpr = "<w:rPr>" + ("<w:b/>" if bold else "")
        if size_pt:
            rpr += f'<w:sz w:val="{int(size_pt * 2)}"/>'
        rpr += "</w:rPr>"
    return f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r></w:p>'


def to_docx(pages: list[list[Line]], target: Path) -> None:
    body = body_size(pages)
    parts = []
    for n, lines in enumerate(pages):
        first = True
        for b in blocks(lines, body) or [Block("p", "")]:
            brk = n > 0 and first
            first = False
            if b.kind == "h1":
                parts.append(_para(b.text, 20, True, brk))
            elif b.kind == "h2":
                parts.append(_para(b.text, 14, True, brk))
            else:
                parts.append(_para(b.text, None, b.bold, brk))
    doc = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}">'
        f"<w:body>{''.join(parts)}<w:sectPr/></w:body></w:document>"
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", DOCX_TYPES)
        z.writestr("_rels/.rels", DOCX_RELS)
        z.writestr("word/document.xml", doc)


# --- Excel ---


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet(rows: list[list[str]]) -> str:
    out = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, cell in enumerate(row):
            ref = f"{_col(c)}{r}"
            value = as_number(cell)
            if value is not None:
                cells.append(f'<c r="{ref}"><v>{value:g}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{_xml_text(cell)}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(out)}</sheetData></worksheet>"
    )


def to_xlsx(pages: list[list[Line]], target: Path) -> None:
    if len(pages) > MAX_SHEETS:
        sheets = [[line.cells for lines in pages for line in lines]]
    else:
        sheets = [[line.cells for line in lines] for lines in pages] or [[]]
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    names = "".join(
        f'<sheet name="Pagina {i}" sheetId="{i}" r:id="rId{i}"/>' for i in range(1, len(sheets) + 1)
    )
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{ns}" '
        f'xmlns:r="{rel}"><sheets>{names}</sheets></workbook>'
    )
    wb_rels = "".join(
        f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    sheet_types = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/'
        'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f"{sheet_types}</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        z.writestr("xl/workbook.xml", workbook)
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{wb_rels}</Relationships>",
        )
        for i, rows in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet(rows))


def to_csv(pages: list[list[Line]], target: Path) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")  # ; zoals Excel in NL/BE
    for lines in pages:
        for line in lines:
            writer.writerow(line.cells)
    target.write_text("﻿" + buf.getvalue(), encoding="utf-8")  # BOM: Excel leest UTF-8


def to_html(pages: list[list[Line]], target: Path) -> None:
    body = body_size(pages)
    parts = []
    for n, lines in enumerate(pages):
        if n:
            parts.append('<hr class="pagina">')
        for b in blocks(lines, body):
            tag = {"h1": "h1", "h2": "h2"}.get(b.kind, "p")
            parts.append(f"<{tag}>{html.escape(b.text)}</{tag}>")
    target.write_text(
        '<!doctype html>\n<html><head><meta charset="utf-8"><title>PDF</title></head><body>\n'
        + "\n".join(parts)
        + "\n</body></html>\n",
        encoding="utf-8",
    )


def _md_escape(s: str) -> str:
    return re.sub(r"([\\`*_\[\]#<>|])", r"\\\1", s)


def to_md(pages: list[list[Line]], target: Path) -> None:
    body = body_size(pages)
    parts = []
    for n, lines in enumerate(pages):
        if n:
            parts.append("---")
        for b in blocks(lines, body):
            prefix = {"h1": "# ", "h2": "## "}.get(b.kind, "")
            parts.append(prefix + _md_escape(b.text))
    target.write_text("\n\n".join(parts) + "\n", encoding="utf-8")


# --- RTF ---


def _rtf_text(s: str) -> str:
    out = []
    for ch in s:
        code = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\t":
            out.append("\\tab ")
        elif code < 32:
            continue
        elif code < 128:
            out.append(ch)
        else:
            # \uN: a signed 16-bit number per UTF-16 unit, then what an old reader shows instead
            raw = ch.encode("utf-16-le")
            for k in range(0, len(raw), 2):
                unit = int.from_bytes(raw[k : k + 2], "little")
                out.append(f"\\u{unit - 65536 if unit > 32767 else unit}?")
    return "".join(out)


def to_rtf(pages: list[list[Line]], target: Path) -> None:
    body = body_size(pages)
    parts = [r"{\rtf1\ansi\ansicpg1252\deff0\uc1{\fonttbl{\f0\fswiss Helvetica;}}\f0\fs22"]
    for n, lines in enumerate(pages):
        if n:
            parts.append(r"\page")
        for b in blocks(lines, body):
            text = _rtf_text(b.text)
            if b.kind == "h1":
                parts.append(rf"{{\pard\sb240\sa120\b\fs40 {text}\par}}")
            elif b.kind == "h2":
                parts.append(rf"{{\pard\sb200\sa100\b\fs28 {text}\par}}")
            else:
                # The control word itself, not the backspace that "\b" is in an expression
                bold = r"\b" if b.bold else ""
                parts.append(rf"{{\pard\sa120{bold} {text}\par}}")
    parts.append("}")
    target.write_text("\n".join(parts), encoding="ascii")


# --- OpenDocument ---

ODT_MIME = "application/vnd.oasis.opendocument.text"
ODF = "urn:oasis:names:tc:opendocument:xmlns"
ODT_MANIFEST = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    f'<manifest:manifest xmlns:manifest="{ODF}:manifest:1.0" manifest:version="1.2">'
    f'<manifest:file-entry manifest:full-path="/" manifest:version="1.2" '
    f'manifest:media-type="{ODT_MIME}"/>'
    '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
    "</manifest:manifest>"
)
# name → (font size, bold): a heading, a second heading, a paragraph and a bold paragraph
ODT_STYLES = {"H1": ("20pt", True), "H2": ("14pt", True), "P": ("", False), "PB": ("", True)}


def _odt_text(s: str) -> str:
    return _xml_text(s).replace("\n", "<text:line-break/>").replace("\t", "<text:tab/>")


def _zip_with_type(target: Path, mime: str, files: dict[str, str]) -> None:
    """A zip that starts with its type, uncompressed: how ODF and EPUB want it."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), mime, compress_type=zipfile.ZIP_STORED)
        for name, text in files.items():
            z.writestr(name, text)


def to_odt(pages: list[list[Line]], target: Path) -> None:
    body = body_size(pages)
    styles = []
    for name, (size, bold) in ODT_STYLES.items():
        text = (f' fo:font-size="{size}"' if size else "") + (
            ' fo:font-weight="bold"' if bold else ""
        )
        # The same style with a new page before it: for the first block of a page
        for suffix, brk in (("", ""), ("N", ' fo:break-before="page"')):
            styles.append(
                f'<style:style style:name="{name}{suffix}" style:family="paragraph">'
                f'<style:paragraph-properties fo:margin-bottom="0.2cm"{brk}/>'
                f"<style:text-properties{text}/></style:style>"
            )
    parts = []
    for n, lines in enumerate(pages):
        first = n > 0
        for b in blocks(lines, body) or [Block("p", "")]:
            suffix = "N" if first else ""
            first = False
            if b.kind in ("h1", "h2"):
                level = b.kind[1]
                parts.append(
                    f'<text:h text:style-name="H{level}{suffix}" text:outline-level="{level}">'
                    f"{_odt_text(b.text)}</text:h>"
                )
            else:
                style = ("PB" if b.bold else "P") + suffix
                parts.append(f'<text:p text:style-name="{style}">{_odt_text(b.text)}</text:p>')
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<office:document-content xmlns:office="{ODF}:office:1.0" xmlns:text="{ODF}:text:1.0" '
        f'xmlns:style="{ODF}:style:1.0" xmlns:fo="{ODF}:xsl-fo-compatible:1.0" '
        f'office:version="1.2"><office:automatic-styles>{"".join(styles)}'
        f"</office:automatic-styles><office:body><office:text>{''.join(parts)}"
        "</office:text></office:body></office:document-content>"
    )
    _zip_with_type(
        target, ODT_MIME, {"META-INF/manifest.xml": ODT_MANIFEST, "content.xml": content}
    )


# --- EPUB ---

EPUB_CONTAINER = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="OEBPS/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>'
)
XHTML = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
# So many pages of the PDF in one file of the book: an e-reader loads a file as a whole
EPUB_PAGES = 30


def to_epub(pages: list[list[Line]], target: Path) -> None:
    body = body_size(pages)
    toc: list[tuple[str, str, str]] = []  # (kind, title, where)
    chapters: list[tuple[str, str]] = []
    for start in range(0, len(pages), EPUB_PAGES):
        name = f"part{start // EPUB_PAGES + 1:04d}.xhtml"
        parts = []
        for lines in pages[start : start + EPUB_PAGES]:
            for b in blocks(lines, body):
                text = "<br/>".join(_xml_text(x) for x in b.text.split("\n"))
                if b.kind in ("h1", "h2"):
                    anchor = f"h{len(toc) + 1}"
                    toc.append((b.kind, b.text.replace("\n", " ")[:200], f"{name}#{anchor}"))
                    parts.append(f'<{b.kind} id="{anchor}">{text}</{b.kind}>')
                else:
                    parts.append(f"<p>{'<b>' + text + '</b>' if b.bold else text}</p>")
        if parts:
            chapters.append((name, "".join(parts)))
    if not chapters:
        raise _fail("pdf_no_text")
    title = next((t for kind, t, _ in toc if kind == "h1"), toc[0][1] if toc else "PDF")
    head = f"<head><title>{_xml_text(title)}</title></head>"
    names = [name for name, _ in chapters]
    files = {
        f"OEBPS/{name}": f'{XHTML}<html xmlns="http://www.w3.org/1999/xhtml">{head}'
        f"<body>{content}</body></html>"
        for name, content in chapters
    }
    entries = toc[:2000] or [("h1", title, names[0])]
    files["OEBPS/nav.xhtml"] = (
        f'{XHTML}<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops">{head}<body>'
        '<nav epub:type="toc"><ol>'
        + "".join(f'<li><a href="{where}">{_xml_text(t)}</a></li>' for _, t, where in entries)
        + "</ol></nav></body></html>"
    )
    items = "".join(
        f'<item id="p{i}" href="{name}" media-type="application/xhtml+xml"/>'
        for i, name in enumerate(names)
    )
    spine = "".join(f'<itemref idref="p{i}"/>' for i in range(len(names)))
    files["OEBPS/content.opf"] = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">urn:uuid:{uuid.uuid4()}</dc:identifier>'
        f"<dc:title>{_xml_text(title)}</dc:title><dc:language>und</dc:language>"
        f'<meta property="dcterms:modified">{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}'
        "</meta></metadata><manifest>"
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        f"{items}</manifest><spine>{spine}</spine></package>"
    )
    _zip_with_type(
        target, "application/epub+zip", {"META-INF/container.xml": EPUB_CONTAINER, **files}
    )


WRITERS = {
    "docx": to_docx,
    "xlsx": to_xlsx,
    "csv": to_csv,
    "html": to_html,
    "md": to_md,
    "rtf": to_rtf,
    "odt": to_odt,
    "epub": to_epub,
}


def op_export(sources: list[str], out: Path, opts: dict) -> list[tuple[Path, str]]:
    fmt = opts.get("format", "docx")
    if fmt not in FORMATS:
        raise ValueError("format")
    pages = read(sources[0], opts.get("password"))
    if not any(pages):
        raise _fail("pdf_no_text")
    target = out / f"out.{fmt}"
    WRITERS[fmt](pages, target)
    return [(target, "")]
