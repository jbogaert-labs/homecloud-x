"""Security: geheimen versleuteld in de database (app/sealbox.py): het 2FA-geheim en de geheimen
van plugins. Een gelekte kopie van de database (backup, dump) geeft ze niet meer prijs."""

from __future__ import annotations

import pytest
from sqlalchemy import select, update

from app import plugins, seal_at_rest, totp
from app.models import Setting, User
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
