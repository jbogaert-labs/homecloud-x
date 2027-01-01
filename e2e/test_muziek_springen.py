"""Seeking in the music player: releasing the time bar plays on from the chosen place.

The browser keeps only part of a track ready (Chromium: 12 MB of audio). A jump beyond that loads
the track again and then seeks. The tracks here are noise, which FLAC cannot make smaller, so a
track of three minutes does not fit: 50 % and 90 % are not loaded yet when the bar is released.

- with the mouse, a finger (CDP touch events) and the keyboard;
- the first time (audio.mp4 is being made) and from the cache;
- while playing, while paused, and while the session of the track is still being requested.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import expect

from media_harness import open_app, wait_playing
from test_media_m3 import upload_bytes

LENGTH_S = 180
SCAN_S = 60.0
AUDIO = "audio.music-audio"
BAR = "section.music-bar"
SEEK = f'{BAR} [data-music="seek"]'
# The bar counts in whole seconds, and the track plays on while the test looks
EARLY_S = 1.5
LATE_S = 8.0

pytestmark = pytest.mark.media


def noise(path: Path, title: str, album: str, seed: int, codec: tuple[str, ...]) -> bytes:
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"anoisesrc=d={LENGTH_S}:c=white:seed={seed}:r=44100:a=0.1",
            "-ac", "2", "-metadata", f"title={title}", "-metadata", f"album={album}",
            "-metadata", "artist=Ruis", *codec, str(path),
        ],
        check=True, timeout=60,
    )  # fmt: skip
    return path.read_bytes()


@pytest.fixture(scope="module")
def noise_albums(media_app: Any, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A music library with one long track per album, so that every test has its own first time."""
    media_app.ensure_running()
    owner = media_app.user()
    root = media_app.folder(owner, "Muziek")
    work = tmp_path_factory.mktemp("noise")
    flac = ("-c:a", "flac", "-compression_level", "0")
    opus = ("-c:a", "libopus", "-b:a", "96k")
    albums = {
        "Muis": ("flac", flac), "Opus": ("opus", opus), "Vinger": ("flac", flac),
        "Toetsen": ("flac", flac), "Pauze": ("flac", flac), "Wachten": ("flac", flac),
    }  # fmt: skip
    for seed, (album, (ext, codec)) in enumerate(albums.items(), 1):
        data = noise(work / f"{album}.{ext}", album, album, seed, codec)
        folder = media_app.folder(owner, album, parent=root)
        upload_bytes(media_app, owner, folder, f"01.{ext}", data)
    library = media_app.server.call(
        owner, "POST", "/api/v1/media/libraries", json={"root_id": root, "kind": "music"},
        expect=201,
    ).json()  # fmt: skip
    url = f"/api/v1/media/libraries/{library['id']}/albums"
    end = time.monotonic() + SCAN_S
    while True:
        found = media_app.server.call(owner, "GET", url, expect=200).json()["items"]
        ids = {a["title"]: a["id"] for a in found if a["track_count"] == 1}
        if ids.keys() >= albums.keys():
            return {"owner": owner, "ids": ids}
        assert time.monotonic() < end, f"after {SCAN_S} s: {found}"
        time.sleep(0.25)


def start(media_browsers: Any, albums: dict[str, Any], album: str, **context: Any) -> Any:
    """The page of this album, with its track playing."""
    page = media_browsers.context_as(albums["owner"], **context).new_page()
    open_app(page)
    page.goto(f"/muziek/album/{albums['ids'][album]}")
    page.locator("[data-play-album]").click()
    wait_playing(page, 0.3, AUDIO)
    return page


def point(page: Any, part: float) -> tuple[float, float]:
    """Where the thumb is at this part of the track (0 to 1)."""
    box = page.locator(SEEK).bounding_box()
    thumb = 16
    x = box["x"] + thumb / 2 + part * (box["width"] - thumb)
    return x, box["y"] + box["height"] / 2


def now(page: Any) -> float:
    """The part of the track the bar is at."""
    return float(page.eval_on_selector(SEEK, "(e) => e.value / e.max"))


def drag_mouse(page: Any, to: float, *, drop: float = 0) -> None:
    """Drags the thumb to this part; drop: released this many pixels above the bar."""
    page.mouse.move(*point(page, now(page)))
    page.mouse.down()
    x, y = point(page, to)
    page.mouse.move(x, y, steps=8)
    if drop:
        page.mouse.move(x, y - drop, steps=3)
    page.mouse.up()


def drag_finger(page: Any, to: float) -> None:
    cdp = page.context.new_cdp_session(page)

    def touch(kind: str, *at: float) -> None:
        points = [{"x": at[0], "y": at[1]}] if at else []
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    (x0, y), (x1, _) = point(page, now(page)), point(page, to)
    touch("touchStart", x0, y)
    for k in range(1, 9):
        touch("touchMove", x0 + (x1 - x0) * k / 8, y)
    touch("touchEnd")


def expect_at(page: Any, part: float, *, paused: bool = False) -> None:
    """The element and the bar reach this part of the track, and it plays on from there (or stays
    there while paused)."""
    target = part * LENGTH_S
    page.wait_for_function(
        """([audio, seek, from, to, paused]) => {
          const a = document.querySelector(audio), s = document.querySelector(seek);
          const inside = (t) => t >= from && t <= to;
          return a && a.paused === paused && !a.seeking && a.readyState >= 2
            && inside(a.currentTime) && inside(Number(s.value)); }""",
        arg=[AUDIO, SEEK, target - EARLY_S - LENGTH_S * 0.01, target + LATE_S, paused],
    )
    before = page.eval_on_selector(AUDIO, "(a) => a.currentTime")
    if paused:
        page.wait_for_timeout(500)
        assert page.eval_on_selector(AUDIO, "(a) => a.currentTime") == before
    else:
        wait_playing(page, before + 0.5, AUDIO)


def test_slepen_met_de_muis(media, media_browsers, ffmpeg_count, noise_albums):
    page = start(media_browsers, noise_albums, "Muis")
    for part in (0.5, 0.9, 0.2):
        drag_mouse(page, part)
        expect_at(page, part)
    # Released next to the bar: the place still counts
    drag_mouse(page, 0.7, drop=150)
    expect_at(page, 0.7)
    # From the cache: a new page asks for a file that is ready
    page.reload()
    page.locator("[data-play-album]").click()
    wait_playing(page, 0.3, AUDIO)
    drag_mouse(page, 0.9)
    expect_at(page, 0.9)


def test_slepen_in_een_nummer_dat_flac_wordt(media, media_browsers, ffmpeg_count, noise_albums):
    page = start(media_browsers, noise_albums, "Opus")
    for part in (0.9, 0.5):
        drag_mouse(page, part)
        expect_at(page, part)


def test_slepen_met_een_vinger(media, media_browsers, ffmpeg_count, noise_albums):
    page = start(
        media_browsers, noise_albums, "Vinger",
        viewport={"width": 412, "height": 915}, has_touch=True, is_mobile=True,
    )  # fmt: skip
    for part in (0.8, 0.5):
        drag_finger(page, part)
        expect_at(page, part)


def test_springen_met_het_toetsenbord(media, media_browsers, ffmpeg_count, noise_albums):
    page = start(media_browsers, noise_albums, "Toetsen")
    page.locator(SEEK).focus()
    # Six steps of ten per cent in a row: each one goes on from the one before it
    for _ in range(6):
        page.keyboard.press("PageUp")
    expect_at(page, 0.6)
    page.keyboard.press("Home")
    expect_at(page, 0)


def test_slepen_op_pauze(media, media_browsers, ffmpeg_count, noise_albums):
    page = start(media_browsers, noise_albums, "Pauze")
    page.locator(f'{BAR} [data-music="toggle"]').click()
    expect(page.locator(f'{BAR} [data-music="toggle"]')).to_have_accessible_name("Afspelen")
    drag_mouse(page, 0.8)
    expect_at(page, 0.8, paused=True)
    page.locator(f'{BAR} [data-music="toggle"]').click()
    expect_at(page, 0.8)


def test_slepen_terwijl_het_nummer_nog_laadt(media, media_browsers, ffmpeg_count, noise_albums):
    page = media_browsers.context_as(noise_albums["owner"]).new_page()
    held: list[Callable[[], None]] = []
    page.route("**/api/v1/media/*/play", lambda route: held.append(route.continue_))
    open_app(page)
    page.goto(f"/muziek/album/{noise_albums['ids']['Wachten']}")
    page.locator("[data-play-album]").click()
    expect(page.locator(SEEK)).to_be_enabled()
    drag_mouse(page, 0.6)
    end = time.monotonic() + 10
    while not held and time.monotonic() < end:
        page.wait_for_timeout(50)
    assert len(held) == 1
    held[0]()
    expect_at(page, 0.6)
