"""Een foute sleutel of handtekening krijgt overal hetzelfde antwoord."""

from __future__ import annotations

import uuid

import pytest

from app import setupcode
from app import webauthn as wa
from app.iptv import logos
from app.main import app
from app.media import viewer
from app.models import ScrapeJob
from app.plugins import catalog, runtime
from app.youtube import helper
from tests.factories import maker, user_by_email

pytestmark = pytest.mark.anyio
BAD = "é" * 8
ID = uuid.UUID(int=1)
PLUGINS = ("boeken", "overdracht", "podcasts", "webscraper")


@pytest.fixture
def mounted(settings):
    r = runtime.Runtime(app, settings)
    for p in catalog.PLUGINS:
        if p.id in PLUGINS:
            r._mount(p)
    yield
    for plugin_id in list(r.routes):
        r._unmount(plugin_id)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", f"/api/v1/podcasts/covers/{ID}/{BAD}"),
        ("GET", f"/api/v1/boeken/ol/b/12.webp?sig={BAD}"),
        ("GET", f"/api/v1/iptv/logo/{ID.hex}?sig={BAD}"),
        ("DELETE", f"/api/v1/overdracht/curl/{ID}/{BAD}"),
    ],
    ids=["podcasts", "boeken", "iptv", "overdracht"],
)
async def test_signed_address(client, mounted, method, path):
    assert (await client.request(method, path)).status_code == 404


async def test_feed_address(client, admin, settings, mounted):
    async with maker(settings)() as s:
        user = await user_by_email(s, admin[1]["user"]["email"])
        s.add(ScrapeJob(id=ID, user_id=user.id, name="x", feed_key="abc"))
        await s.commit()
    r = await client.get(f"/api/v1/webscraper/feed/{ID}.json", params={"key": BAD})
    assert r.status_code == 404


async def test_health_token(client, settings):
    settings.health_token = "test-gezondheid"
    r = await client.get("/health/details", headers={"Authorization": f"Bearer {BAD}".encode()})
    assert r.status_code == 401


async def test_passkey_state(client):
    body = {"id": "eA", "client_data_json": "eA", "authenticator_data": "eA", "signature": "eA"}
    r = await client.post("/api/v1/auth/passkey/login", json={**body, "state": f"abc.{BAD}"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "passkey_invalid"
    for challenge in (BAD, "\\ud800"):
        raw = f'{{"type": "webauthn.get", "challenge": "{challenge}"}}'.encode()
        with pytest.raises(wa.WebAuthnError):
            wa.check_client_data(raw, "webauthn.get", "abc", "localhost")


async def test_other_keys(settings, monkeypatch):
    assert not logos.valid(settings, ID.hex, BAD)
    assert viewer.pick(settings, ID, {}, f"{viewer.MAIN}.{BAD}").profile == viewer.MAIN
    monkeypatch.setenv("YOUTUBE_KEY", "sleutel")
    assert helper._refused(BAD).status_code == 401
    settings.setup_code = "ABCD-1234"
    async with maker(settings)() as s:
        assert not await setupcode.check(s, settings, BAD)
        assert await setupcode.check(s, settings, "abcd 1234")
