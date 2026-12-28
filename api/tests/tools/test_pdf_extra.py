"""PDF tools: what came with the Stirling-PDF comparison (docs/tools.md), the work itself.

New options of the existing operations (work.py, pike.py) and the new operations (pike.py,
extra.py), on real PDFs and without the server.
"""

from __future__ import annotations

import ctypes
import io
import time
import zipfile
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pypdfium2.raw as c
import pytest
from PIL import Image, ImageDraw

from app.pdftools import work
from tests.tools.test_pdf_work import make_pdf, pages_of


def run(op, sources, tmp_path, name=None, **opts):
    out = tmp_path / f"out-{name or op}"
    out.mkdir(exist_ok=True)
    return work.run({"op": op, "sources": [str(s) for s in sources], "out": str(out), "opts": opts})


def one(answer) -> str:
    assert "files" in answer, answer
    return answer["files"][0]["path"]


def text_pdf(path, lines=("Hallo wereld",), pages=1, rotate=0, size=(595, 842)):
    """A PDF with real text: every line a text object (a line is text, or (text, font size));
    {p} in a line is the page number."""
    doc = pdfium.PdfDocument.new()
    font = c.FPDFText_LoadStandardFont(doc.raw, b"Helvetica")
    for k in range(pages):
        page = doc.new_page(*size)
        y = size[1] - 100.0
        for line in lines:
            text, points = line if isinstance(line, tuple) else (line, 12)
            obj = c.FPDFPageObj_CreateTextObj(doc.raw, font, ctypes.c_float(points))
            wide = (text.format(p=k + 1) + "\x00").encode("utf-16-le")
            c.FPDFText_SetText(
                obj, ctypes.cast(ctypes.c_char_p(wide), ctypes.POINTER(c.FPDF_WCHAR))
            )
            c.FPDFPageObj_Transform(obj, 1, 0, 0, 1, 72, y)
            c.FPDFPage_InsertObject(page.raw, obj)
            y -= points * 1.6
        page.gen_content()
        if rotate:
            page.set_rotation(rotate)
        page.close()
    with open(path, "wb") as f:
        doc.save(f)
    return path


def texts(path) -> list[str]:
    doc = pdfium.PdfDocument(str(path))
    found = []
    for i in range(len(doc)):
        textpage = doc[i].get_textpage()
        found.append(" ".join(textpage.get_text_bounded().split()))
    return found


def page_size(path, index=0) -> tuple[int, int]:
    w, h = pdfium.PdfDocument(str(path))[index].get_size()
    return round(w), round(h)


def picture(path, index=0, scale=1.0):
    return pdfium.PdfDocument(str(path))[index].render(scale=scale).to_pil().convert("RGB")


def photo(width, height, seed=1):
    """Something a camera could have made: noise with shapes, thousands of colours."""
    import random

    rnd = random.Random(seed)
    img = Image.effect_noise((width, height), 40).convert("RGB")
    draw = ImageDraw.Draw(img)
    for _ in range(40):
        x, y = rnd.randrange(width), rnd.randrange(height)
        box = (x, y, x + rnd.randrange(40, 300), y + rnd.randrange(40, 300))
        draw.ellipse(box, fill=tuple(rnd.randrange(256) for _ in range(3)))
    return img


def scan_pdf(path, pages=2, dpi=200):
    """Pages that are one big image each, as a scanner makes them."""
    doc = pdfium.PdfDocument.new()
    for k in range(pages):
        work._pil_page(doc, photo(round(8.27 * dpi), round(11.69 * dpi), k), dpi, 92)
    with open(path, "wb") as f:
        doc.save(f)
    return path


def make_form(path, read_only=False, can_clear=False):
    """A form: two text fields (one with more lines), a checkbox, a radio group (that a reader
    can only empty with `can_clear`) and a choice."""
    from pikepdf import Array, Dictionary, Name, String

    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(595, 842))
    page = pdf.pages[0]
    font = pdf.make_indirect(
        Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica)
    )
    resources = Dictionary(Font=Dictionary(Helv=font))
    flags = 1 if read_only else 0
    look = String("/Helv 11 Tf 0 g")

    def stream(data):
        s = pdf.make_stream(data)
        s.Type, s.Subtype, s.BBox, s.Resources = (
            Name.XObject,
            Name.Form,
            Array([0, 0, 14, 14]),
            resources,
        )
        return s

    def widget(rect, **kw):
        return pdf.make_indirect(
            Dictionary(
                Type=Name.Annot, Subtype=Name.Widget, Rect=Array(rect), P=page.obj, F=4, **kw
            )
        )

    on, off = stream(b"q 0 0 1 rg 2 2 10 10 re f Q"), stream(b"")
    fields = [
        widget([100, 700, 400, 720], FT=Name.Tx, T=String("naam"), DA=look, Ff=flags),
        widget([100, 600, 400, 680], FT=Name.Tx, T=String("opmerking"), DA=look, Ff=flags | 4096),
        widget(
            [100, 560, 114, 574],
            FT=Name.Btn,
            T=String("akkoord"),
            V=Name.Off,
            AS=Name.Off,
            Ff=flags,
            AP=Dictionary(N=Dictionary(Yes=on, Off=off)),
        ),
    ]
    group = pdf.make_indirect(
        Dictionary(
            FT=Name.Btn,
            T=String("keuze"),
            Ff=flags | 32768 | (0 if can_clear else 16384),
            V=Name.Off,
        )
    )
    kids = [
        widget(
            [100 + 40 * k, 520, 114 + 40 * k, 534],
            Parent=group,
            AS=Name.Off,
            AP=Dictionary(N=Dictionary({f"/{value}": on, "/Off": off})),
        )
        for k, value in enumerate(("rood", "blauw"))
    ]
    group.Kids = Array(kids)
    fields.append(group)
    fields.append(
        widget(
            [100, 480, 300, 500],
            FT=Name.Ch,
            T=String("land"),
            Ff=flags | 131072,
            DA=look,
            Opt=Array([String("Belgie"), String("Nederland"), String("Frankrijk")]),
        )
    )
    page.obj.Annots = Array([f for f in fields if f.get("/Subtype") == Name.Widget] + kids)
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array(fields), DA=look, DR=resources))
    pdf.save(path)
    return path


def signed_pdf(path, source):
    """`source` with a certificate signature (a certificate that signs itself), at `path`."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Signer")])
    now = datetime.datetime.now(datetime.UTC)
    usage = x509.KeyUsage(True, True, False, False, False, False, False, False, False)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(usage, critical=True)
        .sign(key, hashes.SHA256())
    )
    store = path.with_suffix(".p12")
    store.write_bytes(
        pkcs12.serialize_key_and_certificates(
            b"test", key, cert, None, serialization.BestAvailableEncryption(b"geheim")
        )
    )
    signer = signers.SimpleSigner.load_pkcs12(str(store), passphrase=b"geheim")
    with open(source, "rb") as f:
        writer = IncrementalPdfFileWriter(f)
        meta = signers.PdfSignatureMetadata(field_name="Handtekening")
        path.write_bytes(signers.sign_pdf(writer, meta, signer=signer).getvalue())
    return path


# --- pages as a formula --------------------------------------------------------------------


def test_page_formulas():
    # n counts from 1, as in Stirling-PDF: 2n is the even pages, 2n-1 the odd ones
    assert work.parse_spec("2n", 7) == [1, 3, 5]
    assert work.parse_spec("2n-1", 7) == [0, 2, 4, 6]
    assert work.parse_spec("2n+1", 9) == [2, 4, 6, 8]
    assert work.parse_spec("4n+1", 9) == [4, 8]
    assert work.parse_spec("3+2n", 9) == [4, 6, 8]
    assert work.parse_spec("3n", 9) == [2, 5, 8]
    assert work.parse_spec("n", 3) == [0, 1, 2]
    assert work.parse_spec("1, 3N", 6) == [0, 2, 5]
    # the words still work, and a formula without a page in the document is an error
    assert work.parse_spec("even", 5) == [1, 3]
    for bad in ("5n", "0n", "2n+9"):
        with pytest.raises(work.Fail):
            work.parse_spec(bad, 3)
    with pytest.raises(ValueError):
        work.parse_spec("2n+", 3)


# --- the two bugs --------------------------------------------------------------------------


def test_heic_photos_become_pages(tmp_path):
    pillow_heif = pytest.importorskip("pillow_heif")
    pillow_heif.register_heif_opener()
    heic = tmp_path / "foto.heic"
    try:
        Image.new("RGB", (320, 240), (200, 60, 20)).save(heic, "HEIF")
    except (OSError, KeyError, ValueError):
        pytest.skip("this build of pillow-heif cannot write HEIC")
    pdf = make_pdf(tmp_path / "a.pdf", 2)
    assert pages_of(one(run("images", [heic], tmp_path, size="fit"))) == 1
    assert pages_of(one(run("merge", [pdf, heic], tmp_path))) == 3
    stamped = one(run("add_image", [pdf, heic], tmp_path, width=40))
    assert pages_of(stamped) == 2


def test_a_page_with_text_is_not_blank(tmp_path):
    # Page 1: one short line of real text (less ink than a stain); 2: empty; 3: a scan with a
    # short line; 4: a photo
    doc = pdfium.PdfDocument(str(text_pdf(tmp_path / "t.pdf", [("Tot ziens", 14)])))
    doc.new_page(595, 842).close()
    scan = Image.new("L", (1240, 1754), 255)
    ImageDraw.Draw(scan).text((150, 300), "Tot ziens", fill=0, font_size=40)
    work._pil_page(doc, scan, 150, 80)
    work._pil_page(doc, photo(600, 800), 72, 80)
    src = tmp_path / "in.pdf"
    with open(src, "wb") as f:
        doc.save(f)

    # The page with real text stays at every level; the scan with one short line has so little
    # ink that only the strict level keeps it
    for level, gone in ((0.1, 1), (0.5, 2), (2, 2)):
        answer = run("blank", [src], tmp_path, level=level)
        assert answer["files"][0]["suffix"] == f"{gone} weg", level
        assert texts(one(answer))[0] == "Tot ziens"
    # Only the ink counts: the short line goes too (what the tool did before)
    assert run("blank", [src], tmp_path, ignore_text=True)["files"][0]["suffix"] == "3 weg"
    # The pages that went, as a second file, to check
    answer = run("blank", [src], tmp_path, removed=True)
    assert [pages_of(f["path"]) for f in answer["files"]] == [2, 2]
    assert answer["files"][1]["suffix"] == "weggehaalde pagina's"
    # Nothing blank: one file, nothing removed
    answer = run("blank", [text_pdf(tmp_path / "vol.pdf", pages=2)], tmp_path, removed=True)
    assert [f["suffix"] for f in answer["files"]] == ["0 weg"]


def test_recognised_text_counts_as_text(tmp_path):
    # A scan with a short line, after text recognition: the invisible layer says it is a page
    scan = Image.new("L", (1240, 1754), 255)
    ImageDraw.Draw(scan).text((150, 300), "Tot ziens", fill=0, font_size=40)
    doc = pdfium.PdfDocument.new()
    work._pil_page(doc, scan, 150, 80)
    doc.new_page(595, 842).close()
    src = tmp_path / "scan.pdf"
    with open(src, "wb") as f:
        doc.save(f)
    assert run("blank", [src], tmp_path, name="before") == {"error": "pdf_pages"}  # both "blank"
    layers = {"0": [["Tot", 0.12, 0.17, 0.05, 0.02], ["ziens", 0.18, 0.17, 0.08, 0.02]]}
    with_text = one(run("ocr", [src], tmp_path, layers=layers))
    answer = run("blank", [with_text], tmp_path)
    assert answer["files"][0]["suffix"] == "1 weg" and pages_of(one(answer)) == 1
    # A speck that was read as one character is not text
    speck = one(
        run("ocr", [src], tmp_path, name="speck", layers={"1": [[".", 0.5, 0.5, 0.01, 0.01]]})
    )
    assert run("blank", [speck], tmp_path, name="speck-blank") == {"error": "pdf_pages"}


# --- smaller, with the text kept -----------------------------------------------------------


def test_compress_keeps_the_text(tmp_path):
    scan = scan_pdf(tmp_path / "scan.pdf", pages=2)
    words = [["Factuur", 0.1, 0.1, 0.2, 0.03], ["2026", 0.4, 0.1, 0.1, 0.03]]
    src = one(run("ocr", [scan], tmp_path, layers={"0": words, "1": words}))
    before = pages_of(src), work.Path(src).stat().st_size

    small = one(run("compress", [src], tmp_path))
    assert pages_of(small) == before[0]
    assert work.Path(small).stat().st_size < before[1] / 3
    assert texts(small) == ["Factuur 2026", "Factuur 2026"]
    # The image is still there, in fewer pixels (120 dpi of an A4: 992 wide)
    with pikepdf.open(small) as pdf:
        images = [
            o
            for o in pdf.objects
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image"
        ]
        assert {int(o.Width) for o in images} == {992}
        assert all(o.get("/Filter") == "/DCTDecode" for o in images)
    # The old way, every page an image: small too, but the text is gone
    pages = one(run("compress", [src], tmp_path, name="pages", mode="pages"))
    assert texts(pages) == ["", ""]
    # Grey and stronger: smaller still
    grey = one(run("compress", [src], tmp_path, name="grey", dpi=72, quality=50, gray=True))
    assert work.Path(grey).stat().st_size < work.Path(small).stat().st_size
    with pikepdf.open(grey) as pdf:
        images = [
            o
            for o in pdf.objects
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image"
        ]
        assert all(o.ColorSpace == "/DeviceGray" for o in images)
    for bad in ({"mode": "x"}, {"target_kb": -1}, {"target_kb": "klein"}, {"target_kb": True}):
        assert run("compress", [src], tmp_path, name="bad", **bad) == {"error": "invalid_input"}


def test_compress_to_a_target_size(tmp_path):
    src = scan_pdf(tmp_path / "scan.pdf", pages=2)
    size = work.Path(src).stat().st_size
    mild = work.Path(one(run("compress", [src], tmp_path, name="mild", target_kb=size // 1024)))
    strong = work.Path(one(run("compress", [src], tmp_path, name="strong", target_kb=150)))
    # A target the first step reaches stops there; a small one goes on to stronger steps
    assert strong.stat().st_size <= 150 * 1024 < mild.stat().st_size < size
    # A target nothing reaches: the smallest that could be made, never the original
    tiny = work.Path(one(run("compress", [src], tmp_path, name="tiny", target_kb=1)))
    assert 1024 < tiny.stat().st_size <= strong.stat().st_size


def test_compress_leaves_drawings_sharp_and_text_pdfs_alone(tmp_path):
    # A photo of 2400 px drawn 8 cm wide, and a screenshot with a few plain colours
    doc = pdfium.PdfDocument(str(text_pdf(tmp_path / "t.pdf", ["Regel {p}"] * 3, pages=2)))
    flat = Image.new("RGB", (1600, 900), "white")
    draw = ImageDraw.Draw(flat)
    for k in range(30):
        draw.rectangle((k * 50, 100, k * 50 + 30, 100 + k * 20), fill=(20, 80 + k * 4, 200))
    for index, img in ((0, photo(2400, 1600, 5)), (1, flat)):
        page = doc[index]
        obj = pdfium.PdfImage.new(doc)
        obj.set_bitmap(pdfium.PdfBitmap.from_pil(img))
        obj.set_matrix(
            pdfium.PdfMatrix().scale(227, 227 * img.height / img.width).translate(300, 100)
        )
        page.insert_obj(obj)
        page.gen_content()
        page.close()
    src = tmp_path / "mixed.pdf"
    with open(src, "wb") as f:
        doc.save(f)
    before = picture(src, 1)

    small = one(run("compress", [src], tmp_path))
    assert work.Path(small).stat().st_size < work.Path(src).stat().st_size / 20
    assert texts(small) == texts(src)
    with pikepdf.open(small) as pdf:
        kinds = {
            (int(o.Width), str(o.get("/Filter")))
            for o in pdf.objects
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image"
        }
    # 8 cm at 120 dpi is 378 pixels; the photo as JPEG, the screenshot without loss
    assert kinds == {(378, "/DCTDecode"), (378, "/FlateDecode")}
    after = picture(small, 1)
    # The screenshot looks the same: the same colour in the middle of a bar
    assert (
        sum(
            abs(a - b)
            for a, b in zip(before.getpixel((500, 700)), after.getpixel((500, 700)), strict=True)
        )
        < 40
    )

    # A photo whose colours are mixed with a matte keeps its pixels: its mask must fit it
    with pikepdf.open(src) as pdf:
        big = next(
            o
            for o in pdf.objects
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image" and o.Width == 2400
        )
        shade = Image.new("L", (2400, 1600), 200).tobytes()
        big.SMask = pdf.make_stream(
            shade,
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=2400,
            Height=1600,
            ColorSpace=pikepdf.Name.DeviceGray,
            BitsPerComponent=8,
            Matte=[1, 1, 1],
        )
        pdf.save(tmp_path / "matte.pdf")
    matte = one(run("compress", [tmp_path / "matte.pdf"], tmp_path, name="matte"))
    with pikepdf.open(matte) as pdf:
        widths = sorted(
            int(o.Width)
            for o in pdf.objects
            if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image"
        )
    # The screenshot is smaller; the photo and its mask are as they were
    assert widths == [378, 2400, 2400]

    # Only text: nothing to gain from images, and never an image of the page
    plain = text_pdf(tmp_path / "plain.pdf", ["Alleen tekst"] * 30, pages=3)
    result = one(run("compress", [plain], tmp_path, name="plain"))
    assert texts(result) == texts(plain)
    assert work.Path(result).stat().st_size <= work.Path(plain).stat().st_size


# --- numbers and watermarks ----------------------------------------------------------------


def test_stamp_file_name_digits_and_look(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3)
    out = one(
        run(
            "stamp",
            [src],
            tmp_path,
            kind="numbers",
            text="{filename} {n}/{total}",
            digits=6,
            names=["Offerte 2026.pdf"],
            position="bottom-right",
            color="#cc0000",
            font="courier",
            bold=True,
            margin=5,
        )
    )
    assert texts(out) == [f"Offerte 2026 00000{n}/3" for n in (1, 2, 3)]
    img = picture(out, 0, 2)
    reds = sum(1 for r, g, b in img.get_flattened_data() if r > 170 and g < 60 and b < 60)
    assert reds > 50  # the colour that was asked
    # Without a name (an upload without one): {filename} is empty, not an error
    assert texts(one(run("stamp", [src], tmp_path, name="noname", text="{filename}{n}")))[0] == "1"
    for bad in (
        {"color": "red"},
        {"font": "comic"},
        {"digits": 0},
        {"digits": 13},
        {"position": "x"},
    ):
        assert run("stamp", [src], tmp_path, name="bad", text="x", **bad) == {
            "error": "invalid_input"
        }


def _ink_box(img, dark=140):
    """Where the dark pixels are: (left, top, right, bottom) as parts of the image."""
    mask = img.convert("L").point(lambda v: 255 if v < dark else 0)
    left, top, right, bottom = mask.getbbox()
    return left / img.width, top / img.height, right / img.width, bottom / img.height


def test_stamp_on_a_turned_page(tmp_path):
    # A white page turned a quarter: the number still stands upright in the corner you see
    doc = pdfium.PdfDocument.new()
    doc.new_page(400, 600).close()
    page = doc[0]
    page.set_rotation(90)
    page.close()
    src = tmp_path / "turned.pdf"
    with open(src, "wb") as f:
        doc.save(f)
    out = one(
        run(
            "stamp",
            [src],
            tmp_path,
            text="Pagina 1",
            position="bottom-right",
            size=20,
            opacity=1,
            color="#000000",
        )
    )
    assert page_size(out) == (600, 400)
    left, top, right, bottom = _ink_box(picture(out, 0, 2))
    assert left > 0.75 and right > 0.9 and top > 0.8, (left, top, right, bottom)
    assert (right - left) * 600 > (bottom - top) * 400  # wider than high: it reads left to right
    out = one(
        run(
            "stamp",
            [src],
            tmp_path,
            name="mid",
            kind="text",
            text="Links",
            position="middle-left",
            rotation=90,
            size=20,
            opacity=1,
            color="#000000",
        )
    )
    left, top, right, bottom = _ink_box(picture(out, 0, 2))
    assert right < 0.2 and 0.3 < top < 0.5 < bottom < 0.7, (left, top, right, bottom)
    assert (right - left) * 600 < (bottom - top) * 400  # turned: higher than wide


def test_watermark_over_the_whole_page(tmp_path):
    src = text_pdf(tmp_path / "t.pdf", ["Tekst"])
    once = one(run("stamp", [src], tmp_path, name="once", kind="text", text="CONCEPT", size=30))
    tiled = one(
        run(
            "stamp",
            [src],
            tmp_path,
            name="tile",
            kind="text",
            text="CONCEPT",
            size=30,
            tile=True,
            rotation=30,
        )
    )
    assert texts(once)[0].count("CONCEPT") == 1
    assert 6 <= texts(tiled)[0].count("CONCEPT") <= work.MAX_TILES
    # A page as big as a poster: still not more than MAX_TILES
    big = text_pdf(tmp_path / "big.pdf", ["Tekst"], size=(5000, 5000))
    many = one(run("stamp", [big], tmp_path, name="many", kind="text", text="X", size=6, tile=True))
    assert texts(many)[0].count("X") <= work.MAX_TILES


# --- split, images, sizes ------------------------------------------------------------------


def test_split_in_parts_and_at_blank_pages(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 7)
    answer = run("split", [src], tmp_path, mode="parts", n=3)
    assert [pages_of(f["path"]) for f in answer["files"]] == [3, 2, 2]
    assert [f["suffix"] for f in answer["files"]] == ["p1-3", "p4-5", "p6-7"]
    assert len(run("split", [src], tmp_path, name="many", mode="parts", n=50)["files"]) == 7
    assert run("split", [src], tmp_path, name="bad", mode="parts", n=1) == {
        "error": "invalid_input"
    }

    # A blank sheet between two documents of one scan: two files, the sheet itself is gone
    doc = pdfium.PdfDocument(str(text_pdf(tmp_path / "t.pdf", ["Document, pagina {p}"], pages=4)))
    doc.new_page(595, 842, index=2).close()
    doc.new_page(595, 842, index=0).close()
    scans = tmp_path / "scans.pdf"
    with open(scans, "wb") as f:
        doc.save(f)
    answer = run("split", [scans], tmp_path, name="blank", mode="blank")
    assert [pages_of(f["path"]) for f in answer["files"]] == [2, 2]
    assert [f["suffix"] for f in answer["files"]] == ["p2-3", "p5-6"]
    empty = tmp_path / "empty.pdf"
    doc = pdfium.PdfDocument.new()
    doc.new_page(595, 842).close()
    with open(empty, "wb") as f:
        doc.save(f)
    assert run("split", [empty], tmp_path, name="none", mode="blank") == {"error": "pdf_pages"}


def test_images_in_more_formats(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3)
    for fmt, kind in (
        ("png", "PNG"),
        ("jpg", "JPEG"),
        ("webp", "WEBP"),
        ("tiff", "TIFF"),
        ("gif", "GIF"),
        ("bmp", "BMP"),
    ):
        answer = run("to_images", [src], tmp_path, name=fmt, format=fmt, dpi=72, spec="1-2")
        assert [f["suffix"] for f in answer["files"]] == ["p1", "p2"]
        assert Image.open(one(answer)).format == kind
    # An unknown format was always PNG
    assert one(run("to_images", [src], tmp_path, name="x", format="x", dpi=72)).endswith(".png")
    # One TIFF with every page
    tiff = Image.open(
        one(run("to_images", [src], tmp_path, name="one", format="tiff", one=True, dpi=72))
    )
    assert tiff.n_frames == 3
    # Black and white: one bit per pixel, as a fax
    bw = Image.open(
        one(
            run(
                "to_images",
                [text_pdf(tmp_path / "t.pdf")],
                tmp_path,
                name="bw",
                format="tiff",
                color="bw",
                dpi=100,
            )
        )
    )
    assert bw.mode == "1"
    grey = Image.open(one(run("to_images", [src], tmp_path, name="grey", color="gray", dpi=72)))
    assert grey.mode == "L"
    assert run("to_images", [src], tmp_path, name="bad", color="sepia") == {
        "error": "invalid_input"
    }


def test_comic_book_there_and_back(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 12)
    answer = run("to_images", [src], tmp_path, format="jpg", archive="cbz", dpi=72)
    comic = one(answer)
    assert comic.endswith(".cbz") and len(answer["files"]) == 1
    with zipfile.ZipFile(comic) as z:
        assert z.namelist() == [f"{n:03d}.jpg" for n in range(1, 13)]
    assert pages_of(one(run("images", [comic], tmp_path, size="fit"))) == 12

    # Names without leading zeros: page 2 before page 10; folders and other files are skipped
    mixed = tmp_path / "strip.cbz"
    with zipfile.ZipFile(mixed, "w") as z:
        for n in (10, 2, 1):
            buf = io.BytesIO()
            Image.new("RGB", (100 * n, 50), "white").save(buf, "PNG")
            z.writestr(f"boek/pagina {n}.png", buf.getvalue())
        z.writestr("boek/info.txt", "geen afbeelding")
        z.writestr("__MACOSX/.verborgen.png", b"x")
    out = one(run("images", [mixed], tmp_path, name="order", size="fit"))
    assert [page_size(out, i)[0] for i in range(3)] == [100, 200, 1000]

    empty = tmp_path / "leeg.zip"
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("leesmij.txt", "x")
    assert run("images", [empty], tmp_path, name="empty") == {"error": "pdf_image"}
    broken = tmp_path / "kapot.cbz"
    broken.write_bytes(b"PK\x03\x04" + b"geen zip" * 20)
    assert run("images", [broken], tmp_path, name="broken") == {"error": "pdf_image"}


def test_paper_sizes(tmp_path):
    src = text_pdf(tmp_path / "t.pdf", ["Pagina {p}"], pages=2)
    for size, want, label in (
        ("a3", (842, 1191), "A3"),
        ("a5", (420, 595), "A5"),
        ("legal", (612, 1008), "Legal"),
        ("a0", (2384, 3370), "A0"),
    ):
        answer = run("scale", [src], tmp_path, name=size, size=size)
        assert page_size(one(answer)) == want and answer["files"][0]["suffix"] == label
    answer = run("scale", [src], tmp_path, name="custom", size="custom", width=100, height=150)
    assert page_size(one(answer)) == (283, 425) and answer["files"][0]["suffix"] == "100 x 150 mm"
    # The page as it is, the content at 80 %: room around it
    answer = run("scale", [src], tmp_path, name="keep", size="keep", zoom=80)
    assert page_size(one(answer)) == (595, 842) and answer["files"][0]["suffix"] == "80 %"
    assert texts(one(answer)) == ["Pagina 1", "Pagina 2"]
    assert run("scale", [src], tmp_path, name="bad", size="a9") == {"error": "invalid_input"}
    assert run("scale", [src], tmp_path, name="bad2", size="custom") == {"error": "invalid_input"}
    # Images to PDF and Per sheet know the same sizes
    img = tmp_path / "foto.png"
    Image.new("RGB", (300, 200), "red").save(img)
    assert page_size(one(run("images", [img], tmp_path, size="a5"))) == (420, 595)
    assert page_size(one(run("nup", [src], tmp_path, n=2, size="a3"))) == (1191, 842)


def test_pages_per_sheet_in_a_grid_with_borders(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 7)
    answer = run("nup", [src], tmp_path, cols=3, rows=2, border=True)
    out = one(answer)
    assert pages_of(out) == 2 and answer["files"][0]["suffix"] == "6 per vel"
    assert page_size(out) == (842, 595)  # wider than high: the sheet lies down
    # The second sheet holds one page: one border, around the first cell only
    lines = picture(out, 1).convert("L").point(lambda v: 255 if 90 < v < 150 else 0)
    left, _top, right, bottom = lines.getbbox()
    assert left <= 1 and right < 842 / 3 + 3 and bottom < 595 / 2 + 3
    assert pages_of(one(run("nup", [src], tmp_path, name="one-row", cols=7, rows=1))) == 1
    for bad in (
        {"cols": 1, "rows": 1},
        {"cols": 9, "rows": 1},
        {"cols": 2, "rows": 2, "booklet": True},
    ):
        assert run("nup", [src], tmp_path, name="bad", **bad) == {"error": "invalid_input"}


def test_crop_to_the_content_and_to_a_box(tmp_path):
    src = text_pdf(tmp_path / "t.pdf", ["Een regel tekst", "en nog een"])
    out = one(run("crop", [src], tmp_path, auto=True, margin=5))
    w, h = page_size(out)
    assert w < 200 and h < 80 and texts(out) == ["Een regel tekst en nog een"]
    # Drawn on the preview: from 10 % of the left and the top, half as wide, a quarter as high
    box = {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.25}
    assert page_size(one(run("crop", [src], tmp_path, name="box", box=box))) == (298, 210)
    # On a turned page the box is where you see it
    turned = text_pdf(tmp_path / "turned.pdf", ["Gedraaid"], rotate=90)
    assert page_size(one(run("crop", [turned], tmp_path, name="turned", box=box))) == (421, 149)
    # An empty page stays as it is
    doc = pdfium.PdfDocument(str(src))
    doc.new_page(595, 842).close()
    with open(tmp_path / "with-empty.pdf", "wb") as f:
        doc.save(f)
    out = one(run("crop", [tmp_path / "with-empty.pdf"], tmp_path, name="empty", auto=True))
    assert page_size(out, 1) == (595, 842) and page_size(out, 0)[0] < 200
    for bad in (
        {"box": {"x": 0.5, "y": 0, "w": 0, "h": 1}},
        {"box": {"x": 0, "y": 0, "w": 1, "h": 1}, "auto": True},
    ):
        assert run("crop", [src], tmp_path, name="bad", **bad) == {"error": "invalid_input"}


# --- redact and colours --------------------------------------------------------------------

LETTER = ["Rekening BE68 5390 0754 7034", "Tel 0478 12 34 56 en 0499 98 76 54", "Jonas en jonasson"]


def test_redact_with_patterns(tmp_path):
    src = text_pdf(tmp_path / "t.pdf", LETTER, pages=2)
    patterns = [r"BE\d{2}(?: ?\d{4}){3}", r"0\d{3} \d{2} \d{2} \d{2}"]
    out = one(run("redact", [src], tmp_path, find=patterns, regex=True))
    assert texts(out) == ["", ""]  # the pages became images: the text under the boxes is gone
    strip = picture(out, 0).crop((70, 90, 400, 140)).convert("L")
    assert sum(strip.histogram()[:40]) > 1500  # black boxes where the numbers were
    assert run("redact", [src], tmp_path, name="none", find=[r"\d{9}"], regex=True) == {
        "error": "pdf_redact_none"
    }
    for bad in ("(", "[a-", "a" * 201):
        assert run("redact", [src], tmp_path, name="bad", find=[bad], regex=True) == {
            "error": "pdf_redact_pattern"
        }


def test_a_pattern_that_runs_for_ever_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(work, "PATTERN_SECONDS", 1.0)
    src = text_pdf(tmp_path / "t.pdf", ["a" * 60 + "b"])
    started = time.monotonic()
    answer = run("redact", [src], tmp_path, find=[r"(a+)+$"], regex=True)
    assert answer == {"error": "pdf_redact_pattern"} and time.monotonic() - started < 20


def test_redact_whole_words_pages_and_colour(tmp_path):
    src = text_pdf(tmp_path / "t.pdf", LETTER, pages=2)

    def covered(path, colour):
        img = picture(path, 0)
        if colour == "red":
            return sum(1 for r, g, b in img.get_flattened_data() if r > 180 and g < 60 and b < 60)
        return sum(img.convert("L").histogram()[:40])

    word = one(
        run(
            "redact",
            [src],
            tmp_path,
            name="word",
            find=["jonas"],
            whole_words=True,
            color="#cc0000",
        )
    )
    part = one(run("redact", [src], tmp_path, name="part", find=["jonas"]))
    # "Jonas" alone is one box; without whole words "jonasson" is covered too
    assert covered(word, "red") > 200 and covered(part, "black") > covered(word, "red") * 1.5
    # A whole page covered
    out = one(run("redact", [src], tmp_path, name="page", pages="2"))
    assert texts(out)[0] != "" and texts(out)[1] == ""
    assert sum(picture(out, 1).convert("L").histogram()[:40]) > 400_000
    assert run("redact", [src], tmp_path, name="bad", find=["x"], color="zwart") == {
        "error": "invalid_input"
    }


def test_colours_adjusted_and_of_your_own(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1)
    out = one(run("recolor", [src], tmp_path, mode="adjust", saturation=0, dpi=72))
    r, g, b = picture(out).getpixel((50, 50))
    assert abs(r - g) < 6 and abs(g - b) < 6  # no colour left
    plain = picture(
        one(run("recolor", [src], tmp_path, name="same", mode="adjust", dpi=72))
    ).getpixel((50, 50))
    bright = picture(
        one(run("recolor", [src], tmp_path, name="bright", mode="adjust", brightness=180, dpi=72))
    ).getpixel((50, 50))
    assert sum(bright) > sum(plain)
    text = text_pdf(tmp_path / "t.pdf", [("TEKST", 60)])
    out = one(
        run(
            "recolor",
            [text],
            tmp_path,
            name="custom",
            mode="custom",
            ink="#ffff00",
            paper="#000080",
            dpi=72,
        )
    )
    r, g, b = picture(out).getpixel((300, 700))  # paper
    assert b > 100 and r < 30 and g < 30
    colours = {
        px for px in picture(out).get_flattened_data() if px[0] > 200 and px[1] > 200 and px[2] < 80
    }
    assert colours  # the letters are yellow
    assert run("recolor", [src], tmp_path, name="bad", mode="custom", ink="geel") == {
        "error": "invalid_input"
    }


# --- structure (pikepdf) -------------------------------------------------------------------


def test_cut_pages_into_a_grid(tmp_path):
    src = text_pdf(tmp_path / "t.pdf", ["Pagina {p}"], pages=3)
    answer = run("sections", [src], tmp_path, cols=2, rows=2, spec="1")
    out = one(answer)
    assert pages_of(out) == 6 and answer["files"][0]["suffix"] == "2 x 2"
    assert [page_size(out, i) for i in (0, 3, 4)] == [(298, 421), (298, 421), (595, 842)]
    # From the top left, row by row: the text is in the first part
    assert texts(out) == ["Pagina 1", "", "", "", "Pagina 2", "Pagina 3"]
    # A turned page: the parts are cut as you see it (the text is in the right half)
    turned = text_pdf(tmp_path / "turned.pdf", ["Gedraaid"], rotate=90)
    out = one(run("sections", [turned], tmp_path, name="turned", cols=2, rows=1))
    assert [page_size(out, i) for i in (0, 1)] == [(421, 595), (421, 595)]
    assert texts(out) == ["", "Gedraaid"]
    for bad in ({"cols": 1, "rows": 1}, {"cols": 9, "rows": 2}):
        assert run("sections", [src], tmp_path, name="bad", **bad) == {"error": "invalid_input"}
    big = make_pdf(tmp_path / "big.pdf", 40)
    assert run("sections", [big], tmp_path, name="many", cols=8, rows=8) == {
        "error": "pdf_too_many"
    }


def test_merge_with_a_bookmark_per_file(tmp_path):
    a, b = make_pdf(tmp_path / "a.pdf", 3), text_pdf(tmp_path / "b.pdf", pages=2)
    img = tmp_path / "foto.png"
    Image.new("RGB", (300, 200), "red").save(img)
    names = ["Eerste deel.pdf", "Tweede: deel.pdf", "foto.png"]
    out = one(run("merge", [a, b, img], tmp_path, toc=True, names=names))
    toc = [(m.get_title(), m.get_dest().get_index()) for m in pdfium.PdfDocument(out).get_toc()]
    assert toc == [("Eerste deel", 0), ("Tweede deel", 3), ("foto", 5)]
    # Without names (the work asked directly): numbers
    out = one(run("merge", [a, b], tmp_path, name="plain", toc=True))
    assert [m.get_title() for m in pdfium.PdfDocument(out).get_toc()] == ["1", "2"]
    assert (
        list(pdfium.PdfDocument(one(run("merge", [a, b], tmp_path, name="none"))).get_toc()) == []
    )


def test_metadata_dates_and_own_fields(tmp_path):
    src = text_pdf(tmp_path / "t.pdf")
    out = one(
        run(
            "metadata",
            [src],
            tmp_path,
            title="Titel",
            created="2026-12-28T15:22:00+01:00",
            modified="2026-12-28",
            custom={"Dossier": "A-12", "Klant": "Jan"},
        )
    )
    with pikepdf.open(out) as pdf:
        info = {k: str(v) for k, v in pdf.docinfo.items()}
    assert info["/CreationDate"] == "D:20261228152200+01'00'"
    assert info["/ModDate"] == "D:20261228000000"
    assert info["/Dossier"] == "A-12" and info["/Klant"] == "Jan" and info["/Title"] == "Titel"
    # "" removes a field of your own and a date
    out = one(run("metadata", [out], tmp_path, name="less", created="", custom={"Klant": ""}))
    with pikepdf.open(out) as pdf:
        assert "/Klant" not in pdf.docinfo and "/CreationDate" not in pdf.docinfo
        assert str(pdf.docinfo["/Dossier"]) == "A-12"
    for bad in (
        {"custom": {"Title": "x"}},
        {"custom": {"met spatie": "x"}},
        {"custom": {"A": 1}},
        {"created": "gisteren"},
        {"custom": ["x"]},
    ):
        assert run("metadata", [src], tmp_path, name="bad", **bad) == {"error": "invalid_input"}


def test_overlay_with_more_layers(tmp_path):
    base = text_pdf(tmp_path / "base.pdf", ["Pagina {p}"], pages=4)
    one_ = text_pdf(tmp_path / "l1.pdf", ["LAAG EEN"], pages=2)
    two = text_pdf(tmp_path / "l2.pdf", ["LAAG TWEE"])

    def layers(order):
        out = one(run("overlay", [base, one_, two], tmp_path, name=order, order=order))
        return ["EEN" if "LAAG EEN" in t else "TWEE" for t in texts(out)]

    assert layers("sequence") == ["EEN", "EEN", "TWEE", "EEN"]  # file after file, then again
    assert layers("interleave") == ["EEN", "TWEE", "EEN", "EEN"]  # a page of each in turn
    assert run("overlay", [base, one_], tmp_path, name="bad", order="x") == {
        "error": "invalid_input"
    }
    assert run("overlay", [base] * 12, tmp_path, name="many") == {"error": "invalid_input"}


def test_attachments_portfolio_and_removing(tmp_path):
    src = text_pdf(tmp_path / "t.pdf")
    extra = make_pdf(tmp_path / "bijlage.pdf", 1)
    note = tmp_path / "notitie.txt"
    note.write_text("hallo")
    names = ["t.pdf", "bijlage.pdf", "notitie.txt"]
    out = one(run("attach", [src, extra, note], tmp_path, names=names, portfolio=True))
    with pikepdf.open(out) as pdf:
        assert sorted(pdf.attachments.keys()) == ["bijlage.pdf", "notitie.txt"]
        assert "/Collection" in pdf.Root and pdf.Root.PageMode == "/UseAttachments"
    # One of them
    less = one(run("remove_attachments", [out], tmp_path, name="one", remove=["notitie.txt"]))
    with pikepdf.open(less) as pdf:
        assert list(pdf.attachments.keys()) == ["bijlage.pdf"] and "/Collection" in pdf.Root
    # All of them: the portfolio goes with them
    none = one(run("remove_attachments", [out], tmp_path, name="all"))
    with pikepdf.open(none) as pdf:
        assert not list(pdf.attachments.keys()) and "/Collection" not in pdf.Root
    assert run("remove_attachments", [src], tmp_path, name="nothing") == {
        "error": "pdf_no_attachments"
    }
    assert run("remove_attachments", [out], tmp_path, name="other", remove=["x"]) == {
        "error": "pdf_no_attachments"
    }
    assert run("remove_attachments", [out], tmp_path, name="bad", remove="x") == {
        "error": "invalid_input"
    }


def test_sanitize_removes_embedded_fonts(tmp_path):
    src = text_pdf(tmp_path / "t.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        program = pdf.make_stream(b"font program")
        pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/X"), FontFile2=program
            )
        )
        pdf.Root.Keep = pdf.objects[-1]  # referenced, so that it is written
        pdf.save(src)
    out = one(run("sanitize", [src], tmp_path, js=False, files=False, fonts=True))
    with pikepdf.open(out) as pdf:
        assert "/FontFile2" not in pdf.Root.Keep and texts(out) == ["Hallo wereld"]


# --- forms and signatures ------------------------------------------------------------------

VALUES = {
    "naam": "Jonas Bogaert",
    "opmerking": "Eerste regel\nTweede regel",
    "akkoord": True,
    "keuze": "blauw",
    "land": "Nederland",
}


def test_fill_in_a_form(tmp_path):
    form = make_form(tmp_path / "form.pdf")
    fields = run("form_fields", [form], tmp_path)
    assert [(f["name"], f["type"]) for f in fields["fields"]] == [
        ("naam", "text"),
        ("opmerking", "text"),
        ("akkoord", "checkbox"),
        ("land", "choice"),
        ("keuze", "radio"),
    ]
    by_name = {f["name"]: f for f in fields["fields"]}
    assert by_name["opmerking"]["multiline"] and not by_name["naam"]["multiline"]
    assert by_name["keuze"]["options"] == ["rood", "blauw"] and by_name["keuze"]["value"] == ""
    assert by_name["land"]["options"] == ["Belgie", "Nederland", "Frankrijk"]
    assert by_name["akkoord"]["value"] is False and fields["pages"] == 1

    answer = run("form_fill", [form], tmp_path, values=VALUES)
    filled = one(answer)
    assert answer["files"][0]["suffix"] == "ingevuld"
    again = run("form_fields", [filled], tmp_path, name="again")
    assert {f["name"]: f["value"] for f in again["fields"]} == VALUES
    with pikepdf.open(filled) as pdf:
        assert all("/AP" in a for a in pdf.pages[0].Annots)  # every field has its looks
    # Part of the fields; the others keep what they had
    partly = one(
        run(
            "form_fill",
            [filled],
            tmp_path,
            name="partly",
            values={"keuze": "rood", "akkoord": False},
        )
    )
    fields = run("form_fields", [partly], tmp_path, name="partly-f")["fields"]
    assert {f["name"]: f["value"] for f in fields} == VALUES | {"keuze": "rood", "akkoord": False}
    # No option at all: only in a group that allows it
    assert run("form_fill", [filled], tmp_path, name="clear", values={"keuze": ""}) == {
        "error": "invalid_input"
    }
    loose = make_form(tmp_path / "loose.pdf", can_clear=True)
    chosen = one(run("form_fill", [loose], tmp_path, name="choose", values={"keuze": "blauw"}))
    cleared = one(run("form_fill", [chosen], tmp_path, name="cleared", values={"keuze": ""}))
    group = {f["name"]: f for f in run("form_fields", [cleared], tmp_path, name="cl-f")["fields"]}
    assert group["keuze"]["value"] == "" and group["keuze"]["can_clear"] is True

    # Flattened: the values are part of the page and the form is gone
    flat = one(run("form_fill", [form], tmp_path, name="flat", values=VALUES, flatten=True))
    assert pdfium.PdfDocument(flat).get_formtype() == 0
    text = texts(flat)[0]
    assert all(
        word in text for word in ("Jonas Bogaert", "Eerste regel", "Tweede regel", "Nederland")
    )

    for bad in (
        {"keuze": "groen"},
        {"land": "Duitsland"},
        {"akkoord": "ja"},
        {"naam": 5},
        {"bestaat niet": "x"},
        {},
    ):
        assert run("form_fill", [form], tmp_path, name="bad", values=bad) == {
            "error": "invalid_input"
        }
    plain = text_pdf(tmp_path / "plain.pdf")
    assert run("form_fields", [plain], tmp_path, name="plain") == {"error": "pdf_no_form"}
    assert run("form_fill", [plain], tmp_path, name="plain-fill", values={"a": "b"}) == {
        "error": "pdf_no_form"
    }


def test_unlock_a_form(tmp_path):
    locked = make_form(tmp_path / "locked.pdf", read_only=True)
    before = run("form_fields", [locked], tmp_path, name="before")["fields"]
    out = one(run("unlock_forms", [locked], tmp_path))
    after = run("form_fields", [out], tmp_path, name="after")["fields"]
    assert all(f["read_only"] for f in before) and not any(f["read_only"] for f in after)
    # Only the lock went: a field of more lines still is one
    assert {f["name"]: f.get("multiline") for f in after}["opmerking"] is True
    assert run("unlock_forms", [text_pdf(tmp_path / "t.pdf")], tmp_path, name="none") == {
        "error": "pdf_no_form"
    }


def test_remove_certificate_signatures(tmp_path):
    plain = text_pdf(tmp_path / "t.pdf", ["Contract"], pages=2)
    signed = signed_pdf(tmp_path / "signed.pdf", plain)
    assert work.inspect([str(signed)], {})["signatures"] == 1
    out = one(run("remove_signatures", [signed], tmp_path))
    info = work.inspect([out], {})
    assert info["signatures"] == 0 and info["form"] is None and info["pages"] == 2
    assert texts(out) == ["Contract", "Contract"]
    assert b"/ByteRange" not in work.Path(out).read_bytes()  # the signed bytes are gone too
    assert run("remove_signatures", [out], tmp_path, name="again") == {"error": "pdf_no_signatures"}

    # A signed form: the signature goes, the other fields stay
    form = signed_pdf(tmp_path / "form-signed.pdf", make_form(tmp_path / "form.pdf"))
    out = one(run("remove_signatures", [form], tmp_path, name="form"))
    fields = run("form_fields", [out], tmp_path, name="fields")
    assert len(fields["fields"]) == 5 and fields["skipped"] == 0
    assert work.inspect([out], {})["signatures"] == 0

    # Fields written inside the list itself (no object of their own): only the signed one goes
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        value = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Sig))
        pdf.Root.AcroForm = pikepdf.Dictionary(
            SigFlags=3,
            Fields=pikepdf.Array(
                [
                    pikepdf.Dictionary(FT=pikepdf.Name.Tx, T=pikepdf.String("naam")),
                    pikepdf.Dictionary(FT=pikepdf.Name.Sig, T=pikepdf.String("teken"), V=value),
                    pikepdf.Dictionary(FT=pikepdf.Name.Tx, T=pikepdf.String("plaats")),
                ]
            ),
        )
        pdf.save(tmp_path / "direct.pdf")
    out = one(run("remove_signatures", [tmp_path / "direct.pdf"], tmp_path, name="direct"))
    with pikepdf.open(out) as pdf:
        assert [str(f.T) for f in pdf.Root.AcroForm.Fields] == ["naam", "plaats"]
        assert "/SigFlags" not in pdf.Root.AcroForm


# --- which way is up, a name, and what changed ---------------------------------------------


def test_orientation_and_straighten(tmp_path):
    up = text_pdf(tmp_path / "up.pdf", ["Deze tekst staat recht"] * 5, pages=2)
    side = text_pdf(tmp_path / "side.pdf", ["Deze tekst staat op zijn kant"] * 5, rotate=90)
    down = text_pdf(tmp_path / "down.pdf", ["Deze tekst staat op zijn kop"] * 5, rotate=180)
    doc = pdfium.PdfDocument(one(run("merge", [up, side, down], tmp_path)))
    doc.new_page(595, 842).close()
    src = tmp_path / "mix.pdf"
    with open(src, "wb") as f:
        doc.save(f)
    found = run("orientation", [src], tmp_path)
    # Page 3 lies on its side, 4 is upside down; 5 has no text: a scan, for the text recognition
    assert found == {"pages": 5, "turns": {"3": 270, "4": 180}, "scans": [5]}
    answer = run("rotate", [src], tmp_path, pages=found["turns"], auto=True)
    assert answer["files"][0]["suffix"] == "2 rechtgezet"
    assert run("orientation", [one(answer)], tmp_path, name="after")["turns"] == {}
    # Nothing to turn is fine when the route found the turns; asked by hand it is an error
    answer = run("rotate", [up], tmp_path, name="none", pages={}, auto=True)
    assert answer["files"][0]["suffix"] == "0 rechtgezet" and pages_of(one(answer)) == 2
    assert run("rotate", [up], tmp_path, name="hand", pages={}) == {"error": "invalid_input"}


def test_rename_after_the_title(tmp_path):
    lines = [
        ("Kleine kop bovenaan", 9),
        ("Jaarverslag 2026:", 26),
        ("de cijfers", 26),
        ("Gewone tekst in kleine letters.", 11),
    ]
    src = text_pdf(tmp_path / "t.pdf", lines)
    answer = run("rename", [src], tmp_path)
    assert answer["files"][0]["name"] == "Jaarverslag 2026 de cijfers"
    assert work.Path(one(answer)).read_bytes() == src.read_bytes()  # the file itself is the same
    # A scan without text: the title of the metadata, if it has one that says something
    scan = make_pdf(tmp_path / "scan.pdf", 1)
    assert run("rename", [scan], tmp_path, name="none") == {"error": "pdf_no_title"}
    for title, want in (
        ("Scan van de offerte", "Scan van de offerte"),
        ("Microsoft Word - brief.docx", None),
        ("untitled", None),
    ):
        with pikepdf.open(scan, allow_overwriting_input=True) as pdf:
            pdf.docinfo["/Title"] = pikepdf.String(title)
            pdf.save(scan)
        answer = run("rename", [scan], tmp_path, name="meta")
        if want:
            assert answer["files"][0]["name"] == want
        else:
            assert answer == {"error": "pdf_no_title"}


def test_compare_as_images(tmp_path):
    first = text_pdf(
        tmp_path / "v1.pdf", ["Offerte voor Jan", "Prijs: 100 euro", "Levering in januari"]
    )
    second = text_pdf(
        tmp_path / "v2.pdf", ["Offerte voor Jan", "Prijs: 125 euro", "Levering in januari"], pages=2
    )
    answer = run("diff", [first, second], tmp_path)
    out = one(answer)
    assert answer["files"][0]["suffix"] == "2 van 2 pagina's anders" and pages_of(out) == 2
    pixels = list(picture(out, 0, 100 / 72).get_flattened_data())
    red = sum(1 for r, g, b in pixels if r - max(g, b) > 60)
    green = sum(1 for r, g, b in pixels if g - max(r, b) > 40)
    assert red > 20 and green > 20  # "100" went, "125" came
    # The second page only the second PDF has: marked whole, in the colour of what is new
    r, g, b = picture(out, 1).getpixel((300, 400))
    assert g > r and g > b
    same = run("diff", [first, first], tmp_path, name="same")
    assert same["files"][0]["suffix"] == "geen verschillen"
    assert run("diff", [first], tmp_path, name="one") == {"error": "invalid_input"}


# --- what else came out of the comparison -------------------------------------------------------


def test_a_comic_book_in_another_archive(tmp_path):
    """CBT (tar) and CB7 (7z, through libarchive like CBR): a page per image, in the order a
    reader shows them; an archive that cannot be read, or without images, is no source."""
    import tarfile

    from app import libarchive

    images = []
    for k in (1, 2, 10):
        path = tmp_path / f"p{k}.png"
        Image.new("RGB", (60 + k, 80), (k * 20, 100, 200)).save(path)
        images.append(path)
    cbt = tmp_path / "strip.cbt"
    with tarfile.open(cbt, "w") as t:
        for path in reversed(images):
            t.add(path, arcname=f"strip/{path.name}")
        t.add(make_pdf(tmp_path / "x.pdf", 1), arcname="strip/leesmij.pdf")
    made = one(run("images", [cbt], tmp_path, "cbt", size="fit"))
    assert [page_size(made, i)[0] for i in range(pages_of(made))] == [61, 62, 70]
    # Nothing of the archive stays next to the result
    assert [p.name for p in (tmp_path / "out-cbt").iterdir()] == ["out.pdf"]
    empty = tmp_path / "leeg.cbt"
    with tarfile.open(empty, "w") as t:
        t.add(tmp_path / "x.pdf", arcname="leesmij.pdf")
    assert run("images", [empty], tmp_path, "empty") == {"error": "pdf_image"}
    locked = Path(__file__).parent / "files" / "password.rar"
    assert run("images", [locked], tmp_path, "rar") == {"error": "pdf_image"}
    if not libarchive.available():
        pytest.skip("no libarchive here")
    cb7 = tmp_path / "strip.cb7"
    items = [libarchive.WriteItem(f"strip/{p.name}", False, p, 0.0) for p in reversed(images)]
    libarchive.write_7z(cb7, items)
    made = one(run("images", [cb7], tmp_path, "cb7", size="fit"))
    assert [page_size(made, i)[0] for i in range(pages_of(made))] == [61, 62, 70]


def _dark_box(path, index=0) -> tuple[float, float, float, float]:
    """Where the dark pixels of a page are, as parts of the page as you see it."""
    img = pdfium.PdfDocument(str(path))[index].render(scale=1).to_pil().convert("L")
    box = img.point(lambda v: 255 if v < 128 else 0).getbbox()
    assert box is not None
    return (
        box[0] / img.width,
        box[1] / img.height,
        box[2] / img.width,
        box[3] / img.height,
    )


def test_a_qr_code_on_the_pages(tmp_path):
    """add_qr: a QR code of a text in a corner, also on a turned page, and readable as a QR
    code again (segno makes it; here we only look where it landed)."""
    src = text_pdf(tmp_path / "in.pdf", (), pages=2)
    pdf = pikepdf.open(src)
    pdf.pages[1].Rotate = 90
    pdf.save(tmp_path / "turned.pdf")
    made = one(
        run(
            "add_qr",
            [tmp_path / "turned.pdf"],
            tmp_path,
            qr="https://example.com/dossier/42",
            position="top-right",
            width=30,
            margin=10,
        )
    )
    for index in (0, 1):
        left, top, right, bottom = _dark_box(made, index)
        # 10 mm from the top and the right edge, 30 mm wide, on the page as you see it
        assert right > 0.9 and top < 0.1 and left > 0.5 and bottom < 0.3, (index, left, top)
    assert run("add_qr", [src], tmp_path, "none") == {"error": "invalid_input"}
    assert run("add_qr", [src], tmp_path, "long", qr="x" * 1001) == {"error": "pdf_qr_long"}
    assert "files" in run("add_qr", [src], tmp_path, "max", qr="x" * 1000)
    # An image can turn too: a wide bar at 90 degrees stands upright
    bar = tmp_path / "bar.png"
    Image.new("RGB", (300, 60), (0, 0, 0)).save(bar)
    made = one(run("add_image", [src, bar], tmp_path, position="center", width=60, rotation=90))
    left, top, right, bottom = _dark_box(made)
    assert (bottom - top) * 842 > (right - left) * 595 * 3


def test_text_anywhere_on_a_page(tmp_path):
    """add_text: every text starts at its corner, with more lines under each other, also on a
    turned page; a page that does not exist or a text without letters is refused."""
    src = text_pdf(tmp_path / "in.pdf", (), pages=2)
    pdf = pikepdf.open(src)
    pdf.pages[1].Rotate = 90
    pdf.save(tmp_path / "turned.pdf")
    made = one(
        run(
            "add_text",
            [tmp_path / "turned.pdf"],
            tmp_path,
            items=[
                {"page": 1, "x": 0.1, "y": 0.1, "text": "Jan Peeters\nKerkstraat 1\n\n9000 Gent"},
                {"page": 2, "x": 0.5, "y": 0.5, "text": "In het midden"},
                {"page": 1, "x": 0.6, "y": 0.9, "text": "28-12-2026"},
            ],
            size=14,
            color="#0033aa",
            font="times",
            bold=True,
        )
    )
    first, second = texts(made)
    assert first == "Jan Peeters Kerkstraat 1 9000 Gent 28-12-2026" and second == "In het midden"
    left, top, _right, _bottom = _dark_box(made, 0)
    assert abs(left - 0.1) < 0.02 and abs(top - 0.1) < 0.02
    # The turned page: the text starts in the middle of what you see, and reads from left to right
    left, top, right, bottom = _dark_box(made, 1)
    assert abs(left - 0.5) < 0.02 and abs(top - 0.5) < 0.03 and (right - left) > (bottom - top)
    for items, error in (
        ([{"page": 3, "x": 0, "y": 0, "text": "x"}], "pdf_pages"),
        ([{"page": 1, "x": 0, "y": 0, "text": "  "}], "invalid_input"),
        ([], "invalid_input"),
        ("tekst", "invalid_input"),
    ):
        assert run("add_text", [src], tmp_path, "bad", items=items) == {"error": error}


def test_colour_channels_and_details_per_page(tmp_path):
    grey = tmp_path / "grey.png"
    Image.new("RGB", (100, 100), (100, 100, 100)).save(grey)
    src = one(run("images", [grey], tmp_path, size="fit"))
    made = one(run("recolor", [src], tmp_path, mode="adjust", red=200, green=100, blue=0))
    pixel = pdfium.PdfDocument(made)[0].render(scale=1).to_pil().convert("RGB").getpixel((50, 50))
    assert abs(pixel[0] - 200) < 6 and abs(pixel[1] - 100) < 6 and pixel[2] < 6
    report = work.run({"op": "inspect", "sources": [src], "out": str(tmp_path), "opts": {}})
    assert report["page_details"] == [
        {
            "page": 1,
            "width": 35,
            "height": 35,
            "rotation": 0,
            "characters": 0,
            "images": 1,
            "drawings": 0,
            "annotations": 0,
        }
    ]
    assert report["page_details_partial"] is False
    text = text_pdf(tmp_path / "text.pdf", ["Hallo wereld"], pages=2, rotate=90)
    report = work.run({"op": "inspect", "sources": [str(text)], "out": str(tmp_path), "opts": {}})
    assert [(d["page"], d["rotation"], d["characters"] > 5) for d in report["page_details"]] == [
        (1, 90, True),
        (2, 90, True),
    ]


def test_export_to_rtf_odt_and_epub(tmp_path):
    """The text with its headings in three more formats; the readers of the app (the ones of
    the search index) read the RTF and the ODT back, the EPUB is checked as a book."""
    from xml.etree import ElementTree

    from app.extract import rtf
    from app.extract.collect import Clock, Collector
    from app.office import reader

    lines = [("Jaarverslag 2026", 24), "Dit is de eerste alinea met een é en een €.", "Slot."]
    src = text_pdf(tmp_path / "in.pdf", lines, pages=2)
    made = one(run("export", [src], tmp_path, "rtf", format="rtf"))
    assert made.endswith(".rtf")
    out = Collector(100_000, Clock(30))
    with open(made, "rb") as f:
        assert f.read(6) == b"{\\rtf1"
        rtf.read(f, out)
    text = " ".join("".join(out.parts).split())
    assert "Jaarverslag 2026" in text and "een é en een €." in text and text.count("Slot.") == 2

    made = one(run("export", [src], tmp_path, "odt", format="odt"))
    parts: list[str] = []
    with open(made, "rb") as f:
        reader.all_text(f, parts.append, lambda: None, lambda meta: None)
    text = " ".join(" ".join(parts).split())
    assert "Jaarverslag 2026" in text and "een é en een €." in text and text.count("Slot.") == 2
    with zipfile.ZipFile(made) as z:
        first = z.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
        assert z.read("mimetype") == b"application/vnd.oasis.opendocument.text"
        # The second page starts on a new page
        assert b'fo:break-before="page"' in z.read("content.xml")

    made = one(run("export", [src], tmp_path, "epub", format="epub"))
    with zipfile.ZipFile(made) as z:
        first = z.infolist()[0]
        assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
        assert z.read("mimetype") == b"application/epub+zip"
        container = ElementTree.fromstring(z.read("META-INF/container.xml"))
        root = next(e.get("full-path") for e in container.iter() if e.tag.endswith("rootfile"))
        package = ElementTree.fromstring(z.read(root))
        ns = {"o": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
        assert package.find("o:metadata/dc:title", ns).text == "Jaarverslag 2026"
        hrefs = {i.get("id"): i.get("href") for i in package.findall("o:manifest/o:item", ns)}
        spine = [hrefs[i.get("idref")] for i in package.findall("o:spine/o:itemref", ns)]
        assert spine == ["part0001.xhtml"]
        book = ElementTree.fromstring(z.read("OEBPS/part0001.xhtml"))
        words = " ".join("".join(book.itertext()).split())
        assert "een é en een €." in words and words.count("Jaarverslag 2026") == 3  # + the title
        nav = ElementTree.fromstring(z.read("OEBPS/nav.xhtml"))
        links = [a.get("href") for a in nav.iter("{http://www.w3.org/1999/xhtml}a")]
        anchors = {e.get("id") for e in book.iter() if e.get("id")}
        assert len(links) == 2 and all(x.split("#")[1] in anchors for x in links)
    # A scan has no text to export, in any format
    blank = make_pdf(tmp_path / "blank.pdf", 1)
    assert run("export", [blank], tmp_path, "none", format="epub") == {"error": "pdf_no_text"}


def test_export_keeps_a_bold_paragraph_bold(tmp_path):
    """A long line in bold is a bold paragraph (a short one is a heading): in the RTF with the
    control word for bold and no control character, in the ODT and the e-book as bold too."""
    from app.pdftools import export

    bold = " ".join(["Vetgedrukt"] * 9) + "."
    lines = [
        export.Line(text=bold, size=11.0, bold=True, cells=[bold]),
        export.Line(text="Gewone tekst.", size=11.0, bold=False, cells=["Gewone tekst."]),
    ]
    export.to_rtf([lines], tmp_path / "out.rtf")
    data = (tmp_path / "out.rtf").read_bytes()
    assert rb"{\pard\sa120\b Vetgedrukt" in data and rb"{\pard\sa120 Gewone tekst.\par}" in data
    assert not any(byte < 32 and byte != 10 for byte in data)
    export.to_odt([lines], tmp_path / "out.odt")
    with zipfile.ZipFile(tmp_path / "out.odt") as z:
        content = z.read("content.xml").decode()
    assert '<text:p text:style-name="PB">Vetgedrukt' in content
    assert '<text:p text:style-name="P">Gewone tekst.</text:p>' in content
    export.to_epub([lines], tmp_path / "out.epub")
    with zipfile.ZipFile(tmp_path / "out.epub") as z:
        book = z.read("OEBPS/part0001.xhtml").decode()
    assert "<p><b>Vetgedrukt" in book and "<p>Gewone tekst.</p>" in book


def _lines_sheet(angle: float) -> Image.Image:
    """A sheet with rows of dark blocks as lines of text, turned `angle` degrees (as a scanner
    that pulled the paper in askew)."""
    img = Image.new("L", (827, 1169), 245)
    draw = ImageDraw.Draw(img)
    for row in range(14):
        x, y = 90, 120 + row * 62
        for k in range(9):
            width = 30 + (row * 7 + k * 13) % 60
            draw.rectangle([x, y, x + width, y + 16], fill=30)
            x += width + 14
    return img.rotate(angle, resample=Image.BICUBIC, fillcolor=245)


def _content(path, index: int) -> bytes:
    with pikepdf.open(path) as pdf:
        page = pdf.pages[index]
        page.contents_coalesce()
        return page.Contents.read_bytes()


def _slants(path) -> list[float]:
    from app.ocr import deskew

    doc = pdfium.PdfDocument(str(path))
    return [
        deskew.measure(doc[i].render(scale=100 / 72, grayscale=True).to_pil().convert("L"))
        for i in range(len(doc))
    ]


def test_a_skewed_scan_is_straightened(tmp_path):
    """Straighten a scan: the content turns back around the middle of the page, also on a page
    that is stored sideways; a straight page and the size of the pages stay as they are."""
    doc = work._new()
    for angle in (4.0, 0.0, -2.5):
        work._pil_page(doc, _lines_sheet(angle).convert("RGB"), 100)
    work._pil_page(doc, _lines_sheet(3.0).rotate(90, expand=True).convert("RGB"), 100)
    sideways = doc[3]
    sideways.set_rotation(90)
    sideways.close()
    source = tmp_path / "scan.pdf"
    work._save(doc, source)
    assert _slants(source) == [-4.0, 0.0, 2.5, -3.0]
    before = _content(source, 1)

    answer = run("deskew", [source], tmp_path)
    assert answer["files"][0]["suffix"] == "3 rechtgezet"
    assert _slants(one(answer)) == [0.0, 0.0, 0.0, 0.0]
    assert [page_size(one(answer), i) for i in range(4)] == [page_size(source, i) for i in range(4)]
    assert _content(one(answer), 1) == before  # the straight page is untouched
    assert _content(one(answer), 0) != _content(source, 0)
    with pikepdf.open(one(answer)) as pdf:
        assert len(pdf.pages[0].get_images()) == 1  # still the scan, not a new picture

    # Only the pages that are asked for
    answer = run("deskew", [source], tmp_path, name="one", spec="1")
    assert answer["files"][0]["suffix"] == "1 rechtgezet"
    assert _slants(one(answer)) == [0.0, 0.0, 2.5, -3.0]


def test_ready_made_page_orders(tmp_path):
    """Pages in a ready-made order, for a document of any length."""
    assert work.page_order("reverse", 4) == [3, 2, 1, 0]
    # Fronts 1-3 scanned first, then the stack turned over: backs 6, 4, 2 become 2, 4, 6
    assert work.page_order("duplex", 6) == [0, 5, 1, 4, 2, 3]
    assert work.page_order("duplex", 5) == [0, 4, 1, 3, 2]  # the last sheet has no back
    assert work.page_order("interleave", 6) == [0, 3, 1, 4, 2, 5]
    assert work.page_order("odd_even", 5) == [0, 2, 4, 1, 3]
    assert work.page_order("remove_first", 3) == [1, 2]
    assert work.page_order("remove_last", 3) == [0, 1]
    assert work.page_order("remove_first_last", 3) == [1]
    assert work.page_order("duplicate", 2, 3) == [0, 0, 0, 1, 1, 1]
    with pytest.raises(work.Fail):
        work.page_order("remove_first_last", 2)  # nothing would be left

    def which(path) -> list[int]:
        """The pages of make_pdf by their own shade: page i has red i * 40."""
        return [round(picture(path, i).getpixel((100, 140))[0] / 40) for i in range(pages_of(path))]

    six = make_pdf(tmp_path / "six.pdf", 6)
    assert which(six) == [0, 1, 2, 3, 4, 5]
    answer = run("pages", [six], tmp_path, order="duplex")
    assert which(one(answer)) == [0, 5, 1, 4, 2, 3]
    answer = run("pages", [six], tmp_path, name="twice", order="duplicate", copies=2)
    assert pages_of(one(answer)) == 12
    answer = run("pages", [six], tmp_path, name="less", order="remove_first_last")
    assert pages_of(one(answer)) == 4
    assert run("pages", [six], tmp_path, name="bad", order="sideways") == {"error": "invalid_input"}
    assert run("pages", [six], tmp_path, name="many", order="duplicate", copies=99) == {
        "error": "invalid_input"
    }
    # Without an order the pages of `spec`, as before
    assert pages_of(one(run("pages", [six], tmp_path, name="spec", spec="1-2"))) == 2
