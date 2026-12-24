"""Reading a long text takes time in proportion to its length. The limit is wide, for a slow
runner."""

from __future__ import annotations

import multiprocessing
import re

import pytest

from app.iptv import m3u
from app.media import music
from app.opnsense import client as opnsense
from app.podcasts import rss
from app.striptags import strip_tags
from app.taken import overnemen
from app.thuis import recepten
from app.translate import files

LIMIT_S = 20
MB = 1_000_000


def _recipe(page: str) -> None:
    try:
        recepten.parse(page)
    except recepten.NoRecipe:
        pass


CASES = {
    "artist with spaces": lambda: music.lead_key("a" + " " * MB + "b"),
    "artist with guests": lambda: music.without_guests("feat " * (MB // 5) + "\nx"),
    "playlist values": lambda: m3u._attributes('a="' * (MB // 3) + '="' * (MB // 2)),
    "playlist header": lambda: m3u.parse(
        "#EXTM3U " + "a" * MB + "\n#EXTINF:-1,x\nhttp://tv.example/1"
    ),
    "playlist channel": lambda: m3u.parse(
        "#EXTM3U\n#EXTINF:-1 " + "a" * MB + ",x\nhttp://tv.example/1"
    ),
    "task note": lambda: overnemen._text({"content": "<" * MB, "contentType": "html"}),
    "episode description": lambda: rss.plain("<" * MB),
    "recipe text": lambda: recepten._text("<" * MB),
    "recipe duration": lambda: recepten._minutes("P" + "1" * MB),
    "firewall message": lambda: opnsense._plain("<" * MB),
    "odt tags": lambda: files._odt_text(b"<" * MB),
    "odt spaces": lambda: files._odt_text(b"<text:s " * (MB // 8)),
    "docx open texts": lambda: list(files._W_T.finditer(b"<w:t>" * (MB // 5))),
    "docx open tags": lambda: list(files._W_T.finditer(b"<w:t " * (MB // 5))),
    "open script tags": lambda: _recipe("<script " * (MB // 8)),
    "script tags without an end": lambda: _recipe(
        '<script type="application/ld+json">' * (MB // 35)
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_long_text_is_not_slow(name):
    # In a process of its own: a regular expression holds the GIL and cannot be interrupted
    p = multiprocessing.get_context("fork").Process(target=CASES[name])
    p.start()
    p.join(LIMIT_S)
    slow = p.is_alive()
    if slow:
        p.kill()
        p.join()
    assert not slow, f"{name}: not done after {LIMIT_S} s"
    assert p.exitcode == 0


@pytest.mark.parametrize(
    "text",
    [
        "",
        "a",
        "<b>a</b>",
        "a < b",
        "<>",
        "<<b>x",
        "a<b",
        "1 < 2 <i>and</i> 3 < 4",
        "<a\nb>c<d",
        "a>b",
    ],
)
def test_strip_tags_gives_what_the_plain_pattern_gives(text):
    for by in ("", "\n"):
        assert strip_tags(text, by) == re.sub(r"<[^>]+>", by, text)


def test_guests_and_credits_are_still_recognised():
    assert music.without_guests("A (feat. B)") == "A"
    assert music.without_guests("A  B ft. C") == "A B"
    assert music.without_guests("feat. X") == "feat. X"
    assert music.lead_key("Simon  &  Garfunkel") == "simon"


def test_a_playlist_keeps_its_attributes():
    found = m3u.parse(
        '#EXTM3U x-tvg-url="https://guide.example/g.xml"\n'
        '#EXTINF:-1 tvg-id="a"group-title="G" tvg-name="",N\nhttp://tv.example/1'
    )
    assert found.guide_url == "https://guide.example/g.xml"
    assert (found.entries[0].tvg_id, found.entries[0].group) == ("a", "G")


def test_a_recipe_is_found_behind_other_scripts():
    page = (
        "<script>let a = 1 < 2;</script>"
        "<SCRIPT async type='application/LD+JSON' id=x>no json</script>"
        '<script type="application/ld+json">{"@type": "Recipe", "name": "<b>Soup</b>",'
        ' "totalTime": "PT1H30M", "recipeIngredient": ["water"]}</SCRIPT>'
    )
    assert recepten.parse(page)["title"] == "Soup"
