"""De artiestenpagina van de YouTube-helper: alle kanalen van één artiest samen.

Muziek staat op YouTube vaak op meer dan één kanaal: het officiële kanaal, een automatisch kanaal
("<naam> - Topic") en soms VEVO. Wie op de kanaalnaam bij een video klikt, komt op een van de drie
terecht, en Topic heeft geen tabs Releases en Afspeellijsten. YouTube Music kent het verband: de
pagina van elk van die kanalen noemt hetzelfde officiële kanaal (de knop Abonneren). Deze module
volgt dat id en vergelijkt nooit enkel namen, zodat naamgenoten niet gemengd raken.

Waar alles vandaan komt (zonder account, sleutel of cookies):

- releases: de tab Releases van het officiële kanaal (miniatuur, aantal nummers), met soort (album,
  single, ep) en jaar uit de discografie van YouTube Music; wat enkel daar staat, komt erbij
- afspeellijsten: de tab Afspeellijsten van het officiële kanaal en van VEVO
- video's: de tabs Video's en Live van het officiële kanaal, dan die van VEVO

Alles gaat per bladzijde (YouTube geeft er 30 per keer): `page()` krijgt het aantal bladzijden dat
de app wil zien en haalt alleen op wat er nog niet is. Een artiest blijft `TTL` seconden in het
geheugen. Wat mislukt, blijft in het antwoord staan als `error` en wordt bij de volgende vraag
opnieuw geprobeerd; het heet dus nooit "deze artiest heeft geen albums".
"""

from __future__ import annotations

import http.client
import json
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import unquote
from urllib.request import Request, urlopen

API = "https://youtubei.googleapis.com/youtubei/v1/"
WEB, MUSIC = "WEB", "WEB_REMIX"
TTL = 6 * 3600
KEEP = 64  # artiesten (en zoektermen) in het geheugen
FOUND_TTL = 3600  # een zoekterm
TRIES = 3
TIMEOUT = 10
MAX_BYTES = 16 * 1024 * 1024
CHANNEL_ID = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
LIST_ID = re.compile(r"^[A-Za-z0-9_-]{12,64}$")
ONLY_ARTISTS = "EgWKAQIgAWoKEAkQBRAKEAMQBA=="  # de filter Artiesten van YouTube Music
ONLY_CHANNELS = "EgIQAg=="  # de filter Kanaal van youtube.com
_VEVO = re.compile(r"\s*vevo$", re.IGNORECASE)
_FEAT = re.compile(r"[(\[]\s*(?:feat|ft|featuring)\b[^)\]]*[)\]]|\b(?:feat|ft)\..*$", re.IGNORECASE)
_KINDS = {"album": "album", "single": "single", "ep": "ep"}


class Unavailable(Exception):
    """YouTube gaf geen bruikbaar antwoord (na een paar keer proberen)."""


def _pause(seconds: float) -> None:
    """Even wachten voor een nieuwe poging (tests vervangen deze functie)."""
    time.sleep(seconds)


def _post(endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
    """Eén verzoek aan YouTube (tests vervangen deze functie)."""
    req = Request(  # noqa: S310 - vaste https
        f"{API}{endpoint}?prettyPrint=false",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
        raw = resp.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("het antwoord is te groot")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("geen geldig antwoord")
    return data


def _ask(endpoint: str, client: str, tries: int = TRIES, **body: Any) -> dict[str, Any]:
    """Een verzoek als de website (WEB) of als YouTube Music (WEB_REMIX). De teksten zijn altijd
    Engels (hl), want de soort van een release staat enkel in de tekst."""
    day = time.strftime("%Y%m%d", time.gmtime())
    version = f"1.{day}.01.00" if client == MUSIC else f"2.{day}.01.00"
    body["context"] = {"client": {"clientName": client, "clientVersion": version, "hl": "en"}}
    for attempt in range(tries):
        try:
            return _post(endpoint, body)
        except HTTPError as exc:
            if exc.code in (400, 404):
                raise Unavailable("YouTube kent dit niet") from exc
            reason = "YouTube weigert het verzoek" if exc.code in (403, 429) else "YouTube stoort"
            if attempt == tries - 1:
                raise Unavailable(f"{reason} ({exc.code})") from exc
        except (URLError, http.client.HTTPException, OSError, ValueError) as exc:
            if attempt == tries - 1:
                raise Unavailable("YouTube is niet bereikbaar") from exc
        _pause(0.5 + attempt)
    raise Unavailable("YouTube is niet bereikbaar")


# --- lezen wat YouTube geeft ---


def _find(node: Any, key: str) -> Iterator[Any]:
    """Elke waarde onder key, op elke diepte (de plaats verandert vaak, de naam zelden)."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                yield v
            yield from _find(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from _find(v, key)


def _dicts(node: Any, key: str) -> Iterator[dict[str, Any]]:
    return (v for v in _find(node, key) if isinstance(v, dict))


def _text(node: Any) -> str:
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    if isinstance(node.get("runs"), list):
        return "".join(str(r.get("text", "")) for r in node["runs"] if isinstance(r, dict))
    return str(node.get("simpleText") or node.get("content") or "")


def _number(text: str) -> int | None:
    found = re.match(r"^\s*([\d.,]+)\s*([KMB])?\b", text)
    if not found:
        return None
    if unit := found.group(2):
        try:
            return int(
                float(found.group(1).replace(",", "")) * {"K": 1e3, "M": 1e6, "B": 1e9}[unit]
            )
        except ValueError:
            return None
    digits = re.sub(r"\D", "", found.group(1))
    return int(digits) if digits else None


def _seconds(text: str) -> int | None:
    if not re.fullmatch(r"\d{1,3}(?::\d{2}){1,2}", text):
        return None
    total = 0
    for part in text.split(":"):
        total = total * 60 + int(part)
    return total


def _thumb(node: Any) -> str | None:
    """De grootste miniatuur van i.ytimg.com (de enige host die de CSP van de app toelaat)."""
    best: tuple[int, str] | None = None
    for key in ("thumbnails", "sources"):
        for group in _find(node, key):
            for th in group if isinstance(group, list) else []:
                url = str(th.get("url") or "") if isinstance(th, dict) else ""
                if not url.startswith("https://i.ytimg.com/") or len(url) > 500:
                    continue
                size = int(th.get("width") or 0)
                if best is None or size > best[0]:
                    best = (size, url)
    return best[1] if best else None


def key(title: str) -> str:
    """Een titel om te vergelijken: zonder hoofdletters, accenten, leestekens en "(feat. …)"."""
    plain = _FEAT.sub("", title)
    plain = unicodedata.normalize("NFKD", plain).casefold()
    return "".join(c for c in plain if c.isalnum()) or title.strip().casefold()


def _items(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Lijsten en video's op een bladzijde: {id, title, count, duration, thumb, live, video}."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(item: dict[str, Any]) -> None:
        pattern = VIDEO_ID if item["video"] else LIST_ID
        if pattern.match(item["id"]) and item["id"] not in seen:
            seen.add(item["id"])
            out.append(item)

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for v in node:
                walk(v)
            return
        if not isinstance(node, dict):
            return
        for name, v in node.items():
            if not isinstance(v, dict):
                walk(v)
            elif name == "lockupViewModel":
                add(_lockup(v))
            elif name in ("playlistRenderer", "gridPlaylistRenderer"):
                count = str(v.get("videoCount") or "") or _text(v.get("videoCountText"))
                add(
                    {
                        "id": str(v.get("playlistId") or ""),
                        "title": _text(v.get("title"))[:200],
                        "count": _number(count),
                        "duration": None,
                        "thumb": _thumb(v.get("thumbnails") or v),
                        "live": False,
                        "video": False,
                    }
                )
            elif name in ("videoRenderer", "gridVideoRenderer"):
                add(
                    {
                        "id": str(v.get("videoId") or ""),
                        "title": _text(v.get("title"))[:300],
                        "count": None,
                        "duration": _seconds(_text(v.get("lengthText"))),
                        "thumb": _thumb(v.get("thumbnail")),
                        "live": "lengthText" not in v,
                        "video": True,
                    }
                )
            else:
                walk(v)

    walk(data)
    return out


def _lockup(v: dict[str, Any]) -> dict[str, Any]:
    image = v.get("contentImage")
    badges = [_text(b.get("text")) for b in _dicts(image, "thumbnailBadgeViewModel")]
    video = v.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO"
    duration = next((s for b in badges if (s := _seconds(b)) is not None), None)
    title = next((_text(m.get("title")) for m in _dicts(v, "lockupMetadataViewModel")), "")
    return {
        "id": str(v.get("contentId") or ""),
        "title": title[: 300 if video else 200],
        "count": None
        if video
        else next((n for b in badges if (n := _number(b)) is not None), None),
        "duration": duration,
        "thumb": _thumb(image),
        # Zonder duur is het een livestream of een aankondiging
        "live": video and duration is None,
        "video": video,
    }


def _next(data: dict[str, Any]) -> str | None:
    """Het token van de volgende bladzijde: achteraan in het raster van de gekozen tab, of in de
    aangevulde items. Andere tokens (sorteren, panelen) tellen niet."""
    lists: list[Any] = []
    received = ("onResponseReceivedActions", "onResponseReceivedCommands")
    for action in [a for k in received for a in data.get(k) or []]:
        for name in ("appendContinuationItemsAction", "reloadContinuationItemsCommand"):
            if isinstance(action, dict) and isinstance(action.get(name), dict):
                lists.append(action[name].get("continuationItems"))
    for tab in _dicts(data.get("contents"), "tabRenderer"):
        content = tab.get("content")
        lists += [g.get("contents") for g in _dicts(content, "richGridRenderer")]
        lists += [g.get("items") for g in _dicts(content, "gridRenderer")]
        lists += [g.get("contents") for g in _dicts(content, "itemSectionRenderer")]
        lists += [g.get("contents") for g in _dicts(content, "sectionListRenderer")]
    for found in _dicts(data.get("contents"), "primaryContents"):  # zoekresultaten
        lists += [g.get("contents") for g in _dicts(found, "sectionListRenderer")]
    for items in lists:
        last = items[-1] if isinstance(items, list) and items else None
        if isinstance(last, dict) and isinstance(last.get("continuationItemRenderer"), dict):
            token = next(_find(last["continuationItemRenderer"], "token"), None)
            if isinstance(token, str):
                return token
    return None


def _releases(data: Any, kind: str | None = None) -> list[dict[str, Any]]:
    """De releases op een pagina van YouTube Music: {id, title, kind, year, explicit}."""
    out = []
    for item in _dicts(data, "musicTwoRowItemRenderer"):
        pid = next((p for p in _find(item, "playlistId") if str(p).startswith("OLAK5uy_")), None)
        if not pid or not LIST_ID.match(str(pid)):
            continue
        parts = [p.strip() for p in _text(item.get("subtitle")).split("•")]
        named = next((_KINDS[p.lower()] for p in parts if p.lower() in _KINDS), None)
        year = next((int(p) for p in parts if re.fullmatch(r"(?:19|20)\d{2}", p)), None)
        out.append(
            {
                "id": str(pid),
                "title": _text(item.get("title"))[:200],
                "kind": named or kind,
                "year": year,
                "explicit": "MUSIC_EXPLICIT_BADGE" in _find(item, "iconType"),
            }
        )
    return out


class _MusicPage:
    """De pagina van een kanaal op YouTube Music: de naam en het officiële kanaal van de artiest, en
    zijn releases (of de weg naar de volledige lijst)."""

    def __init__(self, cid: str) -> None:
        data = _ask("browse", MUSIC, browseId=cid)
        header = (data.get("header") or {}).get("musicImmersiveHeaderRenderer")
        self.artist = isinstance(header, dict)
        self.name = _text((header or {}).get("title"))[:200]
        button = next(_dicts(header, "subscribeButtonRenderer"), {})
        official = str(button.get("channelId") or "")
        self.official = official if CHANNEL_ID.match(official) else cid
        self.releases: list[dict[str, Any]] = []
        self.full: list[tuple[str, str]] = []  # (browseId, params) van de volledige lijsten
        for shelf in _dicts(data, "musicCarouselShelfRenderer"):
            head = next(_dicts(shelf, "musicCarouselShelfBasicHeaderRenderer"), {})
            kind = {"Albums": "album", "Singles & EPs": "single", "Singles": "single"}.get(
                _text(head.get("title"))
            )
            if kind is None:
                continue
            more = next(
                (
                    (str(e["browseId"]), unquote(str(e.get("params") or "")))
                    for e in _dicts(head, "browseEndpoint")
                    if str(e.get("browseId", "")).startswith("MPAD")
                ),
                None,
            )
            if more:
                self.full.append(more)
            self.releases += _releases(shelf.get("contents"), kind)


def _artists_found(query: str) -> list[dict[str, Any]]:
    """Artiesten van YouTube Music; audience (luisteraars per maand of abonnees) houdt naamgenoten
    uit elkaar."""
    data = _ask("search", MUSIC, query=query, params=ONLY_ARTISTS)
    out: list[dict[str, Any]] = []
    for row in _dicts(data, "musicResponsiveListItemRenderer"):
        end = (row.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
        cid = str(end.get("browseId") or "")
        if not CHANNEL_ID.match(cid) or any(o["id"] == cid for o in out):
            continue
        cols = [
            _text(c.get("text"))
            for c in _dicts(row.get("flexColumns"), "musicResponsiveListItemFlexColumnRenderer")
        ]
        parts = [p.strip() for p in (cols[1] if len(cols) > 1 else "").split("•")]
        audience = next((n for p in parts if (n := _number(p)) is not None), None)
        out.append({"id": cid, "title": (cols or [""])[0][:200], "handle": None,
                    "kind": "artist", "audience": audience})  # fmt: skip
    return out


def _channels_found(query: str, n: int) -> list[dict[str, Any]]:
    """Gewone kanalen, zoals de filter Kanaal op youtube.com."""
    out: list[dict[str, Any]] = []
    data = _ask("search", WEB, tries=2, query=query, params=ONLY_CHANNELS)
    while True:
        before = len(out)
        for row in _dicts(data, "channelRenderer"):
            cid = str(row.get("channelId") or "")
            if not CHANNEL_ID.match(cid) or any(o["id"] == cid for o in out):
                continue
            # YouTube zet de @naam in de tekst van het aantal abonnees, en dat aantal ernaast
            handle = _text(row.get("subscriberCountText"))
            out.append(
                {
                    "id": cid,
                    "title": _text(row.get("title"))[:200],
                    "handle": handle if re.fullmatch(r"@[\w.-]{3,100}", handle) else None,
                    "kind": "channel",
                    "audience": _number(_text(row.get("videoCountText"))),
                }
            )
        token = _next(data)
        if len(out) >= n or len(out) == before or not token:
            return out[:n]
        try:
            data = _ask("search", WEB, tries=2, continuation=token)
        except Unavailable:
            return out  # de eerste bladzijden zijn er


_found: OrderedDict[tuple[str, int], tuple[float, list[dict[str, Any]]]] = OrderedDict()


def search(query: str, n: int = 12) -> list[dict[str, Any]]:
    """Eerst de artiesten van YouTube Music, dan de gewone kanalen: [{id, title, handle, kind:
    artist|channel, audience}]. Eén van de twee mag mislukken (dan niet in de cache)."""
    with _guard:
        hit = _found.get((query, n))
    if hit and time.monotonic() - hit[0] < FOUND_TTL:
        return hit[1]
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(_artists_found, query), pool.submit(_channels_found, query, n)]
    failed = [e for j in jobs if (e := j.exception()) is not None]
    if len(failed) == 2 or any(not isinstance(e, Unavailable) for e in failed):
        raise failed[0]
    rows = [r for j in jobs if j.exception() is None for r in j.result()]
    known: dict[str, dict[str, Any]] = {}
    for r in rows:
        known.setdefault(r["id"], r)
    unique = list(known.values())[:n]
    if not failed:
        with _guard:
            _found[(query, n)] = (time.monotonic(), unique)
            while len(_found) > KEEP:
                _found.popitem(last=False)
    return unique


# --- één artiest ---


class _Feed:
    """Eén tab van één kanaal, bladzijde per bladzijde."""

    def __init__(self, channel: dict[str, Any], params: str) -> None:
        self.channel, self.params = channel, params
        self.items: list[dict[str, Any]] = []
        self.token: str | None = None
        self.pages = 0
        self.error: str | None = None

    @property
    def done(self) -> bool:
        return self.pages > 0 and self.token is None

    def more(self) -> None:
        """De volgende bladzijde. YouTube toont een tab alleen als er iets in staat, maar antwoordt
        soms toch met een lege (bijvoorbeeld zonder bekend land): dat is een fout, geen leeg
        kanaal."""
        try:
            for attempt in range(TRIES):
                if self.token:
                    data = _ask("browse", WEB, continuation=self.token)
                else:
                    data = _ask("browse", WEB, browseId=self.channel["id"], params=self.params)
                found = _items(data)
                if found:
                    break
                if attempt < TRIES - 1:
                    _pause(0.5)
            else:
                raise Unavailable("YouTube gaf een lege bladzijde")
        except Unavailable as exc:
            self.error = str(exc)
            return
        known = {i["id"] for i in self.items}
        self.items += [i for i in found if i["id"] not in known]
        token = _next(data)
        self.token = token if token != self.token else None
        self.pages += 1
        self.error = None


def _ensure(feeds: list[_Feed], pages: int) -> None:
    """Bladzijden ophalen tot er samen `pages` zijn: eerst het eerste kanaal, dan het volgende."""
    for feed in feeds:
        while not feed.done and sum(f.pages for f in feeds) < pages:
            feed.more()
            if feed.error:
                break  # het volgende kanaal mag nog


class _Artist:
    def __init__(self, cid: str) -> None:
        self.cid = cid
        self.made = time.monotonic()
        self.lock = threading.Lock()
        self.page: _MusicPage | None = None
        self.handle: str | None = None
        self.channels: list[dict[str, Any]] = []
        self.looked = False  # VEVO en Topic gezocht
        self.looks = 0
        self.home: set[str] = set()  # kanalen waarvan de tabs bekend zijn
        self.feeds: dict[str, list[_Feed]] = {"releases": [], "playlists": [], "videos": []}
        self.known: list[dict[str, Any]] | None = None  # de discografie van YouTube Music
        self.failed: set[str] = set()

    # -- de kanalen

    def _step(self, name: str, work: Callable[[], None]) -> None:
        """Een onderdeel dat mag mislukken; de volgende vraag probeert het opnieuw."""
        try:
            work()
            self.failed.discard(name)
        except Unavailable:
            self.failed.add(name)

    def _tabs(self, channel: dict[str, Any]) -> None:
        """De tabs van een kanaal, en zijn naam."""
        if channel["id"] in self.home:
            return
        data = _ask("browse", WEB, browseId=channel["id"])
        meta = next(_dicts(data.get("metadata"), "channelMetadataRenderer"), {})
        channel["title"] = _text(meta.get("title"))[:200] or channel["title"]
        if channel["kind"] == "official":
            found = re.search(
                r"/(@[A-Za-z0-9._-]{3,100})$", str(meta.get("vanityChannelUrl") or "")
            )
            self.handle = found.group(1) if found else None
        where = {"Releases": "releases", "Playlists": "playlists", "Videos": "videos",
                 "Live": "videos"}  # fmt: skip
        for tab in _dicts(data.get("contents"), "tabRenderer"):
            kind = where.get(_text(tab.get("title")))
            end = next(_dicts(tab.get("endpoint"), "browseEndpoint"), {})
            if kind and end.get("params"):
                self.feeds[kind].append(_Feed(channel, unquote(str(end["params"]))))
        self.home.add(channel["id"])

    def _same(self, cid: str) -> _MusicPage | None:
        """De pagina van cid als die bij hetzelfde officiële kanaal hoort, anders None."""
        page = _MusicPage(cid)
        assert self.page is not None
        return page if page.artist and page.official == self.page.official else None

    def _topic(self) -> None:
        """Het kanaal met de discografie, als de geopende pagina er geen heeft."""
        assert self.page is not None
        if self.page.releases:
            return
        name = key(self.page.name)
        found = [a["id"] for a in _artists_found(self.page.name) if key(a["title"]) == name]
        for cid in [c for c in found if c != self.page.official][:3]:
            if (page := self._same(cid)) is not None and page.releases:
                self.page.releases, self.page.full = page.releases, page.full
                self._add(cid, f"{self.page.name} - Topic", "topic")
                return

    def _vevo(self) -> None:
        """Het VEVO-kanaal. Iedereen kan een kanaal "… VEVO" noemen: enkel het kanaal dat YouTube
        Music aan deze artiest koppelt, telt."""
        assert self.page is not None
        if any(c["kind"] == "vevo" for c in self.channels):
            return
        name = key(self.page.name)
        query = re.sub(r"\s+", "", self.page.name) + "VEVO"
        data = _ask("search", WEB, tries=2, query=query, params=ONLY_CHANNELS)
        tried = 0
        for row in _dicts(data, "channelRenderer"):
            cid, title = str(row.get("channelId") or ""), _text(row.get("title"))
            if not CHANNEL_ID.match(cid) or not _VEVO.search(title) or tried >= 2:
                continue
            if cid == self.page.official or key(_VEVO.sub("", title)) != name:
                continue
            tried += 1
            if self._same(cid) is not None:
                self._add(cid, title, "vevo")
                return

    def _add(self, cid: str, title: str, kind: str) -> None:
        if all(c["id"] != cid for c in self.channels):
            self.channels.append({"id": cid, "title": title[:200], "kind": kind})

    def _discography(self) -> None:
        assert self.page is not None
        if self.known is not None:
            return
        full: list[dict[str, Any]] = []
        for browse, params in self.page.full:
            for attempt in range(TRIES):
                data = _ask("browse", MUSIC, browseId=browse, params=params)
                if found := _releases(data):
                    break
                if attempt < TRIES - 1:
                    _pause(0.5)
            else:
                raise Unavailable("YouTube gaf een lege bladzijde")
            full += found
        have = {r["id"] for r in full}
        self.known = full + [r for r in self.page.releases if r["id"] not in have]

    def load(self, releases: int, playlists: int, videos: int) -> None:
        if self.page is None:
            self.page = _MusicPage(self.cid)
            official = self.page.official
            self._add(official, self.page.name, "official")
        official_channel = self.channels[0]
        self._tabs(official_channel)  # zonder het officiële kanaal is er geen pagina
        if not self.page.name:
            self.page.name = official_channel["title"]
        if self.page.artist and not self.looked:
            if self.cid != self.page.official and not self._opened_known():
                self._opened()
            with ThreadPoolExecutor(2) as pool:
                for job in [
                    pool.submit(self._step, "topic", self._topic),
                    pool.submit(self._step, "vevo", self._vevo),
                ]:
                    job.result()
            # Een artiest met releases heeft ook een discografie; gaf YouTube Music die niet, dan
            # kijkt de volgende vraag nog eens (hooguit een paar keer: nodig is ze niet)
            self.looks += 1
            whole = bool(self.page.releases) or not self.feeds["releases"] or self.looks >= TRIES
            self.looked = whole and not self.failed & {"topic", "vevo"}
            if self.page.releases and not self.known:
                self.known = None
        for channel in self.channels[1:]:
            if channel["kind"] == "vevo":
                self._step("vevo-tabs", lambda c=channel: self._tabs(c))
        wanted = {"releases": releases, "playlists": playlists, "videos": videos}
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(_ensure, self.feeds[k], n) for k, n in wanted.items() if n]
            jobs.append(pool.submit(self._step, "discography", self._discography))
            for job in jobs:
                job.result()

    def _opened_known(self) -> bool:
        return any(c["id"] == self.cid for c in self.channels)

    def _opened(self) -> None:
        """Het kanaal waarop geklikt is, als dat niet het officiële is: VEVO of Topic."""
        assert self.page is not None
        data = _ask("browse", WEB, browseId=self.cid)
        meta = next(_dicts(data.get("metadata"), "channelMetadataRenderer"), {})
        title = _text(meta.get("title")) or self.page.name
        self._add(self.cid, title, "vevo" if _VEVO.search(title) else "topic")

    # -- het antwoord

    def _release_list(self) -> list[dict[str, Any]]:
        """De tab Releases met soort en jaar uit YouTube Music. Die twee geven dezelfde release een
        ander id, dus hier telt de titel (binnen dezelfde artiest). Staat een titel er meer dan eens
        (met en zonder grove taal, of als single én album), dan kent enkel YouTube Music het
        verschil."""
        known: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        for r in self.known or []:
            known.setdefault(key(r["title"]), []).append(r)
        tab: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        feeds = self.feeds["releases"]
        for feed in feeds:
            for item in feed.items:
                if not item["video"]:
                    tab.setdefault(key(item["title"]), []).append(item)
        out: list[dict[str, Any]] = []
        for name, items in tab.items():
            music = known.pop(name, [])
            counts = {i["count"] for i in items}
            if len(music) > 1:
                count = items[0]["count"] if len(counts) == 1 else None
                rows = [{**m, "count": count, "thumb": items[0]["thumb"]} for m in music]
            else:
                extra = music[0] if music else {"kind": None, "year": None, "explicit": False}
                rows = [
                    {**extra, "id": i["id"], "title": i["title"], "count": i["count"],
                     "thumb": i["thumb"]}
                    for i in items
                ]  # fmt: skip
            out += rows
        if all(f.done for f in feeds) or any(f.error for f in feeds):
            # Nog niet alles geladen: wat hier overblijft, kan op een volgende bladzijde staan
            out += [{**r, "count": None, "thumb": None} for rows in known.values() for r in rows]
        unique: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
        for r in out:
            r["kind"] = r["kind"] or _guess(r["count"])
            same = (key(r["title"]), r["kind"], r["year"], r["explicit"], r["count"])
            unique.setdefault(same, r)
        return list(unique.values())

    def _lists(self, kind: str) -> list[dict[str, Any]]:
        out, seen = [], set()
        for feed in self.feeds[kind]:
            for item in feed.items:
                if item["id"] in seen or item["live"] or item["video"] != (kind == "videos"):
                    continue
                seen.add(item["id"])
                row = {k: item[k] for k in ("id", "title", "thumb")}
                row["channel"] = feed.channel["title"]
                row["duration" if kind == "videos" else "count"] = (
                    item["duration"] if kind == "videos" else item["count"]
                )
                out.append(row)
        return out

    def _part(self, kind: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        feeds = self.feeds[kind]
        error = next((f.error for f in feeds if f.error), None)
        return {
            "items": items,
            "pages": sum(f.pages for f in feeds),
            "more": any(not f.done for f in feeds),
            "error": error,
        }

    def answer(self, videos: bool) -> dict[str, Any]:
        assert self.page is not None
        releases = self._part("releases", self._release_list())
        if "discography" in self.failed or ("topic" in self.failed and not self.feeds["releases"]):
            releases["error"] = releases["error"] or "YouTube Music gaf geen discografie"
        has_videos = bool(self.feeds["videos"])
        return {
            "id": self.page.official,
            "title": self.page.name,
            "handle": self.handle,
            "channels": [dict(c) for c in self.channels],
            "incomplete": bool(self.failed & {"topic", "vevo", "vevo-tabs"}),
            "releases": releases,
            "playlists": self._part("playlists", self._lists("playlists")),
            "videos": self._part("videos", self._lists("videos"))
            if videos or not has_videos
            else None,
        }


def _guess(count: int | None) -> str:
    """De soort van een release die YouTube Music niet kent, zoals muziekdiensten ze indelen."""
    if count is None or count > 6:
        return "album"
    return "single" if count <= 3 else "ep"


_artists: OrderedDict[str, _Artist] = OrderedDict()
_guard = threading.Lock()


def clear() -> None:
    with _guard:
        _artists.clear()
        _found.clear()


def page(cid: str, releases: int = 4, playlists: int = 2, videos: int = 0) -> dict[str, Any]:
    """De artiest van kanaal cid met (minstens) zoveel bladzijden per onderdeel. Werpt Unavailable
    als zelfs het officiële kanaal niet te lezen is."""
    with _guard:
        artist = _artists.get(cid)
        if artist is None or time.monotonic() - artist.made > TTL:
            artist = _artists[cid] = _Artist(cid)
        _artists.move_to_end(cid)
        while len(_artists) > KEEP:
            _artists.popitem(last=False)
    with artist.lock:
        artist.load(releases, playlists, videos)
        # Van een ander kanaal van dezelfde artiest: dezelfde pagina, zonder nieuwe verzoeken
        with _guard:
            for channel in artist.channels:
                _artists.setdefault(channel["id"], artist)
        return artist.answer(videos > 0)
