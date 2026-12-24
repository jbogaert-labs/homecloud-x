"""Security: geheimen versleuteld in de database (app/sealbox.py): het 2FA-geheim en de geheimen
van plugins. Een gelekte kopie van de database (backup, dump) geeft ze niet meer prijs."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update

from app import ntfy, ntfy_client, overdracht_nas, plugins, seal_at_rest, totp
from app.models import Setting, Transfer, User
from app.nas import ntlm
from tests.conftest import ADMIN
from tests.factories import maker
from tests.test_2fa import enable

pytestmark = pytest.mark.anyio


async def row(settings) -> User:
    async with maker(settings)() as session:
        return await session.scalar(select(User).where(User.email == ADMIN["email"]))


async def test_2fa_geheim_versleuteld_en_oude_omgezet(client, admin, settings):
    headers, _ = admin
    secret, _ = await enable(client, headers)
    stored = (await row(settings)).totp_secret
    assert stored != secret and totp.is_sealed(stored) and totp.reveal(stored) == secret
    # Een oud, onversleuteld geheim: werkt, en wordt bij het starten versleuteld
    async with maker(settings)() as session:
        await session.execute(update(User).values(totp_secret=secret))
        await session.commit()
    await seal_at_rest.run(settings)
    stored = (await row(settings)).totp_secret
    assert totp.is_sealed(stored) and totp.reveal(stored) == secret
    body = {"email": ADMIN["email"], "password": ADMIN["password"]}
    code = totp.code_at(secret, totp.current_step() + 1)
    r = await client.post("/api/v1/auth/login", json={**body, "code": code})
    assert r.status_code == 200, r.text


async def test_plugin_geheim_versleuteld(client, admin, settings):
    headers, _ = admin
    r = await client.put(
        "/api/v1/admin/plugins/vaultx/options",
        json={"values": {"token": "heel-geheim-token-123"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    async with maker(settings)() as session:
        raw = (await session.get(Setting, plugins.KEY)).value
        assert "heel-geheim-token-123" not in str(raw)
        state = await plugins.read(session, fresh=True)
        assert plugins.options_of(state, "vaultx")["token"] == "heel-geheim-token-123"
        # Oud en onversleuteld: bij het starten versleuteld, en nog steeds hetzelfde
        await plugins.store(session, "vaultx", options={"token": "oud-token-456"})
    await seal_at_rest.run(settings)
    async with maker(settings)() as session:
        raw = (await session.get(Setting, plugins.KEY)).value
        assert "oud-token-456" not in str(raw)
        state = await plugins.read(session, fresh=True)
        assert plugins.options_of(state, "vaultx")["token"] == "oud-token-456"


async def test_voor_een_downgrade_alles_weer_leesbaar_voor_een_oude_versie(client, admin, settings):
    """db-downgrade naar een versie van vóór 0.10.1: die leest alleen onversleutelde geheimen.
    Zonder unseal_all kan de beheerder daar niet meer inloggen met 2FA (500)."""
    from app.nas import smb

    headers, _ = admin
    secret, _ = await enable(client, headers)
    r = await client.put(
        "/api/v1/admin/plugins/vaultx/options",
        json={"values": {"token": "heel-geheim-token-123"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    nt = bytes(range(16))
    async with maker(settings)() as session:
        session.add(
            Setting(
                key=smb.KEY,
                value={
                    "hashes": {"7": smb._seal("app:7", nt)},
                    "accounts": {"1": {"nt": smb._seal("account:1", nt), "pw": "x"}},
                },
            )
        )
        await session.commit()

    assert await seal_at_rest.unseal_all(settings) == 4
    assert (await row(settings)).totp_secret == secret
    async with maker(settings)() as session:
        raw = (await session.get(Setting, plugins.KEY)).value
        assert raw["vaultx"]["options"]["token"] == "heel-geheim-token-123"
        value = (await session.get(Setting, smb.KEY)).value
        assert value["hashes"] == {"7": nt.hex()}
        assert value["accounts"]["1"] == {"nt": nt.hex(), "pw": "x"}

    # De volgende start van deze versie versleutelt alles weer, en het werkt nog
    await seal_at_rest.run(settings)
    stored = (await row(settings)).totp_secret
    assert totp.is_sealed(stored) and totp.reveal(stored) == secret
    async with maker(settings)() as session:
        value = (await session.get(Setting, smb.KEY)).value
        assert smb._unseal("app:7", value["hashes"]["7"]) == nt
        assert smb._unseal("account:1", value["accounts"]["1"]["nt"]) == nt
        state = await plugins.read(session, fresh=True)
        assert plugins.options_of(state, "vaultx")["token"] == "heel-geheim-token-123"
    body = {"email": ADMIN["email"], "password": ADMIN["password"]}
    code = totp.code_at(secret, totp.current_step() + 1)
    r = await client.post("/api/v1/auth/login", json={**body, "code": code})
    assert r.status_code == 200, r.text


async def test_onderwerpen_en_nt_hashes_heen_en_terug(client, admin, settings):
    async with maker(settings)() as session:
        me = str((await session.scalar(select(User))).id)
        topic = "p" + "a" * 32
        subs = [{"id": "1", "server_id": "2", "topic": "alarm-geheim", "name": "x"}]
        session.add(Setting(key=ntfy.KEY, value={topic: me}))
        session.add(Setting(key=ntfy_client.KEY, value={me: {"servers": [], "subs": subs}}))
        await session.commit()

    async def stored() -> str:
        async with maker(settings)() as session:
            rows = [await session.get(Setting, k) for k in (ntfy.KEY, ntfy_client.KEY)]
            assert str(await ntfy.user_of(session, topic)) == me
            assert (await ntfy_client.mine(session, uuid.UUID(me)))["subs"] == subs
            return str([r.value for r in rows])

    assert topic in await stored()  # oud en leesbaar werkt nog
    await seal_at_rest.run(settings)
    text = await stored()
    assert topic not in text and "alarm-geheim" not in text
    assert await seal_at_rest.unseal_all(settings) == 2
    assert topic in await stored()

    t = Transfer(nas_login=None)
    password = await overdracht_nas.set_login(t)
    assert overdracht_nas.nt_of(t) == ntlm.nt_hash(password)
    assert len(t.nas_nt) <= 64 and ntlm.nt_hash(password).hex() != t.nas_nt
