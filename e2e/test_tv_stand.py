"""De tv-stand (fase 11, stap 9): /tv?app=webos zet hem aan op dit toestel, de pijltjes verplaatsen
de focus (tv.ts, een eigen chunk sinds 20/12) en /tv?uit=1 zet hem weer uit."""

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
    # Het chunk met de toetsen laadt na de start: de pijl naar beneden geeft een element focus
    page.wait_for_function(CHUNK)
    page.keyboard.press("ArrowDown")
    page.wait_for_function(ACTIVE)
    # Onthouden op dit toestel
    page.goto("/")
    assert page.evaluate(TV_CLASS)
    page.goto("/tv?uit=1")
    expect(page).to_have_url(f"{server.url}/")
    page.reload()
    assert not page.evaluate(TV_CLASS)
