"""Een link van een muziek- of videodienst als ingebedde speler (plugin streaming,
docs/streaming.md): de officiële spelers die de diensten zelf maken om in te bedden.

`player(link)` → Player (dienst, soort, het adres van de speler en een hoogte), of None als de
link geen ondersteunde vorm heeft. Alleen de id's uit de link komen in het adres van de speler,
gecontroleerd met een strikt patroon; de rest van de link (bv. ?si= van Spotify) valt weg.
Korte links (spotify.link, link.deezer.com, on.soundcloud.com, ...) wijzen pas na een redirect
naar iets: die kent de server niet, de web-app vraagt dan de gewone link.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlsplit

PLAYER_ORIGINS = (
    "https://open.spotify.com",
    "https://embed.music.apple.com",
    "https://widget.deezer.com",
    "https://w.soundcloud.com",
    "https://embed.tidal.com",
    # YouTube (www.youtube-nocookie.com) staat al in de vaste CSP (de YouTube-tab van Muziek)
)

_ID = re.compile(r"^[A-Za-z0-9]{6,40}$")
_NUM = re.compile(r"^\d{1,15}$")
_SLUG = re.compile(r"^[A-Za-z0-9._~%-]{1,200}$")
_YT_VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YT_LIST = re.compile(r"^[A-Za-z0-9_-]{10,64}$")
_COUNTRY = re.compile(r"^[a-z]{2}$")
_LOCALE = re.compile(r"^(intl-)?[a-z]{2}(-[a-zA-Z]{2})?$")
MAX_LINK = 2000

SHORT_HOSTS = {
    "spotify.link",
    "link.deezer.com",
    "deezer.page.link",
    "on.soundcloud.com",
    "tidal.link",
}


@dataclass(frozen=True)
class Player:
    service: str
    # track, album, playlist, artist, episode, show, video, profile
    kind: str
    url: str
    height: int
    # Video in 16:9 (YouTube, Tidal-video): de web-app schaalt de hoogte mee met de breedte
    video: bool = False


def _parts(link: str) -> tuple[str, list[str], dict[str, list[str]]] | None:
    link = link.strip()
    if not link or len(link) > MAX_LINK:
        return None
    if "://" not in link:
        link = "https://" + link
    try:
        u = urlsplit(link)
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or u.username or u.password:
        return None
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    path = [p for p in u.path.split("/") if p]
    return host, path, parse_qs(u.query)


def _spotify_uri(link: str) -> Player | None:
    # spotify:track:<id> (wat "Kopiëren als Spotify-URI" geeft)
    parts = link.strip().split(":")
    if len(parts) == 3 and parts[0] == "spotify":
        return _spotify([parts[1], parts[2]])
    return None


def _spotify(path: list[str]) -> Player | None:
    if path and _LOCALE.match(path[0]) and len(path) > 2:
        path = path[1:]
    if path[:1] == ["embed"]:
        path = path[1:]
    if len(path) < 2 or not _ID.match(path[1]):
        return None
    kind = path[0]
    if kind not in ("track", "album", "playlist", "artist", "episode", "show"):
        return None
    height = 152 if kind in ("track", "episode") else 352
    return Player("spotify", kind, f"https://open.spotify.com/embed/{kind}/{path[1]}", height)


def _apple(path: list[str], query: dict[str, list[str]]) -> Player | None:
    # music.apple.com/<land>/<soort>/<naam>/<id>[?i=<nummer>]
    if len(path) < 3 or not _COUNTRY.match(path[0]):
        return None
    kind = path[1]
    if kind not in ("album", "playlist", "song", "station"):
        return None
    rest = path[2:]
    if not rest or not all(_SLUG.match(p) for p in rest) or len(rest) > 2:
        return None
    url = "https://embed.music.apple.com/" + "/".join([path[0], kind, *rest])
    track = (query.get("i") or [""])[0]
    if track and _NUM.match(track):
        url += f"?i={track}"
    single = kind == "song" or bool(track and _NUM.match(track))
    return Player("applemusic", "track" if single else kind, url, 175 if single else 450)


def _deezer(path: list[str]) -> Player | None:
    if path and re.match(r"^[a-z]{2}$", path[0]):
        path = path[1:]
    if len(path) < 2 or not _NUM.match(path[1]):
        return None
    kind = path[0]
    if kind not in ("track", "album", "playlist", "artist"):
        return None
    height = 152 if kind == "track" else 380
    return Player("deezer", kind, f"https://widget.deezer.com/widget/auto/{kind}/{path[1]}", height)


def _soundcloud(path: list[str]) -> Player | None:
    if not path or not all(_SLUG.match(p) for p in path) or len(path) > 3:
        return None
    if path[0] in ("discover", "search", "you", "stream", "upload", "settings", "pages"):
        return None
    if len(path) == 1:
        kind = "profile"
    elif len(path) == 3 and path[1] == "sets":
        kind = "playlist"
    elif len(path) == 2 and path[1] not in ("sets", "tracks", "likes", "reposts", "albums"):
        kind = "track"
    else:
        return None
    page = "https://soundcloud.com/" + "/".join(path)
    url = f"https://w.soundcloud.com/player/?url={quote(page, safe='')}&visual=false"
    return Player("soundcloud", kind, url, 166 if kind == "track" else 450)


_TIDAL = {"track": "tracks", "album": "albums", "playlist": "playlists", "video": "videos"}


def _tidal(path: list[str]) -> Player | None:
    if path[:1] == ["browse"]:
        path = path[1:]
    if len(path) < 2 or path[0] not in _TIDAL:
        return None
    kind, ident = path[0], path[1]
    ok = re.match(r"^[0-9a-f-]{36}$", ident) if kind == "playlist" else _NUM.match(ident)
    if not ok:
        return None
    url = f"https://embed.tidal.com/{_TIDAL[kind]}/{ident}"
    if kind == "video":
        return Player("tidal", kind, url, 360, video=True)
    return Player("tidal", kind, url, 120 if kind == "track" else 400)


def _youtube(host: str, path: list[str], query: dict[str, list[str]]) -> Player | None:
    video = ""
    if host == "youtu.be" and path:
        video = path[0]
    elif path[:1] == ["watch"]:
        video = (query.get("v") or [""])[0]
    elif path[:1] in (["shorts"], ["embed"], ["live"]) and len(path) > 1:
        video = path[1]
    playlist = (query.get("list") or [""])[0]
    base = "https://www.youtube-nocookie.com/embed/"
    if video and _YT_VIDEO.match(video):
        url = base + video
        if playlist and _YT_LIST.match(playlist):
            url += f"?list={playlist}"
        return Player("youtube", "video", url, 360, video=True)
    if path[:1] == ["playlist"] and playlist and _YT_LIST.match(playlist):
        return Player("youtube", "playlist", f"{base}videoseries?list={playlist}", 360, video=True)
    return None


def is_short(link: str) -> bool:
    """Een korte link die pas na een redirect iets wordt (de web-app vraagt de gewone link)."""
    parts = _parts(link)
    return parts is not None and parts[0] in SHORT_HOSTS


def player(link: str) -> Player | None:
    """De ingebedde speler voor een link, of None."""
    if link.strip().startswith("spotify:"):
        return _spotify_uri(link)
    parts = _parts(link)
    if parts is None:
        return None
    host, path, query = parts
    if host == "open.spotify.com":
        return _spotify(path)
    if host in ("music.apple.com", "embed.music.apple.com"):
        return _apple(path, query)
    if host == "deezer.com":
        return _deezer(path)
    if host == "soundcloud.com":
        return _soundcloud(path)
    if host in ("tidal.com", "listen.tidal.com", "embed.tidal.com"):
        return _tidal(path)
    if host in ("youtube.com", "youtu.be", "music.youtube.com", "youtube-nocookie.com"):
        return _youtube(host, path, query)
    return None
