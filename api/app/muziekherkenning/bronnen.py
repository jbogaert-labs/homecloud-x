"""De diensten van de plugin muziekherkenning, met een vaste adresbalk en verdedigend gelezen.

- AcoustID (`api.acoustid.org/v2/lookup`): vingerafdruk + duur → opnames van MusicBrainz.
  Gratis sleutel voor een applicatie (acoustid.org/new-application). Hooguit 3 per seconde.
- AudD (`api.audd.io`): een fragment (hooguit 10 MB) → één nummer, ook uit een opname met
  ruis. Token uit het dashboard van AudD (de eerste 300 herkenningen gratis).
- ListenBrainz (`api.listenbrainz.org`): `/1/lb-radio/artist/{mbid}` (gelijkaardige artiesten,
  zonder sleutel) en `/1/popularity/top-recordings-for-artist/{mbid}` (vraagt een token van een
  gebruiker van ListenBrainz, gratis in zijn instellingen).
- MusicBrainz (zoeken naar een artiest) en de Cover Art Archive gaan via de client van media
  (app/media/providers/http.py), met zijn token bucket en zijn regels.

Alles hier gaat via `_request` (tests vervangen die). Een fout zegt alleen welke dienst en een
vaste reden (BronFout.code), nooit de tekst van httpx of een sleutel.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import httpx

from app import __version__

log = logging.getLogger("platform.muziekherkenning")

ACOUSTID = "https://api.acoustid.org/v2/lookup"
AUDD = "https://api.audd.io/"
LISTENBRAINZ = "https://api.listenbrainz.org"
# De domeinen die een firewall moet toelaten (naast musicbrainz.org en coverartarchive.org)
DOMAINS = ("api.acoustid.org", "api.audd.io", "api.listenbrainz.org")

USER_AGENT = f"alles-in-1-platform/{__version__} ( https://github.com/jbogaert-labs/homecloud-x )"
TIMEOUT_S = 20.0
MAX_JSON = 2_000_000
MAX_CLIP = 10 * 1024 * 1024  # de grens van AudD
ACOUSTID_GAP_S = 0.34  # hooguit 3 per seconde

Kind = Literal["niet_bereikbaar", "sleutel", "te_snel", "antwoord"]


class BronFout(Exception):
    """Een dienst antwoordde niet zoals verwacht. code: niet_bereikbaar, sleutel (geweigerd of
    op), te_snel of antwoord (kapot)."""

    def __init__(self, dienst: str, code: Kind):
        super().__init__(f"{dienst}: {code}")
        self.dienst = dienst
        self.code = code


@dataclass
class Match:
    """Eén herkend nummer, zoals de web-app het toont."""

    title: str
    artist: str
    bron: Literal["acoustid", "audd"]
    score: float = 1.0
    album: str | None = None
    year: int | None = None
    recording_mbid: str | None = None
    artist_mbid: str | None = None
    release_mbid: str | None = None
    release_group_mbid: str | None = None
    duration_ms: int | None = None
    link: str | None = None
    # In je bibliotheek (bibliotheek.py vult het in): node-id's van nummers
    in_library: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# --- verdedigend lezen ---------------------------------------------------------------------------


def mbid(value: Any) -> str | None:
    if not isinstance(value, str) or len(value.strip()) != 36:
        return None
    try:
        return str(uuid.UUID(value.strip()))
    except ValueError:
        return None


def _text(value: Any, limit: int = 255) -> str | None:
    if not isinstance(value, str):
        return None
    clean = "".join(c for c in value if c.isprintable())
    return " ".join(clean.split())[:limit] or None


def _int(value: Any, low: int = 0, high: int = 10**9) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if not isinstance(value, int):
        return None
    return value if low <= value <= high else None


def _year(value: Any) -> int | None:
    if isinstance(value, dict):
        value = value.get("year")
    if isinstance(value, str) and len(value) >= 4 and value[:4].isdigit():
        value = int(value[:4])
    found = _int(value, 1800, 2200)
    return found


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _credit(artists: Any) -> tuple[str | None, str | None]:
    """(naam, MBID van de eerste artiest) uit een lijst artiesten van AcoustID of een
    artist-credit van MusicBrainz. Met joinphrase ("A feat. B") zoals daar; zonder: komma's."""
    parts: list[tuple[str, str]] = []
    first: str | None = None
    for a in _list(artists):
        a = _dict(a)
        inner = _dict(a.get("artist"))
        name = _text(a.get("name")) or _text(inner.get("name"))
        if not name:
            continue
        join = a.get("joinphrase")
        parts.append((name, join if isinstance(join, str) else ""))
        if first is None:
            first = mbid(a.get("id")) or mbid(inner.get("id"))
    if not parts:
        return None, None
    if any(join for _, join in parts[:-1]):
        text = "".join(name + join for name, join in parts)
    else:
        text = ", ".join(name for name, _ in parts)
    return (_text(text) or parts[0][0]), first


# --- HTTP ----------------------------------------------------------------------------------------


async def _request(
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any]:
    """Eén verzoek: (status, JSON of None). Tests vervangen deze functie."""
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_S,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})},
            follow_redirects=False,
            trust_env=True,
        ) as client:
            r = await client.request(method, url, params=params, data=data, files=files)
    except httpx.HTTPError as exc:
        log.info("%s %s: %s", method, url.split("?")[0], type(exc).__name__)
        raise BronFout(_dienst(url), "niet_bereikbaar") from None
    if len(r.content) > MAX_JSON:
        raise BronFout(_dienst(url), "antwoord")
    try:
        body = r.json()
    except ValueError:
        body = None
    log.info("%s %s → %s", method, url.split("?")[0], r.status_code)
    return r.status_code, body


def _dienst(url: str) -> str:
    if "acoustid" in url:
        return "acoustid"
    if "audd" in url:
        return "audd"
    return "listenbrainz"


def _check(dienst: str, status: int) -> None:
    if status in (401, 403):
        raise BronFout(dienst, "sleutel")
    if status == 429:
        raise BronFout(dienst, "te_snel")
    if status >= 400:
        raise BronFout(dienst, "niet_bereikbaar" if status >= 500 else "antwoord")


# --- AcoustID ------------------------------------------------------------------------------------

_acoustid_lock = asyncio.Lock()
_acoustid_last = 0.0


async def acoustid(key: str, fingerprint: str, duration_s: int, limit: int = 5) -> list[Match]:
    """De opnames bij een vingerafdruk, beste eerst (hooguit limit, één per opname)."""
    global _acoustid_last
    async with _acoustid_lock:
        wait = _acoustid_last + ACOUSTID_GAP_S - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _acoustid_last = time.monotonic()
        # POST: een vingerafdruk van 120 s is te lang voor een adres
        status, body = await _request(
            "POST",
            ACOUSTID,
            data={
                "client": key,
                "duration": str(max(1, int(duration_s))),
                "fingerprint": fingerprint,
                "meta": "recordings releasegroups compress",
                "format": "json",
            },
        )
    body = _dict(body)
    if body.get("status") == "error":
        code = _int(_dict(body.get("error")).get("code"))
        # 4: ongeldige sleutel van de applicatie, 14: te snel (AcoustID-documentatie)
        if code == 4:
            raise BronFout("acoustid", "sleutel")
        if code == 14:
            raise BronFout("acoustid", "te_snel")
        raise BronFout("acoustid", "antwoord")
    _check("acoustid", status)
    return parse_acoustid(body, limit)


def parse_acoustid(body: Any, limit: int = 5) -> list[Match]:
    out: list[Match] = []
    seen: set[str] = set()
    results = sorted(
        (_dict(r) for r in _list(_dict(body).get("results"))),
        key=lambda r: -(r.get("score") if isinstance(r.get("score"), int | float) else 0),
    )
    for result in results:
        score = result.get("score")
        score = float(score) if isinstance(score, int | float) and 0 <= score <= 1 else 0.0
        for rec in _list(result.get("recordings")):
            rec = _dict(rec)
            title = _text(rec.get("title"))
            artist, artist_id = _credit(rec.get("artists"))
            rid = mbid(rec.get("id"))
            if not title or not artist or (rid and rid in seen):
                continue
            if rid:
                seen.add(rid)
            groups = [_dict(g) for g in _list(rec.get("releasegroups"))]
            # Liefst een album, anders de eerste groep
            group = next(
                (g for g in groups if g.get("type") == "Album"), groups[0] if groups else {}
            )
            release = _dict(next(iter(_list(group.get("releases"))), {}))
            duration = _int(rec.get("duration"), 1, 24 * 3600)
            out.append(
                Match(
                    title=title,
                    artist=artist,
                    bron="acoustid",
                    score=round(score, 3),
                    album=_text(group.get("title")),
                    year=_year(release.get("date")),
                    recording_mbid=rid,
                    artist_mbid=artist_id,
                    release_mbid=mbid(release.get("id")),
                    release_group_mbid=mbid(group.get("id")),
                    duration_ms=duration * 1000 if duration else None,
                )
            )
            if len(out) >= limit:
                return out
    return out


# --- AudD ----------------------------------------------------------------------------------------


async def audd(token: str, clip: bytes, filename: str = "clip.webm") -> list[Match]:
    """Het nummer in een fragment (hooguit één), met de gegevens van MusicBrainz als AudD ze
    heeft."""
    if len(clip) > MAX_CLIP:
        raise BronFout("audd", "antwoord")
    status, body = await _request(
        "POST",
        AUDD,
        data={"api_token": token, "return": "musicbrainz"},
        files={"file": (filename, clip, "application/octet-stream")},
    )
    _check("audd", status)
    body = _dict(body)
    if body.get("status") == "error":
        code = _int(_dict(body.get("error")).get("error_code"))
        # 900/901/902: token ongeldig, op of zonder; 300-reeks: het fragment
        if code in (900, 901, 902, 903, 904):
            raise BronFout("audd", "sleutel")
        if code == 611:
            raise BronFout("audd", "te_snel")
        raise BronFout("audd", "antwoord")
    return parse_audd(body)


def parse_audd(body: Any) -> list[Match]:
    result = _dict(_dict(body).get("result"))
    title = _text(result.get("title"))
    artist = _text(result.get("artist"))
    if not title or not artist:
        return []
    found = Match(
        title=title,
        artist=artist,
        bron="audd",
        album=_text(result.get("album")),
        year=_year(result.get("release_date")),
        link=_link(result.get("song_link")),
    )
    mb = _dict(next(iter(_list(result.get("musicbrainz"))), {}))
    if mb:
        found.recording_mbid = mbid(mb.get("id"))
        _, found.artist_mbid = _credit(mb.get("artist-credit"))
        length = _int(mb.get("length"), 1, 24 * 3600 * 1000)
        found.duration_ms = length
        releases = [_dict(r) for r in _list(mb.get("releases"))]
        wanted = (found.album or "").casefold()
        release = next(
            (r for r in releases if (_text(r.get("title")) or "").casefold() == wanted),
            releases[0] if releases else {},
        )
        found.release_mbid = mbid(release.get("id"))
        found.release_group_mbid = mbid(_dict(release.get("release-group")).get("id"))
    return [found]


def _link(value: Any) -> str | None:
    text = _text(value, 500)
    if text and text.startswith("https://") and " " not in text:
        return text
    return None


# --- ListenBrainz --------------------------------------------------------------------------------


@dataclass
class Similar:
    mbid: str
    name: str
    # Hoe sterk (som van de luisterbeurten van de nummers die LB Radio terugaf)
    weight: int = 0


async def similar_artists(artist_mbid: str, limit: int = 12) -> list[Similar]:
    """De gelijkaardige artiesten (zonder de artiest zelf), sterkste eerst."""
    wanted = mbid(artist_mbid)
    if wanted is None:
        return []
    status, body = await _request(
        "GET",
        f"{LISTENBRAINZ}/1/lb-radio/artist/{wanted}",
        params={
            "mode": "easy",
            "max_similar_artists": str(limit + 1),
            "max_recordings_per_artist": "3",
            "pop_begin": "0",
            "pop_end": "100",
        },
    )
    if status == 404:
        return []
    _check("listenbrainz", status)
    return parse_similar(body, wanted, limit)


def parse_similar(body: Any, seed: str, limit: int = 12) -> list[Similar]:
    out: dict[str, Similar] = {}
    for key, recordings in _dict(body).items():
        artist = mbid(key)
        if artist is None or artist == seed:
            continue
        for rec in _list(recordings):
            rec = _dict(rec)
            name = _text(rec.get("similar_artist_name"))
            if not name:
                continue
            entry = out.setdefault(artist, Similar(mbid=artist, name=name))
            entry.weight += _int(rec.get("total_listen_count")) or 0
    return sorted(out.values(), key=lambda s: (-s.weight, s.name.casefold()))[:limit]


@dataclass
class TopTrack:
    title: str
    artist: str
    recording_mbid: str | None
    release: str | None
    release_mbid: str | None
    listens: int
    duration_ms: int | None
    in_library: list[str] = field(default_factory=list)


async def top_tracks(artist_mbid: str, token: str, limit: int = 15) -> list[TopTrack]:
    """De meest beluisterde nummers van een artiest (vraagt een token van ListenBrainz)."""
    wanted = mbid(artist_mbid)
    if wanted is None or not token:
        return []
    status, body = await _request(
        "GET",
        f"{LISTENBRAINZ}/1/popularity/top-recordings-for-artist/{wanted}",
        headers={"Authorization": f"Token {token}"},
    )
    if status == 404:
        return []
    _check("listenbrainz", status)
    return parse_top(body, limit)


def parse_top(body: Any, limit: int = 15) -> list[TopTrack]:
    out: list[TopTrack] = []
    seen: set[str] = set()
    for rec in _list(body):
        rec = _dict(rec)
        title = _text(rec.get("recording_name"))
        artist = _text(rec.get("artist_name"))
        if not title or not artist or title.casefold() in seen:
            continue
        seen.add(title.casefold())
        out.append(
            TopTrack(
                title=title,
                artist=artist,
                recording_mbid=mbid(rec.get("recording_mbid")),
                release=_text(rec.get("release_name")),
                release_mbid=mbid(rec.get("caa_release_mbid")) or mbid(rec.get("release_mbid")),
                listens=_int(rec.get("total_listen_count")) or 0,
                duration_ms=_int(rec.get("length"), 1, 24 * 3600 * 1000),
            )
        )
        if len(out) >= limit:
            break
    return out


# --- MusicBrainz (via de client van media) -------------------------------------------------------


@dataclass
class ArtistHit:
    mbid: str
    name: str
    detail: str | None = None


def parse_artists(body: Any, limit: int = 8) -> list[ArtistHit]:
    out: list[ArtistHit] = []
    for a in _list(_dict(body).get("artists")):
        a = _dict(a)
        found = mbid(a.get("id"))
        name = _text(a.get("name"))
        if not found or not name:
            continue
        bits = [_text(a.get("disambiguation"), 120), _text(a.get("country"), 2)]
        out.append(
            ArtistHit(mbid=found, name=name, detail=" · ".join(b for b in bits if b) or None)
        )
        if len(out) >= limit:
            break
    return out


def parse_artist(body: Any) -> ArtistHit | None:
    body = _dict(body)
    found = mbid(body.get("id"))
    name = _text(body.get("name"))
    if not found or not name:
        return None
    return ArtistHit(mbid=found, name=name, detail=_text(body.get("disambiguation"), 120))
