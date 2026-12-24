"""Een bewaard geheim gaat niet vanzelf mee naar een andere server (errors.secret_again)."""

import pytest

from app import mail, plugins
from app.plugins import catalog
from tests.factories import code_of, maker
from tests.test_nas_sftp import rt  # noqa: F401

pytestmark = pytest.mark.anyio
PLUGINS = "/api/v1/admin/plugins"
# Geheimen die niet naar een ingesteld adres gaan: een vaste dienst, of alleen hier gebruikt
FIXED = {
    ("muziekherkenning", "audd_token"),
    ("muziekherkenning", "acoustid_key"),
    ("muziekherkenning", "listenbrainz_token"),
    ("ondertitelbronnen", "subdl_key"),
    ("vaultx", "token"),
    ("weer", "sleutel"),
    ("gesprekken", "turn_secret"),
}


def test_elk_geheim_zegt_waar_het_heen_gaat():
    for p in catalog.by_id().values():
        keys = {o.key for o in p.options}
        for o in p.options:
            assert set(o.goes_to) <= keys, (p.id, o.key)
            if o.kind == "secret":
                assert bool(o.goes_to) != ((p.id, o.key) in FIXED), (p.id, o.key)


async def test_plugin(client, admin, rt, settings):  # noqa: F811
    headers, _ = admin
    await client.post(f"{PLUGINS}/camera/enable", headers=headers)

    async def put(**values):
        r = await client.put(f"{PLUGINS}/camera/options", json={"values": values}, headers=headers)
        return r.status_code, None if r.is_success else code_of(r)

    assert await put(recorder_url="http://10.0.0.5:8100", token="t1") == (200, None)
    assert await put(recorder_url="http://10.0.0.5:8100") == (200, None)
    assert await put(recorder_url="http://10.0.0.6:8100") == (422, "secret_again")
    assert await put(recorder_url="http://10.0.0.6:8100", token="t2") == (200, None)
    # Het adres leegmaken mag altijd; het geheim is dan ook weg
    assert await put(recorder_url="") == (200, None)
    async with maker(settings)() as session:
        saved = (await plugins.read(session, fresh=True))["camera"]["options"]
    assert not saved.get("token")


async def test_mail(client, admin, rt, monkeypatch):  # noqa: F811
    headers, _ = admin
    await client.post(f"{PLUGINS}/mail/enable", headers=headers)
    monkeypatch.setattr(mail, "folders", lambda a: [])
    body = {"email": "a@example.com", "imap_host": "imap.example.com", "username": "a",
            "smtp_host": "smtp.example.com", "password": "p"}  # fmt: skip
    api = "/api/v1/mail/accounts"
    r = await client.post(api, json=body, headers=headers)
    assert r.status_code == 201, r.text
    url = f"{api}/{r.json()['id']}"
    del body["password"]
    r = await client.put(url, json={**body, "name": "x"}, headers=headers)
    assert r.status_code == 200, r.text
    r = await client.put(url, json={**body, "smtp_host": "smtp.example.net"}, headers=headers)
    assert r.status_code == 422 and code_of(r) == "secret_again"


async def test_extern(client, admin, rt):  # noqa: F811
    headers, _ = admin
    await client.post(f"{PLUGINS}/extern/enable", headers=headers)
    api = "/api/v1/extern/connections"
    body = {"name": "x", "kind": "sftp", "host": "10.0.0.5", "username": "a", "password": "p"}
    r = await client.post(f"{api}?test=false", json=body, headers=headers)
    assert r.status_code == 201, r.text
    url = f"{api}/{r.json()['id']}"
    del body["password"]
    assert (await client.put(url, json=body, headers=headers)).status_code == 200
    moved = {**body, "host": "10.0.0.6"}
    r = await client.put(url, json=moved, headers=headers)
    assert r.status_code == 422 and code_of(r) == "secret_again"
    test = {**moved, "id": url.rsplit("/", 1)[1]}
    r = await client.post("/api/v1/extern/test", json=test, headers=headers)
    assert r.status_code == 422 and code_of(r) == "secret_again"
    r = await client.put(url, json={**moved, "clear_password": True}, headers=headers)
    assert r.status_code == 200 and r.json()["has_password"] is False
