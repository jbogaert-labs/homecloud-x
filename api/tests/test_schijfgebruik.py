"""Disk usage (plugin schijfgebruik; app/schijfgebruik.py, routers/schijfgebruik.py)."""

from __future__ import annotations

import os
import uuid
from datetime import timedelta
from threading import Event

import pytest
from sqlalchemy import func, select, update

from app import schijfgebruik as S
from app.main import app
from app.models import Blob, Node, Version, now
from app.plugins import runtime
from tests.factories import maker
from tests.test_files import new_user

pytestmark = pytest.mark.anyio
API = "/api/v1/schijfgebruik"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def root(client, headers) -> str:
    return (await client.get("/api/v1/auth/me", headers=headers)).json()["root_id"]


async def folder(client, headers, parent, name) -> str:
    r = await client.post(f"/api/v1/files/{parent}/folders", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def put(client, headers, parent, name, data: bytes) -> str:
    url = f"/api/v1/files/{parent}/upload"
    r = await client.put(url, params={"name": name}, content=data, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def get(client, headers, where="", **params):
    r = await client.get(f"{API}{where}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def admin_headers(admin):
    return admin[0]


@pytest.fixture
async def world(rt, client, admin_headers):
    top = await root(client, admin_headers)
    a = await folder(client, admin_headers, top, "a")
    b = await folder(client, admin_headers, a, "b")
    return {
        "top": top,
        "a": a,
        "b": b,
        "deep": await put(client, admin_headers, b, "deep.txt", b"x" * 500),
        "copy": await put(client, admin_headers, a, "copy.txt", b"x" * 500),
        "small": await put(client, admin_headers, top, "small.txt", b"y" * 30),
    }


async def test_the_sizes_add_up_along_the_tree(world, client, admin_headers):
    r = await get(client, admin_headers)
    assert r["folder"]["size"] == 1030 and r["folder"]["files"] == 3
    assert [(i["name"], i["size"]) for i in r["items"]] == [("a", 1000), ("small.txt", 30)]
    assert {c["name"] for c in r["items"][0]["children"]} == {"b", "copy.txt"}
    assert r["rest"] == 0
    r = await get(client, admin_headers, folder=world["b"])
    assert [p["name"] for p in r["path"]][1:] == ["a", "b"]
    assert [i["name"] for i in r["items"]] == ["deep.txt"]


async def test_overview_largest_and_scope(world, client, admin_headers, settings):
    r = await get(client, admin_headers, "/overzicht")
    assert r["duplicates"] == 500 and r["trash"] == 0
    assert sum(t["size"] for t in r["types"]) == 1030
    assert [(a["key"], a["files"]) for a in r["ages"]] == [("month", 3)]

    async with maker(settings)() as s:
        old = now() - timedelta(days=400)
        await s.execute(
            update(Node).where(Node.id == uuid.UUID(world["deep"])).values(modified_at=old)
        )
        await s.commit()
    r = await get(client, admin_headers, "/bestanden", age="two_years")
    assert [(i["name"], i["path"]) for i in r["items"]] == [("deep.txt", "a/b")]
    r = await get(client, admin_headers, "/bestanden", folder=world["a"], sort="old")
    assert [i["name"] for i in r["items"]] == ["deep.txt", "copy.txt"]
    r = await get(client, admin_headers, "/mappen")
    assert {(i["path"], i["size"]) for i in r["items"]} == {("a", 500), ("a/b", 500), ("", 30)}


async def test_trash_does_not_count(world, client, admin_headers):
    await client.delete(f"/api/v1/files/{world['a']}", headers=admin_headers)
    r = await get(client, admin_headers)
    assert r["folder"]["size"] == 30 and [i["name"] for i in r["items"]] == ["small.txt"]
    assert (await get(client, admin_headers, "/overzicht"))["trash"] == 1000


async def test_only_your_own_files(world, client, admin_headers):
    other = await new_user(client, admin_headers, "kim@example.com")
    assert (await get(client, other))["folder"]["size"] == 0
    for path in ("", "/overzicht", "/bestanden", "/mappen"):
        r = await client.get(f"{API}{path}", params={"folder": world["a"]}, headers=other)
        assert r.status_code == 404, path
    r = await client.post(f"{API}/versies", json={"folder": world["a"]}, headers=other)
    assert r.status_code == 404
    assert (await client.get(f"{API}/server", headers=other)).status_code == 403


async def test_clean_up_versions(world, client, admin_headers, settings):
    for data in (b"1" * 10, b"2" * 20, b"3" * 40):
        url = f"/api/v1/files/{world['small']}/content"
        r = await client.put(url, content=data, headers=admin_headers)
        assert r.status_code == 200, r.text
    r = await get(client, admin_headers)
    assert r["folder"]["versions"] == 60 and r["folder"]["size"] == 1040
    # Of recent versions nothing goes
    body = {"keep": 0, "older_days": 5}
    r = await client.post(f"{API}/versies", json=body, headers=admin_headers)
    assert r.json() == {"removed": 0, "bytes": 0}
    r = await client.post(f"{API}/versies", json={"keep": 1}, headers=admin_headers)
    assert r.json() == {"removed": 2, "bytes": 40}
    async with maker(settings)() as s:
        assert await s.scalar(select(func.count()).select_from(Version)) == 1
        # The content itself is gone too: the current file, one version and x*500
        assert await s.scalar(select(func.count()).select_from(Blob)) == 3
    r = await client.get(f"/api/v1/files/{world['small']}/content", headers=admin_headers)
    assert r.content == b"3" * 40


def test_scan(tmp_path):
    (tmp_path / "d" / "e").mkdir(parents=True)
    (tmp_path / "d" / "e" / "big").write_bytes(b"x" * 100_000)
    os.link(tmp_path / "d" / "e" / "big", tmp_path / "d" / "same")
    (tmp_path / "loop").symlink_to(tmp_path)
    entries, complete = S.scan(str(tmp_path), Event())
    assert complete and entries[0].name == "d"
    # A hard link counts once, a symlink is not followed
    assert 100_000 <= entries[0].size < 200_000 and entries[0].files == 2
    assert {c.name for c in entries[0].children} == {"e", "same"}
    stop = Event()
    stop.set()
    assert S.scan(str(tmp_path), stop) == ([], False)


async def test_server_stays_inside_its_roots(world, client, admin_headers, settings):
    data = settings.data_dir
    (data / "map").mkdir()
    (data / "map" / "f").write_bytes(b"x" * 5000)
    r = await get(client, admin_headers, "/server", root="data")
    assert r["complete"] and "map" in {i["name"] for i in r["items"]}
    assert (await get(client, admin_headers, "/server", root="data", path="map"))["path"] == "map"
    (data / "out").symlink_to("/etc")
    for path in ("../..", "out", "nothing"):
        r = await client.get(
            f"{API}/server", params={"root": "data", "path": path}, headers=admin_headers
        )
        assert r.status_code == 404, path
