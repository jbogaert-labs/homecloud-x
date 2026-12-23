"""Songteksten bij een nummer, met tijden als ze er zijn (LRC). M9.

GET /api/v1/media/lyrics/{node_id} (routers/media_lyrics.py) geeft Lyrics: per regel de tijd
in ms (of None zonder tijd) en de tekst.

**Waar de tekst vandaan komt**, in deze volgorde:
1. **een los .lrc-bestand** naast het nummer, met dezelfde naam (`01 - Titel.flac` en
   `01 - Titel.lrc`, hoofdletters tellen niet), in dezelfde map, niet in de prullenbak en
   alleen als de gebruiker dat bestand zelf ook mag lezen (dezelfde regel als het nummer). Zo
   doen Jellyfin, Navidrome en de meeste spelers het, en zo zetten lrcget en MusicBrainz
   Picard ze neer;
2. **de tag in het bestand** (uit de probe: `lyrics`, `lyrics-<taal>` van ID3 USLT,
   `unsyncedlyrics`; Vorbis LYRICS en MP4 ©lyr heten ook `lyrics`). Veel taggers zetten daar
   LRC in; dan heeft de tekst toch tijden. Een tag die de probe afkapte (de oude grens van 500
   tekens, of fit bij een te groot antwoord) gebruiken we niet: een halve tekst is erger dan geen.

De app leest hier zelf geen mediabestand (geen mutagen in het proces van de app): alleen een
klein tekstbestand van hooguit MAX_BYTES, en de tags uit de database.

**LRC** (parse): `[mm:ss.xx]tekst`, ook `[mm:ss]`, `[mm:ss:xx]` en `[mm:ss.xxx]`, en meer tijden
voor één regel (`[00:12.00][00:45.00]refrein`). `[offset:+/-ms]` schuift alles (positief: eerder,
zoals de standaard). Woordtijden van enhanced LRC (`<00:12.34>`) gaan weg. Kopregels zoals
`[ar:…]`, `[ti:…]` en `[length:…]` tellen niet. Zonder één enkele tijd is het gewone tekst: de
regels zoals ze er staan, zonder tijden.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

MAX_BYTES = 256 * 1024  # groter is geen songtekst
MAX_LINES = 2000
MAX_LINE = 500  # tekens per regel
OLD_TAG_TEXT = 500  # de grens van de probe vóór de songteksten (worker/ops/probe.py)

_STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_LEAD = re.compile(r"^(?:\s*\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\])+")
_META = re.compile(r"^\s*\[([a-zA-Z#]+):(.*)\]\s*$")
_WORD = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")
_LANG_KEY = re.compile(r"^(?:unsynced)?lyrics(?:-[a-z]{2,3})?$")


@dataclass
class Line:
    ms: int | None
    text: str


@dataclass
class Parsed:
    synced: bool
    lines: list[Line] = field(default_factory=list)


def _ms(minutes: str, seconds: str, frac: str | None) -> int:
    ms = (int(minutes) * 60 + int(seconds)) * 1000
    if frac:
        # .5 is 500 ms, .05 is 50 ms, .005 is 5 ms
        ms += int(frac.ljust(3, "0")[:3])
    return ms


def _clean(text: str) -> str:
    text = _WORD.sub("", text).replace("\x00", "")
    return " ".join(text.split())[:MAX_LINE]


def decode(data: bytes) -> str:
    """UTF-8 (met of zonder BOM), UTF-16 met BOM, anders cp1252 (oude Windows-bestanden)."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse(text: str) -> Parsed:
    """LRC of gewone tekst naar regels (zie de uitleg bovenaan)."""
    offset = 0
    timed: list[tuple[int, int, str]] = []  # (ms, volgorde, tekst)
    plain: list[str] = []
    order = 0
    for raw in text.splitlines():
        lead = _LEAD.match(raw)
        if lead:
            body = _clean(raw[lead.end() :])
            for m in _STAMP.finditer(lead.group(0)):
                timed.append((_ms(*m.groups()), order, body))
                order += 1
            continue
        meta = _META.match(raw)
        if meta:
            if meta.group(1).lower() == "offset":
                try:
                    offset = int(meta.group(2).strip())
                except ValueError:
                    pass
            continue
        plain.append(_clean(raw))
        if len(timed) + len(plain) > MAX_LINES * 2:
            break
    if timed:
        timed.sort()
        lines = [Line(max(0, ms - offset), body) for ms, _, body in timed[:MAX_LINES]]
        return Parsed(synced=True, lines=lines)
    # Gewone tekst: lege regels vooraan en achteraan weg, en nooit twee lege na elkaar
    out: list[Line] = []
    for body in plain:
        if not body and (not out or not out[-1].text):
            continue
        out.append(Line(None, body))
        if len(out) >= MAX_LINES:
            break
    while out and not out[-1].text:
        out.pop()
    return Parsed(synced=False, lines=out)


def lrc_name(track_name: str) -> str:
    """De naam van het .lrc-bestand bij een nummer (in kleine letters, om te vergelijken)."""
    stem = track_name.rsplit(".", 1)[0] if "." in track_name.lstrip(".") else track_name
    return f"{stem}.lrc".lower()


def tag_text(tags: Mapping[str, str] | None, truncated: Mapping[str, int] | None) -> str | None:
    """De songtekst uit de tags van de probe, of None (geen, of afgekapt)."""
    if not tags or (truncated and truncated.get("tags")):
        return None
    keys = [k for k in tags if _LANG_KEY.match(k)]
    # lyrics eerst, dan lyrics-<taal>, dan unsyncedlyrics
    keys.sort(key=lambda k: (k.startswith("unsynced"), k != "lyrics", k))
    for key in keys:
        value = tags.get(key) or ""
        if len(value) == OLD_TAG_TEXT:
            continue  # een oude probe kapte hier af
        if value.strip():
            return value
    return None
