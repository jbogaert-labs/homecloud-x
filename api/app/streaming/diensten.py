"""De diensten van de plugin streaming (docs/streaming.md): wat het platform van elke bekende
streamingdienst weet en hoe je ze opent.

Geen enkele van de grote betaaldiensten laat zich inbedden: Netflix, Prime Video, Apple TV,
Disney+, YouTube en YouTube Music sturen `X-Frame-Options` of `frame-ancestors` die een kader op
een andere site verbieden, en hun video staat achter DRM (Widevine, PlayReady, FairPlay) die
alleen in hun eigen site of app speelt. Het platform omzeilt dat niet. Zulke diensten opent de
web-app in een eigen venster, en de Android-app (ook op Android TV) start hun eigen app.

Wat wel kan:
- de spelers die een muziekdienst zelf maakt om in te bedden (Spotify, Apple Music, Deezer,
  SoundCloud, Tidal, YouTube-video's): een link van een nummer, album, afspeellijst of artiest
  wordt een speler in de pagina (app/streaming/links.py);
- Stremio Web (web.stremio.com of een eigen container): ingebed als de site het toestaat, wat de
  server bij het openen nakijkt (app/streaming/inbedden.py), anders in een eigen venster.

Pakketnamen: de Android-app start de app van de dienst met zijn pakketnaam (`android`, op een tv
eerst `android_tv`). Staat die niet op het toestel, dan opent ze het webadres; Android geeft dat
aan de app van de dienst als die de link claimt, anders aan de browser.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app import plugins

PLUGIN = "streaming"
Kind = Literal["video", "music"]
# frame: altijd ingebed; probe: ingebed als de site het toestaat (nagekeken); window: eigen venster
Mode = Literal["frame", "probe", "window"]

DEFAULT_STREMIO = "https://web.stremio.com"


@dataclass(frozen=True)
class Dienst:
    id: str
    name: str
    kind: Kind
    web: str
    mode: Mode = "window"
    android: str = ""
    android_tv: str = ""
    # Links van deze dienst worden een ingebedde speler (app/streaming/links.py)
    embeds_links: bool = False
    note: str = ""
    note_en: str = ""


_DRM = (
    "Laat zich niet inbedden (de site verbiedt het en de video staat achter DRM): opent in een "
    "eigen venster of in de eigen app."
)
_DRM_EN = (
    "Cannot be embedded (the site forbids it and the video is DRM-protected): opens in its own "
    "window or in its own app."
)

DIENSTEN: tuple[Dienst, ...] = (
    Dienst(
        id="stremio",
        name="Stremio",
        kind="video",
        web=DEFAULT_STREMIO,
        mode="probe",
        android="com.stremio.one",
        android_tv="com.stremio.one",
        note="Stremio Web, ingebed als de site dat toestaat. Afspelen vraagt een streaming-server "
        "(de Stremio-app op je computer of een eigen container): kies hem in Stremio bij "
        "Instellingen → Streaming-server.",
        note_en="Stremio Web, embedded when the site allows it. Playback needs a streaming "
        "server (the Stremio app on your computer or your own container): pick it in Stremio "
        "under Settings → Streaming server.",
    ),
    Dienst(
        id="netflix",
        name="Netflix",
        kind="video",
        web="https://www.netflix.com/browse",
        android="com.netflix.mediaclient",
        android_tv="com.netflix.ninja",
        note=_DRM,
        note_en=_DRM_EN,
    ),
    Dienst(
        id="prime",
        name="Prime Video",
        kind="video",
        web="https://www.primevideo.com",
        android="com.amazon.avod.thirdpartyclient",
        android_tv="com.amazon.amazonvideo.livingroom",
        note=_DRM,
        note_en=_DRM_EN,
    ),
    Dienst(
        id="appletv",
        name="Apple TV",
        kind="video",
        web="https://tv.apple.com",
        android="com.apple.atve.androidtv.appletv",
        android_tv="com.apple.atve.androidtv.appletv",
        note=_DRM,
        note_en=_DRM_EN,
    ),
    Dienst(
        id="disney",
        name="Disney+",
        kind="video",
        web="https://www.disneyplus.com",
        android="com.disney.disneyplus",
        android_tv="com.disney.disneyplus",
        note=_DRM,
        note_en=_DRM_EN,
    ),
    Dienst(
        id="youtube",
        name="YouTube",
        kind="video",
        web="https://www.youtube.com",
        android="com.google.android.youtube",
        android_tv="com.google.android.youtube.tv",
        embeds_links=True,
        note="De site zelf opent in een eigen venster; een link van een video of afspeellijst "
        "wordt een speler hier.",
        note_en="The site itself opens in its own window; a link to a video or playlist becomes "
        "a player here.",
    ),
    Dienst(
        id="spotify",
        name="Spotify",
        kind="music",
        web="https://open.spotify.com",
        android="com.spotify.music",
        android_tv="com.spotify.tv.android",
        embeds_links=True,
        note="De webspeler opent in een eigen venster. Een link van een nummer, album, "
        "afspeellijst, artiest of podcast wordt een speler hier: volledige nummers als je in deze "
        "browser bij Spotify bent ingelogd, anders fragmenten van 30 seconden.",
        note_en="The web player opens in its own window. A link to a track, album, playlist, "
        "artist or podcast becomes a player here: full tracks when you are logged in to Spotify "
        "in this browser, otherwise 30-second previews.",
    ),
    Dienst(
        id="applemusic",
        name="Apple Music",
        kind="music",
        web="https://music.apple.com",
        android="com.apple.android.music",
        embeds_links=True,
        note="De webspeler opent in een eigen venster. Een link van een nummer, album of "
        "afspeellijst wordt een speler hier: volledig als je in deze browser bij Apple Music bent "
        "ingelogd, anders fragmenten.",
        note_en="The web player opens in its own window. A link to a song, album or playlist "
        "becomes a player here: full when you are signed in to Apple Music in this browser, "
        "otherwise previews.",
    ),
    Dienst(
        id="deezer",
        name="Deezer",
        kind="music",
        web="https://www.deezer.com",
        android="deezer.android.app",
        android_tv="deezer.android.tv",
        embeds_links=True,
        note="Een link van een nummer, album, afspeellijst of artiest wordt een speler hier "
        "(volledig als je in deze browser bij Deezer bent ingelogd).",
        note_en="A link to a track, album, playlist or artist becomes a player here (full when "
        "you are logged in to Deezer in this browser).",
    ),
    Dienst(
        id="soundcloud",
        name="SoundCloud",
        kind="music",
        web="https://soundcloud.com",
        android="com.soundcloud.android",
        embeds_links=True,
        note="Een link van een nummer, afspeellijst of profiel wordt een speler hier.",
        note_en="A link to a track, playlist or profile becomes a player here.",
    ),
    Dienst(
        id="tidal",
        name="Tidal",
        kind="music",
        web="https://listen.tidal.com",
        android="com.aspiro.tidal",
        android_tv="com.aspiro.tidal",
        embeds_links=True,
        note="Een link van een nummer, album, afspeellijst of video wordt een speler hier "
        "(volledig als je in deze browser bij Tidal bent ingelogd).",
        note_en="A link to a track, album, playlist or video becomes a player here (full when "
        "you are logged in to Tidal in this browser).",
    ),
    Dienst(
        id="ytmusic",
        name="YouTube Music",
        kind="music",
        web="https://music.youtube.com",
        android="com.google.android.apps.youtube.music",
        note=_DRM,
        note_en=_DRM_EN,
    ),
)

BY_ID = {d.id: d for d in DIENSTEN}
MAX_CUSTOM = 20
_PACKAGE_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._")


def stremio_url(state: dict[str, dict[str, Any]]) -> str:
    """Het adres van Stremio Web: de optie, of web.stremio.com."""
    url = str(plugins.options_of(state, PLUGIN).get("stremio_url") or "").strip().rstrip("/")
    return url if plugins.origin_of(url) else DEFAULT_STREMIO


def chosen(state: dict[str, dict[str, Any]]) -> list[str]:
    """De ids van de diensten die de beheerder toont (optie `diensten`, leeg: alle)."""
    raw = str(plugins.options_of(state, PLUGIN).get("diensten") or "")
    wanted = [p.strip().lower() for p in raw.replace(";", ",").split(",") if p.strip()]
    known = [i for i in wanted if i in BY_ID]
    return known or [d.id for d in DIENSTEN]


def _package(value: str) -> str:
    value = value.strip()
    if not value or "." not in value or len(value) > 120 or not set(value) <= _PACKAGE_OK:
        return ""
    return value


def custom(state: dict[str, dict[str, Any]]) -> list[Dienst]:
    """Eigen diensten (optie `eigen`): `Naam|https://adres|android.pakket` per dienst, gescheiden
    door een puntkomma of een nieuwe regel; het pakket mag weg. Een eigen dienst opent in een
    eigen venster, tenzij de server bij het openen ziet dat de site inbedden toestaat."""
    raw = str(plugins.options_of(state, PLUGIN).get("eigen") or "")
    found: list[Dienst] = []
    for n, entry in enumerate(raw.replace("\n", ";").split(";")):
        parts = [p.strip() for p in entry.split("|")]
        if len(parts) < 2 or not parts[0] or not plugins.origin_of(parts[1]):
            continue
        package = _package(parts[2]) if len(parts) > 2 else ""
        found.append(
            Dienst(
                id=f"eigen-{n}",
                name=parts[0][:40],
                kind="video",
                web=parts[1],
                mode="probe",
                android=package,
                android_tv=package,
            )
        )
        if len(found) >= MAX_CUSTOM:
            break
    return found


def shown(state: dict[str, dict[str, Any]]) -> list[Dienst]:
    """De diensten op de pagina, in volgorde: de gekozen bekende, dan de eigen. Stremio krijgt
    het adres uit de opties."""
    out: list[Dienst] = []
    for i in chosen(state):
        d = BY_ID[i]
        if d.id == "stremio":
            d = Dienst(**{**d.__dict__, "web": stremio_url(state)})
        out.append(d)
    return out + custom(state)


def frame_origins(state: dict[str, dict[str, Any]]) -> list[str]:
    """Wat de web-app mag inbedden zolang de plugin aan staat (frame-src van de CSP,
    plugins.frame_sources): de spelers van de muziekdiensten, Stremio Web en de eigen diensten.
    Of een site het zelf toestaat, kijkt de server per keer na (inbedden.allows)."""
    from app.streaming import links

    found = list(links.PLAYER_ORIGINS)
    sites = [stremio_url(state)] if "stremio" in chosen(state) else []
    for web in [*sites, *(d.web for d in custom(state))]:
        origin = plugins.origin_of(web)
        if origin and origin not in found:
            found.append(origin)
    return found
