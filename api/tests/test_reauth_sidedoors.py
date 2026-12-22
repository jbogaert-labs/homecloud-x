"""Security: nieuwe manieren om in te loggen alleen na bevestiging, en geen wachtwoordcontroles
buiten de teller per account of 2FA om (Nextcloud-koppeling, printen, SMB)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import loginguard, totp
from app.main import app
from app.models import LoginGuard, Setting, User
from app.nas import smb
from app.printserver import auth as print_auth
from app.security import SecurityConfig, SecurityPolicy
from tests.conftest import ADMIN
from tests.factories import code_of, maker
from tests.test_2fa import enable

pytestmark = pytest.mark.anyio
APW = "/api/v1/account/app-passwords"
PASSKEY_OPTIONS = "/api/v1/auth/passkeys/options"


async def test_app_wachtwoord_en_passkey_vragen_het_wachtwoord(client, admin):
    headers, _ = admin
    r = await client.post(APW, json={"name": "x"}, headers=headers)
    assert r.status_code == 400 and code_of(r) == "reauth_required"
    r = await client.post(APW, json={"name": "x", "password": "fout-fout"}, headers=headers)
    assert r.status_code == 400 and code_of(r) == "wrong_current_password"
    r = await client.post(PASSKEY_OPTIONS, headers=headers)
    assert r.status_code == 400 and code_of(r) == "reauth_required"
    r = await client.post(PASSKEY_OPTIONS, json={"password": "fout-fout"}, headers=headers)
    assert r.status_code == 400 and code_of(r) == "wrong_current_password"
    r = await client.post(APW, json={"name": "x", "password": ADMIN["password"]}, headers=headers)
    assert r.status_code == 201, r.text
    r = await client.post(PASSKEY_OPTIONS, json={"password": ADMIN["password"]}, headers=headers)
    assert r.status_code == 200, r.text


async def test_met_2fa_ook_de_code(client, admin):
    headers, _ = admin
    secret, _ = await enable(client, headers)
    body = {"name": "x", "password": ADMIN["password"]}
    r = await client.post(APW, json=body, headers=headers)
    assert r.status_code == 400 and code_of(r) == "totp_required"
    r = await client.post(APW, json={**body, "code": "000000"}, headers=headers)
    assert r.status_code == 400 and code_of(r) == "bad_password_or_code"
    code = totp.code_at(secret, totp.current_step() + 1)
    r = await client.post(APW, json={**body, "code": code}, headers=headers)
    assert r.status_code == 201, r.text


async def lock(settings, email: str = ADMIN["email"]) -> User:
    async with maker(settings)() as session:
        user = await session.scalar(select(User).where(User.email == email))
        session.add(
            LoginGuard(
                user_id=user.id,
                failures=loginguard.FREE,
                locked_until=datetime.now(UTC) + timedelta(minutes=5),
            )
        )
        await session.commit()
        return user


async def test_nextcloud_koppeling_telt_per_account(client, admin, settings):
    r = await client.post("/index.php/login/v2", headers={"User-Agent": "mirall/3.14"})
    login_path = r.json()["login"].split("http://test", 1)[1]
    poll = r.json()["poll"]["token"]
    bad = {"email": ADMIN["email"], "password": "fout-fout"}
    await client.post(login_path, data=bad)
    async with maker(settings)() as session:
        guard = await session.scalar(select(LoginGuard))
        assert guard is not None and guard.failures == 1
    # Op slot: ook het juiste wachtwoord koppelt niet
    await session_clear(settings)
    await lock(settings)
    good = {"email": ADMIN["email"], "password": ADMIN["password"]}
    page = await client.post(login_path, data=good)
    assert "klopt niet" in page.text
    assert (await client.post("/index.php/login/v2/poll", data={"token": poll})).status_code == 404


async def test_nextcloud_koppeling_vraagt_eerst_wachtwoord_en_2fa(client, admin, settings):
    """Zoals op de website: een tijdelijk wachtwoord of ontbrekende verplichte 2FA geeft geen
    app-wachtwoord."""
    good = {"email": ADMIN["email"], "password": ADMIN["password"]}

    async def link() -> str:
        r = await client.post("/index.php/login/v2", headers={"User-Agent": "mirall/3.14"})
        path = r.json()["login"].split("http://test", 1)[1]
        return (await client.post(path, data=good)).text

    app.state.security = SecurityPolicy(SecurityConfig(require_2fa=True))
    assert "Log eerst in op de website" in await link()
    app.state.security = SecurityPolicy(SecurityConfig(require_2fa=False))
    for until in (timedelta(hours=1), -timedelta(hours=1)):
        async with maker(settings)() as session:
            user = await session.scalar(select(User).where(User.email == ADMIN["email"]))
            user.password_temp_until = datetime.now(UTC) + until
            await session.commit()
        assert "Log eerst in op de website" in await link()


async def session_clear(settings) -> None:
    async with maker(settings)() as session:
        for row in await session.scalars(select(LoginGuard)):
            await session.delete(row)
        await session.commit()


async def test_printen_met_gewoon_wachtwoord_niet_met_2fa_of_op_slot(client, admin, settings):
    headers, _ = admin
    print_auth._cache.clear()
    async with maker(settings)() as session:
        who = await print_auth.login(session, ADMIN["email"], ADMIN["password"], "192.168.0.20")
        assert who is not None
    print_auth._cache.clear()
    await lock(settings)
    async with maker(settings)() as session:
        who = await print_auth.login(session, ADMIN["email"], ADMIN["password"], "192.168.0.21")
        assert who is None
    await session_clear(settings)
    await enable(client, headers)
    print_auth._cache.clear()
    async with maker(settings)() as session:
        who = await print_auth.login(session, ADMIN["email"], ADMIN["password"], "192.168.0.22")
        assert who is None
    # Een app-wachtwoord werkt wel (hier direct in de tabel gezet)
    async with maker(settings)() as session:
        from app.models import AppPassword
        from app.nc.auth import new_app_password
        from app.security import hash_token

        user = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        secret = new_app_password()
        session.add(AppPassword(user_id=user.id, name="printer", token_hash=hash_token(secret)))
        await session.commit()
        who = await print_auth.login(session, ADMIN["email"], secret, "192.168.0.23")
        assert who is not None


async def test_smb_bewaart_geen_bruikbare_hash_voor_wie_smb_niet_gebruikt(client, admin, settings):
    async with maker(settings)() as session:
        user = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        # Geen NAS-toegang SMB: niets bewaard
        await smb.remember_account(session, user, ADMIN["password"])
        row = await session.get(Setting, smb.KEY)
        assert row is None or str(user.id) not in (row.value or {}).get("accounts", {})
        # Met toegang: bewaard, maar versleuteld (niet de NT-hash zelf)
        from app.nas import access

        await access.set_level(session, user.id, "smb", "write")
        await smb.remember_account(session, user, ADMIN["password"])
        row = await session.get(Setting, smb.KEY, populate_existing=True)
        stored = row.value["accounts"][str(user.id)]
        nt, proof = smb.ntlm.nt_hash(ADMIN["password"]), f"account:{stored['pw']}"
        assert nt.hex() not in str(row.value) and isinstance(stored["nt"], dict)
        assert await smb._hashes_of(session, user) == [(proof, nt)]
        # Een oude onversleutelde hash telt niet meer
        row.value = {"accounts": {str(user.id): {"nt": nt.hex(), "pw": stored["pw"]}}}
        await session.commit()
        assert await smb._hashes_of(session, user) == []
        # Met 2FA: de hash van het gewone wachtwoord gaat weg en telt niet
        await smb.remember_account(session, user, ADMIN["password"])
        user.totp_secret = "x"
        await session.commit()
        assert await smb._hashes_of(session, user) == []
        await smb.remember_account(session, user, ADMIN["password"])
        row = await session.get(Setting, smb.KEY, populate_existing=True)
        assert str(user.id) not in row.value.get("accounts", {})
