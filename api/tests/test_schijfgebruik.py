"""Disk usage (plugin schijfgebruik; app/schijfgebruik.py, routers/schijfgebruik.py): your own
files. The disk of the server is in tests/test_schijfscan.py."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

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


async def test_the_map_goes_as_deep_as_it_stays_visible(world, client, admin_headers):
    r = await get(client, admin_headers)
    a = r["items"][0]
    b = next(c for c in a["children"] if c["name"] == "b")
    # A folder inside a folder shows what is in it too, and a folder knows its newest change
    assert [c["name"] for c in b["children"]] == ["deep.txt"]
    assert a["modified_at"] and r["folder"]["modified_at"] >= a["modified_at"]
    # What is too small to see stays out of the deeper levels, but never out of the totals
    c = await folder(client, admin_headers, world["b"], "c")
    await put(client, admin_headers, c, "huge.bin", b"z" * 400_000)
    await put(client, admin_headers, c, "tiny.txt", b"t")
    r = await get(client, admin_headers)
    b = next(x for x in r["items"][0]["children"] if x["name"] == "b")
    deep = next(x for x in b["children"] if x["name"] == "c")
    assert [x["name"] for x in deep["children"]] == ["huge.bin"]
    assert deep["size"] == 400_001 and deep["files"] == 2


async def test_per_year_per_size_and_by_name(world, client, admin_headers, settings):
    async with maker(settings)() as s:
        old = datetime(2019, 12, 31, 23, 0, tzinfo=UTC)
        await s.execute(
            update(Node).where(Node.id == uuid.UUID(world["deep"])).values(modified_at=old)
        )
        await s.commit()
    r = await get(client, admin_headers, "/overzicht")
    assert r["months"][0] == {"key": "2019-12", "size": 500, "files": 1}
    assert sum(m["files"] for m in r["months"]) == 3
    # 30 bytes is under 1 KiB (class 1), 500 bytes too
    assert r["sizes"] == [{"key": "1", "from": 1, "size": 1030, "files": 3}]
    r = await get(client, admin_headers, "/bestanden", year=2019)
    assert [i["name"] for i in r["items"]] == ["deep.txt"]
    r = await get(client, admin_headers, "/bestanden", year=2019, month=12)
    assert [i["name"] for i in r["items"]] == ["deep.txt"]
    r = await get(client, admin_headers, "/bestanden", year=2019, month=11)
    assert r["items"] == []
    r = await get(client, admin_headers, "/bestanden", klasse=1, sort="name")
    assert [i["name"] for i in r["items"]] == ["copy.txt", "deep.txt", "small.txt"]
    assert (await get(client, admin_headers, "/bestanden", klasse=2))["items"] == []
    r = await get(client, admin_headers, "/bestanden", sort="small")
    assert r["items"][0]["name"] == "small.txt"
    # A part of the name, capitals do not matter; * and ? are wildcards for the whole name
    for q, names in (
        ("EEP", ["deep.txt"]),
        ("*.txt", ["copy.txt", "deep.txt", "small.txt"]),
        ("c?py*", ["copy.txt"]),
        ("100%", []),
    ):
        r = await get(client, admin_headers, "/bestanden", q=q, sort="name")
        assert [i["name"] for i in r["items"]] == names, q


async def test_leftovers_and_empty_folders(world, client, admin_headers):
    top = world["top"]
    for name, data in (
        (".DS_Store", b"x" * 10),
        ("Thumbs.db", b"x" * 20),
        ("~$report.docx", b"x" * 30),
        ("._photo.jpg", b"x" * 40),
        ("draft.TMP", b"x" * 50),
        ("notes.txt~", b"x" * 60),
        ("empty.txt", b""),
        ("under_score.txt", b"x" * 70),  # no leftover: _ is not a wildcard
        ("tmp.txt", b"x" * 80),
    ):
        await put(client, admin_headers, top, name, data)
    r = await get(client, admin_headers, "/overzicht")
    assert r["junk"] == {"size": 210, "count": 7}
    r = await get(client, admin_headers, "/bestanden", junk=True)
    assert {i["name"] for i in r["items"]} == {
        "._photo.jpg",
        ".DS_Store",
        "~$report.docx",
        "draft.TMP",
        "empty.txt",
        "notes.txt~",
        "Thumbs.db",
    }
    # Of a chain of empty folders only the highest; a folder with a file below it is not empty
    hollow = await folder(client, admin_headers, top, "hollow")
    await folder(client, admin_headers, hollow, "inner")
    await folder(client, admin_headers, world["b"], "void")
    assert (await get(client, admin_headers, "/overzicht"))["empty_folders"] == 2
    r = await get(client, admin_headers, "/mappen", leeg=True)
    assert [(i["path"], i["files"]) for i in r["items"]] == [("a/b/void", 0), ("hollow", 0)]
    assert (await get(client, admin_headers, "/overzicht", folder=world["a"]))["empty_folders"] == 1
