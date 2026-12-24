"""External storage and Mail let a user name a server (security review MP-06). Only an admin
may name one in the own network or use NFS; others get public servers, and the admin's relay
only with their own address."""

from __future__ import annotations

import pytest

from app.main import app
from app.plugins import runtime
from tests.factories import code_of, create_user, maker
from tests.test_photos import login

pytestmark = pytest.mark.anyio


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
async def bob(client, settings):
    async with maker(settings)() as session:
        await create_user(session, "bob@example.nl", display_name="Bob")
        await session.commit()
    return await login(client, "bob@example.nl")


def connection(**kw):
    return {"kind": "sftp", "host": "127.0.0.1", "port": 22, "username": "u", "password": "p", **kw}


@pytest.mark.parametrize("host", ["127.0.0.1", "192.168.1.20", "10.0.0.5", "169.254.169.254"])
async def test_a_user_cannot_connect_to_the_own_network(client, rt, bob, host):
    for path in ("/api/v1/extern/test", "/api/v1/extern/connections?test=false"):
        r = await client.post(path, json=connection(host=host), headers=bob)
        assert r.status_code == 403 and code_of(r) == "extern_private", r.text
    r = await client.post(
        "/api/v1/extern/shares", json=connection(kind="smb", host=host, port=445), headers=bob
    )
    assert r.status_code == 403 and code_of(r) == "extern_private"


async def test_nfs_is_for_admins(client, admin, rt, bob):
    r = await client.post(
        "/api/v1/extern/connections?test=false",
        json=connection(kind="nfs", host="9.9.9.9", port=2049, uid=0),
        headers=bob,
    )
    assert r.status_code == 403 and code_of(r) == "extern_admin_only"
    headers, _ = admin
    r = await client.post(
        "/api/v1/extern/connections?test=false",
        json=connection(kind="nfs", host="192.168.1.20", port=2049),
        headers=headers,
    )
    assert r.status_code == 201, r.text


async def test_a_saved_connection_is_checked_again_when_used(client, admin, rt, bob, settings):
    """A connection saved before this check (or whose name now points inward) is refused when
    it is opened, not only when it is saved."""
    from app import extern

    async with maker(settings)() as session:
        from sqlalchemy import select

        from app.models import User

        bob_id = await session.scalar(select(User.id).where(User.email == "bob@example.nl"))
        c = await extern.save(session, settings, bob_id, connection(name="oud", path="/"))
    r = await client.get(f"/api/v1/extern/{c.id}/list?path=/", headers=bob)
    assert r.status_code == 403 and code_of(r) == "extern_private", r.text


def test_every_connection_goes_through_connect():
    """Only app/extern itself makes a backend; a route that did so could skip the guard."""
    import re
    from pathlib import Path

    import app

    root = Path(app.__file__).parent
    made = re.compile(r"\b(?:_backend|(?:Smb|Sftp|Ftp|Nfs)Backend)\(")
    found = {
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if any(made.search(line) and "class " not in line for line in p.read_text().splitlines())
    }
    assert found == {"extern/__init__.py"}


async def test_every_route_with_a_connection_is_guarded(client, admin, rt, bob, settings):
    """All routes under /extern/{cid}; a new route has to be added here."""
    from sqlalchemy import select

    from app import extern
    from app.models import User
    from app.routers.extern import router
    from app.security import _encode

    async with maker(settings)() as session:
        user = await session.scalar(select(User).where(User.email == "bob@example.nl"))
        c = await extern.save(session, settings, user.id, connection(name="oud", path="/"))
        top = str(user.root_id)
        token = _encode(settings, {"sub": str(user.id), "typ": "extern", "c": c.id, "p": "/a"}, 5)
    calls = {
        ("GET", "/{cid}/list"): {"params": {"path": "/"}},
        ("GET", "/{cid}/file"): {"params": {"path": "/a", "token": token}},
        ("PUT", "/{cid}/file"): {"params": {"path": "/a"}, "content": b"x"},
        ("POST", "/{cid}/mkdir"): {"json": {"path": "/a"}},
        ("POST", "/{cid}/rename"): {"json": {"path": "/a", "to": "/b"}},
        ("POST", "/{cid}/delete"): {"json": {"paths": ["/a"]}},
        ("POST", "/{cid}/to-files"): {"json": {"paths": ["/a"], "folder_id": top}},
        ("POST", "/{cid}/from-files"): {"json": {"node_ids": [top], "path": "/"}},
    }
    routes = {
        (method, r.path.removeprefix("/api/v1/extern"))
        for r in router.routes
        for method in r.methods
        if "/{cid}/" in r.path
    }
    assert routes - {("POST", "/{cid}/link")} == set(calls)  # link opens nothing
    for (method, path), kw in calls.items():
        r = await client.request(
            method, "/api/v1/extern" + path.replace("{cid}", c.id), headers=bob, **kw
        )
        assert r.status_code == 403 and code_of(r) == "extern_private", (method, path, r.text)


async def test_the_checked_address_is_the_one_that_is_used(monkeypatch):
    from app import extern, netguard

    async def addresses(host, port=0):
        return ["203.0.113.7"]

    monkeypatch.setattr(netguard, "addresses", addresses)
    seen = []

    class Fake:
        async def connect(self):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(extern, "_backend", lambda c, *_: seen.append(c.host) or Fake())
    c = extern.Connection(id="x", name="x", kind="sftp", host="files.example.com", port=22)
    await extern.connect(c)
    c.allow_lan = True
    await extern.connect(c)
    assert seen == ["203.0.113.7", "files.example.com"]


async def test_fittrackee_only_from_the_internet(client, admin, rt, bob):
    import asyncio

    from app.sport import fittrackee

    url = "/api/v1/sport/fittrackee"
    body = {"email": "a@example.com", "password": "geheim"}
    for bad in (
        "http://user:pw@example.com",
        "https://example.com/#x",
        "https://example.com/?a=1",
        "https://example.com:99999",
    ):
        r = await client.post(url, json={"url": bad, **body}, headers=bob)
        assert r.status_code == 422 and code_of(r) == "sport_ft_url", bad
    r = await client.post(url, json={"url": "http://127.0.0.1:9", **body}, headers=bob)
    assert r.status_code == 202
    for _ in range(100):
        state = (await client.get(url, headers=bob)).json()
        if state["state"] != "running":
            break
        await asyncio.sleep(0.05)
    assert state["state"] == "failed" and state["message"] == fittrackee.REFUSED


async def test_mail_servers_in_the_own_network_and_the_relay(client, admin, rt, bob, monkeypatch):
    from app import mail

    monkeypatch.setattr(mail, "folders", lambda account: [])  # no real mail server
    headers, _ = admin
    account = {
        "email": "bob@example.nl",
        "imap_host": "192.168.1.5",
        "smtp_host": "192.168.1.5",
        "username": "bob",
        "password": "geheim",
    }
    r = await client.post("/api/v1/mail/accounts", json=account, headers=bob)
    assert r.status_code == 403 and code_of(r) == "mail_private"
    r = await client.put(
        "/api/v1/admin/plugins/mail/options",
        json={"values": {"relay_host": "192.168.1.210"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    # The relay is allowed, but only to send as yourself
    other = {**account, "imap_host": "9.9.9.9", "smtp_host": "192.168.1.210"}
    r = await client.post(
        "/api/v1/mail/accounts", json={**other, "email": "ceo@example.com"}, headers=bob
    )
    assert r.status_code == 403 and code_of(r) == "mail_relay_sender"
    r = await client.post("/api/v1/mail/accounts", json=other, headers=bob)
    assert r.status_code == 201, r.text
