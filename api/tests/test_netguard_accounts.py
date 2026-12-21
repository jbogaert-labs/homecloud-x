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
