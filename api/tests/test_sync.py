"""Plugin sync (docs/synchroniseren.md): de losse onderdelen (apparaat-ID, BEP-berichten,
versievectoren, negeerpatronen, LZ4, QR-code, conflictnamen) en de API. Tegen een echte
Syncthing: tests/test_sync_syncthing.py."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import replace
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import netguard, plugins
from app.db import get_engine
from app.main import app
from app.models import Setting, SyncFile, SyncFolder, User
from app.plugins import catalog, runtime
from app.routers import sync as router
from app.sync import crypt, engine, ident, lz4, manage, proto, qr, store
from app.sync import folder as folder_module
from app.sync.conn import CLIENT_NAME, CLIENT_VERSION, follows_newest
from app.sync.engine import (
    IGNORED_KEY,
    STATUS_KEY,
    Engine,
    auto_addresses,
    parse_address,
    write_setting,
)
from app.sync.folder import Folder, conflict_name, edged, global_of, have, resume
from app.sync.ignore import Matcher
from app.sync.limit import Limit, limited
from tests.factories import code_of, maker
from tests.test_shares import person

pytestmark = pytest.mark.anyio
API = "/api/v1/sync"
FORMATTED = "P56IOI7-MZJNU2Y-IQGDREY-DM2MGTI-MGL3BXN-PQ6W5BM-TBBZ4TJ-XZWICQ2"


# -- los -------------------------------------------------------------------------------------------


def test_apparaat_id():
    raw = ident.parse_id(FORMATTED)
    assert ident.format_id(raw) == FORMATTED
    for variant in (
        "P56IOI7MZJNU2YIQGDREYDM2MGTIMGL3BXNPQ6W5BMTBBZ4TJXZWICQ2",
        "p56ioi7-mzjnu2y-iqgdrey-dm2mgti-mgl3bxn-pq6w5bm-tbbz4tj-xzwicq2",
        "P56IOI7 MZJNU2Y IQGDREY DM2MGTI MGL3BXN PQ6W5BM TBBZ4TJ XZWICQ2",
        "P56IOI7MZJNU2IQGDREYDM2MGTMGL3BXNPQ6W5BTBBZ4TJXZWICQ",  # zonder controletekens
    ):
        assert ident.parse_id(variant) == raw, variant
    with pytest.raises(ident.BadDeviceId):
        ident.parse_id(FORMATTED.replace("P56", "P57"))
    with pytest.raises(ident.BadDeviceId):
        ident.parse_id("kort")
    # Een nieuw certificaat: het ID is de SHA-256 ervan, en de sleutel hoort erbij
    cert, key = ident.new_certificate()
    raw = ident.check_pair(cert, key)
    assert len(raw) == 32 and ident.parse_id(ident.format_id(raw)) == raw
    other_cert, _ = ident.new_certificate()
    with pytest.raises(ident.BadDeviceId):
        ident.check_pair(other_cert, key)
    assert len(ident.short_text(ident.short_id(raw))) == 7


def test_berichten_heen_en_terug():
    fi = proto.FileInfo(
        name="map/é.txt", size=300_000, modified_s=1_700_000_000, modified_ns=123_456_000,
        modified_by=0xFEDCBA9876543210, version={1: 5, 0xFEDCBA9876543210: 7}, sequence=42,
        block_size=proto.MIN_BLOCK,
        blocks=[proto.Block(0, proto.MIN_BLOCK, b"a" * 32), proto.Block(proto.MIN_BLOCK,
                                                                         300_000 - proto.MIN_BLOCK,
                                                                         b"b" * 32)],
    )  # fmt: skip
    back = proto.FileInfo.decode(fi.encode())
    assert back == fi
    cc = proto.ClusterConfig([
        proto.Folder("abcde-fghij", "Foto's", proto.SEND_ONLY, devices=[
            proto.Device(b"x" * 32, "telefoon", ["dynamic", "tcp://1.2.3.4:22000"],
                         max_sequence=9, index_id=(1 << 64) - 5),
        ]),
    ])  # fmt: skip
    assert proto.ClusterConfig.decode(cc.encode()) == cc
    idx = proto.Index("abcde-fghij", [fi])
    assert proto.Index.decode(idx.encode()) == idx
    req = proto.Request(7, "f", "a/b", 131072, 131072, b"h" * 32, block_no=1)
    assert proto.Request.decode(req.encode()) == req
    # Onbekende velden worden overgeslagen
    extra = fi.encode() + proto.W().int(99, 5).str(98, "x").done()
    assert proto.FileInfo.decode(extra) == fi


def test_versievectoren():
    a, b = {1: 1, 2: 1}, {1: 1, 2: 2}
    assert proto.compare(a, a) == proto.EQUAL
    assert proto.compare(b, a) == proto.GREATER
    assert proto.compare(a, b) == proto.LESSER
    c = {1: 2, 2: 1}
    assert proto.concurrent(proto.compare(b, c))
    assert proto.compare(proto.merged(b, c), c) == proto.GREATER
    assert proto.updated({1: 5}, 1, 3) == {1: 6}
    assert proto.updated({1: 5}, 1, 100) == {1: 100}


def _row(device, version, *, deleted=False, ms=0, invalid=False):
    return store.Row(device=device, name="a", type=0, size=1, modified_s=ms, modified_ns=0,
                     modified_by=0, version=version, deleted=deleted, invalid=invalid,
                     sequence=1, block_size=0, blocks_hash=b"")  # fmt: skip


def test_globale_versie_en_conflicten():
    old, new = _row("x", {1: 1}), _row("y", {1: 1, 2: 1})
    assert global_of({"x": old, "y": new}) is new
    # Gelijktijdig: de jongste wijziging wint; wijzigen wint van verwijderen
    left, right = _row("x", {1: 2}, ms=10), _row("y", {2: 2}, ms=20)
    assert global_of({"x": left, "y": right}) is right
    gone = _row("y", {2: 3}, deleted=True, ms=30)
    assert global_of({"x": left, "y": gone}) is left
    # The rule of Syncthing 2: the newest wins, also when it is a deletion
    assert global_of({"x": left, "y": gone}, newest=True) is gone
    assert global_of({"x": left, "y": replace(gone, modified_s=5)}, newest=True) is left
    # A deletion that follows the change is no conflict, with either rule
    after = _row("y", {1: 2, 2: 3}, deleted=True, ms=1)
    assert global_of({"x": left, "y": after}) is after
    assert global_of({"x": left, "y": after}, newest=True) is after
    # Ongeldig telt niet mee
    assert global_of({"x": old, "y": _row("y", {9: 9}, invalid=True)}) is old
    assert have(None, gone) and not have(None, left) and have(left, left)


def test_negeerpatronen():
    # De eerste regel die past, beslist: de uitzondering staat dus voor *.tmp
    m = Matcher(
        "// commentaar\n!belangrijk.tmp\n*.tmp\n/alleen-hier\n(?i)THUMBS.db\nfoto's/**/cache\n"
    )
    assert m.ignored("a.tmp") and m.ignored("map/b.tmp")
    assert not m.ignored("belangrijk.tmp")
    assert m.ignored("alleen-hier") and m.ignored("alleen-hier/x")
    assert not m.ignored("sub/alleen-hier")
    assert m.ignored("thumbs.db") and m.ignored("x/Thumbs.DB")
    assert m.ignored("foto's/2024/cache") and m.ignored("foto's/2024/cache/x.jpg")
    assert m.ignored(".stfolder") and m.ignored("a/.stversions/x")
    assert not m.ignored("gewoon.txt")
    # (?d): may go when it is all that keeps a folder from being deleted
    m = Matcher("!(?d)bewaar.db\n(?d)(?i)thumbs.db\n(?d)cache\n*.bak\n")
    assert m.deletable("map/Thumbs.DB") and m.deletable("cache") and m.deletable("x/cache/y")
    assert m.ignored("oud.bak") and not m.deletable("oud.bak")
    assert not m.ignored("bewaar.db") and not m.deletable("bewaar.db")
    assert not m.deletable("gewoon.txt") and not m.deletable(".stversions/x")
    assert m.deletable("map/.syncthing.film.mkv.tmp") and m.deletable("~syncthing~a.tmp")


def test_lz4():
    data = b"hallo " * 100
    assert lz4.decompress(lz4.compress_literal(data), len(data)) == data
    # Letterlijk "abc", dan 9 bytes terug vanaf 3 terug (overlappend): "abcabcabcabc"
    block = bytes([0x35]) + b"abc" + bytes([3, 0])
    assert lz4.decompress(block, 12) == b"abcabcabcabc"
    with pytest.raises(lz4.Lz4Error):
        lz4.decompress(block, 11)


def test_qr_code():
    modules = qr.encode(FORMATTED)
    assert len(modules) == 37  # versie 5
    assert modules[0][:7] == [True] * 7  # zoekpatroon
    svg = qr.svg(FORMATTED)
    assert svg.startswith("<svg") and 'viewBox="0 0 45 45"' in svg


def test_conflictnaam_en_adressen():
    from datetime import UTC, datetime

    t = datetime(2026, 12, 7, 10, 11, 12, tzinfo=UTC)
    short = ident.short_id(ident.parse_id(FORMATTED))
    tag = ident.short_text(short)
    assert conflict_name("a.txt", short, t) == f"a.sync-conflict-20261207-101112-{tag}.txt"
    assert conflict_name("x.tar.gz", short, t).endswith(f"-{tag}.gz")
    assert conflict_name("noext", short, t) == f"noext.sync-conflict-20261207-101112-{tag}"
    assert parse_address("tcp://192.168.1.5:22001") == ("192.168.1.5", 22001)
    assert parse_address("tcp://nas.local") == ("nas.local", 22000)
    assert parse_address("tcp6://[fe80::1]:22000") == ("fe80::1", 22000)
    assert parse_address("quic://1.2.3.4:22000") is None
    assert parse_address("dynamic") == ("dynamic", 22000)  # geen schema: een hostnaam


async def test_adres_voor_je_apparaten_automatisch(settings):
    """Jonas 8-12: poort en VIP voorinvullen. Eerst PLATFORM_LAN_ADDRESS (het VIP), dan het
    Extern adres van NFS of FTP, dan het IP in de adresbalk; een domeinnaam niet (die gaat via
    Nginx Proxy Manager), loopback ook niet."""
    state = plugins.effective({})
    assert auto_addresses(settings, state, "media.example.com") == ""
    assert auto_addresses(settings, state, "127.0.0.1") == ""
    assert auto_addresses(settings, state, None) == ""
    assert auto_addresses(settings, state, "192.168.1.145") == "tcp://192.168.1.145:22000"
    assert auto_addresses(settings, state, "[fd00::5]") == "tcp://[fd00::5]:22000"
    state = plugins.effective({
        "nas-ftp": {"options": {"public_ip": "10.0.0.6"}},
        "sync": {"options": {"port": 22001}},
    })  # fmt: skip
    assert auto_addresses(settings, state, "192.168.1.145") == "tcp://10.0.0.6:22001"
    state["nas-nfs"]["options"] = {"address": "10.0.0.5"}
    assert auto_addresses(settings, state, "media.example.com") == "tcp://10.0.0.5:22001"
    vip = settings.model_copy(update={"lan_address": "192.168.1.145"})
    assert auto_addresses(vip, state, "media.example.com") == "tcp://192.168.1.145:22001"


def test_in_de_catalogus():
    p = catalog.by_id()["sync"]
    assert p.builtin and not p.default_on and p.migrations == ("0053", "0080")
    assert p.tasks == ("app.sync.engine:serve",) and p.routers == ("app.routers.sync:router",)
    assert {o.key for o in p.options} == {
        "port", "device_name", "addresses", "local_discovery", "send_kib", "recv_kib",
    }  # fmt: skip


# -- de API ----------------------------------------------------------------------------------------


@pytest.fixture
async def mounted(settings, client):
    rt = runtime.Runtime(app, settings)
    rt._mount(catalog.by_id()["sync"])
    yield
    rt._unmount("sync")


async def test_apparaten_en_mappen(client, admin, settings, mounted):
    h, _ = admin
    ov = (await client.get(API, headers=h)).json()
    assert ov["running"] is False and ov["devices"] == [] and ov["is_admin"]
    # Geen adres ingevuld en het VIP onbekend (de test draait op "test"): niets voorgesteld;
    # wie het platform via zijn IP opent, krijgt dat IP met de poort
    assert ov["addresses"] == []
    ov = (await client.get(f"http://192.168.1.145{API}", headers=h)).json()
    assert ov["addresses"] == ["tcp://192.168.1.145:22000"]
    # Beheer → Plugins toont het grijs in het lege veld; de poort staat er al (22000)
    body = (await client.get("http://192.168.1.145/api/v1/admin/plugins", headers=h)).json()
    sync = next(p for p in body["plugins"] if p["id"] == "sync")
    options = {o["key"]: o for o in sync["options"]}
    assert options["addresses"]["value"] == ""
    assert options["addresses"]["auto"] == "tcp://192.168.1.145:22000"
    assert options["port"]["value"] == 22000 and options["port"]["auto"] is None
    own = ov["device_id"]
    assert ident.parse_id(own)
    r = await client.get(f"{API}/qr.svg", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")

    r = await client.post(f"{API}/devices", headers=h, json={"device_id": "fout" * 14})
    assert r.status_code == 422 and code_of(r) == "sync_bad_device_id"
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": own})
    assert r.status_code == 422 and code_of(r) == "sync_own_device"
    r = await client.post(f"{API}/devices", headers=h,
                          json={"device_id": FORMATTED.lower(), "name": "Telefoon"})  # fmt: skip
    assert r.status_code == 201, r.text
    dev = r.json()
    assert dev["device_id"] == FORMATTED
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": FORMATTED})
    assert r.status_code == 409 and code_of(r) == "sync_device_exists"
    r = await client.post(f"{API}/devices", headers=h,
                          json={"device_id": ident.format_id(b"\x01" * 32),
                                "addresses": ["ftp://x"]})  # fmt: skip
    assert r.status_code == 422

    # Een map zonder gekozen map in Bestanden: Synchroniseren/<naam>
    other = ident.format_id(b"\x02" * 32)
    r = await client.post(f"{API}/folders", headers=h, json={"label": "Foto's", "devices": [other]})
    assert r.status_code == 422 and code_of(r) == "sync_unknown_device"
    r = await client.post(
        f"{API}/folders",
        headers=h,
        json={"label": "Foto's", "devices": [FORMATTED], "type": "sendonly"},
    )
    assert r.status_code == 201, r.text
    folder = r.json()
    assert len(folder["folder_id"]) == 11 and folder["folder_id"][5] == "-"
    ov = (await client.get(API, headers=h)).json()
    f = ov["folders"][0]
    assert f["path"] == "Synchroniseren/Foto's" and f["devices"] == [FORMATTED]
    assert f["type"] == "sendonly" and f["rescan_s"] == 60
    # Dezelfde map in Bestanden kan niet twee keer
    r = await client.post(f"{API}/folders", headers=h,
                          json={"label": "Nog eens", "node_id": f["node_id"]})  # fmt: skip
    assert r.status_code == 409 and code_of(r) == "sync_folder_used"
    # Hetzelfde map-ID ook niet
    r = await client.post(f"{API}/folders", headers=h,
                          json={"label": "X", "folder_id": folder["folder_id"]})  # fmt: skip
    assert r.status_code == 409 and code_of(r) == "sync_folder_taken"

    # Knoppen: overschrijven alleen bij verzenden, terugdraaien alleen bij ontvangen
    r = await client.post(f"{API}/folders/{folder['id']}/revert", headers=h)
    assert r.status_code == 409 and code_of(r) == "sync_not_receiveonly"
    r = await client.post(f"{API}/folders/{folder['id']}/override", headers=h)
    assert r.status_code == 204
    async with maker(settings)() as session:
        row = await session.scalar(select(SyncFolder))
        assert row.requested == "override"

    r = await client.put(
        f"{API}/folders/{folder['id']}",
        headers=h,
        json={"ignore": "*.tmp", "paused": True, "max_conflicts": -1},
    )
    assert r.status_code == 200, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["folders"][0]["ignore"] == "*.tmp" and ov["folders"][0]["paused"]

    # Een andere gebruiker ziet niets en mag niets
    oh, _ = await person(client, h, "lotte@example.nl")
    ov2 = (await client.get(API, headers=oh)).json()
    assert ov2["devices"] == [] and ov2["folders"] == [] and not ov2["is_admin"]
    r = await client.put(f"{API}/folders/{folder['id']}", headers=oh, json={"paused": False})
    assert r.status_code == 404
    r = await client.delete(f"{API}/devices/{dev['id']}", headers=oh)
    assert r.status_code == 404
    gh, _ = await person(client, h, "gast@example.nl", role="guest")
    r = await client.get(API, headers=gh)
    assert r.status_code == 403 and code_of(r) == "guest"

    # Apparaat weg: ook uit de mappen
    r = await client.delete(f"{API}/devices/{dev['id']}", headers=h)
    assert r.status_code == 204
    ov = (await client.get(API, headers=h)).json()
    assert ov["devices"] == [] and ov["folders"][0]["devices"] == []
    r = await client.delete(f"{API}/folders/{folder['id']}", headers=h)
    assert r.status_code == 204
    assert (await client.get(API, headers=h)).json()["folders"] == []


async def test_wachtende_apparaten_en_mappen(client, admin, settings, mounted):
    h, _ = admin
    now = 1_765_000_000.0
    async with maker(settings)() as session:
        await write_setting(session, STATUS_KEY, {
            "at": 9e12, "node": "local", "name": "HomeCloud-X", "port": 22000,
            "connections": {}, "folders": {},
            "pending_devices": {FORMATTED: {"name": "laptop", "address": "tcp://1.2.3.4:5",
                                            "client": "syncthing v2.0", "time": now}},
            "pending_folders": {FORMATTED: {"abcde-fghij": {"label": "Muziek", "time": now}}},
            "discovered": {},
        })  # fmt: skip
        await session.commit()
    ov = (await client.get(API, headers=h)).json()
    assert ov["running"] and [p["device_id"] for p in ov["pending_devices"]] == [FORMATTED]
    assert ov["pending_folders"] == []  # pas als het apparaat van jou is
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": FORMATTED})
    assert r.status_code == 201, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["devices"][0]["name"] == "laptop"  # de naam uit de melding
    assert ov["pending_devices"] == []
    pf = ov["pending_folders"]
    assert [(p["folder_id"], p["label"]) for p in pf] == [("abcde-fghij", "Muziek")]
    r = await client.post(f"{API}/pending/folders/accept", headers=h,
                          json={"device_id": FORMATTED, "folder_id": "abcde-fghij",
                                "label": "Muziek", "type": "receiveonly"})  # fmt: skip
    assert r.status_code == 201, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["pending_folders"] == []
    f = ov["folders"][0]
    assert (f["folder_id"], f["type"], f["path"]) == (
        "abcde-fghij",
        "receiveonly",
        "Synchroniseren/Muziek",
    )
    r = await client.post(f"{API}/pending/folders/ignore", headers=h,
                          json={"device_id": FORMATTED, "folder_id": "andere"})  # fmt: skip
    assert r.status_code == 204
    r = await client.post(f"{API}/pending/devices/ignore", headers=h,
                          json={"device_id": ident.format_id(b"\x03" * 32)})  # fmt: skip
    assert r.status_code == 204
    async with maker(settings)() as session:
        ignored = (await session.get(Setting, IGNORED_KEY)).value
    assert "andere" in ignored["folders"][FORMATTED] and len(ignored["devices"]) == 1


async def test_identiteit_overnemen(client, admin, settings, mounted):
    h, _ = admin
    before = (await client.get(API, headers=h)).json()["device_id"]  # maakt het eigen certificaat
    cert, key = ident.new_certificate()
    want = ident.format_id(ident.check_pair(cert, key))
    assert want != before
    oh, _ = await person(client, h, "lotte@example.nl")
    r = await client.post(f"{API}/identity", headers=oh,
                          json={"cert": cert.decode(), "key": key.decode()})  # fmt: skip
    assert r.status_code == 403
    other_cert, _ = ident.new_certificate()
    r = await client.post(f"{API}/identity", headers=h,
                          json={"cert": other_cert.decode(), "key": key.decode()})  # fmt: skip
    assert r.status_code == 422 and code_of(r) == "sync_bad_identity"
    r = await client.post(f"{API}/identity", headers=h,
                          json={"cert": cert.decode(), "key": key.decode()})  # fmt: skip
    assert r.status_code == 200 and r.json()["device_id"] == want
    assert (await client.get(API, headers=h)).json()["device_id"] == want
    assert (settings.data_dir / "sync" / "cert.pem.oud").exists()


def test_the_private_key_of_sync_is_created_without_rights_for_others(tmp_path, monkeypatch):
    """The key file never exists with the umask's rights, not even before the chmod."""
    import os
    import stat

    monkeypatch.setattr(os, "chmod", lambda *a, **k: None)  # the mode must come from creating
    old = os.umask(0o022)
    try:
        ident._write(tmp_path / "key.pem", b"secret", 0o600)
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "key.pem").stat().st_mode) == 0o600
    assert not (tmp_path / "key.tmp").exists()


async def test_adres_in_het_eigen_netwerk_enkel_van_een_beheerder(monkeypatch):
    seen = []

    async def connect(host, port):
        seen.append((host, port))
        raise ConnectionRefusedError(111, "geweigerd")

    monkeypatch.setattr(engine.asyncio, "open_connection", connect)
    with pytest.raises(netguard.Refused):
        await engine._open(("127.0.0.1", 22), False)
    assert seen == []
    for host, lan in (("127.0.0.1", True), ("1.1.1.1", False)):
        with pytest.raises(ConnectionRefusedError):
            await engine._open((host, 22), lan)
    assert seen == [("127.0.0.1", 22), ("1.1.1.1", 22)]


def test_precieze_fout_enkel_voor_een_beheerder():
    status = {"dial_errors": {"A": "tcp://10.0.0.9:22: ConnectionRefusedError"}}
    for role, want in (("admin", status["dial_errors"]["A"]), ("user", "")):
        assert router._dial_error(User(role=role), status, "A") == want
        assert router._dial_error(User(role=role), status, "B") is None


# -- versleuteld delen en limieten ---------------------------------------------------------------


def test_encrypted_names_blocks_and_index():
    key = crypt.folder_key("abc", "pw")
    # Nagerekend met een eigen AES-SIV (RFC 5297) op AES-CMAC
    assert crypt.token("abc", key).hex().startswith("0130f59ea4c3310a873e072979c609b2")
    # HChaCha20: het voorbeeld van draft-irtf-cfrg-xchacha, 2.2.1
    nonce = bytes.fromhex("000000090000004a0000000031415927") + bytes(8)
    box, short = crypt._xchacha(bytes(range(32)), nonce)
    subkey = "82413b4227b27bfed30e42508a877d73a0f9e4d58a74a853c12ec41326d3ecdc"
    assert short == bytes(12)
    assert box.encrypt(short, b"x", None) == ChaCha20Poly1305(bytes.fromhex(subkey)).encrypt(
        short, b"x", None
    )

    for name in ("a", "map/ä b.txt", "x" * 900):
        sealed = crypt.seal_name(name, key)
        parts = sealed.split("/")
        assert parts[0][1:] == ".syncthing-enc" and len(parts[1]) == 2
        assert max(map(len, parts)) <= 200 and crypt.open_name(sealed, key) == name
    with pytest.raises(crypt.CryptError):
        crypt.open_name(crypt.seal_name("a", key), crypt.folder_key("abc", "ander"))
    for wrong in ("", "a", "a.txt", "A.syncthing-enc/", "A.syncthing-enc/!!/x"):
        with pytest.raises(crypt.CryptError):
            crypt.open_name(wrong, key)

    blocks = [
        proto.Block(0, proto.MIN_BLOCK, b"1" * 32),
        proto.Block(proto.MIN_BLOCK, 7, b"2" * 32),
    ]
    fi = proto.FileInfo(name="map/a.txt", size=proto.MIN_BLOCK + 7, version={5: 3, 9: 4},
                        sequence=12, block_size=proto.MIN_BLOCK, blocks=blocks)  # fmt: skip
    out = crypt.seal_info(fi, key)
    assert out.version == {1: 7} and out.sequence == 12 and b"a.txt" not in out.encode()
    assert [(b.offset, b.size) for b in out.blocks] == [(0, 131112), (131112, 1064)]
    assert out.size == 132176 and out.block_size == 131112
    out.sequence = 99
    back = crypt.open_info(proto.FileInfo.decode(out.encode()), key)
    assert back.sequence == 99 and back.name == fi.name and back.blocks == blocks
    # Gegevens van een ander bestand onder deze naam: geweigerd
    other = crypt.seal_info(replace(fi, name="map/b.txt"), key)
    with pytest.raises(crypt.CryptError):
        crypt.open_info(replace(other, name=out.name), key)

    # Een verzoek van het versleutelde apparaat voor het laatste, kleine blok
    b = out.blocks[1]
    req = crypt.open_request(
        proto.Request(1, "abc", out.name, b.offset, b.size, b.hash, block_no=1), key
    )
    assert (req.name, req.offset, req.size, req.hash) == (
        "map/a.txt", proto.MIN_BLOCK, crypt.MIN_SIZE, b"2" * 32,
    )  # fmt: skip
    asked = crypt.seal_request(proto.Request(1, "abc", "map/a.txt", proto.MIN_BLOCK, 7,
                                             b"2" * 32, block_no=1), key)  # fmt: skip
    assert (asked.name, asked.offset, asked.size) == (out.name, b.offset, b.size)
    # The hash goes along, sealed like the one in the index: Syncthing 2.1 and later refuse a
    # request without it
    assert asked.hash == b.hash and crypt.open_request(asked, key).hash == b"2" * 32
    data = crypt.seal_block(b"1234567", "map/a.txt", key)
    assert len(data) == b.size and crypt.open_block(data, "map/a.txt", key, 7) == b"1234567"
    for size in (0, 100, crypt.MAX_REQUEST + 1):
        with pytest.raises(crypt.CryptError):
            crypt.open_request(proto.Request(1, "abc", out.name, 0, size), key)


def test_when_a_folder_is_refused():
    key = crypt.folder_key("abc", "pw")
    token = crypt.token("abc", key)
    plain, sealed = proto.Device(b"x"), proto.Device(b"x", encryption_password_token=token)
    wrong = proto.Device(b"x", encryption_password_token=b"y" * 28)
    check = Engine._refusal
    assert check(False, None, "abc", plain, plain) is None
    assert check(False, None, "abc", None, None) is None
    assert check(False, None, "abc", plain, sealed) == "needs_password"
    assert check(False, None, "abc", sealed, plain) == "receive_encrypted"
    assert check(True, key, "abc", plain, sealed) is None
    assert check(True, key, "abc", sealed, plain) is None  # een ander vertrouwd apparaat
    assert check(True, key, "abc", plain, plain) == "plain"
    assert check(True, key, "abc", sealed, sealed) == "plain"
    assert check(True, key, "abc", plain, wrong) == "password"
    assert check(True, None, "abc", plain, sealed) == "password"


async def test_the_limit_spreads_the_bytes(monkeypatch):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr("app.sync.limit.time.monotonic", lambda: clock.now)
    one, both = Limit(10), Limit(0)
    assert not limited((both,)) and limited((both, one))
    assert one.reserve(10 * 1024) == pytest.approx(1) and both.reserve(10**9) == 0
    assert one.reserve(5 * 1024) == pytest.approx(1.5)
    clock.now += 60  # stilte spaart niets op
    assert one.reserve(10 * 1024) == pytest.approx(1)
    one.rate = 0
    assert one.reserve(10**9) == 0


async def test_password_and_limits_in_the_api(client, admin, settings, mounted):
    h, _ = admin
    a, b = (ident.format_id(hashlib.sha256(x).digest()) for x in (b"a", b"b"))
    for dev in (a, b):
        r = await client.post(f"{API}/devices", headers=h, json={"device_id": dev, "name": dev[:3],
                                                                "send_kib": 50})  # fmt: skip
        assert r.status_code == 201, r.text
    pk = (await client.get(API, headers=h)).json()["devices"][0]["id"]
    assert (
        await client.put(f"{API}/devices/{pk}", headers=h, json={"recv_kib": -1})
    ).status_code == 422
    assert (
        await client.put(f"{API}/devices/{pk}", headers=h, json={"recv_kib": 9})
    ).status_code == 200
    d = (await client.get(API, headers=h)).json()["devices"][0]
    assert (d["send_kib"], d["recv_kib"]) == (50, 9)

    r = await client.post(f"{API}/folders", headers=h, json={
        "label": "Map", "devices": [a], "passwords": {a: "geheim-1", b: "geheim-2"},
    })  # fmt: skip
    folder = r.json()["id"]

    async def state() -> tuple[list[str], dict[str, str]]:
        got = await client.get(API, headers=h)
        assert "geheim" not in got.text
        async with async_sessionmaker(get_engine(settings))() as session:
            row = await session.get(SyncFolder, uuid.UUID(folder))
            assert "geheim" not in str(row.passwords)
            return got.json()["folders"][0]["encrypted"], manage.passwords_of(settings, row)

    # Een wachtwoord voor een apparaat waarmee je niet deelt, bewaren we niet
    assert await state() == ([a], {a: "geheim-1"})
    put = lambda body: client.put(f"{API}/folders/{folder}", headers=h, json=body)  # noqa: E731
    await put({"label": "Anders", "devices": [a, b], "passwords": {b: "geheim-2"}})
    assert await state() == (sorted([a, b]), {a: "geheim-1", b: "geheim-2"})
    await put({"passwords": {a: ""}})
    assert await state() == ([b], {b: "geheim-2"})
    await put({"devices": [a]})
    assert await state() == ([], {})

    # Een ander app-geheim: het wachtwoord is weg, maar de map wordt niet ineens gewoon gedeeld
    await put({"passwords": {a: "geheim-3"}})
    async with async_sessionmaker(get_engine(settings))() as session:
        row = await session.get(SyncFolder, uuid.UUID(folder))
        row.passwords = {a: "onzin"}
        assert manage.passwords_of(settings, row) == {a: ""}


# -- conflict rule, names, resuming, reuse, forgetting ---------------------------------------------


def test_which_program_follows_the_rule_of_syncthing_2():
    assert follows_newest("syncthing", "v2.0.0") and follows_newest("syncthing", "v2.2.0-rc.1")
    assert follows_newest("syncthing", "v10.1.0") and follows_newest(CLIENT_NAME, CLIENT_VERSION)
    for name, version in (
        ("syncthing", "v1.30.0"), ("syncthing", "v0.14.52"), ("syncthing", ""),
        ("syncthing", "unknown-dev"), ("platform", "v1.27.0"), ("iets-anders", "v2.0.0"),
    ):  # fmt: skip
        assert not follows_newest(name, version), (name, version)


def test_names_with_spaces_around_them():
    assert edged(" a.txt") and edged("map /a.txt") and edged("a/b.txt ")
    assert not edged("a b/c d.txt") and not edged("a.txt")


def test_resume_keeps_the_whole_blocks(tmp_path):
    blocks = [b"a" * 8, b"b" * 8, b"c" * 3]
    hashes = [hashlib.sha256(b).digest() for b in blocks]
    path = tmp_path / "deel"
    assert resume(path, hashes, 8, hashlib.sha256()) == 0 and not path.exists()
    # Two whole blocks and the start of the third
    path.write_bytes(blocks[0] + blocks[1] + b"c")
    digest = hashlib.sha256()
    assert resume(path, hashes, 8, digest) == 2
    assert path.read_bytes() == blocks[0] + blocks[1]
    assert digest.digest() == hashlib.sha256(blocks[0] + blocks[1]).digest()
    # Everything is there (the last block is shorter)
    path.write_bytes(b"".join(blocks))
    assert resume(path, hashes, 8, hashlib.sha256()) == 3 and path.stat().st_size == 19
    # Left over from another version of the file: only what still fits stays
    path.write_bytes(blocks[0] + b"x" * 8 + blocks[2])
    assert resume(path, hashes, 8, hashlib.sha256()) == 1 and path.read_bytes() == blocks[0]
    path.write_bytes(b"heel iets anders")
    assert resume(path, hashes, 8, hashlib.sha256()) == 0 and path.read_bytes() == b""


async def _folders(client, h, settings, *shared: list[str]) -> list[Folder]:
    """A folder per list of devices, as the engine sees them (without running it)."""
    out = []
    eng = Engine(settings, ident.load(settings))
    for i, devices in enumerate(shared):
        r = await client.post(
            f"{API}/folders", headers=h, json={"label": f"Map {i}", "devices": devices}
        )
        assert r.status_code == 201, r.text
        async with async_sessionmaker(get_engine(settings))() as session:
            row = await session.get(SyncFolder, uuid.UUID(r.json()["id"]))
        out.append(Folder(eng, engine._config(row, settings)))
    return out


def _file(folder: Folder, device: str, name: str, version: dict, *, seq=1, deleted=False,
          blob=None, data=b"inhoud") -> dict:  # fmt: skip
    fi = proto.FileInfo(
        name=name,
        size=0 if deleted else len(data),
        deleted=deleted,
        version=version,
        sequence=seq,
        modified_s=max(version.values()),
        blocks=[] if deleted else [proto.Block(0, len(data), hashlib.sha256(data).digest())],
    )
    return store.values(folder.cfg.pk, device, fi, blob=blob)


async def _put(settings, *items: dict) -> None:
    async with async_sessionmaker(get_engine(settings))() as session:
        await store.put(session, list(items))
        await session.commit()


async def test_content_is_reused_only_where_the_devices_may_have_it(client, admin, settings,
                                                                    mounted):  # fmt: skip
    h, _ = admin
    other, _ = await person(client, h, "ander@example.com")
    a, b = (ident.format_id(hashlib.sha256(x).digest()) for x in (b"a", b"b"))
    for headers in (h, other):
        for dev in (a, b):
            r = await client.post(f"{API}/devices", headers=headers, json={"device_id": dev})
            assert r.status_code == 201, r.text
    mine, both, second = await _folders(client, h, settings, [a], [a, b], [b])
    (foreign,) = await _folders(client, other, settings, [a])
    wanted = SyncFile(**_file(mine, a, "nieuw.bin", {1: 5}))

    # Someone else's folder, and a folder that this device takes no part in: never
    await _put(settings, _file(foreign, "", "x.bin", {1: 1}, blob="f" * 64),
               _file(second, "", "x.bin", {1: 1}, blob="e" * 64))  # fmt: skip
    assert await mine._reusable(wanted) is None
    # A folder that the device shares as well, and the folder itself
    await _put(settings, _file(both, "", "x.bin", {1: 1}, blob="d" * 64))
    assert await mine._reusable(wanted) == "d" * 64
    assert await both._reusable(wanted) == "d" * 64
    # The other way round: "both" has a device that "mine" does not have
    await _put(settings, _file(both, "", "x.bin", {1: 2}, deleted=True),
               _file(mine, "", "y.bin", {1: 1}, blob="c" * 64))  # fmt: skip
    assert await both._reusable(wanted) is None and await mine._reusable(wanted) == "c" * 64


async def test_old_deletions_are_forgotten(client, admin, settings, mounted, monkeypatch):
    h, _ = admin
    a = ident.format_id(hashlib.sha256(b"a").digest())
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": a})
    assert r.status_code == 201, r.text
    (folder,) = await _folders(client, h, settings, [a])
    long_ago, now = 1_500_000_000, int(folder_module.time.time())
    await _put(
        settings,
        # Gone everywhere, long ago
        _file(folder, "", "oud", {1: long_ago}, seq=1, deleted=True),
        _file(folder, a, "oud", {1: long_ago}, seq=1, deleted=True),
        # Deleted here long ago, but the device still has it
        _file(folder, "", "leeft", {1: long_ago}, seq=2, deleted=True),
        _file(folder, a, "leeft", {2: long_ago}, seq=2),
        # Deleted not long ago
        _file(folder, "", "vers", {1: now - 60}, seq=3, deleted=True),
        # The newest row of a device stays whatever its age, ours too: its sequence number
        # says where the next index update starts
        _file(folder, "", "laatste", {1: long_ago}, seq=4, deleted=True),
        _file(folder, a, "laatste", {1: long_ago}, seq=9, deleted=True),
    )
    await folder.init()
    plan = await folder.analyze()
    assert sorted(plan.forget) == ["laatste", "oud"]
    await folder._forget(plan.forget)
    async with async_sessionmaker(get_engine(settings))() as session:
        left = sorted((r.device, r.name) for r in await store.rows(session, folder.cfg.pk))
        top = await store.max_sequence(session, folder.cfg.pk, a)
    assert left == [
        ("", "laatste"), ("", "leeft"), ("", "vers"), (a, "laatste"), (a, "leeft"),
    ]  # fmt: skip
    assert top == 9


async def test_the_conflict_rule_follows_the_devices(client, admin, settings, mounted):
    h, _ = admin
    a, b = (ident.format_id(hashlib.sha256(x).digest()) for x in (b"a", b"b"))
    for dev in (a, b):
        r = await client.post(f"{API}/devices", headers=h, json={"device_id": dev})
        assert r.status_code == 201, r.text
    plain, mixed = await _folders(client, h, settings, [a], [a, b])
    eng = plain.engine
    eng.devices = dict.fromkeys((a, b))  # as after reading the configuration
    mixed.engine = eng
    mixed.cfg.passwords = {}
    # Nothing known about a device yet: the old rule, which never loses a change
    assert not plain.newest and not mixed.newest
    await eng._client_seen(a, proto.Hello("a", "syncthing", "v2.2.0"))
    assert plain.newest and not mixed.newest
    await eng._client_seen(b, proto.Hello("b", "syncthing", "v1.30.0"))
    assert plain.newest and not mixed.newest
    # A device that only stores the folder encrypted decides nothing
    mixed.cfg.passwords = {b: "geheim"}
    assert mixed.newest
    # Remembered for when the device is away: a new engine reads it back
    async with async_sessionmaker(get_engine(settings))() as session:
        row = await session.get(Setting, engine.CLIENTS_KEY)
    assert row.value[a] == {"name": "syncthing", "version": "v2.2.0", "newest": True}
    assert row.value[b]["newest"] is False

    # What the platform ignores but a device has: in our index as theirs, invalid, so that the
    # device sees us as complete
    plain.configure(replace(plain.cfg, ignore="*.iso"))
    await _put(settings, _file(plain, a, "groot.iso", {7: 100}))
    await plain.init()
    plain.scanned = True
    assert await plain.pull() == 0
    async with async_sessionmaker(get_engine(settings))() as session:
        (own,) = await store.rows(session, plain.cfg.pk, [""])
    assert own.invalid and own.version == {7: 100} and own.node_id is None
    assert plain.summary.completion == {a: 100.0} and plain.summary.need_items == 0
