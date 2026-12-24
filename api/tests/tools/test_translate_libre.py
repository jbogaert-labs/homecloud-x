"""The LibreTranslate API for other apps (plugin vertaal-api), HTML in the own engine, and arm64."""

from __future__ import annotations

import platform
import time

import pytest

from app import plugins
from app.translate import local, markup
from tests.test_chromium import rt  # noqa: F401
from tests.tools.test_translate_local import _model, _runtime

pytestmark = pytest.mark.anyio

BASE = "/api/v1/tools/libretranslate"


@pytest.fixture
async def key(client, admin, settings, rt, monkeypatch):  # noqa: F811
    headers, _ = admin
    from app.routers import translate_libre

    translate_libre._languages.clear()
    translate_libre.limiter.reset()
    r = await client.post("/api/v1/admin/plugins/vertaal-api/enable", headers=headers)
    assert r.status_code == 200, r.text
    real = plugins.on
    monkeypatch.setattr(plugins, "on", lambda pid: pid == "vertalen-lokaal" or real(pid))
    _runtime(settings)
    for pair in local.wanted_pairs(["nl", "fr"]):
        _model(settings, *pair)
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db import get_engine
    from app.models import AppPassword, User
    from app.security import hash_token

    async with async_sessionmaker(get_engine(settings))() as s:
        user = await s.scalar(select(User))
        s.add(AppPassword(user_id=user.id, name="translate", token_hash=hash_token("geheim-1")))
        await s.commit()
    return "geheim-1"


async def test_languages_and_translate(client, key):
    r = await client.get(f"{BASE}/languages")
    assert {x["code"]: x["targets"] for x in r.json()} == {
        "en": ["fr", "nl"],
        "fr": ["en", "nl"],
        "nl": ["en", "fr"],
    }
    one = {"q": "Dit is een zin.", "source": "auto", "target": "en", "api_key": key}
    r = await client.post(f"{BASE}/translate", json=one)
    assert r.status_code == 200, r.text
    assert r.json()["translatedText"] == "[nl_en]Dit is een zin."
    assert r.json()["detectedLanguage"]["language"] == "nl"
    assert r.json()["detectedLanguage"]["confidence"] > 50
    # A form, and a list
    r = await client.post(f"{BASE}/translate", data=one | {"source": "nl"})
    assert r.json() == {"translatedText": "[nl_en]Dit is een zin."}
    r = await client.post(f"{BASE}/translate", json=one | {"q": ["een", "twee"], "source": "nl"})
    assert r.json() == {"translatedText": ["[nl_en]een", "[nl_en]twee"]}
    page = '<p class="x">Een &amp; twee <a href="/a">drie</a></p><script>var nl = "de";</script>'
    r = await client.post(
        f"{BASE}/translate", json=one | {"q": page, "source": "nl", "format": "html"}
    )
    assert r.json()["translatedText"] == (
        '<p class="x">[nl_en]Een &amp; twee <a href="/a">[nl_en]drie</a></p>'
        '<script>var nl = "de";</script>'
    )
    r = await client.post(f"{BASE}/detect", data={"q": "This is the thing", "api_key": key})
    assert r.json()[0]["language"] == "en"


async def test_refusals(client, key):
    ok = {"q": "een", "source": "nl", "target": "en", "api_key": key}
    for change, status in (
        ({"api_key": ""}, 403),
        ({"api_key": "wrong"}, 403),
        ({"api_key": 5}, 403),
        ({"target": "de"}, 400),
        ({"source": "xx"}, 400),
        ({"target": ["en"]}, 400),
        ({"q": None}, 400),
        ({"q": [1]}, 400),
        ({"q": "a" * 20_001}, 400),
        ({"q": ["a"] * 501}, 400),
        ({"format": "pdf"}, 400),
    ):
        r = await client.post(f"{BASE}/translate", json=ok | change)
        assert (r.status_code, list(r.json())) == (status, ["error"]), change
    for body in (b"", b"[]", b"{", b"\xff"):
        assert (await client.post(f"{BASE}/translate", content=body)).status_code == 400
    r = await client.post(f"{BASE}/translate", data=ok, files={"file": b"x"})
    assert r.status_code == 400


async def test_password_and_session_do_not_work(client, admin, key):
    headers, _ = admin
    r = await client.post(f"{BASE}/translate", json={"q": "een", "target": "en"}, headers=headers)
    assert r.status_code == 403


async def test_off_means_no_routes(client, admin, rt):  # noqa: F811
    assert (await client.get(f"{BASE}/languages")).status_code in (404, 405)


def test_markup():
    for page in ("", "gewoon", "a < b", "<!-- x", "<p>a</p> <b>b", "<pre>x", "<STYLE>a{}</style>b"):
        parts = markup.split(page)
        want = page.replace("a < b", "a &lt; b")
        assert markup.join_all([parts], list(parts.texts)) == [want]
    assert markup.split("<code>x</code><p>y</p>").texts == ("y",)


async def test_arm64(settings, monkeypatch):
    old = local.runtime_dir(settings)
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    assert local.runtime_dir(settings) != old
    assert all("aarch64" in url for url, _ in local.WHEELS[("cp312", "aarch64")])
    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    assert local.wheels() is None


async def test_html_that_never_closes_is_read_once():
    start = time.monotonic()
    for piece in ("<!", "<!--", "<script", "<b "):
        markup.split(piece * 100_000)
    assert time.monotonic() - start < 5
    assert markup.split("a <b>c</b> d <b").texts == ("a ", "c", " d ")
