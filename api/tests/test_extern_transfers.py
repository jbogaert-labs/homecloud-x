"""External storage (docs/externe-opslag.md): the transfer queue, comparing folders, permissions,
the sites of FileZilla and WebDAV, against real servers on 127.0.0.1."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as dt
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import asyncssh
import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select, update

from app import extern
from app.extern import filezilla, transfers, webdav
from app.extern import ftp as ftpc
from app.extern.base import ExternError
from app.main import app
from app.models import ExternTransfer
from app.nas import ftp, nfs, smb
from tests.factories import maker
from tests.test_extern import give
from tests.test_files import new_user, root
from tests.test_nas_sftp import app_password, free_port, rt  # noqa: F401

pytestmark = pytest.mark.anyio
API = "/api/v1/extern"
BIG = os.urandom(6 * 1024 * 1024 + 321)


@pytest.fixture
async def disk(tmp_path):
    """A plain SFTP server on a folder of the disk: (folder, connection)."""
    base = tmp_path / "server"
    base.mkdir()
    port = free_port()

    class Auth(asyncssh.SSHServer):
        def begin_auth(self, username):
            return True

        def password_auth_supported(self):
            return True

        def validate_password(self, username, password):
            return password == "geheim"

    server = await asyncssh.listen(
        "127.0.0.1", port, server_factory=Auth,
        server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
        sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=str(base).encode()),
    )  # fmt: skip
    yield base, {"kind": "sftp", "host": "127.0.0.1", "port": port, "username": "u",
                 "password": "geheim"}  # fmt: skip
    server.close()


@pytest.fixture(autouse=True)
def no_own_loop(monkeypatch):
    """The plugins started by `rt` do not work on the queue too: that is up to `runner`."""

    async def idle(settings):
        await asyncio.Event().wait()

    monkeypatch.setattr(transfers, "loop", idle)
    monkeypatch.setattr(transfers, "wake", asyncio.Event())  # one per event loop


@pytest.fixture
async def runner(settings, client, monkeypatch):
    monkeypatch.setattr(transfers, "WAITS", (0, 0, 0))
    r = transfers.Runner(settings)
    task = asyncio.create_task(r.run())
    yield r
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def connect(client, headers, conn) -> str:
    r = await client.post(f"{API}/connections", headers=headers, json=conn)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def queue(client, headers) -> dict[str, dict]:
    r = await client.get(f"{API}/queue", headers=headers)
    assert r.status_code == 200, r.text
    return {i["path"]: i for i in r.json()["items"]}


async def settled(client, headers, seconds: float = 30) -> dict[str, dict]:
    for _ in range(int(seconds * 10)):
        items = await queue(client, headers)
        if not any(i["state"] in ("waiting", "running") for i in items.values()):
            return items
        transfers.wake.set()
        await asyncio.sleep(0.1)
    raise AssertionError(items)


async def action(client, headers, name: str, ids: list[str] | None = None) -> None:
    r = await client.post(f"{API}/queue/action", headers=headers, json={"action": name, "ids": ids})
    assert r.status_code == 204, r.text


async def folder(client, headers, parent: str, name: str) -> str:
    r = await client.post(f"/api/v1/files/{parent}/folders", headers=headers, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def tree(client, headers, folder_id: str) -> dict[str, dict]:
    r = await client.get(f"/api/v1/files/{folder_id}/children", headers=headers)
    return {n["name"]: n for n in r.json()["children"]}


async def add(client, headers, cid, direction, items, on_exists="overwrite"):
    r = await client.post(f"{API}/queue", headers=headers,
                          json={"connection_id": cid, "direction": direction, "items": items,
                                "on_exists": on_exists})  # fmt: skip
    return r


async def upload(client, headers, cid, path, files: dict[str, bytes], on_exists="overwrite"):
    listed = [{"name": n, "size": len(d)} for n, d in files.items()]
    body = {"connection_id": cid, "path": path, "on_exists": on_exists, "files": listed}
    r = await client.post(f"{API}/queue/upload", headers=headers, json=body)
    assert r.status_code == 201, r.text
    for row, data in zip(r.json(), files.values(), strict=True):
        if not row["complete"]:
            url, at = f"{API}/queue/{row['id']}/data", row["done"]
            r = await client.put(url, headers=headers, params={"offset": at}, content=data[at:])
            assert r.status_code == 200 and r.json()["complete"], r.text


async def round_trip(client, headers, conn, settings) -> None:
    """Folder from the browser to the server, to Files, and back to another folder."""
    cid = await connect(client, headers, conn)
    files = {"map/a.txt": b"hallo", "map/diep/er/big.bin": BIG, "map/leeg.txt": b""}
    await upload(client, headers, cid, "/", files)
    items = await settled(client, headers)
    assert {p: i["state"] for p, i in items.items()} == {f"/{n}": "done" for n in files}, items
    await action(client, headers, "clear")

    home = (await root(client, headers))["folder"]["id"]
    target = await folder(client, headers, home, f"Uit {conn['kind']}")
    r = await add(client, headers, cid, "down", [{"path": "/map", "folder_id": target}])
    assert r.status_code == 201, r.text
    items = await settled(client, headers)
    assert all(i["state"] == "done" for i in items.values()) and len(items) == 3, items
    top = (await tree(client, headers, target))["map"]["id"]
    assert set(await tree(client, headers, top)) == {"a.txt", "leeg.txt", "diep"}

    r = await client.post(f"{API}/{cid}/mkdir", headers=headers, json={"path": "/terug"})
    r = await add(client, headers, cid, "up", [{"path": "/terug", "node_id": top}])
    assert r.status_code == 201, r.text
    items = await settled(client, headers)
    assert items["/terug/map/diep/er/big.bin"]["state"] == "done", items
    r = await client.post(f"{API}/{cid}/compare", headers=headers,
                          json={"path": "/terug", "folder_id": target})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["same"] == 3 and r.json()["items"] == []
    async with maker(settings)() as s:
        c = await extern.connection(s, settings, uuid.UUID(await me(client, headers)), cid)
    c.allow_lan = True
    b = await extern.connect(c)
    try:
        where = extern.join(c.path, "/terug/map/diep/er/big.bin")
        assert b"".join([x async for x in b.read(where)]) == BIG
        assert b"".join([x async for x in b.read(where, 5_000_000)]) == BIG[5_000_000:]
    finally:
        await extern.close(b)
    r = await client.post(f"{API}/{cid}/delete", headers=headers,
                          json={"paths": ["/terug", "/map"]})  # fmt: skip
    assert r.status_code == 204, r.text
    state = settings.data_dir / "extern"
    assert not list(state.glob("*.part"))


async def me(client, headers) -> str:
    return (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]


async def test_sftp_round_trip(client, admin, settings, rt, disk, runner):  # noqa: F811
    await round_trip(client, admin[0], disk[1], settings)


async def test_ftp_round_trip(client, admin, settings, rt, runner):  # noqa: F811
    headers, _ = admin
    await give(client, headers, "ftp")
    login, password = await app_password(client, headers)
    port, lo = free_port(), free_port()
    conf = ftp.Conf(port=port, passive=(lo, lo + 5), public_ip="", tls_only=False)
    listener, _ = await ftp.start(settings, conf, "127.0.0.1")
    try:
        conn = {"kind": "ftp", "host": "127.0.0.1", "port": port, "username": login,
                "password": password}  # fmt: skip
        await round_trip(client, headers, conn, settings)
    finally:
        listener.close()


async def test_smb_round_trip(client, admin, settings, rt, runner):  # noqa: F811
    headers, _ = admin
    for plugin in ("nas", "nas-smb"):
        await client.post(f"/api/v1/admin/plugins/{plugin}/enable", headers=headers)
    await give(client, headers, "smb")
    login, password = await app_password(client, headers)
    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")
    try:
        await round_trip(client, headers, {"kind": "smb", "host": "127.0.0.1", "port": port,
                                           "share": "platform", "username": login,
                                           "password": password}, settings)  # fmt: skip
    finally:
        await smb.stop(listener, server)


async def test_nfs_round_trip(client, admin, settings, rt, runner):  # noqa: F811
    import ipaddress

    headers, _ = admin
    owner = await give(client, headers, "nfs")
    port = free_port()
    clients = [nfs.Client(ipaddress.ip_network("127.0.0.1/32"), owner["email"].lower())]
    listener, server = await nfs.start(settings, port, clients, "127.0.0.1")
    try:
        await round_trip(client, headers, {"kind": "nfs", "host": "127.0.0.1", "port": port,
                                           "share": "/"}, settings)  # fmt: skip
    finally:
        await nfs.stop(listener, server)


async def test_webdav_round_trip(client, admin, settings, rt, runner):  # noqa: F811
    """Against the WebDAV server of the platform itself."""
    headers, _ = admin
    login, password = await app_password(client, headers)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, lifespan="off",
                                           log_level="error"))  # fmt: skip
    task = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110
        await asyncio.sleep(0.05)
    try:
        conn = {"kind": "webdav", "host": "127.0.0.1", "port": port, "username": login,
                "password": password, "path": f"/remote.php/dav/files/{login}"}  # fmt: skip
        r = await client.post(f"{API}/connections", headers=headers,
                              json={**conn, "password": "fout"})  # fmt: skip
        assert r.json()["detail"]["code"] == "extern_auth", r.text
        await round_trip(client, headers, conn, settings)
        cid = await connect(client, headers, conn)
        await client.post(f"{API}/{cid}/mkdir", headers=headers, json={"path": "/x y"})
        r = await client.post(f"{API}/{cid}/mkdir", headers=headers, json={"path": "/x y"})
        assert r.status_code == 409, r.text
        r = await client.post(f"{API}/{cid}/rename", headers=headers,
                              json={"path": "/x y", "to": "/é#%"})  # fmt: skip
        assert r.status_code == 204, r.text
        r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": "/é#%"})
        assert r.status_code == 200 and r.json()["can_chmod"] is False, r.text
        r = await client.post(f"{API}/{cid}/chmod", headers=headers,
                              json={"paths": ["/é#%"], "mode": "700"})  # fmt: skip
        assert r.json()["detail"]["code"] == "extern_unsupported"
    finally:
        server.should_exit = True
        await task


# -- continuing halfway -------------------------------------------------------------------


async def test_resume(client, admin, settings, rt, disk, runner, monkeypatch):  # noqa: F811
    """The connection drops halfway: up and down go on from there, and send no byte twice."""
    from app.extern.sftp import SftpBackend

    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    written, reads = [], []
    write, read = SftpBackend.write, SftpBackend.read

    async def flaky(self, path, src, offset=0, progress=None):
        written.append(offset)
        sent = 0

        def count(n):
            nonlocal sent
            sent += n
            progress(n)
            if len(written) < 3 and sent >= 2 * 1024 * 1024:
                raise ExternError("unreachable")

        await write(self, path, src, offset, count)

    async def leaky(self, path, offset=0):
        reads.append(offset)
        got = 0
        async with contextlib.aclosing(read(self, path, offset)) as chunks:
            async for chunk in chunks:
                yield chunk
                got += len(chunk)
                if len(reads) < 3 and got >= 2 * 1024 * 1024:
                    raise ExternError("unreachable")

    monkeypatch.setattr(SftpBackend, "write", flaky)
    monkeypatch.setattr(SftpBackend, "read", leaky)
    (base / "big.bin").write_bytes(b"something older" * 400_000)
    await upload(client, headers, cid, "/", {"big.bin": BIG})
    items = await settled(client, headers)
    assert items["/big.bin"]["state"] == "done", items
    assert written == [0, 2 * 1024 * 1024, 4 * 1024 * 1024]
    assert (base / "big.bin").read_bytes() == BIG

    await action(client, headers, "clear")
    home = (await root(client, headers))["folder"]["id"]
    await add(client, headers, cid, "down", [{"path": "/big.bin", "folder_id": home}])
    items = await settled(client, headers)
    assert items["/big.bin"]["state"] == "done", items
    assert reads == [0, 2 * 1024 * 1024, 4 * 1024 * 1024]
    assert (await tree(client, headers, home))["big.bin"]["size"] == len(BIG)


async def test_restart(client, admin, settings, rt, disk, monkeypatch):  # noqa: F811
    """The app stops halfway an upload: the next start goes on from there."""
    from app.extern.sftp import SftpBackend

    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    write, offsets, half = SftpBackend.write, [], asyncio.Event()

    async def hang(self, path, src, offset=0, progress=None):
        def count(n):
            progress(n)
            half.set()

        await write(self, path, src, offset, count)
        await asyncio.Event().wait()

    async def normal(self, path, src, offset=0, progress=None):
        offsets.append(offset)
        await write(self, path, src, offset, progress)

    monkeypatch.setattr(SftpBackend, "write", hang)
    await upload(client, headers, cid, "/", {"x.bin": BIG})
    task = asyncio.create_task(transfers.Runner(settings).run())
    await asyncio.wait_for(half.wait(), 10)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert (await queue(client, headers))["/x.bin"]["state"] in ("running", "waiting")

    monkeypatch.setattr(SftpBackend, "write", normal)
    task = asyncio.create_task(transfers.Runner(settings).run())
    items = await settled(client, headers)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert items["/x.bin"]["state"] == "done" and offsets[0] > 0, (items, offsets)
    assert (base / "x.bin").read_bytes() == BIG


async def test_no_resume_on_what_was_there(client, admin, settings, rt, disk, runner, monkeypatch):  # noqa: F811, E501
    """A server that throws the half file away still has the old one: start again, do not mix."""
    from app.extern.sftp import SftpBackend

    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    write, offsets = SftpBackend.write, []

    async def lost(self, path, src, offset=0, progress=None):
        offsets.append(offset)
        if len(offsets) == 1:
            progress(3 * 1024 * 1024)
            raise ExternError("unreachable")
        await write(self, path, src, offset, progress)

    monkeypatch.setattr(SftpBackend, "write", lost)
    (base / "x.bin").write_bytes(b"o" * 5_000_000)
    await upload(client, headers, cid, "/", {"x.bin": BIG})
    items = await settled(client, headers)
    assert items["/x.bin"]["state"] == "done" and offsets == [0, 0]
    assert (base / "x.bin").read_bytes() == BIG


async def test_pieces_from_the_browser(client, admin, settings, rt, disk, runner):  # noqa: F811
    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    body = {"connection_id": cid, "path": "/in", "files": [
        {"name": "sub/f.bin", "size": 10}, {"name": "sub/leeg", "is_dir": True}]}  # fmt: skip
    row, _ = (await client.post(f"{API}/queue/upload", headers=headers, json=body)).json()
    url = f"{API}/queue/{row['id']}/data"
    r = await client.put(url, headers=headers, params={"offset": 0}, content=b"01234")
    assert r.json() == {"done": 5, "complete": False}
    r = await client.put(url, headers=headers, params={"offset": 0}, content=b"01234")
    assert r.status_code == 409 and r.json()["detail"]["params"]["done"] == 5, r.text
    # The page was closed: choosing the same file again continues
    again = (await client.post(f"{API}/queue/upload", headers=headers, json=body)).json()[0]
    assert again == {"id": row["id"], "done": 5, "complete": False}
    r = await client.put(url, headers=headers, params={"offset": 5}, content=b"567890123")
    assert r.status_code == 413, r.text
    other = await new_user(client, headers, "bo@example.com")
    assert (
        await client.put(url, headers=other, params={"offset": 5}, content=b"x")
    ).status_code == 404  # noqa: E501
    r = await client.put(url, headers=headers, params={"offset": 5}, content=b"56789")
    assert r.json()["complete"], r.text
    await settled(client, headers)
    # /in did not exist: the folder where you are is always there, so this one failed
    items = await queue(client, headers)
    assert items["/in/sub/f.bin"]["state"] == "failed"
    (base / "in").mkdir()
    await action(client, headers, "resume")
    items = await settled(client, headers)
    assert items["/in/sub/f.bin"]["state"] == "done", items
    assert (base / "in/sub/f.bin").read_bytes() == b"0123456789" and (base / "in/sub/leeg").is_dir()


async def test_pause_and_remove(client, admin, settings, rt, disk, runner, monkeypatch):  # noqa: F811
    from app.extern.sftp import SftpBackend

    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    busy = asyncio.Event()

    async def slow(self, path, src, offset=0, progress=None):
        while True:
            busy.set()
            progress(1)
            await asyncio.sleep(0.01)

    monkeypatch.setattr(SftpBackend, "write", slow)
    await upload(client, headers, cid, "/", {"a": BIG, "b": BIG, "c": b"1"})
    await asyncio.wait_for(busy.wait(), 10)
    await asyncio.sleep(0.3)
    items = await queue(client, headers)
    # At most two at once on one connection
    assert sorted(i["state"] for i in items.values()) == ["running", "running", "waiting"]
    await action(client, headers, "pause")
    for _ in range(100):
        transfers.wake.set()
        await asyncio.sleep(0.05)
        if not runner.jobs:
            break
    items = await queue(client, headers)
    assert {i["state"] for i in items.values()} == {"paused"} and not runner.jobs
    assert items["/a"]["done"] > 0
    await action(client, headers, "remove", [items["/a"]["id"]])
    assert set(await queue(client, headers)) == {"/b", "/c"}
    assert len(list((settings.data_dir / "extern").glob("*.part"))) == 2
    await action(client, headers, "remove")
    assert not list((settings.data_dir / "extern").glob("*.part"))


async def test_existing_files(client, admin, settings, rt, disk, runner):  # noqa: F811
    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    (base / "a.txt").write_bytes(b"old")
    for how, state, left in (("skip", "skipped", b"old"), ("different", "done", b"new!")):
        await upload(client, headers, cid, "/", {"a.txt": b"new!"}, how)
        assert (await settled(client, headers))["/a.txt"]["state"] == state
        assert (base / "a.txt").read_bytes() == left
        await action(client, headers, "clear")
    await upload(client, headers, cid, "/", {"a.txt": b"more"}, "rename")
    assert (await settled(client, headers))["/a (2).txt"]["state"] == "done"
    assert (base / "a (2).txt").read_bytes() == b"more"
    await action(client, headers, "clear")
    home = (await root(client, headers))["folder"]["id"]
    down = [{"path": "/a.txt", "folder_id": home}]
    for how, names in (
        ("skip", {"a.txt"}),
        ("different", {"a.txt"}),
        ("rename", {"a.txt", "a (2).txt"}),
    ):  # noqa: E501
        await add(client, headers, cid, "down", down, how)
        await settled(client, headers)
        await action(client, headers, "clear")
        assert {n for n in await tree(client, headers, home) if n.startswith("a")} == names


async def test_login_refused_stops_the_connection(client, admin, settings, rt, disk, runner):  # noqa: F811, E501
    headers, _ = admin
    base, conn = disk
    r = await client.post(f"{API}/connections?test=false", headers=headers,
                          json={**conn, "password": "fout"})  # fmt: skip
    cid = r.json()["id"]
    await upload(client, headers, cid, "/", {f"{i}.txt": b"x" for i in range(5)})
    items = await settled(client, headers)
    assert {(i["state"], i["error"]) for i in items.values()} == {("failed", "auth")}
    await client.put(f"{API}/connections/{cid}", headers=headers, json=conn)
    await action(client, headers, "resume")
    assert {i["state"] for i in (await settled(client, headers)).values()} == {"done"}
    assert len(list(base.iterdir())) == 5


async def test_rights(client, admin, settings, rt, disk):  # noqa: F811
    headers, _ = admin
    _, conn = disk
    cid = await connect(client, headers, {**conn, "readonly": True})
    home = (await root(client, headers))["folder"]["id"]
    up = [{"path": "/", "node_id": home}]
    assert (await add(client, headers, cid, "up", up)).status_code == 403
    other = await new_user(client, headers, "bo@example.com")
    assert (await add(client, other, cid, "down", up)).status_code == 404
    own = (await root(client, other))["folder"]["id"]
    r = await add(client, headers, cid, "down", [{"path": "/", "folder_id": own}])
    assert r.status_code in (403, 404), r.text
    assert (await add(client, headers, cid, "down", [{"path": "/a"}])).status_code == 422
    assert (await add(client, headers, cid, "down", [{"path": "/../a", "folder_id": home}])
            ).status_code == 422  # fmt: skip
    r = await add(client, headers, cid, "down", [{"path": "/", "folder_id": home}])
    assert r.status_code == 201
    item = next(iter((await queue(client, headers)).values()))
    await action(client, other, "remove", [item["id"]])
    assert await queue(client, headers) and not await queue(client, other)


async def test_too_many(client, admin, settings, rt, disk, runner, monkeypatch):  # noqa: F811
    headers, _ = admin
    base, conn = disk
    monkeypatch.setattr(transfers, "MAX_ITEMS", 3)
    (base / "m").mkdir()
    for i in range(4):
        (base / "m" / str(i)).write_text("x")
    cid = await connect(client, headers, conn)
    home = (await root(client, headers))["folder"]["id"]
    await add(client, headers, cid, "down", [{"path": "/m", "folder_id": home}])
    items = await settled(client, headers)
    assert items["/m"]["error"] == "too_many_items", items


async def test_cleanup(client, admin, settings, rt, disk):  # noqa: F811
    headers, _ = admin
    cid = await connect(client, headers, disk[1])
    await client.post(f"{API}/queue/upload", headers=headers,
                      json={"connection_id": cid, "files": [{"name": "x", "size": 9}]})  # fmt: skip
    async with maker(settings)() as s:
        await s.execute(update(ExternTransfer).values(
            created_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=4)))  # fmt: skip
        await s.commit()
    stray = settings.data_dir / "extern" / f"{uuid.uuid4()}.part"
    stray.write_text("x")
    os.utime(stray, (1, 1))
    await transfers.Runner(settings).cleanup()
    assert not stray.exists()
    async with maker(settings)() as s:
        assert (await s.scalars(select(ExternTransfer))).all() == []


# -- comparing and permissions --------------------------------------------------------------


async def test_compare(client, admin, settings, rt, disk, runner):  # noqa: F811
    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    home = (await root(client, headers))["folder"]["id"]
    here = await folder(client, headers, home, "hier")
    (base / "s" / "sub").mkdir(parents=True)
    for name in ("same", "other", "sub/deep"):
        (base / "s" / name).write_bytes(b"12345")
    await add(client, headers, cid, "down", [{"path": f"/s/{n}", "folder_id": here}
                                             for n in ("same", "other", "sub")])  # fmt: skip
    await settled(client, headers)
    (base / "s" / "other").write_bytes(b"123456")
    (base / "s" / "sub" / "new").write_bytes(b"1")
    (base / "s" / "map").mkdir()
    (base / "s" / "map" / "in").write_bytes(b"1")
    await folder(client, headers, here, "only here")
    os.utime(base / "s" / "same", (4e9, 4e9))
    url, body = f"{API}/{cid}/compare", {"path": "/s", "folder_id": here}
    out = (await client.post(url, headers=headers, json=body)).json()
    found = {i["path"]: i["state"] for i in out["items"]}
    assert found == {"other": "different", "sub/new": "server", "map": "server",
                     "only here": "files"}  # fmt: skip
    assert out["same"] == 2
    out = (await client.post(url, headers=headers, json={**body, "by": "time"})).json()
    same = next(i for i in out["items"] if i["path"] == "same")
    assert same["state"] == "different" and same["newer"] == "server"
    out = (await client.post(url, headers=headers, json={**body, "subfolders": False})).json()
    assert "sub/new" not in {i["path"] for i in out["items"]}
    # Bring over what is missing here, with the data of the comparison
    new = next(i for i in (await client.post(url, headers=headers, json=body)).json()["items"]
               if i["path"] == "sub/new")  # fmt: skip
    await add(client, headers, cid, "down", [
        {"path": f"{new['remote_dir']}/new", "folder_id": new["folder_id"]}])  # fmt: skip
    await settled(client, headers)
    out = (await client.post(url, headers=headers, json=body)).json()
    assert "sub/new" not in {i["path"] for i in out["items"]}


async def test_chmod_sftp(client, admin, settings, rt, disk):  # noqa: F811
    headers, _ = admin
    base, conn = disk
    cid = await connect(client, headers, conn)
    (base / "d" / "e").mkdir(parents=True)
    (base / "d" / "f").write_text("x")
    for p in ("d", "d/e", "d/f"):
        (base / p).chmod(0o755)
    url = f"{API}/{cid}/chmod"
    r = await client.post(url, headers=headers, json={"paths": ["/d/f"], "mode": "640"})
    assert r.json() == {"changed": 1}, r.text
    r = await client.get(f"{API}/{cid}/list", headers=headers, params={"path": "/d"})
    assert r.json()["can_chmod"]
    assert {e["name"]: e["mode"] for e in r.json()["entries"]} == {"e": "755", "f": "640"}
    r = await client.post(url, headers=headers,
                          json={"paths": ["/d"], "mode": "700", "recursive": True,
                                "only": "folders"})  # fmt: skip
    assert r.json() == {"changed": 2}
    modes = [(base / p).stat().st_mode & 0o777 for p in ("d", "d/e", "d/f")]
    assert modes == [0o700, 0o700, 0o640]
    r = await client.post(url, headers=headers, json={"paths": ["/d"], "mode": "899"})
    assert r.status_code == 422


def test_ftp_permissions(monkeypatch):
    e = ftpc.parse_list_line("-rw-r-x--T 1 ftp ftp 12 Mar 03 2024 a b.txt")
    assert e and e.mode == 0o650 and e.name == "a b.txt"
    e = ftpc.parse_list_line("drwxr-xr-x+ 2 u g 4096 Jan 1 2024 d")
    assert e and e.mode == 0o755
    assert ftpc._octal("0644") == 0o644 and ftpc._octal("x") is None
    sent = []

    class Fake:
        def sendcmd(self, cmd):
            sent.append(cmd)
            if len(sent) > 1:
                raise ftpc.ftplib.error_perm("502 no")

    b = ftpc.FtpBackend("h", 21, "", "", False)
    b._ftp = Fake()  # type: ignore[assignment]
    b._chmod("/a b", 0o55)
    assert sent == ["SITE CHMOD 055 /a b"]
    with pytest.raises(ExternError, match="chmod"):
        b._chmod("/a", 0o644)


# -- FileZilla --------------------------------------------------------------------------------


def sites(host: str = "sftp.example.com") -> bytes:
    pw = base64.b64encode("géheim".encode()).decode()
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<FileZilla3 version="3.66.1" platform="linux"><Servers>
  <Folder expanded="1">Werk
    <Server><Host>{host}</Host><Port>2222</Port><Protocol>1</Protocol><User>anna</User>
      <Pass encoding="base64">{pw}</Pass><Logontype>1</Logontype><Name>Web</Name>
      <RemoteDir>1 0 4 home 8 my files</RemoteDir></Server>
  </Folder>
  <Server><Host>ftp.example.com</Host><Port>21</Port><Protocol>0</Protocol><User>bo</User>
    <Pass encoding="crypt" pubkey="x">AAAA</Pass><Name>Crypt</Name></Server>
  <Server><Host>s3.example.com</Host><Protocol>7</Protocol><Name>Bucket</Name></Server>
  <Server><Host>a b</Host><Protocol>6</Protocol><Name>Fout</Name></Server>
</Servers></FileZilla3>""".encode()


def test_filezilla_file():
    web, crypt, bucket, bad = filezilla.read(sites())
    assert web.name == "Werk / Web" and web.data["password"] == "géheim"
    assert (web.data["kind"], web.data["port"], web.data["path"]) == (
        "sftp",
        2222,
        "/home/my files",
    )  # noqa: E501
    assert crypt.data["kind"] == "ftps" and crypt.data["password"] == ""
    assert bucket.problem == "protocol" and bad.problem == "invalid"
    assert filezilla.remote_dir("1 0") == "/" and filezilla.remote_dir("1 0 99 x") == "/x"
    assert filezilla.remote_dir("1 0 2 ..") == "/" and filezilla.remote_dir("onzin") == "/"
    for bad_file in (b"", b"<a/>", b"<!DOCTYPE x><FileZilla3><Servers/></FileZilla3>"):
        with pytest.raises(ValueError):
            filezilla.read(bad_file)


async def test_filezilla_import(client, admin, settings, rt):  # noqa: F811
    headers, _ = admin
    url = f"{API}/import/filezilla"
    out = (await client.post(url, headers=headers, content=sites("192.168.1.5"))).json()
    assert [a["name"] for a in out["added"]] == ["Werk / Web", "Crypt"]
    assert out["added"][0]["password"] and not out["added"][1]["password"]
    assert [s["reason"] for s in out["skipped"]] == ["protocol", "invalid"]
    lst = (await client.get(f"{API}/connections", headers=headers)).json()
    assert {c["name"] for c in lst} == {"Werk / Web", "Crypt"} and "géheim" not in str(lst)
    out = (await client.post(url, headers=headers, content=sites("192.168.1.5"))).json()
    assert out["added"] == [] and out["skipped"][0]["reason"] == "exists"
    # The own network stays for an admin, also through an import
    other = await new_user(client, headers, "bo@example.com")
    out = (await client.post(url, headers=other, content=sites("192.168.1.5"))).json()
    assert {"name": "Werk / Web", "reason": "private"} in out["skipped"]
    r = await client.post(url, headers=headers, content=b"nee")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "extern_filezilla"


# -- WebDAV over TLS, digest and redirects --------------------------------------------------


def certificate(tmp_path, name: str):
    key = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=9)).sign(key, hashes.SHA256())
    )  # fmt: skip
    file = tmp_path / f"{name}.pem"
    file.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption())
        + cert.public_bytes(serialization.Encoding.PEM)
    )  # fmt: skip
    return file


@pytest.fixture
def https(tmp_path):
    """A small WebDAV server over TLS; `serve(name)` swaps its certificate."""
    import ssl

    seen: list[tuple[str, str, str | None]] = []
    servers = []

    class Handler(BaseHTTPRequestHandler):
        def do_PROPFIND(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            if self.path.startswith("/weg"):
                self.send_response(302)
                self.send_header("Location", "http://192.0.2.1/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = (b'<d:multistatus xmlns:d="DAV:"><d:response><d:href>/</d:href><d:propstat>'
                    b"<d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop>"
                    b"</d:propstat></d:response></d:multistatus>")  # fmt: skip
            self.send_response(207)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):  # noqa: N802
            seen.append((self.command, self.path, self.headers.get("Authorization")))
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="x"')
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    def serve(name: str, port: int = 0) -> int:
        if servers:
            servers[-1].shutdown()
            servers[-1].server_close()
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certificate(tmp_path, name))
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1]

    yield serve, seen
    servers[-1].shutdown()
    servers[-1].server_close()


async def test_webdav_certificate(https):
    serve, seen = https
    port = serve("one")
    b = webdav.WebdavBackend("127.0.0.1", port, "nas.example.com", "u", "p", True)
    await b.connect()
    assert await b.list("/") == [] and len(b.seen_host_key) == 64
    assert seen[0][2] is None and seen[-1][2] == "Basic " + base64.b64encode(b"u:p").decode()
    with pytest.raises(ExternError):
        await b.list("/weg")  # a redirect to another server is not followed
    await b.close()
    known = b.seen_host_key
    b = webdav.WebdavBackend("127.0.0.1", port, "nas.example.com", "u", "p", True, known)
    await b.connect()
    await b.close()

    serve("two", port)
    seen.clear()
    for remembered in (known, webdav.TRUSTED):
        b = webdav.WebdavBackend("127.0.0.1", port, "nas.example.com", "u", "p", True, remembered)
        with pytest.raises(ExternError) as e:
            await b.connect()
        assert e.value.code == "host_key" and seen == []


def test_webdav_answers():
    with pytest.raises(ExternError):
        webdav.parse_multistatus(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>')
    with pytest.raises(ExternError):
        webdav.parse_multistatus(b"<a")
    [(path, e)] = webdav.parse_multistatus(
        b'<D:multistatus xmlns:D="DAV:"><D:response><D:href>http://x/a%20b/c%25.txt</D:href>'
        b"<D:propstat><D:prop><D:resourcetype/><D:getcontentlength>12</D:getcontentlength>"
        b"<D:getlastmodified>Tue, 22 Dec 2026 10:00:00 GMT</D:getlastmodified></D:prop>"
        b"</D:propstat></D:response></D:multistatus>"
    )
    assert path == "/a b/c%.txt" and e.name == "c%.txt" and e.size == 12 and not e.is_dir
    assert e.mtime and e.mtime.hour == 10


def test_free_name():
    assert transfers._free("a.txt", {"a.txt", "a (2).txt"}) == "a (3).txt"
