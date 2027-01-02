"""De artiestenpagina van de YouTube-helper (app/youtube/artist.py): het officiële kanaal, Topic en
VEVO van één artiest samen, zonder naamgenoten en zonder dubbels, per soort, bladzijde per
bladzijde, met een cache en met een fout in plaats van "geen albums". YouTube is hier nep: de
antwoorden hebben dezelfde vorm als de echte (gezien op 1-1-2027)."""

from __future__ import annotations

import io
from urllib.error import HTTPError

import pytest

from app.youtube import artist

OFFICIAL, TOPIC, VEVO = ("UC" + c * 22 for c in "otv")
NAMESAKE, FAKE_VEVO = ("UC" + c * 22 for c in "nf")
CAROUSEL = "musicCarouselShelfRenderer"


def album(n: int) -> str:
    return f"OLAK5uy_{n:033d}"


def runs(text: str) -> dict:
    return {"runs": [{"text": text}]}


def music_release(n: int, title: str, subtitle: str, explicit: bool = False) -> dict:
    badge = {"musicInlineBadgeRenderer": {"icon": {"iconType": "MUSIC_EXPLICIT_BADGE"}}}
    return {"musicTwoRowItemRenderer": {
        "title": runs(title), "subtitle": runs(subtitle),
        "subtitleBadges": [badge] if explicit else [],
        "thumbnailOverlay": {"watchPlaylistEndpoint": {"playlistId": album(n)}},
    }}  # fmt: skip


def music_page(name: str, official: str, releases: bool) -> dict:
    shelves = []
    if releases:
        link = {"browseEndpoint": {"browseId": "MPAD" + TOPIC, "params": "alb%3D"}}
        head = {"title": {"runs": [{"text": "Albums", "navigationEndpoint": link}]}}
        singles = {"title": runs("Singles & EPs")}
        shelves = [
            {CAROUSEL: {"header": {"musicCarouselShelfBasicHeaderRenderer": head},
                        "contents": [music_release(901, "Eerste", "2001")]}},
            {CAROUSEL: {"header": {"musicCarouselShelfBasicHeaderRenderer": singles},
                        "contents": [music_release(904, "Kort (feat. Iemand)", "Single • 2004"),
                                     music_release(905, "Vijf", "EP • 2005")]}},
        ]  # fmt: skip
    button = {"subscribeButtonRenderer": {"channelId": official}}
    header = {"title": runs(name), "subscriptionButton": button}
    return {"header": {"musicImmersiveHeaderRenderer": header}, "contents": shelves}


def release(n: int, title: str, count: int) -> dict:
    thumbs = [{"thumbnails": [{"url": f"https://i.ytimg.com/vi/{n}/hq.jpg", "width": 480}]}]
    return {"richItemRenderer": {"content": {"playlistRenderer": {
        "playlistId": album(n), "title": {"simpleText": title}, "videoCount": str(count),
        "thumbnails": thumbs}}}}  # fmt: skip


def lockup(item: str, title: str, badge: str, video: bool = False) -> dict:
    kind = "VIDEO" if video else "PLAYLIST"
    return {"lockupViewModel": {
        "contentId": item, "contentType": f"LOCKUP_CONTENT_TYPE_{kind}",
        "contentImage": {"badges": [{"thumbnailBadgeViewModel": {"text": badge}}]},
        "metadata": {"lockupMetadataViewModel": {"title": {"content": title}}}}}  # fmt: skip


def more(token: str) -> dict:
    command = {"continuationCommand": {"token": token}}
    return {"continuationItemRenderer": {"continuationEndpoint": command}}


def tab_page(items: list[dict]) -> dict:
    grid = {"tabRenderer": {"selected": True, "content": {"richGridRenderer": {"contents": items}}}}
    # Een token in een paneel (sorteren) is niet de volgende bladzijde
    return {"contents": {"tabs": [grid]}, "panels": [more("verkeerd")]}


class YouTube:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.broken: set[str] = set()  # vragen die een lege bladzijde geven
        self.refused: set[str] = set()  # vragen die 403 geven
        self.lists = 2
        self.no_albums = False  # YouTube Music laat de releases weg

    def post(self, endpoint: str, body: dict) -> dict:
        music = body["context"]["client"]["clientName"] == "WEB_REMIX"
        what = body.get("query") or body.get("continuation") or body["browseId"]
        name = f"{'music' if music else 'web'}:{what}:{body.get('params', '')}"
        if endpoint == "search":
            name = f"{'music' if music else 'web'}:zoek"
        self.asked.append(name)
        if name in self.refused:
            raise HTTPError("https://x", 403, "nee", {}, io.BytesIO())  # type: ignore[arg-type]
        if name in self.broken:
            return tab_page([])
        return self.answer(name, body)

    def answer(self, name: str, body: dict) -> dict:
        if name == "music:zoek":
            return {"rows": [self._artist_row(NAMESAKE, "3 subscribers"),
                             self._artist_row(TOPIC, "1.5M monthly audience")]}  # fmt: skip
        if name == "web:zoek":
            if body.get("query") == "DeBandVEVO":
                return {"rows": [self._channel_row(FAKE_VEVO, "De Band VEVO"),
                                 self._channel_row(VEVO, "DeBandVEVO")]}  # fmt: skip
            if body.get("continuation"):
                rows = [self._channel_row(FAKE_VEVO, "De Band VEVO")]
                return {"onResponseReceivedCommands": [
                    {"appendContinuationItemsAction": {"continuationItems": rows}}]}  # fmt: skip
            row = self._channel_row(OFFICIAL, "De Band", "@deband", "2M subscribers")
            topic = self._channel_row(NAMESAKE, "De Band - Topic")  # al bekend als artiest
            rows = [row, topic, self._channel_row(VEVO, "DeBandVEVO"), more("meer-kanalen")]
            return {"contents": {"primaryContents": {"sectionListRenderer": {"contents": rows}}}}
        if name.startswith("music:UC"):
            official = {NAMESAKE: NAMESAKE, FAKE_VEVO: FAKE_VEVO}.get(body["browseId"], OFFICIAL)
            releases = body["browseId"] in (TOPIC, NAMESAKE) and not self.no_albums
            return music_page("De Band", official, releases)
        if name == f"music:MPAD{TOPIC}:alb=":
            return {"items": [
                music_release(901, "Eerste", "Album • 2001"),
                music_release(902, "Dubbel", "Album • 2002", explicit=True),
                music_release(903, "Dubbel", "Album • 2002"),
                music_release(906, "Enkel op Music", "Album • 2006"),
            ]}  # fmt: skip
        channel, _, params = name.removeprefix("web:").partition(":")
        if not params and channel.startswith("UC"):
            tabs = {OFFICIAL: ["Home", "Videos", "Releases", "Playlists"],
                    VEVO: ["Home", "Videos", "Playlists"]}.get(channel, ["Home"])  # fmt: skip
            title = {OFFICIAL: "De Band Officieel", VEVO: "DeBandVEVO", TOPIC: "De Band - Topic"}
            meta = {"title": title.get(channel, "?"),
                    "vanityChannelUrl": "http://www.youtube.com/@deband"}  # fmt: skip
            return {"metadata": {"channelMetadataRenderer": meta}, "contents": [
                {"tabRenderer": {"title": t, "endpoint": {"browseEndpoint": {"params": t}}}}
                for t in tabs]}  # fmt: skip
        if params == "Releases":
            return tab_page([release(1, "Eerste", 10), release(2, "Dubbel", 12),
                             release(3, "Dubbel", 12), release(4, "Kort", 1),
                             release(5, "VIJF", 5), release(6, "Onbekend", 2)])  # fmt: skip
        if params == "Videos":
            short = {OFFICIAL: "o", VEVO: "v"}[channel]
            return tab_page([lockup("gedeeld0000", "Zelfde video", "3:10", video=True),
                             lockup(short * 11, "Clip", "1:02:03", video=True),
                             lockup("live0000000", "Nu live", "LIVE", video=True)])  # fmt: skip
        if params == "Playlists" and channel == VEVO:
            return tab_page([lockup("PLvevo00000000", "VEVO-lijst", "1 video")])
        page = 1 if params == "Playlists" else int(channel.removeprefix("lijst"))
        rows = [lockup(f"PL{page:04d}{i:08d}", f"Lijst {page}.{i}", "1,234 videos")
                for i in range(30)]  # fmt: skip
        if page < self.lists:
            rows.append(more(f"lijst{page + 1}"))
        if page == 1:
            return tab_page(rows)
        return {"onResponseReceivedActions": [
            {"appendContinuationItemsAction": {"continuationItems": rows}}]}  # fmt: skip

    @staticmethod
    def _channel_row(cid: str, title: str, handle: str = "", fans: str = "") -> dict:
        texts = {"subscriberCountText": {"simpleText": handle}, "videoCountText": runs(fans)}
        return {"channelRenderer": {"channelId": cid, "title": {"simpleText": title}, **texts}}

    @staticmethod
    def _artist_row(cid: str, audience: str) -> dict:
        def column(text: str) -> dict:
            return {"musicResponsiveListItemFlexColumnRenderer": {"text": runs(text)}}

        return {"musicResponsiveListItemRenderer": {
            "navigationEndpoint": {"browseEndpoint": {"browseId": cid}},
            "flexColumns": [column("De Band"), column(f"Artist • {audience}")]}}  # fmt: skip


@pytest.fixture
def youtube(monkeypatch):
    fake = YouTube()
    monkeypatch.setattr(artist, "_post", fake.post)
    monkeypatch.setattr(artist, "_pause", lambda seconds: None)
    artist.clear()
    yield fake
    artist.clear()


@pytest.mark.parametrize("opened", [OFFICIAL, TOPIC, VEVO])
def test_elk_kanaal_opent_dezelfde_volledige_artiest(youtube, opened):
    page = artist.page(opened, videos=2)
    assert (page["id"], page["title"], page["handle"]) == (OFFICIAL, "De Band", "@deband")
    assert page["incomplete"] is False
    kinds = {c["id"]: c["kind"] for c in page["channels"]}
    assert kinds == {OFFICIAL: "official", TOPIC: "topic", VEVO: "vevo"}  # geen naamgenoten

    releases = [
        (r["title"], r["kind"], r["year"], r["count"], r["explicit"])
        for r in page["releases"]["items"]
    ]
    assert releases == [
        ("Eerste", "album", 2001, 10, False),
        ("Dubbel", "album", 2002, 12, True),  # met en zonder grove taal zijn er twee
        ("Dubbel", "album", 2002, 12, False),
        ("Kort", "single", 2004, 1, False),  # "(feat. …)" telt niet mee
        ("VIJF", "ep", 2005, 5, False),
        ("Onbekend", "single", None, 2, False),  # de soort uit het aantal nummers
        ("Enkel op Music", "album", 2006, None, False),
    ]
    assert page["releases"]["items"][0]["thumb"] == "https://i.ytimg.com/vi/1/hq.jpg"
    assert (page["releases"]["more"], page["releases"]["error"]) == (False, None)

    # Twee bladzijden gevraagd: die van het officiële kanaal; die van VEVO komt daarna
    assert len(page["playlists"]["items"]) == 60 and page["playlists"]["more"] is True
    assert page["playlists"]["items"][0]["count"] == 1234
    # Video's van beide kanalen, de gedeelde één keer, geen livestream
    assert [(v["id"], v["duration"], v["channel"]) for v in page["videos"]["items"]] == [
        ("gedeeld0000", 190, "De Band Officieel"),
        ("o" * 11, 3723, "De Band Officieel"),
        ("v" * 11, 3723, "DeBandVEVO"),
    ]


def test_verder_laden_zonder_grens_en_uit_de_cache(youtube):
    youtube.lists = 12  # 360 lijsten: meer dan de oude grens van 300
    page = artist.page(OFFICIAL)
    assert page["videos"] is None and not any(a.endswith(":Videos") for a in youtube.asked)
    before = len(youtube.asked)
    assert artist.page(OFFICIAL) == page
    assert artist.page(VEVO)["id"] == OFFICIAL  # een ander kanaal van dezelfde artiest
    assert len(youtube.asked) == before  # alles uit het geheugen
    page = artist.page(OFFICIAL, playlists=3)
    assert youtube.asked[before:] == ["web:lijst3:"]  # alleen de nieuwe bladzijde
    page = artist.page(OFFICIAL, playlists=50)
    assert len(page["playlists"]["items"]) == 361 and page["playlists"]["more"] is False
    assert page["playlists"]["items"][-1]["channel"] == "DeBandVEVO"
    assert "web:verkeerd:" not in youtube.asked


def test_mislukt_is_geen_lege_artiest(youtube):
    """De oude versie sloeg een tab met een fout over en zei dan "geen albums"."""
    tab = f"web:{OFFICIAL}:Releases"
    youtube.broken.add(tab)
    page = artist.page(OFFICIAL)
    assert page["releases"]["error"] == "YouTube gaf een lege bladzijde"
    assert youtube.asked.count(tab) == artist.TRIES
    # Wat YouTube Music kent, blijft zichtbaar; de afspeellijsten ook
    assert {r["title"] for r in page["releases"]["items"]} >= {"Eerste", "Enkel op Music"}
    assert page["playlists"]["error"] is None and page["playlists"]["items"]
    youtube.broken.clear()
    before = len(youtube.asked)
    page = artist.page(OFFICIAL)  # opnieuw proberen: enkel wat ontbrak
    assert page["releases"]["error"] is None and len(page["releases"]["items"]) == 7
    assert youtube.asked[before:] == [tab]


def test_een_kanaal_dat_niet_te_zoeken_is(youtube):
    youtube.refused.add("web:zoek")
    page = artist.page(OFFICIAL)
    assert page["incomplete"] is True and page["releases"]["items"]
    youtube.refused.clear()
    page = artist.page(OFFICIAL)
    assert page["incomplete"] is False
    assert [c["kind"] for c in page["channels"]].count("vevo") == 1


def test_zonder_officieel_kanaal_geen_pagina(youtube):
    youtube.refused.add(f"music:{OFFICIAL}:")
    with pytest.raises(artist.Unavailable, match=r"YouTube weigert het verzoek \(403\)"):
        artist.page(OFFICIAL)
    youtube.refused.clear()
    assert artist.page(OFFICIAL)["releases"]["items"]  # de fout blijft niet hangen


def test_zoeken_toont_wie_wie_is(youtube):
    artists = [(NAMESAKE, "artist", None, 3), (TOPIC, "artist", None, 1_500_000)]
    first = [(OFFICIAL, "channel", "@deband", 2_000_000), (VEVO, "channel", None, None)]
    found = artist.search("de band")

    def short(rows: list[dict]) -> list[tuple]:
        return [(r["id"], r["kind"], r["handle"], r["audience"]) for r in rows]

    assert short(found) == [*artists, *first, (FAKE_VEVO, "channel", None, None)]
    before = len(youtube.asked)
    assert artist.search("de band") == found and len(youtube.asked) == before  # de cache
    assert short(artist.search("de band", 3)) == [*artists, first[0]]


def test_zoeken_met_een_halve_storing(youtube):
    youtube.refused.add("web:zoek")
    assert {r["kind"] for r in artist.search("de band")} == {"artist"}
    youtube.refused = {"music:zoek"}  # de helft van daarnet zit niet in de cache
    assert {r["kind"] for r in artist.search("de band")} == {"channel"}
    youtube.refused = {"web:zoek", "music:zoek"}
    with pytest.raises(artist.Unavailable):
        artist.search("de band")


def test_discografie_die_eerst_ontbrak(youtube):
    """YouTube Music geeft de releases soms niet mee: de volgende vraag vult de jaren aan."""
    youtube.no_albums = True
    page = artist.page(TOPIC)
    assert {r["year"] for r in page["releases"]["items"]} == {None}
    youtube.no_albums = False
    page = artist.page(TOPIC)
    assert page["releases"]["items"][0]["year"] == 2001


@pytest.mark.parametrize(
    ("text", "seconds"), [("3:10", 190), ("1:02:03", 3723), ("LIVE", None), ("12 videos", None)]
)
def test_duur(text, seconds):
    assert artist._seconds(text) == seconds
