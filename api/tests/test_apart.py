"""Work in a separate process (app/apart.py): limits, errors and a bare environment."""

import os
import re
import time

import pytest

from app import apart, scraper_work
from app import scraper_css as css
from app import scraper_extract as sx
from app import websites_text as wt

pytestmark = pytest.mark.anyio
HERE = "tests.apart_jobs"
SLOW = "(a|a)*b"  # no nesting to recognise, still exponential


@pytest.fixture(autouse=True)
def jobs(monkeypatch):
    """The process finds the test functions too."""
    monkeypatch.setattr(apart, "CODE_ROOT", os.getcwd())


async def test_answer_and_refusal():
    assert await apart.call(f"{HERE}:double", {"n": 4}) == {"n": 8}
    with pytest.raises(apart.Refused) as e:
        await apart.call(f"{HERE}:refuse", "x")
    assert (e.value.code, e.value.about) == ("nope", "x")


async def test_limits_and_crash():
    for job, extra in (("spin", {"cpu_s": 1}), ("sleep", {"wall_s": 0.5}), ("eat", {})):
        with pytest.raises(apart.TooSlow):
            await apart.call(f"{HERE}:{job}", **{"memory_mb": 256, **extra})
    with pytest.raises(apart.Failed) as e:
        await apart.call(f"{HERE}:crash")
    assert not isinstance(e.value, apart.TooSlow)


async def test_no_settings_or_secrets(monkeypatch):
    monkeypatch.setenv("PLATFORM_SECRET", "geheim")
    assert await apart.call(f"{HERE}:env") == ["HOME", "LANG", "PATH"]


async def test_slow_regex_stops(monkeypatch):
    monkeypatch.setattr(scraper_work, "CPU_S", 1)
    spec = sx.make_spec("html", "", [{"name": "t", "selector": "p", "regex": SLOW}])
    page = f"<p>{'a' * 60}c</p>"
    start = time.monotonic()
    with pytest.raises(sx.SpecError) as e:
        await scraper_work.extract(page, "https://x.test/", spec)
    assert e.value.code == "too_slow" and time.monotonic() - start < 10


def test_nested_has_is_counted(monkeypatch):
    monkeypatch.setattr(css, "MAX_STEPS", 50_000)
    root = wt.parse_html("<div>" * 60 + "<p>x</p>" + "</div>" * 60)
    assert css.select(root, "div:has(p)")
    with pytest.raises(css.SelectorSlow):
        css.select(root, "div:has(div:has(div:has(div:has(div:has(b)))))")


def test_only_the_process_runs_user_patterns():
    """The API itself only checks patterns; running them goes through app/scraper_work.py."""
    for name in ("app/scraper.py", "app/routers/webscraper.py", "app/websites.py",
                 "app/routers/websites.py"):  # fmt: skip
        text = open(name).read()
        assert not re.search(r"\b(?:sx\.(?:extract|detail|suggest)|sm\.process|wt\.(?:to_text|"
                             r"select|parse_html))\(", text), name  # fmt: skip
