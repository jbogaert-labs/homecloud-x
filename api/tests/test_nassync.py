"""NAS-sync in twee richtingen (app/nassync.py, migratie 0039): het plan uit P, N en S, en een
echte ronde tegen een map die de NAS speelt."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app import nassync
from app.models import NasEntry, NasUser, Node, User, Version
from app.nassync import NItem, PItem, SItem, decide
from app.storage import BlobStore
from tests.arr.test_subs import maker
from tests.test_files import mkdir, new_user, put, root

pytestmark = pytest.mark.anyio
ID = uuid.uuid4()


def f(sha="a", size=1, mtime=1):
    return PItem("file", ID, sha, size), NItem("file", size, mtime), SItem("file", sha, size, mtime)


def test_plan_basis():
    p_, n_, s_ = f()
    # Nieuw aan één kant
    assert decide({"x": p_}, {}, {}).push == ["x"]
    assert decide({}, {"x": n_}, {}).pull == ["x"]
    # Gelijk: niets
    plan = decide({"x": p_}, {"x": n_}, {"x": s_})
    assert not (plan.push or plan.pull or plan.conflict or plan.trash_p or plan.trash_nas)
    # Gewijzigd aan één kant
    assert decide({"x": PItem("file", ID, "b", 1)}, {"x": n_}, {"x": s_}).push == ["x"]
    assert decide({"x": p_}, {"x": NItem("file", 1, 2)}, {"x": s_}).pull == ["x"]
    # Aan beide kanten
    plan = decide({"x": PItem("file", ID, "b", 1)}, {"x": NItem("file", 2, 2)}, {"x": s_})
    assert plan.conflict == ["x"]
    # Weg aan één kant, de andere ongewijzigd: weg
    assert decide({"x": p_}, {}, {"x": s_}).trash_p == ["x"]
    assert decide({}, {"x": n_}, {"x": s_}).trash_nas == ["x"]
    # Weg aan één kant, de andere gewijzigd: wijzigen wint
    assert decide({"x": PItem("file", ID, "b", 1)}, {}, {"x": s_}).push == ["x"]
    assert decide({}, {"x": NItem("file", 1, 5)}, {"x": s_}).pull == ["x"]
    # Aan beide kanten weg, en aan beide kanten nieuw
    assert decide({}, {}, {"x": s_}).forget == ["x"]
    assert decide({"x": p_}, {"x": n_}, {}).compare == ["x"]


def test_plan_mappen():
    d = PItem("dir", ID), NItem("dir"), SItem("dir")
    p_, n_, s_ = f()
    # Een map weg op de NAS, niets eronder gewijzigd: de map als geheel naar de prullenbak
    plan = decide({"m": d[0], "m/x": p_}, {}, {"m": d[2], "m/x": s_})
    assert plan.trash_p == ["m"] and plan.deletions({"m": d[2], "m/x": s_}) == 1
    # ... maar met iets nieuws eronder in het platform: de map komt terug op de NAS
    plan = decide({"m": d[0], "m/x": p_, "m/y": p_}, {}, {"m": d[2], "m/x": s_})
    assert plan.mkdir_nas == ["m"] and plan.push == ["m/y"] and plan.trash_p == ["m/x"]
    # Een map weg in het platform: als geheel naar .verwijderd
    assert decide({}, {"m": d[1], "m/x": n_}, {"m": d[2], "m/x": s_}).trash_nas == ["m"]
    # Nieuwe mappen
    assert decide({"m": d[0]}, {}, {}).mkdir_nas == ["m"]
    assert decide({}, {"m": d[1]}, {}).mkdir_p == ["m"]
    # Map tegen bestand
    assert decide({"m": d[0]}, {"m": n_}, {}).odd == ["m"]


def test_namen():
    assert nassync.to_nas('a:b?c*"<>|\\') == "a：b？c＊＂＜＞｜＼"
    assert nassync.from_nas(nassync.to_nas("x: y?")) == "x: y?"
    now = datetime(2026, 12, 1, 4, 5, tzinfo=UTC)
    assert (
        nassync.conflict_name("rapport.docx", now) == "rapport (conflict NAS 2026-12-01 0405).docx"
    )
    assert nassync.conflict_name("LEESMIJ", now) == "LEESMIJ (conflict NAS 2026-12-01 0405)"
    with pytest.raises(ValueError):
        nassync.check_folder("../x")
    assert nassync.check_folder(" eva ") == "eva"


def old(path, seconds=3600):
    t = datetime.now(UTC).timestamp() - seconds
    os.utime(path, (t, t))


async def setup(client, admin, settings, tmp_path):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.org")
    home = (await root(client, eva))["folder"]["id"]
    docs = await mkdir(client, eva, home, "Docs")
    a = (await put(client, eva, docs, "a.txt", b"een")).json()
    await put(client, eva, home, "b:c.txt", b"twee")
    async with maker(settings)() as session:
        user = await session.scalar(select(User).where(User.email == "eva@example.org"))
        session.add(NasUser(user_id=user.id, folder="eva"))
        await session.commit()
        uid = user.id
    return eva, home, docs, a, uid, tmp_path / "nas"


async def sync(settings, nas, uid, **kw):
    async with maker(settings)() as session:
        nu = await session.get(NasUser, uid)
        return await nassync.run_user(session, BlobStore(settings.blob_dir), nas, nu, **kw)


async def test_twee_richtingen(client, admin, settings, tmp_path, monkeypatch):
    monkeypatch.setattr(nassync, "MIN_AGE_S", 0)
    eva, home, docs, a, uid, nas = await setup(client, admin, settings, tmp_path)
    nas.mkdir()
    stats = await sync(settings, nas, uid)
    base = nas / "eva"
    assert (base / "Docs" / "a.txt").read_bytes() == b"een"
    assert (base / "b：c.txt").read_bytes() == b"twee"
    assert stats["naar_nas"] == 2 and stats["bestanden"] == 2
    # Een tweede ronde doet niets
    assert "naar_nas" not in await sync(settings, nas, uid)

    # Op de NAS: een nieuw bestand en een gewijzigd
    (base / "Docs" / "nieuw.txt").write_bytes(b"van de nas")
    (base / "Docs" / "a.txt").write_bytes(b"een, gewijzigd")
    old(base / "Docs" / "a.txt", 7200)
    stats = await sync(settings, nas, uid)
    assert stats["naar_platform"] == 2
    kids = (await client.get(f"/api/v1/files/{docs}/children", headers=eva)).json()["children"]
    assert sorted(k["name"] for k in kids) == ["a.txt", "nieuw.txt"]
    data = await client.get(f"/api/v1/files/{a['id']}/content", headers=eva)
    assert data.content == b"een, gewijzigd"
    async with maker(settings)() as session:  # de oude inhoud werd een versie
        assert await session.scalar(select(Version.id).where(Version.node_id == uuid.UUID(a["id"])))

    # In het platform hernoemd: op de NAS hernoemd, niet gekopieerd
    r = await client.patch(f"/api/v1/files/{a['id']}", json={"name": "A.txt"}, headers=eva)
    assert r.status_code == 200
    stats = await sync(settings, nas, uid)
    assert stats.get("verplaatst_nas") == 1 and "naar_verwijderd" not in stats
    assert (base / "Docs" / "A.txt").read_bytes() == b"een, gewijzigd"
    assert not (base / "Docs" / "a.txt").exists()

    # In het platform weggegooid: op de NAS naar .verwijderd
    assert (await client.delete(f"/api/v1/files/{a['id']}", headers=eva)).status_code == 204
    await sync(settings, nas, uid)
    day = datetime.now(UTC).date().isoformat()
    assert (base / ".verwijderd" / day / "Docs" / "A.txt").read_bytes() == b"een, gewijzigd"

    # Op de NAS weggegooid: in het platform naar de prullenbak
    (base / "Docs" / "nieuw.txt").unlink()
    stats = await sync(settings, nas, uid)
    assert stats["prullenbak"] == 1
    kids = (await client.get(f"/api/v1/files/{docs}/children", headers=eva)).json()["children"]
    assert kids == []

    # Op de NAS hernoemd en verplaatst: dezelfde node in het platform
    async with maker(settings)() as session:
        bc = await session.scalar(select(Node).where(Node.name == "b:c.txt"))
    (base / "b：c.txt").rename(base / "Docs" / "bc.txt")
    stats = await sync(settings, nas, uid)
    assert stats.get("verplaatst_platform") == 1
    async with maker(settings)() as session:
        moved = await session.get(Node, bc.id)
        assert (moved.name, str(moved.parent_id), moved.deleted_at) == ("bc.txt", docs, None)


async def test_conflict_en_veiligheid(client, admin, settings, tmp_path, monkeypatch):
    monkeypatch.setattr(nassync, "MIN_AGE_S", 0)
    eva, home, docs, a, uid, nas = await setup(client, admin, settings, tmp_path)
    nas.mkdir()
    await sync(settings, nas, uid)
    base = nas / "eva"

    # Aan beide kanten gewijzigd: beide blijven
    (base / "Docs" / "a.txt").write_bytes(b"nas-versie")
    r = await put(client, eva, docs, "a.txt", b"platform-versie", conflict="replace")
    assert r.status_code == 201, r.text
    stats = await sync(settings, nas, uid)
    assert stats["conflicten"] == 1
    assert (base / "Docs" / "a.txt").read_bytes() == b"platform-versie"
    kids = (await client.get(f"/api/v1/files/{docs}/children", headers=eva)).json()["children"]
    names = sorted(k["name"] for k in kids)
    assert names[0] == "a (conflict NAS " + names[0][len("a (conflict NAS ") :]
    assert names[1] == "a.txt" and len(names) == 2

    # De map op de NAS leeg (share niet gemount): niets doen
    for p in sorted(base.rglob("*"), reverse=True):
        p.rmdir() if p.is_dir() else p.unlink()
    with pytest.raises(nassync.Held, match="leeg"):
        await sync(settings, nas, uid)
    # De map weg
    base.rmdir()
    with pytest.raises(nassync.Held, match="weg"):
        await sync(settings, nas, uid)
    kids = (await client.get(f"/api/v1/files/{docs}/children", headers=eva)).json()["children"]
    assert len(kids) == 2  # niets naar de prullenbak

    # Te veel verwijderingen tegelijk
    monkeypatch.setattr(nassync, "HOLD_MIN", 1)
    base.mkdir()
    (base / "x").write_bytes(b"")  # niet leeg
    with pytest.raises(nassync.Held, match="zouden verdwijnen"):
        await sync(settings, nas, uid)
    async with maker(settings)() as session:
        assert await session.scalar(select(NasEntry.path).where(NasEntry.user_id == uid))


async def test_beheer(client, admin, settings, tmp_path, monkeypatch):
    headers, _ = admin
    eva = await new_user(client, headers, "eva.de-vries@example.org")
    assert eva
    r = (await client.get("/api/v1/admin/nas", headers=headers)).json()
    assert r["available"] is False and r["enabled"] is False
    body = {"enabled": True, "every_min": 10}
    r = await client.put("/api/v1/admin/nas", json=body, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nas_off"

    monkeypatch.setattr(settings, "nas_dir", tmp_path)
    r = await client.put("/api/v1/admin/nas", json=body, headers=headers)
    assert r.status_code == 200 and r.json()["every_min"] == 10
    [u] = [u for u in r.json()["users"] if u["email"].startswith("eva")]
    assert u["folder"] is None
    url = f"/api/v1/admin/nas/users/{u['user_id']}"
    r = await client.put(url, json={"enabled": True}, headers=headers)
    [u] = [u for u in r.json()["users"] if u["email"].startswith("eva")]
    assert (u["folder"], u["enabled"]) == ("eva.de-vries", True)
    r = await client.put(url, json={"enabled": True, "folder": "../x"}, headers=headers)
    assert r.status_code == 422
    assert (await client.post(f"{url}/confirm", headers=headers)).status_code == 204
    assert (await client.post("/api/v1/admin/nas/run", headers=headers)).status_code == 204
    # Een gewone gebruiker niet
    assert (await client.get("/api/v1/admin/nas", headers=eva)).status_code == 403


# ---------------------------------------------------------------------------------------------
# NAS-map: een bibliotheek op de NAS, met één kopie (migratie 0040)


async def setup_map(client, admin, settings, tmp_path):
    from app.models import MediaLibrary, NasMap

    eva, home, docs, a, uid, nas = await setup(client, admin, settings, tmp_path)
    films = await mkdir(client, eva, home, "Films")
    film = (await put(client, eva, films, "film.mkv", b"film-a")).json()
    async with maker(settings)() as session:
        lib = MediaLibrary(owner_id=uid, root_id=uuid.UUID(films), kind="movies", name="Films")
        session.add(lib)
        await session.flush()
        session.add(NasMap(library_id=lib.id, folder="media/films"))
        await session.commit()
        lib_id = lib.id
    nas.mkdir()
    return eva, films, film, uid, lib_id, nas


async def map_sync(settings, nas, lib_id, **kw):
    from app.models import NasMap

    async with maker(settings)() as session:
        nm = await session.get(NasMap, lib_id)
        return await nassync.run_map(session, BlobStore(settings.blob_dir), nas, nm, **kw)


async def test_nas_map(client, admin, settings, tmp_path, monkeypatch):
    monkeypatch.setattr(nassync, "MIN_AGE_S", 0)
    eva, films, film, uid, lib_id, nas = await setup_map(client, admin, settings, tmp_path)
    blobs = BlobStore(settings.blob_dir)
    base = nas / "media" / "films"

    # De eerste ronde: wat er al in de bibliotheek stond, naar de NAS, en dan één kopie
    stats = await map_sync(settings, nas, lib_id)
    assert stats["naar_nas"] == 1 and stats["een_kopie"] == 1, stats
    assert (base / "film.mkv").read_bytes() == b"film-a"
    async with maker(settings)() as session:
        blob = blobs.path((await session.get(Node, uuid.UUID(film["id"]))).blob_id)
    assert blob.is_symlink() and blob.resolve() == (base / "film.mkv").resolve()
    data = await client.get(f"/api/v1/files/{film['id']}/content", headers=eva)
    assert data.content == b"film-a"
    # Replicatie per bibliotheek laat de symlink staan
    from app import blobsplit

    async with maker(settings)() as session:
        target = blobs.copies_dir(2)
        assert not await blobsplit._move(session, blobs, blob.name, target, 3)
    assert blob.is_symlink()

    # De gewone sync van eva slaat de bibliotheek over
    await sync(settings, nas, uid)
    assert (nas / "eva" / "Docs" / "a.txt").exists() and not (nas / "eva" / "Films").exists()

    # Nieuw op de NAS: in het platform, zonder kopie in de blob-opslag
    (base / "Nieuw").mkdir()
    (base / "Nieuw" / "nieuw.mkv").write_bytes(b"nieuw")
    stats = await map_sync(settings, nas, lib_id)
    assert stats["naar_platform"] == 1, stats
    async with maker(settings)() as session:
        node = await session.scalar(select(Node).where(Node.name == "nieuw.mkv"))
    assert blobs.path(node.blob_id).is_symlink()
    data = await client.get(f"/api/v1/files/{node.id}/content", headers=eva)
    assert data.content == b"nieuw"

    # Hernoemd op de NAS: dezelfde node, de symlink wijst mee
    (base / "Nieuw" / "nieuw.mkv").rename(base / "hernoemd.mkv")
    stats = await map_sync(settings, nas, lib_id)
    assert stats.get("verplaatst_platform") == 1 and stats.get("blob_verlegd") == 1, stats
    data = await client.get(f"/api/v1/files/{node.id}/content", headers=eva)
    assert data.content == b"nieuw"

    # Gewijzigd op de NAS: nieuwe inhoud, geen versie (die staat niet meer op de NAS)
    (base / "hernoemd.mkv").write_bytes(b"anders")
    old(base / "hernoemd.mkv", 7200)
    stats = await map_sync(settings, nas, lib_id)
    assert stats["naar_platform"] == 1, stats
    data = await client.get(f"/api/v1/files/{node.id}/content", headers=eva)
    assert data.content == b"anders"
    async with maker(settings)() as session:
        assert await session.scalar(select(Version.id).where(Version.node_id == node.id)) is None

    # Dezelfde inhoud ergens anders in het platform: de blob wordt weer een gewoon bestand,
    # zodat dat bestand heel blijft als het op de NAS verandert
    await put(client, eva, (await root(client, eva))["folder"]["id"], "kopie.mkv", b"anders")
    async with maker(settings)() as session:
        sha = (await session.get(Node, node.id)).blob_id
    assert not blobs.path(sha).is_symlink() and blobs.path(sha).read_bytes() == b"anders"
    await map_sync(settings, nas, lib_id)
    assert not blobs.path(sha).is_symlink()  # niet terug: kopie.mkv gebruikt het ook

    # In het platform weggegooid: op de NAS naar .verwijderd, de blob wijst mee
    assert (await client.delete(f"/api/v1/files/{film['id']}", headers=eva)).status_code == 204
    await map_sync(settings, nas, lib_id)
    day = datetime.now(UTC).date().isoformat()
    target = base / ".verwijderd" / day / "film.mkv"
    assert target.read_bytes() == b"film-a"
    assert blob.is_symlink() and blob.resolve() == target.resolve()


def tree(base):
    """Every path below base with its kind, size, mtime and content: to prove nothing changed."""
    out = {}
    for dirpath, dirs, files in os.walk(base):
        for name in dirs + files:
            path = os.path.join(dirpath, name)
            st = os.lstat(path)
            data = open(path, "rb").read() if name in files else None  # noqa: SIM115
            out[os.path.relpath(path, base)] = (st.st_mode, st.st_size, st.st_mtime_ns, data)
    return out


async def test_nas_map_alleen_lezen(client, admin, settings, tmp_path, monkeypatch):
    """Disk management D9 (0072): a read-only NAS map only brings files in and never writes to
    the folder, which can then be a read-only bind mount (the former TrueNAS pool)."""
    from app.models import NasMap

    monkeypatch.setattr(nassync, "MIN_AGE_S", 0)
    eva, films, film, uid, lib_id, nas = await setup_map(client, admin, settings, tmp_path)
    blobs = BlobStore(settings.blob_dir)
    base = nas / "media" / "films"
    async with maker(settings)() as session:
        (await session.get(NasMap, lib_id)).read_only = True
        await session.commit()

    # No folder: held, and nothing is made
    with pytest.raises(nassync.Held):
        await map_sync(settings, nas, lib_id)
    assert not base.exists()

    (base / "Sub").mkdir(parents=True)
    (base / "a.mkv").write_bytes(b"nas-a")
    (base / "Sub" / "b.mkv").write_bytes(b"nas-b")
    (base / "film.mkv").write_bytes(b"other")  # also in the library, with other content
    before = tree(base)
    stats = await map_sync(settings, nas, lib_id)
    assert stats["naar_platform"] == 2 and stats["alleen_lezen_anders"] == 1, stats
    assert tree(base) == before
    async with maker(settings)() as session:
        a = await session.scalar(select(Node).where(Node.name == "a.mkv"))
        mine = await session.get(Node, uuid.UUID(film["id"]))
    assert blobs.path(a.blob_id).is_symlink()
    assert (await client.get(f"/api/v1/files/{a.id}/content", headers=eva)).content == b"nas-a"
    # The platform keeps its own film.mkv, as a normal blob
    assert not blobs.path(mine.blob_id).is_symlink()
    assert (await client.get(f"/api/v1/files/{film['id']}/content", headers=eva)).content == (
        b"film-a"
    )

    # Thrown away in the platform: stays on the NAS, and does not come back
    assert (await client.delete(f"/api/v1/files/{a.id}", headers=eva)).status_code == 204
    # New in the platform: stays in the platform only
    await put(client, eva, films, "eigen.mkv", b"eigen")
    for _ in range(2):
        await map_sync(settings, nas, lib_id)
        assert tree(base) == before
        async with maker(settings)() as session:
            live = await session.scalars(
                select(Node.name).where(Node.name == "a.mkv", Node.deleted_at.is_(None))
            )
            assert list(live) == []

    # Gone on the NAS: to the trash of the platform
    (base / "Sub" / "b.mkv").unlink()
    before = tree(base)
    stats = await map_sync(settings, nas, lib_id)
    assert stats["prullenbak"] == 1, stats
    assert tree(base) == before
    async with maker(settings)() as session:
        b = await session.scalar(select(Node).where(Node.name == "b.mkv"))
    assert b.deleted_at is not None


async def test_nas_map_beheer(client, admin, settings, tmp_path, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(settings, "nas_dir", tmp_path)
    eva, films, film, uid, lib_id, nas = await setup_map(client, admin, settings, tmp_path)
    r = (await client.get("/api/v1/admin/nas", headers=headers)).json()
    [m] = r["maps"]
    assert (m["name"], m["folder"], m["enabled"], m["read_only"]) == (
        "Films",
        "media/films",
        True,
        False,
    )
    url = f"/api/v1/admin/nas/maps/{lib_id}"
    # In de map van een gebruiker, of erboven: nee
    r = await client.put(url, json={"enabled": True, "folder": "eva/films"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nas_folder_taken"
    r = await client.put(url, json={"enabled": True, "folder": "../x"}, headers=headers)
    assert r.status_code == 422
    # Een andere map zolang er nog niets gesynct is: mag (ook alleen lezen, 0072)
    r = await client.put(
        url, json={"enabled": True, "folder": "films", "read_only": True}, headers=headers
    )
    assert r.status_code == 200 and r.json()["maps"][0]["folder"] == "films"
    assert r.json()["maps"][0]["read_only"] is True
    r = await client.put(url, json={"enabled": True, "folder": "films"}, headers=headers)
    assert r.json()["maps"][0]["read_only"] is False
    # Een gebruiker in de map van een bibliotheek: nee
    r = await client.put(
        f"/api/v1/admin/nas/users/{uid}", json={"enabled": True, "folder": "films"}, headers=headers
    )
    assert r.status_code == 409
    # Na een ronde ligt de map vast
    await map_sync(settings, tmp_path, lib_id)
    r = await client.put(url, json={"enabled": False, "folder": "ander"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "nas_map_in_use"
    r = await client.put(url, json={"enabled": False, "folder": "films"}, headers=headers)
    assert r.status_code == 200 and r.json()["maps"][0]["files"] == 1
    assert (await client.post(f"{url}/confirm", headers=headers)).status_code == 204


async def test_migratie_0072_gelijk_aan_het_model(settings):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db import get_engine
    from app.models import Base

    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "nas_map" in repr(c)] == []


async def test_namen_die_alleen_in_hoofdletters_verschillen(client, admin, settings, tmp_path):
    """Bugaudit M6: twee namen die na NFC en casefold gelijk zijn, zijn op een NAS die geen
    hoofdletters onderscheidt (of namen normaliseert) één bestand. De eerste gaat mee, de tweede
    niet (een fout in de status), en niets gaat naar de prullenbak."""
    eva, home, docs, a, uid, nas = await setup(client, admin, settings, tmp_path)
    await put(client, eva, docs, "Café.jpg", b"groot")
    r = await put(client, eva, docs, "ander.jpg", b"klein")
    # Dezelfde naam in kleine letters en ontleed (NFD): de unieke index (lower(name), 0074) laat
    # dat door, en een NAS-client of een oudere versie kan zo'n naam gezet hebben
    twin = "cafe\u0301.jpg"
    async with maker(settings)() as session:
        node = await session.get(Node, uuid.UUID(r.json()["id"]))
        node.name = twin
        await session.commit()
    async with maker(settings)() as session:
        clashes: list[str] = []
        p = await nassync.platform_side(session, uid, uuid.UUID(home), frozenset(), clashes)
    names = {"Docs/Café.jpg", f"Docs/{twin}"}
    kept = names & set(p)
    assert len(kept) == 1 and clashes == sorted(names - kept)
    nas.mkdir()
    stats = await sync(settings, nas, uid)
    assert stats["fouten"] == 1 and any(clashes[0] in e for e in stats["laatste_fouten"])
    on_nas = [f for f in (nas / "eva" / "Docs").iterdir() if f.suffix == ".jpg"]
    assert len(on_nas) == 1
    stats = await sync(settings, nas, uid)
    assert "naar_prullenbak" not in stats and "prullenbak" not in str(stats)


@pytest.mark.anyio
async def test_niet_overschrijven_wat_tijdens_de_ronde_op_de_nas_wijzigde(tmp_path):
    """Bugaudit L10: _write controleert vlak voor het hernoemen of het doel nog is zoals de
    ronde het zag."""
    src = tmp_path / "bron"
    src.write_bytes(b"platform")
    target = tmp_path / "nas" / "a.txt"
    target.parent.mkdir()
    target.write_bytes(b"oud")
    st = target.stat()
    seen = NItem("file", st.st_size, st.st_mtime_ns)
    target.write_bytes(b"intussen gewijzigd")  # iemand op de NAS
    with pytest.raises(nassync.ChangedOnNas):
        nassync._write(src, target, None, seen)
    assert target.read_bytes() == b"intussen gewijzigd"
    assert not [p for p in target.parent.iterdir() if p.name.startswith(nassync.TMP_PREFIX)]
    # Niets gezien, maar nu staat er een: ook niet
    with pytest.raises(nassync.ChangedOnNas):
        nassync._write(src, target, None, None)
    st = target.stat()
    nassync._write(src, target, None, NItem("file", st.st_size, st.st_mtime_ns))
    assert target.read_bytes() == b"platform"
