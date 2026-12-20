"""TV mode (phase 11, step 9): /tv?app=webos turns it on for this device, the arrow keys move the
focus (tv.ts, its own chunk since 20/12) and /tv?uit=1 turns it off again."""

from __future__ import annotations

from playwright.sync_api import expect

ACTIVE = "() => document.activeElement && document.activeElement !== document.body"
CHUNK = (
    "() => performance.getEntriesByType('resource').some((r) => /\\/tv-[\\w-]+\\.js$/.test(r.name))"
)
TV_CLASS = "() => document.documentElement.classList.contains('tv')"


def test_tv_stand_aan_pijltjes_en_weer_uit(server, user_factory, browsers) -> None:
    kim = user_factory(name="Kim Tv")
    page = browsers.context_as(kim).new_page()
    page.goto("/tv?app=webos")
    expect(page).to_have_url(f"{server.url}/media")
    assert page.evaluate(TV_CLASS)
    # The chunk with the keys loads after start: arrow down gives an element focus
    page.wait_for_function(CHUNK)
    page.keyboard.press("ArrowDown")
    page.wait_for_function(ACTIVE)
    # Remembered on this device
    page.goto("/")
    assert page.evaluate(TV_CLASS)
    page.goto("/tv?uit=1")
    expect(page).to_have_url(f"{server.url}/")
    page.reload()
    assert not page.evaluate(TV_CLASS)
