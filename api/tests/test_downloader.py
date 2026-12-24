"""Downloader (plugin downloader; app/downloader, routers/downloader.py). De servers zijn
nagebootst met een httpx.MockTransport, met Range zoals een echte server."""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import uuid

import httpx
import pytest
from sqlalchemy import select

from app import plugins
from app.downloader import fetch, links
from app.downloader import service as svc
from app.main import app
from app.models import DlItem, Notification
from app.plugins import catalog, runtime
from tests.factories import maker
from tests.test_files import mkdir, root

pytestmark = pytest.mark.anyio
API = "/api/v1/downloader"
BIG = os.urandom(20 * 1024 * 1024 + 123)
SMALL = b"hallo downloader\n" * 1000


def test_manifest():
    p = catalog.by_id()["downloader"]
    assert p.builtin and p.old_default_on and p.migrations == ("0062", "0079")
    assert p.menu == "bestanden" and p.data_dirs == ("downloader",)
    assert p.tasks == ("app.downloader.service:loop",)


def test_links():
    text = """Kijk: https://example.com/a.zip, en ftp://ftp.test/pub/b.iso
    magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Iets
    https://www.youtube.com/watch?v=abcdefghijk  (dubbel: https://example.com/a.zip)
    https://example.com/film.torrent
    # niet: mailto:x@y.z"""
    found = links.find(text)
    assert found == [
        "https://example.com/a.zip",
        "ftp://ftp.test/pub/b.iso",
        "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Iets",
        "https://www.youtube.com/watch?v=abcdefghijk",
        "https://example.com/film.torrent",
    ]
    assert [links.kind_of(u) for u in found] == ["http", "ftp", "torrent", "video", "torrent"]
    assert links.kind_of("magnet:?dn=x") is None
    assert links.clean_name("../../etc/passwd") == "passwd"
    assert links.clean_name("a:b*c?.txt") == "a_b_c_.txt"
    assert links.name_from_url("https://x.test/map/Mijn%20film.mkv?x=1") == "Mijn film.mkv"
    assert links.name_from_disposition("attachment; filename*=UTF-8''caf%C3%A9.pdf") == "café.pdf"
    assert links.is_archive("a.zip") and links.is_archive("x.part1.rar")
    assert not links.is_archive("x.part2.rar") and not links.is_archive("film.mkv")


@pytest.fixture
def server(monkeypatch):
    """files.test: /groot (20 MB, Range), /klein (zonder Range), /pagina (HTML), /weg (404)."""
    state = {"requests": [], "fail_after": None, "files": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append((request.url.path, request.headers.get("range")))
        path = request.url.path
        if path in state["files"]:
            kind = {"content-type": "application/octet-stream"}
            return httpx.Response(200, content=state["files"][path], headers=kind)
        if path == "/klein":
            return httpx.Response(
                200,
                content=SMALL,
                headers={
                    "content-type": "text/plain",
                    "content-disposition": 'attachment; filename="klein.txt"',
                },
            )
        if path == "/pagina":
            return httpx.Response(200, text="<html></html>", headers={"content-type": "text/html"})
        if path in ("/groot", "/archief.zip"):
            body = BIG
            m = re.match(r"bytes=(\d+)-(\d*)", request.headers.get("range", ""))
            if not m:
                return httpx.Response(200, content=body, headers={"accept-ranges": "bytes"})
            a, b = int(m.group(1)), int(m.group(2) or len(body) - 1)
            return httpx.Response(
                206,
                content=body[a : b + 1],
                headers={
                    "content-range": f"bytes {a}-{b}/{len(body)}",
                    "content-type": "application/octet-stream",
                    "etag": '"v1"',
                },
            )
        return httpx.Response(404)

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(fetch.httpx, "AsyncClient", client)
    return state


async def test_http_in_stukken_en_hervatten(tmp_path, server):
    work = tmp_path / "w"
    p = fetch.Progress()
    out = await fetch.http("http://files.test/groot", work, p, parts=4)
    assert out.read_bytes() == BIG and out.name == "groot"
    assert p.parts == 4 and p.size == len(BIG)
    ranges = [r for path, r in server["requests"] if path == "/groot"]
    assert len(ranges) == 5  # het eerste verzoek + 4 stukken

    # Hervatten: twee stukken half binnen, dan verder vanaf daar
    work2 = tmp_path / "w2"
    work2.mkdir()
    step = len(BIG) // 4
    segs = [[k * step, (k + 1) * step - 1 if k < 3 else len(BIG) - 1] for k in range(4)]
    plan = {"name": "groot", "total": len(BIG), "ranges": True, "validator": '"v1"', "segs": segs}
    fetch._save(work2, plan)
    (work2 / "part.0").write_bytes(BIG[: step // 2])
    (work2 / "part.2").write_bytes(BIG[2 * step : 2 * step + 1000])
    server["requests"].clear()
    out = await fetch.http("http://files.test/groot", work2, fetch.Progress(), parts=4)
    assert out.read_bytes() == BIG
    asked = sorted(r for _, r in server["requests"])
    assert f"bytes={step // 2}-{step - 1}" in asked
    assert f"bytes={2 * step + 1000}-{3 * step - 1}" in asked


async def test_http_zonder_range_html_en_fouten(tmp_path, server):
    out = await fetch.http("http://files.test/klein", tmp_path / "a", fetch.Progress())
    assert out.name == "klein.txt" and out.read_bytes() == SMALL
    with pytest.raises(fetch.NotAFile):
        await fetch.http("http://files.test/pagina", tmp_path / "b", fetch.Progress())
    with pytest.raises(fetch.FetchError) as e:
        await fetch.http("http://files.test/weg", tmp_path / "c", fetch.Progress())
    assert e.value.code == "status_404" and not e.value.retry
    with pytest.raises(fetch.FetchError) as e:
        await fetch.http("http://files.test/groot", tmp_path / "d", fetch.Progress(), max_bytes=10)
    assert e.value.code == "too_big"
    # Eigen netwerk: geweigerd zonder lan
    with pytest.raises(fetch.FetchError) as e:
        await fetch.http("http://127.0.0.1/klein", tmp_path / "e", fetch.Progress())
    assert e.value.code == "private"


@pytest.fixture
async def rt(settings, client, monkeypatch):
    # The tests drive the queue themselves (_run). The plugin's own loop (service.loop) would
    # pick the same queued items in the background, and on a slow runner it won the race: the
    # item stayed "active" for the test (seen on PostgreSQL in CI).
    monkeypatch.setattr(
        catalog,
        "PLUGINS",
        tuple(
            dataclasses.replace(p, tasks=()) if p.id == "downloader" else p for p in catalog.PLUGINS
        ),
    )
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _run(settings) -> svc.Runner:
    runner = svc.Runner(settings)
    while await runner.tick():
        await runner.wait()
    await runner.wait()
    return runner


async def test_naar_bestanden_en_naar_pc(client, admin, settings, rt, server):
    headers, _ = admin
    top = (await root(client, headers))["folder"]["id"]
    folder = await mkdir(client, headers, top, "Downloads")
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/groot\nhttp://files.test/klein", "folder_id": folder},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    pkg = r.json()
    assert pkg["name"] == "2 links" and pkg["folder_name"] == "Downloads"
    assert [i["kind"] for i in pkg["items"]] == ["http", "http"]
    await _run(settings)
    state = (await client.get(API, headers=headers)).json()
    items = state["packages"][0]["items"]
    assert [i["state"] for i in items] == ["done", "done"], items
    assert items[0]["size"] == len(BIG) and items[0]["node_id"]
    listing = (await client.get(f"/api/v1/files/{folder}/children", headers=headers)).json()
    names = sorted(n["name"] for n in listing["children"])
    assert names == ["groot", "klein.txt"]
    async with maker(settings)() as session:
        n = (
            await session.scalars(select(Notification).where(Notification.kind == "download"))
        ).all()
        assert len(n) == 2 and n[0].link == f"/map/{folder}"

    # Naar de pc: blijft op de server tot de browser het ophaalt
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/klein", "target": "pc"},
        headers=headers,
    )
    pid = r.json()["id"]
    await _run(settings)
    pkg = next(
        p for p in (await client.get(API, headers=headers)).json()["packages"] if p["id"] == pid
    )
    item = pkg["items"][0]
    assert item["state"] == "done" and item["file"]
    link = (await client.post(f"{API}/items/{item['id']}/link", headers=headers)).json()["url"]
    got = await client.get(link)
    assert got.status_code == 200 and got.content == SMALL
    assert (await client.get(link.replace("token=", "token=x"))).status_code == 401
    assert "klein.txt" in got.headers["content-disposition"]
    # Weg: ook het bestand
    assert (await client.delete(f"{API}/pakketten/{pid}", headers=headers)).status_code == 204
    assert not (svc.root(settings) / "pc" / item["id"]).exists()


async def test_pauze_hervat_en_fouten(client, admin, settings, rt, server):
    headers, _ = admin
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/weg https://www.youtube.com/watch?v=abcdefghijk "
              "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
              "target": "pc"},
        headers=headers,
    )  # fmt: skip
    items = r.json()["items"]
    # Zonder YouTube-helper geen video; een torrent kan niet naar de pc
    assert items[1]["state"] == "failed" and items[1]["error"] == "video_off"
    assert items[2]["state"] == "failed" and items[2]["error"] == "torrent_pc"
    pkg = (await client.post(f"{API}/items/{items[0]['id']}/pauze", headers=headers)).json()
    assert pkg["items"][0]["state"] == "paused"
    assert await svc.Runner(settings).tick() == 0  # gepauzeerd: niets
    await client.post(f"{API}/items/{items[0]['id']}/hervat", headers=headers)
    await _run(settings)
    async with maker(settings)() as session:
        row = await session.get(DlItem, uuid.UUID(items[0]["id"]))
        assert row.state == "failed" and row.error == "status_404"
    # Een webpagina zonder video-helper: mislukt als webpage
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/pagina", "target": "pc"},
        headers=headers,
    )
    await _run(settings)
    async with maker(settings)() as session:
        row = await session.get(DlItem, uuid.UUID(r.json()["items"][0]["id"]))
        assert row.state == "failed" and row.error == "webpage"
    # Scannen kan alleen met de virusscan aan
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/klein", "target": "pc", "scan": True},
        headers=headers,
    )
    assert r.status_code == 409 and r.json()["detail"]["code"] == "downloader_scan_off"
    r = await client.post(f"{API}/pakketten", json={"links": "niets hier"}, headers=headers)
    assert r.status_code == 422


async def test_clamav_vinkje(client, admin, settings, rt, server, monkeypatch):
    from app import virusscan

    headers, _ = admin
    async with maker(settings)() as s:
        await plugins.store(s, "virusscan", installed=True, enabled=True)
    found = {"klein.txt": "Eicar-Test-Signature"}

    async def scan(host, port, path):
        return found.get(path.name)

    monkeypatch.setattr(virusscan, "scan_file", scan)
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/klein", "target": "pc", "scan": True},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    await _run(settings)
    item = (await client.get(API, headers=headers)).json()["packages"][0]["items"][0]
    assert item["state"] == "infected" and item["virus"] == "Eicar-Test-Signature"
    assert not item["file"]
    async with maker(settings)() as session:
        n = (
            await session.scalars(select(Notification).where(Notification.kind == "download"))
        ).all()
        assert n[-1].params["state"] == "failed" and "Eicar" in n[-1].params["reason"]

    # Schoon: gewoon klaar
    found.clear()
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/klein", "target": "pc", "scan": True},
        headers=headers,
    )
    await _run(settings)
    pkg = next(
        p
        for p in (await client.get(API, headers=headers)).json()["packages"]
        if p["id"] == r.json()["id"]
    )
    assert pkg["items"][0]["state"] == "done" and pkg["items"][0]["file"]


async def test_niet_voor_gasten_en_niet_van_een_ander(client, admin, settings, rt, server):
    headers, _ = admin
    r = await client.post(
        f"{API}/pakketten",
        json={"links": "http://files.test/klein", "target": "pc"},
        headers=headers,
    )
    item = r.json()["items"][0]["id"]
    from tests.test_files import new_user

    other = await new_user(client, headers, "ander@example.nl")
    assert (await client.post(f"{API}/items/{item}/link", headers=other)).status_code == 404
    assert (await client.delete(f"{API}/items/{item}", headers=other)).status_code == 404


async def test_ftp_hervatten(client, admin, settings, tmp_path):
    """Tegen de eigen FTP-server van het platform (plugin nas-ftp)."""
    import asyncio
    import threading

    from app.nas import ftp as nasftp
    from tests.test_extern import give
    from tests.test_files import put
    from tests.test_nas_sftp import app_password, free_port

    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    try:
        headers, _ = admin
        await give(client, headers, "ftp")
        login, password = await app_password(client, headers)
        top = (await root(client, headers))["folder"]["id"]
        data = os.urandom(300_000)
        assert (await put(client, headers, top, "iso.bin", data)).status_code in (200, 201)
        port, lo = free_port(), free_port()
        conf = nasftp.Conf(port=port, passive=(lo, lo), public_ip="", tls_only=False)
        listener, _ = await nasftp.start(settings, conf, "127.0.0.1")
        try:
            from urllib.parse import quote

            url = f"ftp://{quote(login)}:{quote(password)}@127.0.0.1:{port}/iso.bin"
            work = tmp_path / "f"
            with pytest.raises(fetch.FetchError) as e:
                await asyncio.to_thread(fetch.ftp, url, work, fetch.Progress(), threading.Event())
            assert e.value.code == "private"
            # Half binnen: verder met REST
            work.mkdir()
            (work / "part.0").write_bytes(data[:100_000])
            p = fetch.Progress()
            out = await asyncio.to_thread(fetch.ftp, url, work, p, threading.Event(), lan=True)
            assert out.read_bytes() == data and out.name == "iso.bin" and p.size == len(data)
        finally:
            listener.close()
    finally:
        await r.stop()
        del app.state.plugins


# --- download hours, archive passwords and Click'n'Load -------------------------------------------


def test_download_hours():
    from datetime import UTC, datetime

    assert svc.hours("1:00", "07:00") == ("01:00", "07:00")
    for frm, to in (("", ""), ("01:00", ""), (None, "x"), ("25:00", "07:00"), ("07:00", "7:00")):
        assert svc.hours(frm, to) is None

    def at(hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 12, 22, hour, minute, tzinfo=UTC)  # an hour later in Brussels

    night, day = ("23:00", "07:00"), ("09:00", "17:00")
    assert [svc.open_now(night, "Europe/Brussels", at(h)) for h in (21, 22, 3, 6)] == [
        False, True, True, False,
    ]  # fmt: skip
    assert [svc.open_now(day, "Europe/Brussels", at(h)) for h in (7, 8, 15, 16)] == [
        False, True, True, False,
    ]  # fmt: skip
    assert svc.open_now(None, "Europe/Brussels")


async def test_wait_for_the_hours_or_start_now(client, admin, settings, rt, server, monkeypatch):
    headers, _ = admin
    r = await client.put(
        "/api/v1/admin/plugins/downloader/options",
        json={"values": {"from": "01:00", "to": "07:00"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    is_open = [False]
    monkeypatch.setattr(svc, "open_now", lambda *_: is_open[0])
    ids = []
    for _ in range(2):
        r = await client.post(
            f"{API}/pakketten",
            json={"links": "http://files.test/klein", "target": "pc"},
            headers=headers,
        )
        ids.append(r.json()["id"])
    await _run(settings)

    async def states() -> dict[str, str]:
        body = (await client.get(API, headers=headers)).json()
        assert body["caps"]["hours"] == ["01:00", "07:00"] and body["caps"]["open"] is is_open[0]
        return {p["id"]: p["items"][0]["state"] for p in body["packages"]}

    assert await states() == {ids[0]: "queued", ids[1]: "queued"}
    r = await client.post(f"{API}/pakketten/{ids[1]}/nu", headers=headers)
    assert r.status_code == 200 and r.json()["start_now"] is True
    await _run(settings)
    assert await states() == {ids[0]: "queued", ids[1]: "done"}
    is_open[0] = True
    await _run(settings)
    assert (await states())[ids[0]] == "done"


async def test_archive_passwords_are_sealed_and_used(client, admin, settings, rt, server):
    from app.models import DlPackage
    from tests.tools.test_archive_password import RAR

    if shutil.which("unar") is None:
        pytest.skip("unar ontbreekt")
    headers, _ = admin
    async with maker(settings)() as s:
        await plugins.store(s, "tools", installed=True, enabled=True)
    server["files"]["/a.rar"] = RAR.read_bytes()
    top = (await root(client, headers))["folder"]["id"]
    out = {}
    for words in (["fout"], ["fout", "password"]):
        folder = await mkdir(client, headers, top, f"map{len(words)}")
        r = await client.post(
            f"{API}/pakketten",
            json={"links": "http://files.test/a.rar", "folder_id": folder, "extract": True,
                  "passwords": words},
            headers=headers,
        )  # fmt: skip
        assert r.status_code == 201 and "password" not in r.text.replace("a.rar", "")
        async with maker(settings)() as s:
            pkg = await s.get(DlPackage, uuid.UUID(r.json()["id"]))
            assert words[0] not in pkg.passwords
            assert svc.passwords_of(settings, pkg) == words
        await _run(settings)
        body = (await client.get(API, headers=headers)).json()
        item = next(p for p in body["packages"] if p["id"] == r.json()["id"])["items"][0]
        listing = await client.get(f"/api/v1/files/{folder}/children", headers=headers)
        out[len(words)] = (
            item["state"], item["error"], sorted(n["name"] for n in listing.json()["children"])
        )  # fmt: skip
    # Without the right password the archive itself still arrives
    assert out == {
        1: ("done", "unpack_password", ["a.rar"]),
        2: ("done", None, ["a", "a.rar"]),
    }


async def test_click_n_load(client, admin, rt):
    import base64

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    headers, _ = admin
    key = b"1234567890987654"
    text = b"http://files.test/a.zip\r\nhttp://files.test/b.zip"
    text += b"\0" * (-len(text) % 16)
    enc = Cipher(algorithms.AES(key), modes.CBC(key)).encryptor()
    crypted = base64.b64encode(enc.update(text) + enc.finalize()).decode()
    jk = "function f(){ return '" + key.hex() + "';}"

    async def ask(crypted: str, jk: str, headers=headers):
        return await client.post(f"{API}/cnl", json={"crypted": crypted, "jk": jk}, headers=headers)

    r = await ask(crypted.replace("+", " "), jk)
    assert r.json() == {"links": ["http://files.test/a.zip", "http://files.test/b.zip"]}
    for a, b in ((crypted, "function f(){ return g() }"), ("AAAA", jk), ("%%%", jk),
                 (crypted, jk.replace("31", "32", 1))):  # fmt: skip
        r = await ask(a, b)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "downloader_cnl"
    assert (await ask(crypted, jk, {})).status_code == 401

    r = await client.get(f"{API}/click-n-load.user.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")
    assert r.text.startswith("// ==UserScript==") and "__BASE__" not in r.text
