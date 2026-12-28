"""PDF tools: what came with the Stirling-PDF comparison, through the route (routers/pdf_tools):
the names of the sources, answers as JSON, a result that names itself, Straighten pages with
and without text recognition, and the new steps of a sequence."""

from __future__ import annotations

import io
import json
import zipfile
from types import SimpleNamespace
from urllib.parse import unquote

import pypdfium2 as pdfium
import pytest

from app.pdftools import work
from tests.test_files import put, root
from tests.tools.test_pdf_extra import (
    _lines_sheet,
    _slants,
    make_form,
    scan_pdf,
    text_pdf,
    texts,
)
from tests.tools.test_pdf_work import make_pdf

pytestmark = pytest.mark.anyio

API = "/api/v1/tools/pdf"


def upload(name: str, data: bytes, kind: str = "application/pdf"):
    return ("files", (name, data, kind))


async def call(client, headers, op: str, files, **opts):
    return await client.post(
        f"{API}/{op}", files=files, data={"opts": json.dumps(opts)}, headers=headers
    )


def file_name(response) -> str:
    return unquote(response.headers["content-disposition"])


def saved(tmp_path, response, name="result.pdf"):
    path = tmp_path / name
    path.write_bytes(response.content)
    return path


async def test_form_fields_and_fill(client, admin, tmp_path):
    jonas, _ = admin
    form = make_form(tmp_path / "form.pdf").read_bytes()
    r = await call(client, jonas, "form_fields", [upload("aanvraag.pdf", form)])
    assert r.status_code == 200, r.text
    assert [f["name"] for f in r.json()["fields"]] == [
        "naam",
        "opmerking",
        "akkoord",
        "land",
        "keuze",
    ]

    values = {"naam": "Jonas", "akkoord": True, "keuze": "rood", "land": "Belgie"}
    r = await call(client, jonas, "form_fill", [upload("aanvraag.pdf", form)], values=values)
    assert r.status_code == 200, r.text
    assert "aanvraag (ingevuld).pdf" in file_name(r)
    r = await call(client, jonas, "form_fields", [upload("x.pdf", r.content)])
    got = {f["name"]: f["value"] for f in r.json()["fields"]}
    assert got == values | {"opmerking": ""}

    # Saved next to the original in Files
    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "aanvraag.pdf", form)).json()
    r = await client.post(
        f"{API}/form_fill",
        data={
            "ids": node["id"],
            "opts": json.dumps({"values": values, "flatten": True}),
            "save": "true",
        },
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["nodes"][0]["name"] == "aanvraag (ingevuld).pdf"

    plain = text_pdf(tmp_path / "plain.pdf").read_bytes()
    for op, opts in (
        ("form_fields", {}),
        ("form_fill", {"values": {"a": "b"}}),
        ("unlock_forms", {}),
    ):
        r = await call(client, jonas, op, [upload("plain.pdf", plain)], **opts)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_no_form", op
    r = await call(client, jonas, "remove_signatures", [upload("plain.pdf", plain)])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_no_signatures"


async def test_names_of_the_sources(client, admin, tmp_path):
    jonas, _ = admin
    a = make_pdf(tmp_path / "a.pdf", 2).read_bytes()
    b = text_pdf(tmp_path / "b.pdf", pages=3).read_bytes()

    # Merge: a bookmark per file, with its name
    files = [upload("Offerte januari.pdf", a), upload("Algemene voorwaarden.pdf", b)]
    r = await call(client, jonas, "merge", files, toc=True)
    assert r.status_code == 200, r.text
    toc = pdfium.PdfDocument(saved(tmp_path, r)).get_toc()
    assert [(m.get_title(), m.get_dest().get_index()) for m in toc] == [
        ("Offerte januari", 0),
        ("Algemene voorwaarden", 2),
    ]
    # Page numbers: {filename} is the name of the file, whatever `names` the client sends
    r = await call(
        client,
        jonas,
        "stamp",
        [upload("Dossier 12.pdf", b)],
        text="{filename} - {n}",
        digits=3,
        names=["iets anders.pdf"],
    )
    assert r.status_code == 200, r.text
    assert texts(saved(tmp_path, r))[0].endswith("Dossier 12 - 001")


async def test_rename_gives_the_title_as_the_name(client, admin, tmp_path):
    jonas, _ = admin
    lines = [("Jaarverslag 2026", 28), ("Tekst van het verslag", 11)]
    data = text_pdf(tmp_path / "scan0001.pdf", lines).read_bytes()
    r = await call(client, jonas, "rename", [upload("scan0001.pdf", data)])
    assert r.status_code == 200, r.text
    assert "Jaarverslag 2026.pdf" in file_name(r) and "scan0001" not in file_name(r)

    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "scan0001.pdf", data)).json()
    r = await client.post(
        f"{API}/rename", data={"ids": node["id"], "opts": "{}", "save": "true"}, headers=jonas
    )
    assert r.status_code == 201, r.text
    assert r.json()["nodes"][0]["name"] == "Jaarverslag 2026.pdf"

    r = await call(
        client, jonas, "rename", [upload("leeg.pdf", make_pdf(tmp_path / "s.pdf", 1).read_bytes())]
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_no_title"


def test_a_title_as_a_file_name():
    from app.routers.pdf_tools import named_result

    assert named_result("Jaarverslag 2026", "pdf") == "Jaarverslag 2026.pdf"
    assert named_result('a/b\\c: "d" <e> | f?*', "pdf") == "a b c d e f.pdf"
    assert named_result(" .. \n ", "pdf") == "document.pdf"
    assert len(named_result("x" * 500, "pdf")) == 184


@pytest.fixture
def worker(monkeypatch):
    """The media worker with text recognition, replaced: it says how every scan lies."""
    from app.media import client
    from app.ocr import step

    state = {"ocr": True, "rotate": {}, "seen": [], "fail": None}

    async def caps(**_):
        return SimpleNamespace(ocr=state["ocr"])

    async def ocr(settings, path, kind, page):
        if state["fail"]:
            raise state["fail"]
        state["seen"].append((kind, page))
        return {"state": "done", "rotate": state["rotate"].get(page, 0)}, []

    monkeypatch.setattr(client, "caps", caps)
    monkeypatch.setattr(step, "_ocr", ocr)
    return state


def mixed(tmp_path):
    """Page 1 upright text, 2 text on its side, 3 and 4 scans."""
    up = text_pdf(tmp_path / "up.pdf", ["Deze tekst staat recht"] * 4)
    side = text_pdf(tmp_path / "side.pdf", ["Deze tekst ligt op zijn kant"] * 4, rotate=90)
    scan = scan_pdf(tmp_path / "scan.pdf", pages=2, dpi=40)
    doc = pdfium.PdfDocument.new()
    for path in (up, side, scan):
        doc.import_pages(pdfium.PdfDocument(str(path)))
    out = tmp_path / "mixed.pdf"
    with open(out, "wb") as f:
        doc.save(f)
    return out.read_bytes()


def rotations(path) -> list[int]:
    doc = pdfium.PdfDocument(str(path))
    return [doc[i].get_rotation() for i in range(len(doc))]


async def test_straighten_pages(client, admin, tmp_path, worker):
    from app.media import client as media

    jonas, _ = admin
    data = mixed(tmp_path)
    # The text recognition says that page 4 is upside down
    worker["rotate"] = {4: 180}
    r = await call(client, jonas, "auto_rotate", [upload("post.pdf", data)])
    assert r.status_code == 200, r.text
    assert "post (2 rechtgezet).pdf" in file_name(r)
    assert rotations(saved(tmp_path, r)) == [0, 0, 0, 180]
    assert worker["seen"] == [("pdf", 3), ("pdf", 4)]  # only the pages without text

    # Without text recognition the scans stay; the pages with text are still set straight
    worker["ocr"], worker["seen"] = False, []
    r = await call(client, jonas, "auto_rotate", [upload("post.pdf", data)])
    assert r.status_code == 200 and "post (1 rechtgezet).pdf" in file_name(r)
    assert worker["seen"] == []
    # The same when the worker stops halfway, or when the scans are left out on purpose
    worker["ocr"], worker["fail"] = True, media.WorkerDown("weg")
    r = await call(client, jonas, "auto_rotate", [upload("post.pdf", data)])
    assert r.status_code == 200 and "post (1 rechtgezet).pdf" in file_name(r)
    worker["fail"] = None
    r = await call(client, jonas, "auto_rotate", [upload("post.pdf", data)], scans=False)
    assert r.status_code == 200 and worker["seen"] == []
    # Too busy: try again later, not half a result
    worker["fail"] = media.WorkerBusy("druk")
    r = await call(client, jonas, "auto_rotate", [upload("post.pdf", data)])
    assert r.status_code == 429
    worker["fail"] = None

    # Nothing to turn: the same pages back, and the name says so
    straight = text_pdf(tmp_path / "ok.pdf", ["Recht"] * 3, pages=2).read_bytes()
    r = await call(client, jonas, "auto_rotate", [upload("ok.pdf", straight)])
    assert r.status_code == 200 and "ok (0 rechtgezet).pdf" in file_name(r)


async def test_new_steps_in_a_sequence(client, admin, tmp_path, worker):
    jonas, _ = admin
    worker["rotate"] = {3: 90}
    steps = [
        {"op": "auto_rotate", "opts": {}},
        {"op": "stamp", "opts": {"text": "{filename} {n}", "digits": 4}},
        {"op": "compress", "opts": {}},
        {"op": "split", "opts": {"mode": "parts", "n": 2}},
    ]
    r = await call(client, jonas, "sequence", [upload("post.pdf", mixed(tmp_path))], steps=steps)
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = sorted(z.namelist())
        # What a step says about its result stays in the name
        assert names == [
            "post (bewerkt, 2 rechtgezet, p1-2).pdf",
            "post (bewerkt, 2 rechtgezet, p3-4).pdf",
        ]
        first = tmp_path / "first.pdf"
        first.write_bytes(z.read(names[0]))
        second = tmp_path / "second.pdf"
        second.write_bytes(z.read(names[1]))
    assert rotations(first) == [0, 0] and rotations(second) == [90, 0]
    assert [t.split()[-2:] for t in texts(first)] == [["post", "0001"], ["post", "0002"]]

    # A sequence that ends with Rename: the result has the title as its name
    lines = [("Notulen van maart", 24), ("Aanwezig: iedereen", 11)]
    data = text_pdf(tmp_path / "scan.pdf", lines).read_bytes()
    steps = [{"op": "strip_meta", "opts": {}}, {"op": "rename", "opts": {}}]
    r = await call(client, jonas, "sequence", [upload("scan0002.pdf", data)], steps=steps)
    assert r.status_code == 200 and "Notulen van maart.pdf" in file_name(r)

    # What needs a second file or the values of one document is no step
    for op in ("diff", "form_fill"):
        r = await call(
            client, jonas, "sequence", [upload("a.pdf", data)], steps=[{"op": op, "opts": {}}]
        )
        assert r.status_code == 422, op


async def test_compare_two_uploads_and_other_answers(client, admin, tmp_path):
    jonas, _ = admin
    first = text_pdf(tmp_path / "v1.pdf", ["Prijs: 100 euro"]).read_bytes()
    second = text_pdf(tmp_path / "v2.pdf", ["Prijs: 125 euro"]).read_bytes()
    r = await call(
        client, jonas, "diff", [upload("offerte v1.pdf", first), upload("offerte v2.pdf", second)]
    )
    assert r.status_code == 200, r.text
    assert "offerte v1 (vergelijking, 1 van 1 pagina's anders).pdf" in file_name(r)

    # A comic book is one file with its own type; a TIFF with all pages too
    pages = make_pdf(tmp_path / "strip.pdf", 3).read_bytes()
    r = await call(
        client,
        jonas,
        "to_images",
        [upload("strip.pdf", pages)],
        format="jpg",
        archive="cbz",
        dpi=50,
    )
    assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.comicbook+zip"
    assert "strip.cbz" in file_name(r)
    back = await call(
        client, jonas, "images", [upload("strip.cbz", r.content, "application/zip")], size="fit"
    )
    assert back.status_code == 200 and len(pdfium.PdfDocument(saved(tmp_path, back))) == 3
    r = await call(
        client, jonas, "to_images", [upload("strip.pdf", pages)], format="webp", dpi=50, spec="1"
    )
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"

    # The texts of the new error codes
    r = await call(client, jonas, "redact", [upload("v1.pdf", first)], find=["("], regex=True)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_redact_pattern"
    assert "patroon" in r.json()["detail"]["message"] or "pattern" in r.json()["detail"]["message"]


async def test_qr_text_and_new_export_formats(client, admin, tmp_path):
    """A QR code and free text are steps too (one PDF in); an export in a new format comes
    back as that kind of file."""
    jonas, _ = admin
    pdf = text_pdf(tmp_path / "in.pdf", [("Jaarverslag", 24), "Een alinea."]).read_bytes()
    steps = [
        {"op": "add_qr", "opts": {"qr": "https://example.com/42", "position": "top-right"}},
        {"op": "add_text", "opts": {"items": [{"page": 1, "x": 0.1, "y": 0.5, "text": "Gezien"}]}},
    ]
    r = await call(client, jonas, "sequence", [upload("brief.pdf", pdf)], steps=steps)
    assert r.status_code == 200, r.text
    assert "brief (bewerkt).pdf" in file_name(r)
    assert texts(saved(tmp_path, r)) == ["Jaarverslag Een alinea. Gezien"]
    # A QR code of nothing, or with too much text
    r = await call(client, jonas, "add_qr", [upload("brief.pdf", pdf)])
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_input"
    r = await call(client, jonas, "add_qr", [upload("brief.pdf", pdf)], qr="x" * 1001)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "pdf_qr_long"
    for fmt, kind in (
        ("epub", "application/epub+zip"),
        ("odt", "application/vnd.oasis.opendocument.text"),
        ("rtf", "application/rtf"),
    ):
        r = await call(client, jonas, "export", [upload("brief.pdf", pdf)], format=fmt)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].split(";")[0] == kind
        assert f"brief.{fmt}" in file_name(r)
    assert r.content.startswith(b"{\\rtf1")


async def test_straighten_a_scan_as_a_step(client, admin, tmp_path):
    """Straighten a scan through the route: alone and as a step of a sequence."""
    jonas, _ = admin
    doc = work._new()
    work._pil_page(doc, _lines_sheet(3.0).convert("RGB"), 100)
    source = tmp_path / "scan.pdf"
    work._save(doc, source)
    r = await call(client, jonas, "deskew", [upload("bon.pdf", source.read_bytes())])
    assert r.status_code == 200, r.text
    assert "bon (1 rechtgezet).pdf" in file_name(r)
    assert _slants(saved(tmp_path, r)) == [0.0]
    steps = [{"op": "deskew", "opts": {}}, {"op": "rotate", "opts": {"angle": 180}}]
    r = await call(client, jonas, "sequence", [upload("bon.pdf", source.read_bytes())], steps=steps)
    assert r.status_code == 200, r.text
    assert _slants(saved(tmp_path, r, "two.pdf")) == [0.0]
