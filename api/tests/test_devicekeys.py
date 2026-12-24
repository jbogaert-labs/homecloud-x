"""Een nieuw wachtwoord trekt ook app-wachtwoorden en apparaat- en feedsleutels in."""

import uuid

import pytest
from sqlalchemy import select

from app import models, ntfy, websites
from app.boeken import FEED_SETTING
from app.models import (
    AppPassword,
    DavCollection,
    FindDevice,
    NcLoginFlow,
    Passkey,
    PhoneLink,
    ScrapeJob,
    Setting,
    User,
)
from app.nas import smb
from tests.factories import maker

pytestmark = pytest.mark.anyio
NEW = "nieuw-wachtwoord-789"
# Kolommen met een geheim die geen vaste sleutel van een gebruiker zijn
OTHER = {
    ("reset_request", "token_hash"),
    ("refresh_token", "token_hash"),
}


def test_elke_sleutelkolom_is_bekend():
    """Een nieuwe tabel met een sleutel van een gebruiker: ook in devicekeys, of in OTHER."""
    known = {
        ("app_password", "token_hash"),
        ("dav_collection", "feed_key"),
        ("scrape_job", "feed_key"),
        ("find_device", "token_hash"),
        ("phone_link", "token_hash"),
    }
    found = {
        (t.name, c.name)
        for t in models.Base.metadata.tables.values()
        for c in t.columns
        if c.name in ("token_hash", "feed_key", "api_key", "key_hash")
    }
    assert found == known | OTHER


async def fill(settings, user_id) -> None:
    async with maker(settings)() as s:
        row = AppPassword(user_id=user_id, name="rclone", token_hash=uuid.uuid4().hex)
        login = (await s.get(User, user_id)).email
        s.add_all(
            [
                row,
                NcLoginFlow(
                    poll_hash="p", login_hash="l", client="x", login_name=login, secret="s"
                ),
                DavCollection(owner_id=user_id, kind="calendar", slug="x", name="x", feed_key="k1"),
                FindDevice(user_id=user_id, install_id="i", name="t", token_hash="h1"),
                PhoneLink(user_id=user_id, install_id="i", name="t", token_hash="h2"),
                Passkey(
                    user_id=user_id, credential_id=b"c", public_key=b"p", alg=-7, name="Telefoon"
                ),
            ]
        )
        await s.flush()
        other = str(uuid.uuid4())
        s.add(Setting(key=smb.KEY, value={"hashes": {str(row.id): {"a": 1}, other: {"a": 2}}}))
        s.add(
            Setting(key=FEED_SETTING, value={str(user_id): {"hash": "h3"}, other: {"hash": "h4"}})
        )
        await s.commit()
        await ntfy.topic_of(s, user_id)
        await websites.api_key(s, settings, user_id)


async def left(settings, user_id) -> set[str]:
    out = set()
    async with maker(settings)() as s:
        if await s.scalar(select(AppPassword.id).where(AppPassword.user_id == user_id)):
            out.add("app")
        if await s.scalar(select(NcLoginFlow.poll_hash)):
            out.add("flow")
        for m, c in (
            (DavCollection, DavCollection.feed_key),
            (ScrapeJob, ScrapeJob.feed_key),
            (FindDevice, FindDevice.token_hash),
            (PhoneLink, PhoneLink.token_hash),
        ):
            if await s.scalar(select(c).where(c.is_not(None)).limit(1)):
                out.add(m.__tablename__)
        if await s.scalar(select(Passkey.id).where(Passkey.user_id == user_id)):
            out.add("passkey")
        if await ntfy.has_topic(s, user_id):
            out.add("ntfy")
        if str(user_id) in (await s.get(Setting, websites.KEYS)).value:
            out.add("websites")
        if len((await s.get(Setting, smb.KEY)).value["hashes"]) != 1:
            out.add("smb")
        if len((await s.get(Setting, FEED_SETTING)).value) != 1:
            out.add("books")
    return out


ALL = {
    "app",
    "flow",
    "dav_collection",
    "find_device",
    "phone_link",
    "ntfy",
    "websites",
    "smb",
    "books",
    "passkey",
}


async def test_zelf_wijzigen(client, admin, settings):
    headers, _ = admin
    me = uuid.UUID((await client.get("/api/v1/auth/me", headers=headers)).json()["id"])
    await fill(settings, me)
    from tests.conftest import ADMIN

    body = {"current_password": ADMIN["password"], "new_password": NEW, "revoke_keys": False}
    r = await client.post("/api/v1/auth/password", json=body, headers=headers)
    assert r.status_code == 204, r.text
    assert await left(settings, me) == ALL
    body = {"current_password": NEW, "new_password": NEW + "x"}
    r = await client.post("/api/v1/auth/password", json=body, headers=headers)
    assert r.status_code == 204, r.text
    # Een passkey is een eigen manier van inloggen: die haal je zelf weg op je accountpagina
    assert await left(settings, me) == {"passkey"}


async def test_door_de_beheerder(client, admin, settings):
    headers, _ = admin
    user = {"email": "an@example.com", "display_name": "An", "password": "wachtwoord-an-1"}
    an = uuid.UUID((await client.post("/api/v1/users", json=user, headers=headers)).json()["id"])
    await fill(settings, an)
    r = await client.put(
        f"/api/v1/users/{an}/password", json={"new_password": NEW}, headers=headers
    )
    assert r.status_code == 204, r.text
    assert await left(settings, an) == set()


async def test_vanaf_de_commandoregel(client, admin, settings):
    from app import cli

    async with maker(settings)() as s:
        me, email = (await s.execute(select(User.id, User.email))).one()
    await fill(settings, me)
    done = await cli.reset_account(settings, email)
    assert done is not None and done.email == email
    assert await left(settings, me) == set()
