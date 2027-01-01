"""Winkelkaarten in de browser (plugin thuis-winkelkaarten): wat de app op het scherm zet, leest
de app zelf weer in, voor elk codetype, uit een schermafbeelding en met de camera. En de kaart bij
een boodschappenlijst. Alle nummers zijn verzonnen; de API-tests staan in
api/tests/test_thuis_winkelkaarten.py."""

from __future__ import annotations

import base64

import httpx
import pytest
from playwright.sync_api import expect

from conftest import Server, menu_link

pytestmark = pytest.mark.p6
API = "/api/v1/thuis/winkelkaarten"
PAGE = "/thuis/winkelkaarten"
EAN = "2000001234563"
CARDS = {
    "ean13": ("EAN-13", EAN),
    "ean8": ("EAN-8", "20001230"),
    "code128": ("Code 128", "Test-0001/ab"),
    "code39": ("Code 39", "TEST-0001"),
    "itf": ("ITF", "0000123456"),
    "qr": ("QR", "https://example.org/k?id=TEST-0001"),
    "aztec": ("Aztec", "TEST-0001-AZTEC"),
    "pdf417": ("PDF417", "TEST-0001-PDF"),
    "datamatrix": ("Data Matrix", "TEST-0001-DM"),
}
# Een camera die een vast beeld geeft: de kaart op een donkere tafel
CAMERA = """(src) => {
  navigator.mediaDevices.getUserMedia = async () => {
    const img = new Image();
    img.src = src;
    await img.decode();
    const c = document.createElement("canvas");
    c.width = 1280; c.height = 720;
    const x = c.getContext("2d");
    const draw = () => {
      x.fillStyle = "#553322"; x.fillRect(0, 0, 1280, 720);
      const f = Math.min(900 / img.width, 600 / img.height);
      x.drawImage(img, 190, 60, img.width * f, img.height * f);
    };
    draw();
    setInterval(draw, 50);
    return c.captureStream(20);
  };
}"""


def add_cards(server: Server, token: str) -> dict[str, str]:
    ids = {}
    with httpx.Client(base_url=server.url, headers={"Authorization": f"Bearer {token}"}) as c:
        for code, (name, number) in CARDS.items():
            body = {"title": f"Winkel {name}", "data": {"nummer": number, "codetype": code}}
            r = c.post(API, json=body)
            assert r.status_code == 201, r.text
            ids[code] = r.json()["id"]
    return ids


def shown(page, code: str) -> bytes:
    """De kaart zoals ze op het scherm staat, met alles eromheen."""
    page.locator(f'canvas[data-ready^="{code}:"]').first.wait_for()
    return page.screenshot()


def test_toevoegen_tonen_en_uit_een_foto(browsers, server: Server, user_factory) -> None:
    ann = user_factory(name="Ann Kaart")
    page = browsers.context_as(ann, viewport={"width": 390, "height": 844}).new_page()
    page.goto(PAGE)
    page.get_by_role("button", name="Kaart toevoegen", exact=True).first.click()
    form = page.get_by_role("dialog")
    form.get_by_label("Winkel", exact=True).fill("Testmarkt")
    number = form.get_by_label("Nummer in de code", exact=True)
    number.fill("2000001234564")
    form.get_by_label("Codetype", exact=True).select_option("ean13")
    expect(form.get_by_text("Het controlecijfer klopt niet")).to_be_visible()
    save = form.get_by_role("button", name="Bewaren", exact=True)
    expect(save).to_be_disabled()
    number.fill(EAN)
    save.click()

    page.get_by_role("link", name="Testmarkt").click()
    expect(page.get_by_text("2 000001 234563")).to_be_visible()
    photo = shown(page, "ean13")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="Favoriet", exact=True).click()
    expect(page.get_by_role("button", name="Geen favoriet meer")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("heading", name="Favorieten", exact=True)).to_be_visible()

    # Een schermafbeelding van de ene telefoon is een kaart op de andere
    page.get_by_role("button", name="Kaart toevoegen", exact=True).click()
    file = {"name": "kaart.png", "mimeType": "image/png", "buffer": photo}
    form.get_by_label("Uit een foto", exact=True).set_input_files(file)
    expect(form.get_by_text("Gelezen: EAN-13")).to_be_visible()
    expect(number).to_have_value(EAN)


def test_elk_codetype_leest_van_het_scherm(browsers, server: Server, user_factory) -> None:
    ann = user_factory(name="Ann Codes")
    ctx = browsers.context_as(ann, viewport={"width": 390, "height": 844}, device_scale_factor=2)
    page = ctx.new_page()
    ids = add_cards(server, server.token(ann))
    photos = {}
    for code in CARDS:
        page.goto(f"{PAGE}/{ids[code]}")
        photos[code] = shown(page, code)
    page.goto(PAGE)
    page.get_by_role("button", name="Kaart toevoegen", exact=True).click()
    form = page.get_by_role("dialog")
    for code, (name, number) in CARDS.items():
        file = {"name": f"{code}.png", "mimeType": "image/png", "buffer": photos[code]}
        form.get_by_label("Uit een foto", exact=True).set_input_files(file)
        expect(form.get_by_text(f"Gelezen: {name}", exact=True)).to_be_visible(timeout=15_000)
        expect(form.get_by_label("Nummer in de code", exact=True)).to_have_value(number)
        expect(form.get_by_label("Codetype", exact=True)).to_have_value(code)


def test_scannen_met_de_camera(browsers, server: Server, user_factory) -> None:
    ann = user_factory(name="Ann Camera")
    page = browsers.context_as(ann, viewport={"width": 390, "height": 844}).new_page()
    ids = add_cards(server, server.token(ann))
    for code in ("ean13", "qr"):
        page.goto(f"{PAGE}/{ids[code]}")
        photo = page.locator(f'canvas[data-ready^="{code}:"]').screenshot()
        page.goto(PAGE)
        page.evaluate(CAMERA, "data:image/png;base64," + base64.b64encode(photo).decode())
        page.get_by_role("button", name="Kaart toevoegen", exact=True).click()
        form = page.get_by_role("dialog")
        form.get_by_role("button", name="Scannen", exact=True).click()
        expect(form.get_by_text(f"Gelezen: {CARDS[code][0]}")).to_be_visible(timeout=20_000)
        expect(form.get_by_label("Nummer in de code", exact=True)).to_have_value(CARDS[code][1])
        expect(form.locator("video")).to_have_count(0)


def test_kaart_bij_de_boodschappenlijst(browsers, server: Server, user_factory) -> None:
    ann = user_factory(name="Ann Lijst")
    page = browsers.context_as(ann).new_page()
    headers = {"Authorization": f"Bearer {server.token(ann)}"}
    with httpx.Client(base_url=server.url, headers=headers) as c:
        for title in ("Testmarkt Plus", "Andere winkel"):
            data = {"nummer": EAN, "codetype": "ean13"}
            assert c.post(API, json={"title": title, "data": data}).status_code == 201
        c.post("/api/v1/boodschappen", json={"name": "Testmarkt week 12"}).raise_for_status()
    page.goto("/")
    menu_link(page, "Boodschappen").click()
    page.get_by_role("button", name="Kaart Testmarkt Plus tonen").click()
    expect(page.get_by_role("dialog").get_by_text("2 000001 234563")).to_be_visible()
    shown(page, "ean13")
    page.keyboard.press("Escape")
    page.get_by_text("Kaart bij deze lijst", exact=True).click()
    pick = page.get_by_label("Kaart bij deze lijst", exact=True)
    pick.select_option(label="Andere winkel")
    expect(page.get_by_role("button", name="Kaart Andere winkel tonen")).to_be_visible()
    page.reload()
    expect(page.get_by_role("button", name="Kaart Andere winkel tonen")).to_be_visible()
    page.get_by_text("Kaart bij deze lijst", exact=True).click()
    pick.select_option(label="Geen kaart")
    expect(page.get_by_role("button", name="Kaart Andere winkel tonen")).to_have_count(0)
