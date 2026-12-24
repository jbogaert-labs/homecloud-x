"""Een podcastfeed lezen (RSS 2.0 met de iTunes-tags, en Atom met een enclosure-link), en een
OPML-lijst met feeds. Puur: tekst erin, gegevens eruit (geen netwerk, geen database).

Veiligheid: de feed komt van buiten. Een DOCTYPE met entiteiten (de "billion laughs", of een
entiteit die een bestand opvraagt) weigert de parser: zo'n feed is geen podcast.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import unescape
from xml.parsers import expat

from app.striptags import strip_tags

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
ATOM = "{http://www.w3.org/2005/Atom}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
MAX_EPISODES = 1000
MAX_TEXT = 20_000


class FeedError(ValueError):
    """Geen podcastfeed; de tekst is voor de gebruiker."""


@dataclass
class Episode:
    guid: str
    title: str
    audio_url: str
    mime: str = ""
    size: int | None = None
    duration_s: int | None = None
    published_at: datetime | None = None
    description: str = ""
    image: str = ""


@dataclass
class Feed:
    title: str
    author: str = ""
    description: str = ""
    image: str = ""
    link: str = ""
    episodes: list[Episode] = field(default_factory=list)


def _forbid(*_args: object) -> None:
    raise FeedError("Een feed met eigen entiteiten wordt niet gelezen")


def _name(name: str) -> str:
    # expat geeft "uri}naam" (namespace_separator); ElementTree schrijft "{uri}naam"
    return "{" + name if "}" in name else name


def parse_xml(data: str | bytes) -> ET.Element:
    """De wortel van het XML-document, met expat zelf: zo weigeren we elke entiteit uit een
    DOCTYPE (de C-versie van ElementTree laat die handlers niet zetten)."""
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.EntityDeclHandler = _forbid
    parser.UnparsedEntityDeclHandler = _forbid
    parser.ExternalEntityRefHandler = _forbid
    parser.StartElementHandler = lambda name, attrs: builder.start(
        _name(name), {_name(k): v for k, v in attrs.items()}
    )
    parser.EndElementHandler = lambda name: builder.end(_name(name))
    parser.CharacterDataHandler = builder.data
    if isinstance(data, str):
        data = data.encode()
        # de tekst is al gedecodeerd: een andere encoding in de kop klopt niet meer
        data = re.sub(rb"^(<\?xml[^>]*?)\s+encoding=[\"'][^\"']*[\"']", rb"\1", data)
    try:
        parser.Parse(data, True)
        return builder.close()
    except (expat.ExpatError, AssertionError, IndexError) as exc:
        raise FeedError("Dit adres geeft geen geldige feed") from exc


_SPACE = re.compile(r"[ \t]+")


def plain(html: str | None, limit: int = MAX_TEXT) -> str:
    """Tekst zonder HTML-tags (de beschrijving van een aflevering is vaak HTML)."""
    if not html:
        return ""
    text = re.sub(r"(?i)<br\s*/?>|</p>", "\n", html)
    text = unescape(strip_tags(text))
    lines = [_SPACE.sub(" ", line).strip() for line in text.splitlines()]
    out = "\n".join(line for line in lines if line)
    return out[:limit]


def duration(value: str | None) -> int | None:
    """itunes:duration: seconden ("3600"), "MM:SS" of "HH:MM:SS"; None als het niet klopt."""
    if not value:
        return None
    value = value.strip()
    try:
        if ":" in value:
            parts = [float(p) for p in value.split(":")]
            if len(parts) > 3 or any(p < 0 for p in parts):
                return None
            total = 0.0
            for p in parts:
                total = total * 60 + p
            return int(total)
        seconds = float(value)
    except ValueError:
        return None
    return int(seconds) if seconds >= 0 else None


def date(value: str | None) -> datetime | None:
    """pubDate (RFC 822) of een Atom-datum (ISO 8601), altijd met tijdzone (UTC als er geen is)."""
    if not value:
        return None
    value = value.strip()
    found: datetime | None
    try:
        found = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        try:
            found = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if found is None:
        return None
    return found if found.tzinfo else found.replace(tzinfo=UTC)


def _text(el: ET.Element | None, name: str) -> str:
    child = el.find(name) if el is not None else None
    return (child.text or "").strip() if child is not None and child.text else ""


def _int(value: str | None) -> int | None:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _http(url: str) -> str:
    url = (url or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def _image(el: ET.Element) -> str:
    itunes = el.find(f"{ITUNES}image")
    if itunes is not None and itunes.get("href"):
        return _http(itunes.get("href", ""))
    return _http(_text(el.find("image"), "url"))


def _rss(channel: ET.Element) -> Feed:
    feed = Feed(
        title=_text(channel, "title")[:300],
        author=(_text(channel, f"{ITUNES}author") or _text(channel, "managingEditor"))[:200],
        description=plain(_text(channel, f"{ITUNES}summary") or _text(channel, "description")),
        image=_image(channel),
        link=_http(_text(channel, "link")),
    )
    for item in channel.findall("item"):
        enclosure = item.find("enclosure")
        url = _http(enclosure.get("url", "")) if enclosure is not None else ""
        if not url:
            continue  # een bericht zonder audio
        guid = _text(item, "guid") or url
        description = (
            _text(item, f"{CONTENT}encoded")
            or _text(item, "description")
            or _text(item, f"{ITUNES}summary")
        )
        feed.episodes.append(
            Episode(
                guid=guid[:500],
                title=(_text(item, "title") or _text(item, f"{ITUNES}title"))[:500],
                audio_url=url,
                mime=(enclosure.get("type") or "")[:100] if enclosure is not None else "",
                size=_int(enclosure.get("length")) if enclosure is not None else None,
                duration_s=duration(_text(item, f"{ITUNES}duration")),
                published_at=date(_text(item, "pubDate")),
                description=plain(description),
                image=_image(item),
            )
        )
        if len(feed.episodes) >= MAX_EPISODES:
            break
    return feed


def _atom(root: ET.Element) -> Feed:
    def link(el: ET.Element, rel: str) -> ET.Element | None:
        for candidate in el.findall(f"{ATOM}link"):
            if candidate.get("rel", "alternate") == rel:
                return candidate
        return None

    alt = link(root, "alternate")
    feed = Feed(
        title=_text(root, f"{ATOM}title")[:300],
        author=_text(root.find(f"{ATOM}author"), f"{ATOM}name")[:200],
        description=plain(_text(root, f"{ATOM}subtitle")),
        image=_http(_text(root, f"{ATOM}logo") or _text(root, f"{ATOM}icon")),
        link=_http(alt.get("href", "")) if alt is not None else "",
    )
    for entry in root.findall(f"{ATOM}entry"):
        enclosure = link(entry, "enclosure")
        url = _http(enclosure.get("href", "")) if enclosure is not None else ""
        if not url or enclosure is None:
            continue
        feed.episodes.append(
            Episode(
                guid=(_text(entry, f"{ATOM}id") or url)[:500],
                title=_text(entry, f"{ATOM}title")[:500],
                audio_url=url,
                mime=(enclosure.get("type") or "")[:100],
                size=_int(enclosure.get("length")),
                duration_s=duration(_text(entry, f"{ITUNES}duration")),
                published_at=date(
                    _text(entry, f"{ATOM}published") or _text(entry, f"{ATOM}updated")
                ),
                description=plain(_text(entry, f"{ATOM}summary") or _text(entry, f"{ATOM}content")),
                image=_image(entry),
            )
        )
        if len(feed.episodes) >= MAX_EPISODES:
            break
    return feed


def parse(text: str | bytes) -> Feed:
    """De podcast in de feed. FeedError als het geen RSS of Atom is, of geen titel heeft."""
    root = parse_xml(text)
    if root.tag == "rss":
        channel = root.find("channel")
        if channel is None:
            raise FeedError("Dit adres geeft geen podcastfeed")
        feed = _rss(channel)
    elif root.tag == f"{ATOM}feed":
        feed = _atom(root)
    else:
        raise FeedError("Dit adres geeft geen podcastfeed")
    if not feed.title and not feed.episodes:
        raise FeedError("Dit adres geeft geen podcastfeed")
    if not feed.title:
        feed.title = "Podcast"
    return feed


def opml(text: str | bytes) -> list[tuple[str, str]]:
    """De feeds in een OPML-lijst (export van een andere podcast-app): (adres, titel)."""
    root = parse_xml(text)
    if root.tag != "opml":
        raise FeedError("Dit is geen OPML-bestand")
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for outline in root.iter("outline"):
        url = _http(outline.get("xmlUrl", ""))
        if url and url not in seen:
            seen.add(url)
            out.append((url, (outline.get("title") or outline.get("text") or "")[:300]))
    return out


def to_opml(feeds: list[tuple[str, str]]) -> str:
    """Een OPML-lijst met de feeds (adres, titel), voor een andere podcast-app."""
    root = ET.Element("opml", version="2.0")
    head = ET.SubElement(root, "head")
    ET.SubElement(head, "title").text = "Podcasts"
    body = ET.SubElement(root, "body")
    for url, title in feeds:
        ET.SubElement(body, "outline", type="rss", text=title, title=title, xmlUrl=url)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
