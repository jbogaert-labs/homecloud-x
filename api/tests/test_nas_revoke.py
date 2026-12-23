"""Een open NAS-verbinding stopt als de login niet meer geldt, ook met een bestand open."""

import asyncio
import ftplib
import io
import uuid

import anyio.to_thread
import asyncssh
import pytest
import smbclient

from app.nas import access, ftp, sftp, smb
from tests import test_nas_ftp, test_nas_smb
from tests.test_nas_sftp import app_password, connect, free_port, rt, set_level  # noqa: F401

pytestmark = pytest.mark.anyio
PASSWORDS = "/api/v1/account/app-passwords"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(access, "WATCH_S", 0.2)
    monkeypatch.setattr(smb, "CHECK_S", 0.1)


async def revoke_all(client, headers) -> None:
    for row in (await client.get(PASSWORDS, headers=headers)).json():
        r = await client.delete(f"{PASSWORDS}/{row['id']}", headers=headers)
        assert r.is_success, r.text


@pytest.mark.parametrize("how", ["app-wachtwoord", "recht"])
async def test_sftp(client, admin, settings, rt, how):  # noqa: F811
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]
    await set_level(client, headers, me, "write")
    login, password = await app_password(client, headers)
    port = free_port()
    server = await sftp.start(settings, port, "127.0.0.1")
    try:
        async with connect(port, login, password) as conn, conn.start_sftp_client() as c:
            f = await c.open("open.txt", "w")
            await f.write("half")
            await asyncio.sleep(0.6)  # de controle loopt, maar de login geldt nog
            await f.write("en half")
            if how == "recht":
                await set_level(client, headers, me, "read")
            else:
                await revoke_all(client, headers)
            async with asyncio.timeout(10):
                await conn.wait_closed()
            with pytest.raises((asyncssh.Error, ConnectionError)):
                await f.write("meer")
    finally:
        server.close()
    assert not access._connections


async def test_ftp(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    await test_nas_ftp.give(client, headers, "write")
    login, password = await test_nas_ftp.app_password(client, headers)
    port, lo = free_port(), free_port()
    conf = ftp.Conf(port=port, passive=(lo, lo), public_ip="", tls_only=True)
    listener, _ = await ftp.start(settings, conf, "127.0.0.1")
    try:

        def start() -> ftplib.FTP_TLS:
            c = test_nas_ftp.ftps(port)
            c.login(login, password)
            c.prot_p()
            c.storbinary("STOR a.txt", io.BytesIO(b"x"))
            return c

        c = await anyio.to_thread.run_sync(start)
        await revoke_all(client, headers)
        await asyncio.sleep(0.8)
        with pytest.raises((EOFError, OSError, ftplib.Error)):
            await anyio.to_thread.run_sync(c.pwd)

        def guess() -> int:
            c = test_nas_ftp.ftps(port)
            for i in range(50):
                try:
                    c.login(login, "fout")
                except ftplib.error_perm:
                    continue
                except (EOFError, OSError):
                    return i
            return 50

        ftp_tries = await anyio.to_thread.run_sync(guess)
        assert ftp_tries <= ftp.MAX_TRIES
    finally:
        listener.close()
    await asyncio.sleep(0.1)
    assert not access._connections


async def test_smb(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    await test_nas_smb.smb_on(client, headers)
    await test_nas_smb.give(client, headers, "write")
    login, password = await test_nas_smb.app_password(client, headers)
    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")
    path = rf"\\127.0.0.1\platform\t{uuid.uuid4().hex[:6]}.txt"
    try:

        def start():
            smbclient.reset_connection_cache()
            smbclient.register_session("127.0.0.1", username=login, password=password, port=port,
                                       auth_protocol="ntlm", require_signing=True)  # fmt: skip
            f = smbclient.open_file(path, mode="wb", port=port, buffering=0)
            f.write(b"half")
            return f

        f = await anyio.to_thread.run_sync(start)
        await asyncio.sleep(0.6)
        assert len(server.connections) == 1
        await revoke_all(client, headers)
        async with asyncio.timeout(10):
            while server.connections:  # noqa: ASYNC110
                await asyncio.sleep(0.1)

        def write() -> None:
            f.write(b"meer")

        with pytest.raises(Exception):  # noqa: B017 - smbprotocol geeft elke keer een andere
            await anyio.to_thread.run_sync(write)
    finally:
        await smb.stop(listener, server)


def test_plaatsen_per_adres(monkeypatch):
    monkeypatch.setattr(access, "MAX_CONNECTIONS", 1)
    with access.slot("ftp", "a") as one, access.slot("ftp", "a") as two:
        with access.slot("ftp", "b") as other:
            assert (one, two, other) == (True, False, True)
    assert not access._connections
