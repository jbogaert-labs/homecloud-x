"""The PDF tools that came with the comparison against Stirling PDF, in a real browser: a form
filled in, text put on a page, two PDFs compared as an image, a typed signature, a PDF split in
equal parts and turned back to front, a sequence exported and imported, and a saved e-mail read
by the document converter. Each test checks the file that comes out, not only the screen.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from playwright.sync_api import Page, expect


def _upload(path: Path) -> dict:
    return {"name": path.name, "mimeType": "application/pdf", "buffer": path.read_bytes()}


def _download(page: Page, button: str = "Downloaden") -> Path:
    """Click the button of the tool and take the file to the computer (not to Files)."""
    with page.expect_download() as got:
        page.get_by_role("button", name=button, exact=True).click()
        page.get_by_role("button", name="Downloaden naar mijn pc").click()
    return got.value.path()


def _texts(path: Path) -> list[str]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(path)
    return [doc[i].get_textpage().get_text_range().strip() for i in range(len(doc))]


def test_fill_in_a_form(context_as, user_factory, tmp_path):
    """The fields of the PDF show as inputs; what is filled in is in the download."""
    import pikepdf

    from tests.tools.test_pdf_extra import make_form

    page = context_as(user_factory(name="Tools Formulier")).new_page()
    page.goto("/tools/pdf-form_fill")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        _upload(make_form(tmp_path / "formulier.pdf"))
    )
    page.get_by_label("naam", exact=True).fill("Eva Peeters")
    page.get_by_label("akkoord", exact=True).check()
    page.get_by_label("land", exact=True).select_option("Nederland")
    with pikepdf.open(_download(page)) as pdf:
        values = {str(f.T): f.get("/V") for f in pdf.Root.AcroForm.Fields}
    assert str(values["naam"]) == "Eva Peeters"
    assert str(values["land"]) == "Nederland"
    assert values["akkoord"] not in (None, pikepdf.Name.Off)


def test_text_on_a_page(context_as, user_factory, tmp_path):
    """A click on the preview makes a text there; the text is on that page of the download."""
    from tests.tools.test_pdf_extra import text_pdf

    page = context_as(user_factory(name="Tools Tekst")).new_page()
    page.goto("/tools/pdf-add_text")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        _upload(text_pdf(tmp_path / "brief.pdf", lines=("Factuur",), pages=2))
    )
    download = page.get_by_role("button", name="Downloaden", exact=True)
    expect(download).to_be_disabled()
    area = page.get_by_role("group", name="Paginavoorbeeld: klik waar de tekst moet komen")
    expect(area.get_by_role("img")).to_be_visible()
    area.scroll_into_view_if_needed()
    box = area.bounding_box()
    assert box
    page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    # The new text has the focus, so typing goes straight into it
    field = page.get_by_label("Tekst 1 (links 50%, boven 50%)")
    expect(field).to_be_focused()
    page.keyboard.type("Betaald op 28 december")
    expect(page.get_by_text("1 tekst", exact=True)).to_be_visible()
    expect(download).to_be_enabled()
    first, second = _texts(_download(page))
    assert "Betaald op 28 december" in first and "Factuur" in first
    assert "Betaald" not in second


def test_compare_as_an_image(context_as, user_factory, tmp_path):
    """Two versions compared as you see them: one PDF with the differences comes back."""
    import pypdfium2 as pdfium
    from PIL import ImageChops

    from tests.tools.test_pdf_extra import text_pdf

    page = context_as(user_factory(name="Tools Vergelijk")).new_page()
    page.goto("/tools/pdf-compare")
    pickers = page.get_by_label("Bestand kiezen", exact=True)
    pickers.nth(0).set_input_files(_upload(text_pdf(tmp_path / "oud.pdf", lines=("Prijs 100",))))
    pickers.nth(1).set_input_files(
        _upload(text_pdf(tmp_path / "nieuw.pdf", lines=("Prijs 100", "Korting 20")))
    )
    page.get_by_label("Wat vergelijken").select_option(label="Zoals je ze ziet (beeld)")
    out = pdfium.PdfDocument(_download(page, "Verschillen als PDF"))
    assert len(out) == 1
    # The line that is new is green in the result: more green than red or blue somewhere
    img = out[0].render(scale=1).to_pil().convert("RGB")
    red, green, blue = img.split()
    assert ImageChops.subtract(green, ImageChops.lighter(red, blue)).getextrema()[1] > 60


def test_a_typed_signature(context_as, user_factory, tmp_path):
    """A name typed instead of drawn becomes the signature: an image on the last page."""
    import pypdfium2 as pdfium

    from tests.tools.test_pdf_extra import text_pdf

    page = context_as(user_factory(name="Tools Typ")).new_page()
    page.goto("/tools/pdf-sign")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        _upload(text_pdf(tmp_path / "brief.pdf", pages=2))
    )
    download = page.get_by_role("button", name="Downloaden", exact=True)
    expect(download).to_be_disabled()
    page.get_by_label("Of typ je naam").fill("Eva Peeters")
    page.get_by_label("Schrift").select_option(label="Cursief")
    expect(download).to_be_enabled()
    out = pdfium.PdfDocument(_download(page))
    kinds = [{obj.type for obj in out[i].get_objects()} for i in range(len(out))]
    assert pdfium.raw.FPDF_PAGEOBJ_IMAGE not in kinds[0]
    assert pdfium.raw.FPDF_PAGEOBJ_IMAGE in kinds[1]


def test_split_in_parts_and_back_to_front(context_as, user_factory, tmp_path):
    """Split in three equal parts gives a zip with three PDFs; the ready-made order "back to
    front" turns the pages around."""
    from tests.tools.test_pdf_extra import text_pdf

    source = text_pdf(tmp_path / "zes.pdf", lines=("Pagina {p}",), pages=6)
    page = context_as(user_factory(name="Tools Delen")).new_page()
    page.goto("/tools/pdf-split")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(_upload(source))
    page.get_by_label("Splitsen", exact=True).select_option(label="In een aantal gelijke delen")
    page.get_by_label("Aantal delen").fill("3")
    with zipfile.ZipFile(_download(page)) as z:
        parts = sorted(z.namelist())
        assert len(parts) == 3
        counts = []
        for name in parts:
            part = tmp_path / name
            part.write_bytes(z.read(name))
            counts.append(len(_texts(part)))
    assert counts == [2, 2, 2]

    page.goto("/tools/pdf-pages")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(_upload(source))
    page.get_by_label("Volgorde", exact=True).select_option(label="Achterstevoren")
    assert _texts(_download(page)) == [f"Pagina {n}" for n in (6, 5, 4, 3, 2, 1)]


def test_a_sequence_exported_and_imported(context_as, user_factory, tmp_path):
    """A step saved from a tool makes a sequence; its export is a file that brings the sequence
    back after it was deleted."""
    from tests.tools.test_pdf_extra import text_pdf

    page = context_as(user_factory(name="Tools Reeks")).new_page()
    page.goto("/tools/pdf-pages")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        _upload(text_pdf(tmp_path / "drie.pdf", lines=("Pagina {p}",), pages=3))
    )
    page.get_by_label("Volgorde", exact=True).select_option(label="Achterstevoren")
    page.get_by_role("button", name="Aan een reeks toevoegen").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Naam van de reeks").fill("Scans omdraaien")
    dialog.get_by_role("button", name="Toevoegen", exact=True).click()
    expect(page.get_by_text("Stap toegevoegd aan Scans omdraaien")).to_be_visible()

    page.goto("/tools/pdf-sequence")
    saved = page.get_by_role("option", name="Scans omdraaien")
    expect(saved).to_be_attached()
    exported = json.loads(_download(page, "Reeks exporteren").read_text(encoding="utf-8"))
    assert exported["name"] == "Scans omdraaien"
    assert [s["tool"] for s in exported["steps"]] == ["pages"]
    assert exported["steps"][0]["opts"]["order"] == "reverse"

    page.get_by_role("button", name="Reeks verwijderen", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Reeks verwijderen").click()
    expect(saved).to_have_count(0)
    page.get_by_label("Reeks importeren", exact=True).set_input_files(
        {
            "name": "reeks.json",
            "mimeType": "application/json",
            "buffer": json.dumps(exported).encode(),
        }
    )
    expect(page.get_by_text("Reeks geïmporteerd")).to_be_visible()
    expect(saved).to_be_attached()


MAIL = "\r\n".join(
    [
        "From: Eva Peeters <eva@example.com>",
        "To: jonas@example.com",
        "Subject: =?utf-8?Q?Offerte_caf=C3=A9?=",
        "Date: Mon, 28 Dec 2026 14:05:43 +0100",
        'Content-Type: multipart/alternative; boundary="b"',
        "",
        "--b",
        "Content-Type: text/plain; charset=utf-8",
        "",
        "De offerte zit in bijlage.",
        "--b",
        "Content-Type: text/html; charset=utf-8",
        "",
        "<p>De <b>offerte</b> zit in bijlage.</p><script>document.title='x'</script>",
        "--b--",
        "",
    ]
)


def test_a_saved_mail_becomes_a_document(context_as, user_factory):
    """A saved e-mail in the document converter: PDF is the first choice, and as HTML it holds
    the subject, who it is from and the text, without the script of the mail."""
    page = context_as(user_factory(name="Tools Mail")).new_page()
    page.goto("/tools/ebook")
    page.get_by_label("Bestand kiezen", exact=True).set_input_files(
        {"name": "offerte.eml", "mimeType": "message/rfc822", "buffer": MAIL.encode()}
    )
    expect(page.get_by_label("Titel", exact=True)).to_have_value("Offerte café")
    target = page.get_by_label("Naar", exact=True)
    expect(target).to_have_value("pdf")
    target.select_option("html")
    html = _download(page, "Omzetten").read_text(encoding="utf-8")
    assert "<h1>Offerte café</h1>" in html
    assert "Eva Peeters &lt;eva@example.com&gt;" in html
    assert "<strong>offerte</strong> zit in bijlage" in html
    assert "<script" not in html and io.StringIO(html).readline().startswith("<!doctype html>")
