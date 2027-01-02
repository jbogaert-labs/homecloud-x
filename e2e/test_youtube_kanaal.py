"""Muziek → YouTube: de kanaalnaam bij een video is aanklikbaar zoals op YouTube en opent de
artiestenpagina: albums, singles, ep's, afspeellijsten en video's van al zijn kanalen samen, met
zoeken, sorteren, verder laden en een melding als een onderdeel niet lukt. Elke lijst gaat met één
knop in zijn geheel naar de gekozen map, meerdere tegelijk kan ook. Een kanaal zonder id zoekt de
pagina op zijn naam, en een geplakte link naar een afspeellijst opent die ene lijst. YouTube zelf is
vanuit de sandbox onbereikbaar: de routes onder /api/v1/youtube vangt de test af (page.route); de
server testen api/tests/test_youtube_artiesten.py en test_youtube_artiestenpagina.py."""

from __future__ import annotations

import base64
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

from media_harness import open_app

UC = "UC" + "n" * 22
GANG = "UC" + "g" * 22
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
RESULTS = [
    {"id": "aaaaaaaaaaa", "title": "Night Lovell - Dark Light", "channel": "Night Lovell",
     "channel_id": UC, "duration": 218, "live": False},
    {"id": "bbbbbbbbbbb", "title": "Night Lovell - Deira City Centre", "channel": "GANGSTER GANG",
     "channel_id": None, "duration": 211, "live": False},
]  # fmt: skip
ALBUM = "OLAK5uy_" + "a" * 33
RELEASES = [
    {"id": ALBUM, "title": "Red Teenage Melody", "kind": "album", "year": 2018, "count": 12,
     "explicit": False, "thumb": "https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg"},
    {"id": "OLAK5uy_" + "e" * 33, "title": "Concept Vague", "kind": "album", "year": 2014,
     "count": 9, "explicit": True, "thumb": None},
    {"id": "OLAK5uy_" + "f" * 33, "title": "Dark Light", "kind": "single", "year": 2014,
     "count": 1, "explicit": False, "thumb": None},
]  # fmt: skip
LISTS = [
    {"id": "PL" + "b" * 32, "title": "Beste nummers", "channel": "Night Lovell", "count": 30,
     "thumb": None},
    {"id": "PL" + "c" * 32, "title": "Live", "channel": "NightLovellVEVO", "count": None,
     "thumb": None},
]  # fmt: skip
LATER = {"id": "PL" + "k" * 32, "title": "Achteraan", "channel": "Night Lovell", "count": 4,
         "thumb": None}  # fmt: skip
VIDEO = {"id": "ccccccccccc", "title": "Contraband (video)", "channel": "NightLovellVEVO",
         "duration": 185, "thumb": None}  # fmt: skip


def artist_page(query: dict[str, list[str]], broken: bool) -> dict:
    """Wat de server geeft: zoveel bladzijden per onderdeel als gevraagd."""
    lists, videos = int(query["playlists"][0]), int(query["videos"][0])
    fault = "YouTube gaf een lege bladzijde" if broken else None
    return {
        "id": UC, "title": "Night Lovell", "handle": "@nightlovell", "incomplete": False,
        "channels": [{"id": UC, "title": "Night Lovell", "kind": "official"},
                     {"id": "UC" + "v" * 22, "title": "NightLovellVEVO", "kind": "vevo"}],
        "releases": {"items": RELEASES, "pages": 1, "more": False, "error": None},
        "playlists": {"items": LISTS + ([LATER] if lists > 2 else []), "pages": lists,
                      "more": lists < 3, "error": None},
        "videos": {"items": [] if broken else [VIDEO], "pages": 0 if broken else 1,
                   "more": broken, "error": fault} if videos else None,
    }  # fmt: skip


MIX = "PL" + "d" * 32


def test_kanaal_aanklikken_en_hele_lijst_downloaden(media: Any, media_browsers: Any) -> None:
    admin = media.admin
    root = media.folder(admin, "Muziek (YouTube-kanalen)")
    media.server.call(admin, "POST", "/api/v1/media/libraries", json={"root_id": root,
                      "kind": "music", "name": "Muziek (YouTube-kanalen)"}, expect=201)  # fmt: skip
    context = media_browsers.context_as(admin)
    page = context.new_page()
    open_app(page)
    asked: list[str] = []
    posted: list[dict] = []
    broken = {"videos": True}

    def youtube(route: Any) -> None:
        request = route.request
        url = urlsplit(request.url)
        path = url.path.removeprefix("/api/v1/youtube")
        query = parse_qs(url.query)
        asked.append(f"{request.method} {path} {query}")
        if path == "":
            route.fulfill(json={"enabled": True})
        elif path == "/mp3":
            route.fulfill(json=[])
        elif path == "/zoek":
            route.fulfill(json=RESULTS)
        elif path == "/artiesten":
            # Een naamgenoot staat vooraan: de kanaalnaam moet toch het kanaal openen
            namesake = {"id": "UC" + "h" * 22, "title": "Gangster Gang", "handle": None,
                        "kind": "artist", "audience": 12}  # fmt: skip
            route.fulfill(json=[namesake, {"id": GANG, "title": "GANGSTER GANG", "handle": "@gang",
                                           "kind": "channel", "audience": None}])  # fmt: skip
        elif re.fullmatch(r"/artiesten/UC[A-Za-z0-9_-]{22}", path):
            page_data = artist_page(query, broken["videos"])
            if path.endswith(GANG):
                page_data |= {"id": GANG, "title": "GANGSTER GANG", "handle": "@gang"}
            route.fulfill(json=page_data)
        elif path == "/lijst":
            assert query["u"] == [f"https://www.youtube.com/playlist?list={MIX}"]
            route.fulfill(json={"id": MIX, "title": "Mijn mix", "channel": "Night Lovell",
                                "channel_id": UC, "thumb": None, "count": 7})  # fmt: skip
        elif path == "/artiesten/download" and request.method == "POST":
            body = json.loads(request.post_data or "{}")
            posted.append(body)
            route.fulfill(status=202, json={"folder": body["folder"], "lists": len(body["lists"])})
        else:
            route.fulfill(status=404, json={"detail": {"code": "nep", "message": path}})

    page.route(re.compile(r".*/api/v1/youtube(?:[/?].*)?$"), youtube)
    page.route("https://i.ytimg.com/**", lambda r: r.fulfill(body=PNG, content_type="image/png"))
    page.goto("/muziek?tab=youtube")
    search = page.get_by_label("Zoeken op YouTube")
    search.fill("night lovell")
    search.press("Enter")
    results = page.get_by_role("list", name="Resultaten van YouTube")
    expect(results).to_contain_text("Night Lovell - Dark Light")

    # De kanaalnaam is aanklikbaar: de artiestenpagina, met een tabblad per soort
    results.get_by_role("button", name="Night Lovell", exact=True).click()
    expect(page.get_by_role("heading", name="Night Lovell", level=2)).to_be_visible()
    kinds = page.get_by_role("tablist", name="Soort")
    expect(kinds.get_by_role("tab")).to_have_text(
        ["Albums2", "Singles1", "Afspeellijsten2+", "Video's"]
    )
    expect(page.get_by_text("Van Night Lovell, NightLovellVEVO")).to_be_visible()
    asked_page = [a for a in asked if a.startswith(f"GET /artiesten/{UC} ")]
    assert len(asked_page) == 1 and "'videos': ['0']" in asked_page[0], asked_page

    # Sorteren en zoeken in wat geladen is
    albums = page.get_by_role("list", name="Albums").get_by_role("listitem")
    expect(albums.first).to_contain_text("album · 2018 · 12 nummers")
    page.get_by_label("Sorteren").select_option("oldest")
    expect(albums.first).to_contain_text("Concept Vague")
    page.get_by_label("Zoeken bij deze artiest").fill("melody")
    expect(albums).to_have_count(1)
    page.get_by_label("Zoeken bij deze artiest").fill("")

    # Eén album met één knop, in zijn geheel
    page.get_by_role("button", name="Red Teenage Melody downloaden").click()
    expect(page.get_by_role("button", name="Klaargezet")).to_have_count(1)
    first = posted[-1]
    assert first["artist"] == "Night Lovell" and first["kind"] == "mp3" and first["folder"]
    assert first["lists"] == [{"id": ALBUM, "title": "Red Teenage Melody"}]

    # Verder laden in plaats van afkappen
    kinds.get_by_role("tab", name="Afspeellijsten").click()
    lists = page.get_by_role("list", name="Afspeellijsten").get_by_role("listitem")
    expect(lists).to_have_count(2)
    page.get_by_role("button", name="Meer laden").click()
    expect(lists).to_have_count(3)
    expect(page.get_by_role("button", name="Meer laden")).to_have_count(0)

    # Meerdere tegelijk, ook over de tabbladen heen
    page.get_by_role("checkbox", name="Beste nummers kiezen").check()
    kinds.get_by_role("tab", name="Singles").click()
    page.get_by_role("checkbox", name="Dark Light kiezen").check()
    page.get_by_role("button", name=re.compile(r"^2 lijsten downloaden naar ")).click()
    expect(page.get_by_role("button", name="Klaargezet")).to_have_count(1)
    assert [x["title"] for x in posted[-1]["lists"]] == ["Beste nummers", "Dark Light"]

    # Video's pas bij het openen; mislukt dat, dan staat het er, en opnieuw proberen helpt
    kinds.get_by_role("tab", name="Video's").click()
    expect(page.get_by_role("alert")).to_contain_text("YouTube gaf een lege bladzijde")
    broken["videos"] = False
    page.get_by_role("alert").get_by_role("button", name="Opnieuw proberen").click()
    videos = page.get_by_role("list", name="Video's").get_by_role("listitem")
    expect(videos).to_have_count(1)
    expect(videos.first).to_contain_text("3:05 · NightLovellVEVO")
    expect(page.get_by_role("alert")).to_have_count(0)

    # Terug naar de zoekresultaten; een kanaal zonder id zoekt de pagina op zijn naam
    page.get_by_role("button", name="Terug").click()
    expect(results).to_be_visible()
    results.get_by_role("button", name="GANGSTER GANG", exact=True).click()
    expect(page.get_by_role("heading", name="GANGSTER GANG", level=2)).to_be_visible()
    expect(kinds).to_be_visible()
    assert any(a.startswith("GET /artiesten {'q': ['GANGSTER GANG']") for a in asked), asked
    assert any(a.startswith(f"GET /artiesten/{GANG} ") for a in asked), asked

    # Een geplakte link naar een afspeellijst: die ene lijst, met één knop
    page.get_by_role("button", name="Terug").click()
    search.fill(f"https://www.youtube.com/playlist?list={MIX}")
    search.press("Enter")
    expect(page.get_by_role("heading", name="Night Lovell", level=2)).to_be_visible()
    page.get_by_role("button", name="Mijn mix downloaden").click()
    expect(page.get_by_role("button", name="Klaargezet")).to_have_count(1)
    assert posted[-1]["lists"] == [{"id": MIX, "title": "Mijn mix"}]
    assert posted[-1]["artist"] == "Night Lovell"
    # en van daar het hele kanaal
    page.get_by_role("button", name="Alles van Night Lovell").click()
    expect(kinds).to_be_visible()
    assert not any(a.startswith("GET /zoek {'q': ['https://") for a in asked), asked
