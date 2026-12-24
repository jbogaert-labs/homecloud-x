"""Resumed downloads, the space on the disk during an upload, archives in a process of their own,
and Secure cookies behind a proxy."""

from __future__ import annotations

import zipfile

import pytest

from app import archive_work, diskguard
from app.routers import overdracht as od
from tests.conftest import ADMIN
from tests.factories import code_of
from tests.test_nas_sftp import rt  # noqa: F401
from tests.test_overdracht import API, PUB, upload
from tests.test_uploads import meta, root_id

LOGIN = {k: ADMIN[k] for k in ("email", "password")}
pytestmark = pytest.mark.anyio


async def _send(client, headers, size: int, **body):
    r = await client.post(API, json={"title": "Resume", **body}, headers=headers)
    assert r.status_code == 201, r.text
    t = r.json()
    await upload(client, headers, f"{API}/{t['id']}/tus", "a.txt", b"x" * size)
    opened = (await client.post(f"{PUB}/open", json={"token": t["url"].removeprefix("/o/")})).json()
    url = f"{PUB}/bestand/{opened['info']['files'][0]['id']}"
    return t, url, {"key": opened["key"]}


async def test_resumes_together_give_the_file_once(client, admin, rt):  # noqa: F811
    headers, _ = admin
    t, url, params = await _send(client, headers, 100, max_downloads=1)

    async def part(start: str):
        return await client.get(url, params=params, headers={"Range": f"bytes={start}"})

    assert (await client.get(url, params=params)).status_code == 200
    # In pieces, and in any order: together at most the size of the file
    for start, size in (("40-", 60), ("70-79", 10), ("70-", 30)):
        r = await part(start)
        assert r.status_code == 206 and len(r.content) == size
    r = await part("1-")
    assert r.status_code == 410 and code_of(r) == "transfer_used_up"
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert detail["downloads"] == 1
    assert sorted(e["size"] for e in detail["log"] if e["event"] == "resume") == [10, 30, 60]
    assert not od._resuming


async def test_upload_leaves_room_on_the_disk(client, admin, monkeypatch):
    headers, _ = admin
    tus = {**headers, "Tus-Resumable": "1.0.0"}
    parent = await root_id(client, headers)
    about = {"Upload-Metadata": meta(filename="a.txt", parent=parent)}

    monkeypatch.setattr(diskguard, "room", lambda path: 99)
    r = await client.post("/api/v1/tus", headers={**tus, **about, "Upload-Length": "100"})
    assert r.status_code == 507 and code_of(r) == "disk_full"

    monkeypatch.setattr(diskguard, "room", lambda path: 100)
    r = await client.post("/api/v1/tus", headers={**tus, **about, "Upload-Length": "100"})
    assert r.status_code == 201, r.text
    where = r.headers["Location"]
    patch = {**tus, "Upload-Offset": "0", "Content-Type": "application/offset+octet-stream"}
    # Meanwhile something else filled the disk
    monkeypatch.setattr(diskguard, "room", lambda path: 10)
    r = await client.patch(where, headers=patch, content=b"x" * 100)
    assert r.status_code == 507 and r.headers["Upload-Offset"] == "0"
    monkeypatch.setattr(diskguard, "room", lambda path: 100)
    r = await client.patch(where, headers=patch, content=b"x" * 100)
    assert r.status_code == 204


async def test_archive_in_its_own_process(tmp_path):
    src, out = tmp_path / "a.zip", tmp_path / "out"
    out.mkdir()
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("map/é.txt", b"hallo")
        z.writestr("../weg.txt", b"nee")
    found = await archive_work.unpack_apart(src, out, 1000)
    assert [(m.parts, m.is_dir, m.tmp.read_bytes()) for m in found] == [
        (("map", "é.txt"), False, b"hallo")
    ]
    assert found[0].mtime is not None
    with pytest.raises(archive_work.Fail) as e:
        await archive_work.unpack_apart(src, out, 3)
    assert e.value.code == "archive_too_big"
    src.write_bytes(b"geen archief")
    with pytest.raises(archive_work.Fail) as e:
        await archive_work.unpack_apart(src, out, 3)
    assert e.value.code == "archive_unreadable"


async def test_secure_cookie_and_notice_behind_an_unknown_proxy(client, admin):
    headers, _ = admin
    https = {"X-Forwarded-Proto": "https"}
    for extra, secure in ((https, True), ({}, False)):
        r = await client.post("/api/v1/auth/login", json=LOGIN, headers=extra)
        assert r.status_code == 200, r.text
        assert ("Secure" in r.headers["Set-Cookie"]) is secure
    r = await client.get("/api/v1/admin/status", headers={**headers, **https})
    assert "proxy_untrusted" in [n["code"] for n in r.json()["notices"]]
    r = await client.get("/api/v1/admin/status", headers=headers)
    assert "proxy_untrusted" not in [n["code"] for n in r.json()["notices"]]
