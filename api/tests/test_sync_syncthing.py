"""Plugin sync (docs/synchroniseren.md) tegen een echte Syncthing: koppelen, een map delen,
bestanden in twee richtingen, wijzigen, verwijderen, hernoemen en een conflict. Wordt
overgeslagen zonder syncthing (apt install syncthing; of SYNCTHING_BIN=/pad/naar/syncthing voor
een andere versie)."""

from __future__ import annotations

import asyncio
import os
import shutil
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.db import get_engine
from app.main import app
from app.plugins import catalog, runtime
from app.storage import BlobStore
from app.sync import ident
from app.sync.engine import Engine
from app.sync.fs import Fs
from tests.syncthing_helper import BINARY, NEWEST_WINS, Syncthing, free_port, until

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not BINARY, reason="syncthing is niet geïnstalleerd"),
]
API = "/api/v1/sync"


@pytest.fixture
async def platform(settings, client, admin):
    port = free_port()
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        await plugins.store(
            session, "sync", installed=True, enabled=True,
            options={"port": port, "local_discovery": False, "device_name": "Testplatform"},
        )  # fmt: skip
    rt = runtime.Runtime(app, settings)
    rt._mount(catalog.by_id()["sync"])
    engine = Engine(settings, ident.load(settings))
    task = asyncio.create_task(engine.run())
    headers = admin[0]
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    try:
        yield SimpleNamespace(port=port, engine=engine, headers=headers, me=me)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        rt._unmount("sync")


async def tree(settings, user_id: str, root: str) -> dict[str, tuple[bool, bytes | None, str]]:
    """pad → (map?, inhoud, node-id) van de map in het platform."""
    fs = Fs(settings, uuid.UUID(user_id))
    items = await fs.tree(uuid.UUID(root))
    blobs = BlobStore(settings.blob_dir)
    paths = {uuid.UUID(root): ""}
    out = {}
    for it in items:
        if str(it.id) == root:
            continue
        base = paths.get(it.parent_id)
        if base is None:
            continue
        path = f"{base}/{it.name}" if base else it.name
        paths[it.id] = path
        data = None
        if not it.is_dir:
            data = blobs.path(it.blob).read_bytes() if it.blob and it.size else b""
        out[path] = (it.is_dir, data, str(it.id))
    return out


def local(root: Path) -> dict[str, bytes | None]:
    out = {}
    for p in root.rglob("*"):
        rel = p.relative_to(root).as_posix()
        if rel.startswith(".stfolder") or ".syncthing." in rel or rel.startswith(".stversions"):
            continue
        if p.is_symlink():
            # Not followed: it can arrive before what it points to
            out[rel] = os.readlink(p).encode()
            continue
        out[rel] = None if p.is_dir() else p.read_bytes()
    return out


async def upload(client, headers, folder: str, name: str, data: bytes) -> dict:
    r = await client.put(f"/api/v1/files/{folder}/upload", headers=headers,
                         params={"name": name, "conflict": "replace"}, content=data)  # fmt: skip
    assert r.status_code == 201, r.text
    return r.json()


async def test_syncthing_twee_richtingen(platform, client, settings, tmp_path):
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        ov = (await client.get(API, headers=h)).json()
        pid = ov["device_id"]
        assert ov["running"] is False or ov["running"] is True
        r = await client.post(f"{API}/devices", headers=h, json={
            "device_id": st.id, "name": "laptop", "addresses": [f"tcp://127.0.0.1:{st.port}"],
        })  # fmt: skip
        assert r.status_code == 201, r.text
        await st.add_device(pid, f"tcp://127.0.0.1:{platform.port}")
        r = await client.post(
            f"{API}/folders",
            headers=h,
            json={"label": "Gedeeld", "devices": [st.id], "rescan_s": 10},
        )
        assert r.status_code == 201, r.text
        fid = r.json()["folder_id"]

        async def connected() -> bool:
            c = (await st.connections()).get(pid) or {}
            return bool(c.get("connected"))

        await until(connected, 30, what="verbonden")
        # Syncthing ziet de map die het platform aanbiedt
        await until(lambda: _offered(st, fid), 30, what="map aangeboden")

        data_dir = tmp_path / "stdata"
        data_dir.mkdir()
        (data_dir / "a.txt").write_text("hallo van syncthing")
        (data_dir / "sub").mkdir()
        big = os.urandom(3 * 1024 * 1024 + 123)
        (data_dir / "sub" / "groot.bin").write_bytes(big)
        await st.add_folder(fid, data_dir, [pid])

        ov = (await client.get(API, headers=h)).json()
        root = ov["folders"][0]["node_id"]
        await upload(client, h, root, "c.txt", b"van het platform")
        user_id = platform.me["id"]

        async def platform_has(path: str, data: bytes) -> bool:
            t = await tree(settings, user_id, root)
            return path in t and t[path][1] == data

        await until(lambda: platform_has("a.txt", b"hallo van syncthing"), 60, what="a.txt")
        await until(lambda: platform_has("sub/groot.bin", big), 60, what="groot.bin")
        await until(lambda: (data_dir / "c.txt").exists()
                    and (data_dir / "c.txt").read_bytes() == b"van het platform",
                    60, what="c.txt bij syncthing")  # fmt: skip

        async def in_sync() -> bool:
            done = (await st.completion(fid, pid)).get("completion")
            status = await st.status(fid)
            return done == 100 and status.get("needTotalItems") == 0

        await until(in_sync, 60, what="syncthing klaar")

        # Wijzigen bij Syncthing: de oude inhoud blijft als versie in het platform
        (data_dir / "a.txt").write_text("gewijzigd")
        await st.scan(fid)
        await until(lambda: platform_has("a.txt", b"gewijzigd"), 60, what="a.txt gewijzigd")
        node = (await tree(settings, user_id, root))["a.txt"][2]
        versions = (await client.get(f"/api/v1/files/{node}/versions", headers=h)).json()
        assert len(versions) >= 1

        # Wijzigen in het platform
        await upload(client, h, root, "c.txt", b"nieuw van het platform")
        await until(lambda: (data_dir / "c.txt").read_bytes() == b"nieuw van het platform",
                    60, what="c.txt gewijzigd bij syncthing")  # fmt: skip

        # Hernoemen in het platform: bij Syncthing ook (zonder opnieuw te versturen)
        groot = (await tree(settings, user_id, root))["sub/groot.bin"][2]
        r = await client.patch(f"/api/v1/files/{groot}", headers=h, json={"name": "groot2.bin"})
        assert r.status_code == 200, r.text
        sub = data_dir / "sub"
        await until(lambda: (sub / "groot2.bin").exists() and not (sub / "groot.bin").exists(),
                    60, what="hernoemd")  # fmt: skip
        assert (data_dir / "sub" / "groot2.bin").read_bytes() == big

        # Verwijderen in het platform (naar de prullenbak): bij Syncthing weg
        c_node = (await tree(settings, user_id, root))["c.txt"][2]
        r = await client.delete(f"/api/v1/files/{c_node}", headers=h)
        assert r.status_code == 204, r.text
        await until(lambda: not (data_dir / "c.txt").exists(), 60, what="c.txt weg")

        # Verwijderen bij Syncthing: in het platform naar de prullenbak
        (data_dir / "sub" / "groot2.bin").unlink()
        await st.scan(fid)

        async def gone() -> bool:
            return "sub/groot2.bin" not in await tree(settings, user_id, root)

        await until(gone, 60, what="groot2.bin weg in het platform")

        # Een conflict: beide kanten wijzigen a.txt terwijl ze niet verbonden zijn
        await st.pause_device(pid, True)
        await until(lambda: _not_connected(st, pid), 30, what="gepauzeerd")
        (data_dir / "a.txt").write_text("versie van syncthing")
        await st.scan(fid)
        await asyncio.sleep(1.5)
        await upload(client, h, root, "a.txt", b"versie van het platform, later")
        await asyncio.sleep(2)
        await st.pause_device(pid, False)

        async def conflict_settled() -> bool:
            t = await tree(settings, user_id, root)
            mine = {k for k in t if k.startswith("a.sync-conflict-")}
            theirs = {k for k in local(data_dir) if k.startswith("a.sync-conflict-")}
            return (
                bool(mine)
                and mine == theirs
                and (t["a.txt"][1] == (data_dir / "a.txt").read_bytes())
            )

        await until(conflict_settled, 90, what="conflict aan beide kanten")
        t = await tree(settings, user_id, root)
        # De nieuwste wijziging (het platform) wint; die van Syncthing staat in de kopie
        assert t["a.txt"][1] == b"versie van het platform, later"
        copy = next(k for k in t if k.startswith("a.sync-conflict-"))
        assert t[copy][1] == b"versie van syncthing"

        # De kopie staat in Bestanden net voordat ze in de index staat (twee transacties): de
        # lijst met conflicten volgt een tel later
        async def conflicts_listed() -> bool:
            conflicts = (await client.get(f"{API}/conflicts", headers=h)).json()
            return [c["name"] for c in conflicts] == [copy]

        await until(conflicts_listed, 30, what="conflict in de lijst")

        async def overview_done() -> dict | None:
            ov = (await client.get(API, headers=h)).json()
            dev = ov["devices"][0]
            status = ov["folders"][0]["status"] or {}
            if (
                ov["running"]
                and dev["connection"]
                and dev["completion"].get(fid) == 100
                and status["summary"]["need"]["items"] == 0
            ):
                return ov
            print("overzicht", dev["completion"], status.get("summary"), status.get("errors"))
            return None

        ov = await until(overview_done, 30, step=1, what="overzicht bij")
        changes = (await client.get(f"{API}/folders/{ov['folders'][0]['id']}/changes",
                                    headers=h)).json()  # fmt: skip
        assert changes and {"name", "by", "deleted"} <= set(changes[0])
    except BaseException:
        print(st.log()[-6000:])
        raise
    finally:
        await st.stop()


async def _offered(st: Syncthing, folder_id: str) -> bool:
    pending = await st.pending_folders()
    return folder_id in pending


async def _not_connected(st: Syncthing, device_id: str) -> bool:
    c = (await st.connections()).get(device_id) or {}
    return not c.get("connected")


async def _share_encrypted(platform, client, st: Syncthing, password: str) -> tuple[str, str]:
    """Een map die het platform alleen versleuteld met deze Syncthing deelt: (map-ID, node)."""
    h = platform.headers
    pid = (await client.get(API, headers=h)).json()["device_id"]
    r = await client.post(f"{API}/devices", headers=h, json={
        "device_id": st.id, "name": "buiten", "addresses": [f"tcp://127.0.0.1:{st.port}"],
    })  # fmt: skip
    assert r.status_code == 201, r.text
    await st.add_device(pid, f"tcp://127.0.0.1:{platform.port}")
    r = await client.post(f"{API}/folders", headers=h, json={
        "label": "Geheim", "devices": [st.id], "rescan_s": 10, "passwords": {st.id: password},
    })  # fmt: skip
    assert r.status_code == 201, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["folders"][0]["encrypted"] == [st.id] and password not in str(ov)
    return r.json()["folder_id"], ov["folders"][0]["node_id"]


async def test_encrypted_with_an_untrusted_device(platform, client, settings, tmp_path):
    """Platform -> versleuteld apparaat -> een derde, vertrouwd apparaat met hetzelfde wachtwoord,
    en terug. Het platform en het derde apparaat kennen elkaar niet."""
    h = platform.headers
    outside, trusted = Syncthing(tmp_path / "buiten"), Syncthing(tmp_path / "thuis")
    await outside.start()
    await trusted.start()
    try:
        fid, root = await _share_encrypted(platform, client, outside, "een geheim")
        pid = (await client.get(API, headers=h)).json()["device_id"]
        big = os.urandom(3 * 1024 * 1024 + 5)
        await upload(client, h, root, "geheime naam.txt", b"geheime inhoud")
        await upload(client, h, root, "leeg.txt", b"")
        await upload(client, h, root, "groot é.bin", big)

        await outside.add_device(trusted.id, f"tcp://127.0.0.1:{trusted.port}")
        await trusted.add_device(outside.id, f"tcp://127.0.0.1:{outside.port}")
        far = tmp_path / "versleuteld"
        await outside.add_folder(fid, far, [pid, trusted.id], type="receiveencrypted")
        home = tmp_path / "open"
        await trusted.add_folder(fid, home, [], devices=[
            {"deviceID": outside.id, "encryptionPassword": "een geheim"},
        ])  # fmt: skip

        def arrived() -> bool:
            t = local(home)
            return t.get("geheime naam.txt") == b"geheime inhoud" and t.get("groot é.bin") == big

        await until(arrived, 90, what="ontsleuteld op het derde apparaat")
        await until(lambda: local(home).get("leeg.txt") == b"", 30, what="leeg bestand")
        stored = local(far)
        assert any(".syncthing-enc" in p for p in stored)
        assert not any("geheime" in p or "groot" in p for p in stored)
        assert not any(b"geheime inhoud" in (d or b"") or big[:64] in (d or b"") for d in
                       stored.values())  # fmt: skip

        async def complete() -> bool:
            ov = (await client.get(API, headers=h)).json()
            f = ov["folders"][0]["status"]
            return bool(f) and f["refused"] == {} and ov["devices"][0]["completion"] == {fid: 100.0}

        await until(complete, 30, what="het platform ziet dat alles er staat")

        # Terug: nieuw, gewijzigd en verwijderd op het derde apparaat
        (home / "sub").mkdir()
        back = os.urandom(300_000)
        (home / "sub" / "terug.bin").write_bytes(back)
        (home / "geheime naam.txt").write_text("gewijzigd")
        (home / "leeg.txt").unlink()
        await trusted.scan(fid)

        async def returned() -> bool:
            t = await tree(settings, platform.me["id"], root)
            return (
                t.get("sub/terug.bin", (0, None))[1] == back
                and t.get("geheime naam.txt", (0, None))[1] == b"gewijzigd"
                and "leeg.txt" not in t
            )

        await until(returned, 90, what="terug op het platform")
        assert not any(".syncthing-enc" in p for p in await tree(settings, platform.me["id"], root))
    finally:
        await outside.stop()
        await trusted.stop()


async def test_encrypted_folder_never_goes_out_in_the_clear(platform, client, settings, tmp_path):
    """Heeft het andere apparaat de map gewoon (niet versleuteld), of met een ander wachtwoord, dan
    gaat er niets over de lijn en staat de reden in het overzicht."""
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        fid, root = await _share_encrypted(platform, client, st, "een geheim")
        pid = (await client.get(API, headers=h)).json()["device_id"]
        await upload(client, h, root, "geheim.txt", b"geheime inhoud")
        await st.add_folder(fid, tmp_path / "gewoon", [pid])

        async def refused(why: str) -> bool:
            f = (await client.get(API, headers=h)).json()["folders"][0]["status"]
            return bool(f) and f["refused"] == {st.id: why}

        await until(lambda: refused("plain"), 40, what="geweigerd")
        await asyncio.sleep(4)
        assert local(tmp_path / "gewoon") == {}
        assert (await st.status(fid)).get("globalFiles") == 0

        # Zonder wachtwoord mag het wel: dan is het een gewone map
        ov = (await client.get(API, headers=h)).json()
        pk = ov["folders"][0]["id"]
        r = await client.put(f"{API}/folders/{pk}", headers=h, json={"passwords": {st.id: ""}})
        assert r.status_code == 200, r.text
        await until(lambda: local(tmp_path / "gewoon").get("geheim.txt") == b"geheime inhoud", 60,
                    what="gewoon gedeeld")  # fmt: skip
    finally:
        await st.stop()


async def test_speed_limit(platform, client, settings, tmp_path):
    """Met een limiet per apparaat duurt het zo lang als het moet, in twee richtingen."""
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        pid = (await client.get(API, headers=h)).json()["device_id"]
        r = await client.post(f"{API}/devices", headers=h, json={
            "device_id": st.id, "name": "laptop", "addresses": [f"tcp://127.0.0.1:{st.port}"],
            "send_kib": 200, "recv_kib": 200,
        })  # fmt: skip
        assert r.status_code == 201, r.text
        await st.add_device(pid, f"tcp://127.0.0.1:{platform.port}")
        r = await client.post(
            f"{API}/folders", headers=h, json={"label": "Traag", "devices": [st.id]}
        )
        fid = r.json()["folder_id"]
        root = (await client.get(API, headers=h)).json()["folders"][0]["node_id"]
        up, down = os.urandom(1_000_000), os.urandom(1_000_000)
        await upload(client, h, root, "op.bin", up)
        await st.add_folder(fid, tmp_path / "data", [pid])
        start = asyncio.get_running_loop().time()
        await until(lambda: local(tmp_path / "data").get("op.bin") == up, 60, 0.1, "verstuurd")
        assert asyncio.get_running_loop().time() - start > 4
        start = asyncio.get_running_loop().time()
        (tmp_path / "data" / "neer.bin").write_bytes(down)
        await st.scan(fid)

        async def there() -> bool:
            t = await tree(settings, platform.me["id"], root)
            return t.get("neer.bin", (0, None))[1] == down

        await until(there, 60, 0.2, "ontvangen")
        assert asyncio.get_running_loop().time() - start > 4
    finally:
        await st.stop()


# -- the rules of Syncthing 2, names, symlinks, ignored items and resuming ------------------------


async def _pair(platform, client, *sts: Syncthing, **folder) -> tuple[str, str, str, str]:
    """The platform knows these Syncthings and shares one folder with all of them:
    (folder ID, key of the folder, node in Files, device ID of the platform)."""
    h = platform.headers
    pid = (await client.get(API, headers=h)).json()["device_id"]
    for i, st in enumerate(sts):
        r = await client.post(f"{API}/devices", headers=h, json={
            "device_id": st.id, "name": f"toestel {i}",
            "addresses": [f"tcp://127.0.0.1:{st.port}"],
        })  # fmt: skip
        assert r.status_code == 201, r.text
        await st.add_device(pid, f"tcp://127.0.0.1:{platform.port}")
    r = await client.post(f"{API}/folders", headers=h, json={
        "label": "Gedeeld", "devices": [st.id for st in sts], "rescan_s": 10, **folder,
    })  # fmt: skip
    assert r.status_code == 201, r.text
    fid, pk = r.json()["folder_id"], r.json()["id"]
    ov = (await client.get(API, headers=h)).json()
    root = next(f["node_id"] for f in ov["folders"] if f["folder_id"] == fid)
    return fid, pk, root, pid


async def _contents(settings, platform, root: str) -> dict[str, bytes | None]:
    t = await tree(settings, platform.me["id"], root)
    return {path: found[1] for path, found in t.items()}


async def _scanned(platform, fid: str) -> None:
    """The platform has looked at Files again (a change there is in its index now)."""
    folder = platform.engine.folders[fid]
    before = folder.last_scan or 0.0
    folder.wake_scan.set()
    await until(lambda: (folder.last_scan or 0.0) > before, 30, 0.2, "platform gescand")


async def _done(st: Syncthing, fid: str, pid: str) -> bool:
    """This Syncthing needs nothing and sees the platform as complete."""
    done = (await st.completion(fid, pid)).get("completion")
    status = await st.status(fid)
    return done == 100 and status.get("needTotalItems") == 0 and status.get("state") == "idle"


async def _errors(client, platform, fid: str) -> dict[str, str]:
    ov = (await client.get(API, headers=platform.headers)).json()
    status = next(f for f in ov["folders"] if f["folder_id"] == fid)["status"] or {}
    return {e["name"]: e["error"] for e in status.get("errors") or []}


async def _trash(client, platform, settings, root: str, path: str) -> None:
    node = (await tree(settings, platform.me["id"], root))[path][2]
    r = await client.delete(f"/api/v1/files/{node}", headers=platform.headers)
    assert r.status_code == 204, r.text


async def test_a_change_against_a_deletion(platform, client, settings, tmp_path):
    """One side changes a file while the other deletes it, apart from each other. Syncthing 2
    keeps the newest of the two (the loser stays as a conflict copy), Syncthing 1 always keeps
    the change. The platform follows the devices of the folder, so both sides end up equal."""
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        fid, _pk, root, pid = await _pair(platform, client, st)
        data = tmp_path / "data"
        data.mkdir()
        names = ("a.txt", "b.txt", "c.txt", "d.txt")
        for name in names:
            (data / name).write_text(f"begin {name}")
        await st.add_folder(fid, data, [pid])

        async def all_there() -> bool:
            return set(names) <= set(await _contents(settings, platform, root))

        await until(all_there, 60, what="alles op het platform")
        await until(lambda: _done(st, fid, pid), 60, what="bij")
        assert platform.engine.folders[fid].newest is NEWEST_WINS

        await st.pause_device(pid, True)
        await until(lambda: _not_connected(st, pid), 30, what="gepauzeerd")
        # a: changed here, deleted there later       b: changed there, deleted here later
        # c: deleted here, changed there later       d: deleted there, changed here later
        await upload(client, h, root, "a.txt", b"platform a")
        (data / "b.txt").write_text("toestel b")
        await _trash(client, platform, settings, root, "c.txt")
        (data / "d.txt").unlink()
        await st.scan(fid)
        await _scanned(platform, fid)
        await asyncio.sleep(2.5)
        (data / "a.txt").unlink()
        await _trash(client, platform, settings, root, "b.txt")
        (data / "c.txt").write_text("toestel c")
        await upload(client, h, root, "d.txt", b"platform d")
        await st.scan(fid)
        await _scanned(platform, fid)
        await asyncio.sleep(1)
        await st.pause_device(pid, False)

        async def settled() -> dict | None:
            here = await _contents(settings, platform, root)
            return here if here == local(data) and await _done(st, fid, pid) else None

        here = await until(settled, 120, what="beide kanten gelijk")
        assert here["c.txt"] == b"toestel c" and here["d.txt"] == b"platform d"
        copies = {k.split(".sync-conflict-")[0]: v for k, v in here.items() if "conflict" in k}
        if NEWEST_WINS:
            # The deletion was the newest: the file is gone, the change stays as a copy
            assert "a.txt" not in here and "b.txt" not in here
            assert copies == {"a": b"platform a", "b": b"toestel b"}
        else:
            assert here["a.txt"] == b"platform a" and here["b.txt"] == b"toestel b"
            assert copies == {}
        assert await _errors(client, platform, fid) == {}
    except BaseException:
        print(st.log()[-6000:])
        raise
    finally:
        await st.stop()


async def test_a_folder_with_ignored_files_is_deleted_elsewhere(platform, client, settings,
                                                               tmp_path):  # fmt: skip
    """(?d) in front of an ignore pattern: such a file may go when it is all that keeps a
    folder from being deleted. Without it the folder stays, and the error says why."""
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        fid, pk, root, pid = await _pair(platform, client, st, ignore="(?d)Thumbs.db\n*.bak\n")
        data = tmp_path / "data"
        for folder in ("weg", "blijft"):
            (data / folder).mkdir(parents=True)
            (data / folder / "x.txt").write_text(folder)
        await st.add_folder(fid, data, [pid])

        async def both() -> dict | None:
            t = await tree(settings, platform.me["id"], root)
            return t if "weg/x.txt" in t and "blijft/x.txt" in t else None

        t = await until(both, 60, what="beide mappen op het platform")
        await upload(client, h, t["weg"][2], "Thumbs.db", b"miniaturen")
        await upload(client, h, t["blijft"][2], "oud.bak", b"reservekopie")
        await _scanned(platform, fid)
        await asyncio.sleep(2)
        assert "Thumbs.db" not in str(local(data)) and "oud.bak" not in str(local(data))
        await until(lambda: _done(st, fid, pid), 30, what="bij, ook met genegeerde bestanden")

        shutil.rmtree(data / "weg")
        shutil.rmtree(data / "blijft")
        await st.scan(fid)

        async def one_left() -> bool:
            here = await _contents(settings, platform, root)
            return set(here) == {"blijft", "blijft/oud.bak"}

        await until(one_left, 60, what="weg is weg, blijft blijft")
        errors = await until(lambda: _errors(client, platform, fid), 30, what="fout bij blijft")
        assert list(errors) == ["blijft"] and "(?d)" in errors["blijft"]

        r = await client.put(f"{API}/folders/{pk}", headers=h, json={"ignore": "(?d)*.bak\n"})
        assert r.status_code == 200, r.text

        async def empty() -> bool:
            return await _contents(settings, platform, root) == {}

        await until(empty, 90, what="ook blijft is weg")
        await until(lambda: _done(st, fid, pid), 30, what="bij")
    except BaseException:
        print(st.log()[-6000:])
        raise
    finally:
        await st.stop()


async def test_spaces_around_a_name_stay_on_the_device(platform, client, settings, tmp_path):
    """Files stores a name without the spaces around it; on the device the name stays what it
    was, also after a change in the platform."""
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        fid, _pk, root, pid = await _pair(platform, client, st)
        data = tmp_path / "data"
        (data / "map ").mkdir(parents=True)
        (data / " voor.txt").write_text("voor")
        (data / "achter.txt ").write_text("achter")
        (data / "map " / "in.txt").write_text("in de map")
        before = local(data)
        await st.add_folder(fid, data, [pid])
        want = {"voor.txt": b"voor", "achter.txt": b"achter", "map": None,
                "map/in.txt": b"in de map"}  # fmt: skip

        async def arrived() -> bool:
            return await _contents(settings, platform, root) == want

        await until(arrived, 60, what="op het platform, zonder de spaties")
        await _scanned(platform, fid)
        await until(lambda: _done(st, fid, pid), 60, what="bij")
        await asyncio.sleep(3)
        assert local(data) == before and await _errors(client, platform, fid) == {}

        # A change and a new file in the platform reach the device under its own names
        await upload(client, h, root, "voor.txt", b"gewijzigd in het platform")
        sub = (await tree(settings, platform.me["id"], root))["map"][2]
        await upload(client, h, sub, "nieuw.txt", b"nieuw")
        after = {**before, " voor.txt": b"gewijzigd in het platform", "map /nieuw.txt": b"nieuw"}
        await until(lambda: local(data) == after, 60, what="terug op het toestel")

        # A second name that is the same in Files: the first one keeps its place
        (data / "achter.txt").write_text("zonder spatie")
        await st.scan(fid)
        errors = await until(lambda: _errors(client, platform, fid), 60, what="botsing gemeld")
        assert list(errors) == ["achter.txt"] and "spaties" in errors["achter.txt"]
        assert (await _contents(settings, platform, root))["achter.txt"] == b"achter"
        assert local(data) == {**after, "achter.txt": b"zonder spatie"}
    except BaseException:
        print(st.log()[-6000:])
        raise
    finally:
        await st.stop()


async def test_symlinks_and_ignored_items_between_two_devices(platform, client, settings,
                                                             tmp_path):  # fmt: skip
    """Two devices that only know the platform. A symlink does not exist in Files but still
    reaches the other device; what the platform ignores does not, and yet both devices see the
    platform as complete."""
    h = platform.headers
    one, two = Syncthing(tmp_path / "een"), Syncthing(tmp_path / "twee")
    await one.start()
    await two.start()
    try:
        fid, pk, root, pid = await _pair(platform, client, one, two, ignore="*.iso\n")
        left, right = tmp_path / "links", tmp_path / "rechts"
        left.mkdir()
        (left / "doc.txt").write_text("document")
        (left / "groot.iso").write_bytes(b"schijf" * 1000)
        os.symlink("doc.txt", left / "naar-doc")
        await one.add_folder(fid, left, [pid])
        await two.add_folder(fid, right, [pid])

        def linked() -> bool:
            link = right / "naar-doc"
            return link.is_symlink() and os.readlink(link) == "doc.txt"

        await until(linked, 90, what="de symlink op het tweede toestel")
        await until(lambda: local(right).get("doc.txt") == b"document", 30, what="het document")
        assert await _contents(settings, platform, root) == {"doc.txt": b"document"}
        await until(lambda: _done(one, fid, pid), 60, what="het eerste toestel ziet alles bij")
        await until(lambda: _done(two, fid, pid), 60, what="het tweede toestel ook")
        assert not (right / "groot.iso").exists() and await _errors(client, platform, fid) == {}

        # No longer ignored: it comes after all, and goes on to the other device
        r = await client.put(f"{API}/folders/{pk}", headers=h, json={"ignore": ""})
        assert r.status_code == 200, r.text
        await until(lambda: local(right).get("groot.iso") == b"schijf" * 1000, 90,
                    what="niet meer genegeerd")  # fmt: skip

        # The symlink goes on both devices when one of them deletes it
        (left / "naar-doc").unlink()
        await one.scan(fid)
        await until(lambda: not (right / "naar-doc").is_symlink(), 60, what="symlink weg")
        await until(lambda: _done(two, fid, pid), 60, what="bij")
    except BaseException:
        print(one.log()[-4000:], two.log()[-4000:])
        raise
    finally:
        await one.stop()
        await two.stop()


async def test_an_interrupted_download_goes_on(platform, client, settings, tmp_path, monkeypatch):
    """A file is only fetched when the disk has room for it; and what arrived before the
    connection broke is not fetched again."""
    h = platform.headers
    st = Syncthing(tmp_path / "st")
    await st.start()
    try:
        fid, _pk, root, pid = await _pair(platform, client, st)
        dev = (await client.get(API, headers=h)).json()["devices"][0]["id"]
        r = await client.put(f"{API}/devices/{dev}", headers=h, json={"recv_kib": 400})
        assert r.status_code == 200, r.text
        # The engine reads the configuration every few seconds: without the limit the whole
        # file is in before the connection can be broken
        limits = platform.engine.limits
        await until(lambda: st.id in limits and limits[st.id][1].rate == 400, 30, what="limiet")
        data = tmp_path / "data"
        data.mkdir()
        big = os.urandom(4 * 1024 * 1024)
        (data / "groot.bin").write_bytes(big)

        monkeypatch.setattr("app.sync.fs.diskguard.room", lambda path: 1024)
        await st.add_folder(fid, data, [pid])
        errors = await until(lambda: _errors(client, platform, fid), 60, what="geen ruimte")
        assert "schijf" in errors["groot.bin"]
        tmp = BlobStore(settings.blob_dir).tmp
        assert not list(tmp.glob("sync-part-*"))
        monkeypatch.undo()
        platform.engine.folders[fid].wake_pull.set()

        def part() -> int:
            return sum(p.stat().st_size for p in tmp.glob("sync-part-*"))

        await until(lambda: part() >= 1024 * 1024, 60, 0.2, "een deel binnen")
        await st.pause_device(pid, True)
        await until(lambda: _not_connected(st, pid), 30, what="verbinding weg")
        await until(lambda: platform.engine.connection(st.id) is None, 30, what="ook hier weg")
        kept = part()
        assert 1024 * 1024 <= kept < len(big) and kept % (128 * 1024) == 0, kept
        await st.pause_device(pid, False)

        async def whole() -> bool:
            return (await _contents(settings, platform, root)).get("groot.bin") == big

        await until(whole, 120, what="het hele bestand")
        conn = platform.engine.connection(st.id)
        assert conn is not None and conn.bytes_in < len(big) - kept + 512 * 1024
        assert not list(tmp.glob("sync-part-*"))
    finally:
        await st.stop()
