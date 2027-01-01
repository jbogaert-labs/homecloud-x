"""Disk management (plugin schijfbeheer, routers/schijfbeheer.py, app/schijfbeheer/proxmox.py):
against a fake Proxmox API (token header, 401/403, nodes, disks, ZFS pools, storages, container
configs), admins only, off by default; and certificate pinning against a real local TLS server
(the token is never sent to a server with a different certificate)."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import ssl

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.main import app
from app.plugins import catalog, runtime
from app.schijfbeheer import proxmox as pve
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/schijfbeheer"
TOKEN_ID, SECRET = "media@pve!schijfbeheer", "0b6c3c4e-1111-2222-3333-444455556666"

DISKS = [
    {
        "devpath": "/dev/sdb",
        "model": "WDC WD80EFZZ",
        "serial": "WD-AAA111",
        "size": 8001563222016,
        "type": "hdd",
        "rpm": 5400,
        "health": "PASSED",
        "wearout": "N/A",
        "used": "ZFS",
        "gpt": 1,
        "by_id_link": "/dev/disk/by-id/ata-WDC_WD80EFZZ_WD-AAA111",
    },
    {
        "devpath": "/dev/nvme0n1",
        "model": "Samsung SSD 980",
        "serial": "S64ANS0T000001",
        "size": 1000204886016,
        "type": "nvme",
        "health": "PASSED",
        "wearout": 97,
        "used": "partitions",
        "gpt": 1,
    },
    {
        "devpath": "/dev/sda",
        "model": "ST4000VN008",
        "serial": "ZDH0000",
        "size": 4000787030016,
        "type": "hdd",
        "health": "FAILED",
        "wearout": "N/A",
        "gpt": 0,
    },
]


class Fake:
    """A fake Proxmox VE API with two nodes (one offline) and what was asked."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.forbid: set[str] = set()
        self.status: int | None = None
        self.down = False
        self.pool = {
            "name": "tank",
            "state": "ONLINE",
            "status": "",
            "action": "",
            "scan": "scrub repaired 0B in 05:12:33 with 0 errors on Sun Dec 13 05:36:34 2026",
            "errors": "No known data errors",
            "children": [
                {
                    "name": "tank",
                    "state": "ONLINE",
                    "read": 0,
                    "write": 0,
                    "cksum": 0,
                    "children": [
                        {
                            "name": "mirror-0",
                            "state": "ONLINE",
                            "read": 0,
                            "write": 0,
                            "cksum": 0,
                            "children": [
                                {"name": "ata-WDC_WD80EFZZ_WD-AAA111", "state": "ONLINE"},
                                {
                                    "name": "ata-WDC_WD80EFZZ_WD-BBB222",
                                    "state": "ONLINE",
                                    "cksum": 2,
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        self.smart = {
            "health": "PASSED",
            "type": "ata",
            "attributes": [
                {
                    "id": "  5",
                    "name": "Reallocated_Sector_Ct",
                    "value": "200",
                    "worst": "200",
                    "threshold": "140",
                    "raw": "0",
                    "fail": "-",
                }
            ],
        }
        self.smart_disk: str | None = None
        # Phase B: what was changed, and how the task ends
        self.writes: list[tuple[str, str, dict[str, str]]] = []
        self.task_exit = "OK"
        self.pending: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api2/json")
        self.calls.append(f"{request.method} {path}")
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        if request.headers.get("authorization") != f"PVEAPIToken={TOKEN_ID}={SECRET}":
            return httpx.Response(401, json={"data": None, "message": "authentication failure"})
        if request.method != "GET":
            form = dict(httpx.QueryParams(request.content.decode()))
            self.writes.append((request.method, path, form))
            upid = "UPID:pve1:0001:0002:00000003:task:120:media@pve!schijfbeheer:"
            return httpx.Response(200, json={"data": upid})
        if "/tasks/UPID:" in path:
            return httpx.Response(
                200, json={"data": {"status": "stopped", "exitstatus": self.task_exit}}
            )
        if path.endswith("/pending"):
            return httpx.Response(200, json={"data": self.pending})
        if self.status:
            return httpx.Response(self.status, json={"data": None})
        for prefix in self.forbid:
            if path.startswith(prefix):
                return httpx.Response(
                    403,
                    json={
                        "data": None,
                        "message": f"Permission check failed ({prefix}, Sys.Audit)",
                    },
                )
        if path.endswith("/disks/smart"):
            self.smart_disk = request.url.params.get("disk")
        data = self.data(path)
        if data is None:
            return httpx.Response(404, json={"data": None})
        return httpx.Response(200, json={"data": data})

    def data(self, path: str):
        n = "/nodes/pve1"
        return {
            "/version": {"version": "9.1.2", "release": "9.1", "repoid": "abc"},
            "/nodes": [
                {"node": "pve1", "status": "online"},
                {"node": "pve2", "status": "offline"},
                {"node": "bad name!", "status": "online"},
            ],
            f"{n}/disks/list": DISKS,
            f"{n}/disks/zfs": [
                {
                    "name": "tank",
                    "size": 15994458210304,
                    "alloc": 4000000000000,
                    "free": 11994458210304,
                    "frag": 3,
                    "dedup": 1.0,
                    "health": "ONLINE",
                }
            ],
            f"{n}/storage": [
                {
                    "storage": "local-zfs",
                    "type": "zfspool",
                    "content": "rootdir,images",
                    "active": 1,
                    "enabled": 1,
                    "total": 900,
                    "used": 100,
                    "avail": 800,
                },
                {"storage": "tank", "type": "zfspool", "content": "rootdir", "active": 1},
            ],
            f"{n}/lxc": [
                {"vmid": "120", "name": "media", "status": "running"},
                {"vmid": 101, "name": "dns", "status": "stopped"},
            ],
            f"{n}/lxc/120/config": {
                "hostname": "media",
                "unprivileged": 1,
                "rootfs": "local-zfs:subvol-120-disk-0,size=500G",
                "mp1": "/tank/import,mp=/import,ro=1",
                "mp0": "tank:subvol-120-disk-1,mp=/data,backup=0,size=2T",
                "net0": "name=eth0,bridge=vmbr0",
            },
            f"{n}/disks/zfs/tank": self.pool,
            f"{n}/disks/smart": self.smart,
            f"{n}/lxc/101/config": {
                "hostname": "dns",
                "rootfs": "local-zfs:subvol-101-disk-0,size=8G",
            },
        }.get(path)


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(pve, "_transport", httpx.MockTransport(f))
    pve.forget()
    yield f
    pve.forget()


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def enable(http, headers) -> None:
    r = await http.post("/api/v1/admin/plugins/schijfbeheer/enable", headers=headers)
    assert r.status_code == 200, r.text


async def configure(http, headers, **extra) -> None:
    values = {
        "url": "https://192.168.1.10:8006",
        "token_id": TOKEN_ID,
        "token_secret": SECRET,
        **extra,
    }
    r = await http.put(
        "/api/v1/admin/plugins/schijfbeheer/options", json={"values": values}, headers=headers
    )
    assert r.status_code == 200, r.text


def code(r) -> str:
    return r.json()["detail"]["code"]


def test_in_de_catalogus():
    p = catalog.by_id()["schijfbeheer"]
    assert p.builtin and p.off_by_default and not p.default_on
    assert p.menu == "systeem" and p.migrations == ()
    assert p.tasks == ("app.schijfbeheer.monitor:loop", "app.schijfbeheer.snapshots:loop")
    assert {o.key for o in p.options} == {
        "url",
        "token_id",
        "token_secret",
        "fingerprint",
        "allow_writes",
        "cf_url",
        "cf_token",
        "cf_fingerprint",
    }
    assert next(o for o in p.options if o.key == "cf_token").kind == "secret"
    assert next(o for o in p.options if o.key == "allow_writes").default is False
    assert next(o for o in p.options if o.key == "token_secret").kind == "secret"


async def test_standaard_uit(client, admin, rt, fake):
    headers, _ = admin
    assert (await client.get(f"{API}/status", headers=headers)).status_code == 404
    assert fake.calls == []


async def test_alleen_voor_beheerders_en_eerst_instellen(client, admin, settings, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    r = await client.get(f"{API}/status", headers=headers)
    assert r.status_code == 200
    assert r.json() == {
        "configured": False,
        "url": "",
        "token_id": "",
        "has_secret": False,
        "fingerprint": "",
        "writes": False,
        "monitor": {"checked_at": None, "error": None, "error_code": None, "problems": []},
        "cf": {"configured": False, "url": ""},
    }
    r = await client.get(f"{API}/overview", headers=headers)
    assert r.status_code == 409 and code(r) == "schijfbeheer_not_configured"
    async with maker(settings)() as session:
        await create_user(session, "lotte@example.com", display_name="Lotte")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "lotte@example.com", "password": PASSWORD}
    )
    lotte = {"Authorization": f"Bearer {r.json()['access_token']}"}
    for path in ("/status", "/overview"):
        assert (await client.get(f"{API}{path}", headers=lotte)).status_code == 403
    assert (await client.post(f"{API}/test", headers=lotte)).status_code == 403
    assert fake.calls == []


async def test_verbinding_en_overzicht(client, admin, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers)
    r = await client.get(f"{API}/status", headers=headers)
    body = r.json()
    assert body["configured"] is True and body["has_secret"] is True
    assert SECRET not in r.text

    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ok": True,
        "version": "9.1.2",
        "nodes": [{"node": "pve1", "online": True}, {"node": "pve2", "online": False}],
    }

    r = await client.get(f"{API}/overview", headers=headers)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["version"] == "9.1.2"
    one, two = data["nodes"]
    assert two == {
        "node": "pve2",
        "online": False,
        "disks": [],
        "pools": [],
        "storages": [],
        "containers": [],
        "errors": {},
    }
    assert one["errors"] == {}
    disks = {d["devpath"]: d for d in one["disks"]}
    assert list(disks) == ["/dev/nvme0n1", "/dev/sda", "/dev/sdb"]
    assert disks["/dev/sda"]["free"] is True and disks["/dev/sda"]["health"] == "FAILED"
    assert disks["/dev/sdb"]["free"] is False and disks["/dev/sdb"]["used"] == "ZFS"
    assert disks["/dev/sdb"]["life_left"] is None and disks["/dev/nvme0n1"]["life_left"] == 97
    assert disks["/dev/sdb"]["by_id"].endswith("WD-AAA111")
    assert one["pools"] == [
        {
            "name": "tank",
            "size": 15994458210304,
            "alloc": 4000000000000,
            "free": 11994458210304,
            "frag": 3,
            "dedup": 1.0,
            "health": "ONLINE",
        }
    ]
    assert [s["storage"] for s in one["storages"]] == ["local-zfs", "tank"]
    assert one["storages"][0]["content"] == ["images", "rootdir"]
    media, dns = sorted(one["containers"], key=lambda c: -c["vmid"])
    assert media["vmid"] == 120 and media["name"] == "media" and media["unprivileged"] is True
    assert [m["key"] for m in media["mounts"]] == ["rootfs", "mp0", "mp1"]
    root, data_mp, bind = media["mounts"]
    assert root["path"] == "/" and root["backup"] is True and root["storage"] == "local-zfs"
    assert root["size_bytes"] == 500 * 1024**3
    assert data_mp == {
        "key": "mp0",
        "volume": "tank:subvol-120-disk-1",
        "storage": "tank",
        "bind": False,
        "path": "/data",
        "size": "2T",
        "size_bytes": 2 * 1024**4,
        "backup": False,
        "readonly": False,
    }
    assert bind["bind"] is True and bind["storage"] == "" and bind["readonly"] is True
    assert dns["unprivileged"] is False

    # Only GETs, and never for the node with an invalid name or the offline node
    assert all(c.startswith("GET ") for c in fake.calls)
    assert not any("pve2" in c or "bad" in c for c in fake.calls)

    # Cached for a moment; fresh reads again
    before = len(fake.calls)
    await client.get(f"{API}/overview", headers=headers)
    assert len(fake.calls) == before
    await client.get(f"{API}/overview?fresh=true", headers=headers)
    assert len(fake.calls) > before


async def test_fouten_van_proxmox(client, admin, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers, token_secret="fout")
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 502 and code(r) == "schijfbeheer_auth"
    assert "fout" not in r.text

    await configure(client, headers)
    fake.forbid = {"/nodes/pve1/disks"}
    r = await client.get(f"{API}/overview?fresh=true", headers=headers)
    assert r.status_code == 200
    node = r.json()["nodes"][0]
    assert node["disks"] == [] and node["pools"] == []
    assert node["errors"]["disks"]["code"] == "schijfbeheer_forbidden"
    assert node["errors"]["disks"]["params"] == {
        "path": "/nodes/pve1/disks",
        "privilege": "Sys.Audit",
    }
    assert node["containers"] and node["storages"]

    fake.forbid = set()
    fake.status = 500
    r = await client.post(f"{API}/test", headers=headers)
    assert code(r) == "schijfbeheer_status" and r.json()["detail"]["params"] == {"status_code": 500}

    fake.status = None
    fake.down = True
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 502 and code(r) == "schijfbeheer_unreachable"

    await configure(client, headers, url="http://192.168.1.10:8006")
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 422 and code(r) == "schijfbeheer_url"
    await configure(client, headers, token_id="root")
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 422 and code(r) == "schijfbeheer_token_id"
    await configure(client, headers, fingerprint="AB:CD")
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 422 and code(r) == "schijfbeheer_fingerprint_format"


def test_vingerafdruk_en_vormen():
    hex64 = "ab" * 32
    shown = pve.show_fingerprint(hex64)
    assert shown == ":".join(["AB"] * 32)
    assert pve.normalize_fingerprint(shown) == hex64
    assert pve.normalize_fingerprint(f"sha256={hex64.upper()}") == hex64
    assert pve.normalize_fingerprint("  ") == ""
    with pytest.raises(pve.PveError):
        pve.normalize_fingerprint("xyz")
    assert pve.clean_url("https://10.0.0.5:8006/api2/json/") == "https://10.0.0.5:8006"
    assert pve.size_bytes("8G") == 8 * 1024**3 and pve.size_bytes("1.5T") == int(1.5 * 1024**4)
    assert pve.size_bytes("lots") is None
    assert pve.TOKEN_ID.fullmatch(TOKEN_ID) and not pve.TOKEN_ID.fullmatch("root@pam")


# --- certificate pinning against a real TLS server ------------------------------------------


def _self_signed(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "pve1.example.com")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "pve-ssl.pem", tmp_path / "pve-ssl.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    der = cert.public_bytes(serialization.Encoding.DER)
    return cert_file, key_file, hashlib.sha256(der).hexdigest()


@pytest.fixture
async def tls_server(tmp_path):
    """A tiny HTTPS server that answers /api2/json/version and records the headers it got."""
    cert_file, key_file, fp = _self_signed(tmp_path)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(cert_file, key_file)
    seen: list[str] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, ssl.SSLError, ConnectionError):
            writer.close()
            return
        seen.append(head.decode(errors="replace"))
        body = b'{"data":{"version":"9.1.2"}}'
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0, ssl=ctx)
    port = server.sockets[0].getsockname()[1]
    yield f"https://127.0.0.1:{port}", fp, seen
    server.close()
    await server.wait_closed()


async def test_vastgepind_certificaat(tls_server):
    url, fp, seen = tls_server
    t = pve.Target(url, TOKEN_ID, SECRET, pve.show_fingerprint(fp))
    async with pve.Session(pve.check(t)) as s:
        assert await pve.version(s) == "9.1.2"
    assert any(f"PVEAPIToken={TOKEN_ID}={SECRET}" in h for h in seen)


async def test_ander_certificaat_krijgt_geen_token(tls_server):
    url, fp, seen = tls_server
    t = pve.Target(url, TOKEN_ID, SECRET, "00" * 32)
    with pytest.raises(pve.PveError) as e:
        async with pve.Session(pve.check(t)) as s:
            await pve.version(s)
    assert e.value.code == "schijfbeheer_fingerprint"
    assert e.value.params == {"seen": pve.show_fingerprint(fp)}
    assert seen == []


async def test_zonder_vingerafdruk_een_geldig_certificaat_nodig(tls_server):
    url, fp, seen = tls_server
    with pytest.raises(pve.PveError) as e:
        async with pve.Session(pve.check(pve.Target(url, TOKEN_ID, SECRET, ""))) as s:
            await pve.version(s)
    assert e.value.code == "schijfbeheer_tls"
    assert e.value.params == {"seen": pve.show_fingerprint(fp)}
    assert seen == []


# --- phase A2: pool status, SMART, the hourly check -----------------------------------------


async def test_pool_en_smart(client, admin, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers)
    r = await client.get(f"{API}/nodes/pve1/pools/tank", headers=headers)
    assert r.status_code == 200, r.text
    pool = r.json()
    assert pool["state"] == "ONLINE" and pool["scrubbing"] is False
    assert pool["last_scrub"] == "2026-12-13T05:36:34+00:00"
    mirror = pool["children"][0]["children"][0]
    assert mirror["name"] == "mirror-0" and [c["cksum"] for c in mirror["children"]] == [0, 2]

    r = await client.get(f"{API}/nodes/pve1/smart", params={"disk": "/dev/sdb"}, headers=headers)
    assert r.status_code == 200, r.text
    assert fake.smart_disk == "/dev/sdb"
    body = r.json()
    assert body["health"] == "PASSED" and body["attributes"][0]["id"] == 5
    assert body["attributes"][0]["name"] == "Reallocated_Sector_Ct"

    for bad in ("/etc/passwd", "/dev/../etc", "sdb"):
        r = await client.get(f"{API}/nodes/pve1/smart", params={"disk": bad}, headers=headers)
        assert r.status_code == 404 and code(r) == "schijfbeheer_not_found"
    r = await client.get(f"{API}/nodes/bad%20name/pools/tank", headers=headers)
    assert r.status_code == 404


def test_laatste_scrub():
    scan = "scrub repaired 0B in 00:00:01 with 0 errors on Sun Dec  6 00:24:02 2026"
    assert pve.last_scrub(scan) == dt.datetime(2026, 12, 6, 0, 24, 2, tzinfo=dt.UTC)
    assert (
        pve.last_scrub("resilvered 1G in 00:10:00 with 0 errors on Sun Dec 6 00:24:02 2026") is None
    )
    assert pve.last_scrub("none requested") is None
    assert pve.pool_detail({"scan": "scrub in progress since Sun Dec 20 01:00:00 2026"})[
        "scrubbing"
    ]


def test_problemen():
    from app.schijfbeheer import monitor

    now = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    overview = {
        "nodes": [
            {
                "node": "pve1",
                "online": True,
                "disks": [
                    pve.disk(DISKS[0]),
                    pve.disk({**DISKS[1], "wearout": 7}),
                    pve.disk(DISKS[2]),
                    pve.disk({"devpath": "/dev/sdc", "health": "UNKNOWN"}),
                ],
                "pools": [
                    {"name": "tank", "size": 100, "alloc": 85, "health": "DEGRADED"},
                    {"name": "fast", "size": 100, "alloc": 10, "health": "ONLINE"},
                ],
            },
            {"node": "pve2", "online": False, "disks": [], "pools": []},
        ]
    }
    details = {
        ("pve1", "tank"): {"last_scrub": "2026-12-13T05:36:34+00:00", "scrubbing": False},
        ("pve1", "fast"): {"last_scrub": "2026-10-01T00:00:00+00:00", "scrubbing": False},
    }
    found = monitor.problems(overview, details, now)
    assert found == {
        "disk:pve1:S64ANS0T000001:worn": {
            "problem": "disk_worn",
            "node": "pve1",
            "item": "/dev/nvme0n1 (S64ANS0T000001)",
            "value": "7",
        },
        "disk:pve1:ZDH0000:health": {
            "problem": "disk_failed",
            "node": "pve1",
            "item": "/dev/sda (ZDH0000)",
            "value": "FAILED",
        },
        "pool:pve1:tank:state": {
            "problem": "pool_state",
            "node": "pve1",
            "item": "tank",
            "value": "DEGRADED",
        },
        "pool:pve1:tank:full": {
            "problem": "pool_full",
            "node": "pve1",
            "item": "tank",
            "value": "85",
        },
        "pool:pve1:fast:scrub": {
            "problem": "scrub_old",
            "node": "pve1",
            "item": "fast",
            "value": "80",
        },
        "node:pve2": {"problem": "node_offline", "node": "pve2", "item": "pve2", "value": ""},
    }
    # A running scrub is not an old scrub
    details[("pve1", "fast")]["scrubbing"] = True
    assert "pool:pve1:fast:scrub" not in monitor.problems(overview, details, now)
    assert monitor.due({}, now) is True
    assert monitor.due({"checked_at": now.isoformat()}, now) is False


async def test_controle_meldt_nieuw_en_opgelost(client, admin, settings, rt, fake):
    from sqlalchemy import select

    from app.models import Notification
    from app.notify_text import text

    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers)
    r = await client.post(f"{API}/check", headers=headers)
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["error"] is None
    assert {p["key"] for p in first["problems"]} == {"disk:pve1:ZDH0000:health", "node:pve2"}

    async def notes() -> list[Notification]:
        async with maker(settings)() as s:
            rows = await s.scalars(
                select(Notification)
                .where(Notification.kind == "disk_health")
                .order_by(Notification.id)
            )
            return list(rows)

    rows = await notes()
    assert sorted(n.params["problem"] for n in rows) == ["disk_failed", "node_offline"]
    assert all(n.params["state"] == "open" and n.link == "/beheer/schijfbeheer" for n in rows)

    # The same round again: nothing new
    await client.post(f"{API}/check", headers=headers)
    assert len(await notes()) == 2

    # The disk is replaced: solved, and the pool degrades
    DISKS[2]["health"] = "PASSED"
    fake.pool["state"] = "DEGRADED"
    try:
        r = await client.post(f"{API}/check", headers=headers)
    finally:
        DISKS[2]["health"] = "FAILED"
    rows = await notes()
    resolved = [n for n in rows if n.params["state"] == "resolved"]
    assert [n.params["problem"] for n in resolved] == ["disk_failed"]
    assert text("disk_health", resolved[0].params) == (
        "disk_health.resolved",
        "/dev/sda (ZDH0000) op pve1 is weer in orde",
    )
    status = (await client.get(f"{API}/status", headers=headers)).json()["monitor"]
    assert {p["key"] for p in status["problems"]} == {"node:pve2"}

    # Proxmox unreachable: the problems stay, the error is kept
    fake.down = True
    r = await client.post(f"{API}/check", headers=headers)
    assert r.json()["error_code"] == "schijfbeheer_unreachable"
    assert {p["key"] for p in r.json()["problems"]} == {"node:pve2"}


def test_teksten_en_ntfy():
    from app import ntfy_media
    from app.notify_text import text

    p = {"state": "open", "problem": "pool_full", "node": "pve1", "item": "tank", "value": "85"}
    assert text("disk_health", p) == (
        "disk_health.pool_full",
        "ZFS-pool tank op pve1 is voor 85% vol",
    )
    assert text("disk_health", p, "en")[1] == "ZFS pool tank on pve1 is 85% full"
    off = {"state": "resolved", "problem": "node_offline", "node": "pve2", "item": "pve2"}
    assert text("disk_health", off, "en")[1] == "Proxmox node pve2 is online again"
    assert text("disk_health", {"problem": "nonsense"})[0] == "unknown"
    m = ntfy_media.message_of(
        "disk_health", {**p, "problem": "disk_failed", "value": "FAILED"}, None
    )
    assert m is not None and m.priority == 5 and m.link == "/beheer/schijfbeheer"
    assert m.key == "schijf:pve1:disk_failed:tank"
    assert ntfy_media.resolves("disk_health", off)


# --- phase B: changes ------------------------------------------------------------------------


async def _overview() -> dict:
    """The overview the planners get, from the fake (without the HTTP layer)."""
    return await pve.overview(pve.Target("https://192.168.1.10:8006", TOKEN_ID, SECRET, ""))


async def test_plannen_controleren_alles(fake):
    from app.schijfbeheer import changes

    o = await _overview()
    p = changes.plan_mount(o, "pve1", 120, "tank", 100, "/mnt/media/", True)
    assert p.method == "PUT" and p.path == "/nodes/pve1/lxc/120/config"
    assert p.params == {"mp2": "tank:100,mp=/mnt/media,backup=1"}
    assert p.command == "pct set 120 -mp2 tank:100,mp=/mnt/media,backup=1"
    assert p.confirm == ["120"] and p.warnings == ["mount_restart", "mount_owner"]
    assert changes.plan_mount(o, "pve1", 101, "tank", 1, "/srv", False).warnings == []

    def fails(fn, *args) -> str:
        with pytest.raises(pve.PveError) as e:
            fn(o, *args)
        return e.value.code

    assert fails(changes.plan_mount, "pve2", 120, "tank", 1, "/x", False) == (
        "schijfbeheer_node_offline"
    )
    assert fails(changes.plan_mount, "pve1", 999, "tank", 1, "/x", False) == (
        "schijfbeheer_ct_not_found"
    )
    for bad in ("data", "/a/../etc", "/a b", "//x"):
        assert fails(changes.plan_mount, "pve1", 120, "tank", 1, bad, False) == "schijfbeheer_path"
    for reserved in ("/", "/etc", "/usr/local"):
        assert fails(changes.plan_mount, "pve1", 120, "tank", 1, reserved, False) == (
            "schijfbeheer_path_reserved"
        )
    assert fails(changes.plan_mount, "pve1", 120, "tank", 1, "/data", False) == (
        "schijfbeheer_path_used"
    )
    assert fails(changes.plan_mount, "pve1", 120, "nope", 1, "/x", False) == (
        "schijfbeheer_storage"
    )
    assert fails(changes.plan_mount, "pve1", 120, "tank", 0, "/x", False) == "schijfbeheer_size"
    # local-zfs has 800 bytes free in the fake
    assert fails(changes.plan_mount, "pve1", 120, "local-zfs", 1, "/x", False) == (
        "schijfbeheer_no_space"
    )

    g = changes.plan_grow(o, "pve1", 120, "mp0", 50)
    assert g.path == "/nodes/pve1/lxc/120/resize" and g.params == {"disk": "mp0", "size": "+50G"}
    assert g.command == "pct resize 120 mp0 +50G" and g.warnings == ["grow_only"]
    assert fails(changes.plan_grow, "pve1", 120, "mp1", 5) == "schijfbeheer_bind"
    assert fails(changes.plan_grow, "pve1", 120, "mp9", 5) == "schijfbeheer_not_found"
    assert fails(changes.plan_grow, "pve1", 120, "net0", 5) == "schijfbeheer_not_found"

    pool = changes.plan_pool(o, "pve1", "data2", ["/dev/sda"], "single", 12, "lz4", True)
    assert pool.method == "POST" and pool.path == "/nodes/pve1/disks/zfs"
    assert pool.params == {
        "name": "data2",
        "devices": "/dev/sda",
        "raidlevel": "single",
        "ashift": 12,
        "compression": "lz4",
        "add_storage": 1,
    }
    assert pool.confirm == ["ZDH0000"]
    assert pool.warnings == ["pool_wipe", "pool_single", "pool_bad_disk"]
    assert "--devices /dev/sda" in pool.command
    args = ("lz4", True)
    assert fails(changes.plan_pool, "pve1", "tank", ["/dev/sda"], "single", 12, *args) == (
        "schijfbeheer_pool_exists"
    )
    assert fails(changes.plan_pool, "pve1", "1x", ["/dev/sda"], "single", 12, *args) == (
        "schijfbeheer_pool_name"
    )
    assert fails(changes.plan_pool, "pve1", "x", ["/dev/sdb"], "single", 12, *args) == (
        "schijfbeheer_disk_in_use"
    )
    assert fails(changes.plan_pool, "pve1", "x", ["/dev/sda"], "mirror", 12, *args) == (
        "schijfbeheer_raid_disks"
    )
    assert fails(changes.plan_pool, "pve1", "x", ["/dev/sda"], "raid5", 12, *args) == (
        "schijfbeheer_raid"
    )
    assert fails(changes.plan_pool, "pve1", "x", ["/dev/sda"], "single", 20, *args) == (
        "schijfbeheer_ashift"
    )
    assert fails(changes.plan_pool, "pve1", "x", ["/dev/sda", "/dev/sda"], "mirror", 12, *args) == (
        "schijfbeheer_devices"
    )
    assert fails(changes.plan_pool, "pve1", "x", ["/dev/sdz"], "single", 12, *args) == (
        "schijfbeheer_not_found"
    )
    # Planning never changes anything
    assert fake.writes == []


async def test_plan_ondertekend_en_bevestiging(settings, monkeypatch, fake):
    from app.schijfbeheer import changes

    p = changes.plan_grow(await _overview(), "pve1", 120, "mp0", 5)
    token = changes.sign(settings, p)
    body = changes.unsign(settings, token)
    assert body["command"] == "pct resize 120 mp0 +5G" and body["confirm"] == ["120"]
    raw, mac = token.split(".")

    def other(part: str) -> str:
        """Hetzelfde deel met een ander eerste teken. Een vast einde (zoals AA) kan toevallig het
        echte einde zijn, en dan klopt de handtekening gewoon."""
        return ("B" if part[0] == "A" else "A") + part[1:]

    for bad in (other(raw) + "." + mac, raw + "." + other(mac), "x", ""):
        with pytest.raises(pve.PveError) as e:
            changes.unsign(settings, bad)
        assert e.value.code == "schijfbeheer_plan_invalid"
    now = changes.time.time()
    monkeypatch.setattr(changes.time, "time", lambda: now + changes.PLAN_TTL_S + 1)
    with pytest.raises(pve.PveError) as e:
        changes.unsign(settings, token)
    assert e.value.code == "schijfbeheer_plan_expired"

    assert changes.confirmed(["ZDH0000", "120"], [" zdh0000 ", "120"])
    assert not changes.confirmed(["ZDH0000"], ["ZDH000"])
    assert not changes.confirmed(["120"], [])


async def test_wijzigen_staat_standaard_uit(client, admin, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers)
    assert (await client.get(f"{API}/status", headers=headers)).json()["writes"] is False
    body = {"node": "pve1", "vmid": 120, "key": "mp0", "add_gib": 5}
    r = await client.post(f"{API}/plan/grow", json=body, headers=headers)
    assert r.status_code == 403 and code(r) == "schijfbeheer_writes_off"
    r = await client.post(
        f"{API}/apply", json={"plan": "x.y", "confirm": [], "password": PASSWORD}, headers=headers
    )
    assert r.status_code == 403 and code(r) == "schijfbeheer_writes_off"
    assert fake.writes == []


async def test_schijf_toevoegen_met_bevestiging_en_wachtwoord(client, admin, settings, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers, allow_writes=True)
    assert (await client.get(f"{API}/status", headers=headers)).json()["writes"] is True
    body = {
        "node": "pve1",
        "vmid": 120,
        "storage": "tank",
        "size_gib": 100,
        "path": "/mnt/media",
        "backup": False,
    }
    r = await client.post(f"{API}/plan/mount", json=body, headers=headers)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["command"] == "pct set 120 -mp2 tank:100,mp=/mnt/media,backup=0"
    assert plan["confirm_labels"] == ["CT 120"] and "mount_owner" in plan["warnings"]
    assert "params" not in plan and fake.writes == []

    def apply(confirm, password, token=plan["plan"]):
        return client.post(
            f"{API}/apply",
            json={"plan": token, "confirm": confirm, "password": password},
            headers=headers,
        )

    r = await apply(["121"], PASSWORD)
    assert r.status_code == 422 and code(r) == "schijfbeheer_confirm"
    r = await apply(["120"], "wrong")
    assert r.status_code == 401 and code(r) == "schijfbeheer_password"
    assert fake.writes == []

    fake.pending = [{"key": "mp2", "pending": "tank:100,mp=/mnt/media,backup=0"}]
    r = await apply(["120"], PASSWORD)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ok": True,
        "kind": "mount",
        "command": "pct set 120 -mp2 tank:100,mp=/mnt/media,backup=0",
        "done": True,
        "upid": None,
        "restart_needed": True,
    }
    assert fake.writes == [
        ("PUT", "/nodes/pve1/lxc/120/config", {"mp2": "tank:100,mp=/mnt/media,backup=0"})
    ]
    r = await client.get("/api/v1/admin/security/events?kind=disk_change", headers=headers)
    assert r.status_code == 200, r.text
    events = r.json()["events"]
    assert [e["detail"] for e in events] == ["pct set 120 -mp2 tank:100,mp=/mnt/media,backup=0"]


async def test_pool_maken_en_fouten_bij_uitvoeren(client, admin, rt, fake):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers, allow_writes=True)
    body = {"node": "pve1", "name": "data2", "devices": ["/dev/sda"], "raidlevel": "single"}
    r = await client.post(f"{API}/plan/pool", json=body, headers=headers)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["confirm_labels"] == ["/dev/sda (ST4000VN008)"]
    assert plan["summary"]["devices"][0]["serial"] == "ZDH0000"

    # The task fails on the host
    fake.task_exit = "command 'zpool create' failed: exit code 1"
    r = await client.post(
        f"{API}/apply",
        json={"plan": plan["plan"], "confirm": ["zdh0000"], "password": PASSWORD},
        headers=headers,
    )
    assert r.status_code == 502 and code(r) == "schijfbeheer_task_failed"
    assert fake.writes[0][0:2] == ("POST", "/nodes/pve1/disks/zfs")
    assert fake.writes[0][2]["devices"] == "/dev/sda"

    # Meanwhile the disk got used: the plan is no longer valid
    fake.writes.clear()
    DISKS[2]["used"] = "LVM"
    try:
        r = await client.post(
            f"{API}/apply",
            json={"plan": plan["plan"], "confirm": ["ZDH0000"], "password": PASSWORD},
            headers=headers,
        )
    finally:
        DISKS[2].pop("used")
    assert r.status_code == 409 and code(r) == "schijfbeheer_disk_in_use"
    assert fake.writes == []
    r = await client.get("/api/v1/admin/security/events?kind=disk_change", headers=headers)
    details = [e["detail"] for e in r.json()["events"]]
    assert len(details) == 2 and all(d.startswith("FAILED pvesh create") for d in details)


async def test_taak_die_blijft_lopen(fake):
    t = pve.Target("https://192.168.1.10:8006", TOKEN_ID, SECRET, "")
    async with pve.Session(t) as s:
        assert await pve.wait_task(s, "pve1", "not a upid") == {"done": True}
        fake.task_exit = "OK"
        assert await pve.wait_task(s, "pve1", "UPID:pve1:1:") == {"done": True}


# --- phase C: ZFS through ClusterForge -------------------------------------------------------

CF_URL, CF_TOKEN = "http://192.168.1.20:8080", "cfa_" + "a" * 39

CF_STATE = {
    "zfs": True,
    "pools": [
        {
            "name": "tank",
            "health": "ONLINE",
            "layout": "mirror",
            "devices": [{"path": "/dev/disk/by-id/ata-A-part1", "class": "data"}],
        }
    ],
    "datasets": [{"name": "tank"}, {"name": "tank/media"}],
    "snapshots": [],
    "arc": {"max": 0},
    "mem_total": 34359738368,
}


class FakeCf:
    """A fake ClusterForge ZFS actions API."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict | None]] = []
        self.command = "zpool scrub tank"
        self.status = 200
        self.error: dict = {}
        self.snapshots: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        import json as _json

        body = _json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        if request.headers.get("authorization") != f"Bearer {CF_TOKEN}":
            return httpx.Response(401, json={"code": "unauthenticated", "message": "no"})
        if self.status != 200:
            return httpx.Response(self.status, json=self.error)
        path = request.url.path
        if path == "/api/v1/zfs/hosts":
            return httpx.Response(
                200, json={"hosts": [{"node": "pve1", "online": True}, {"node": "x y"}]}
            )
        if path == "/api/v1/zfs/hosts/pve1" and request.method == "GET":
            return httpx.Response(200, json={**CF_STATE, "snapshots": self.snapshots})
        if path == "/api/v1/zfs/hosts/pve1/actions":
            cmd = self.command
            if body["action"] == "snapshot_create":
                p = body["params"]
                cmd = f"zfs snapshot {p['dataset']}@{p['name']}"
                if not body["dry_run"]:
                    self.snapshots.append(
                        {"name": f"{p['dataset']}@{p['name']}", "created": len(self.snapshots)}
                    )
            if body["action"] == "snapshot_destroy" and not body["dry_run"]:
                self.snapshots = [
                    s for s in self.snapshots if s["name"] != body["params"]["snapshot"]
                ]
            plan = {"command": cmd, "warnings": ["resilver"], "devices": [], "undoable": False}
            return httpx.Response(
                200, json={"plan": plan, "dry_run": body["dry_run"], "output": ["done"]}
            )
        return httpx.Response(404, json={"code": "not_found", "message": "?"})

    def runs(self) -> list[dict]:
        return [b for m, p, b in self.calls if m == "POST" and b and not b["dry_run"]]


@pytest.fixture
def fake_cf(monkeypatch):
    from app.schijfbeheer import cf

    f = FakeCf()
    monkeypatch.setattr(cf, "_transport", httpx.MockTransport(f))
    yield f


async def test_clusterforge_fouten(fake_cf):
    from app.schijfbeheer import cf

    t = cf.CfTarget(CF_URL, CF_TOKEN, "")
    assert await cf.hosts(t) == [{"node": "pve1", "online": True, "problem": ""}]
    for bad, code in (
        (cf.CfTarget("", "", ""), "schijfbeheer_cf_not_configured"),
        (cf.CfTarget("ftp://x", CF_TOKEN, ""), "schijfbeheer_cf_url"),
        (cf.CfTarget(CF_URL, "secret", ""), "schijfbeheer_cf_token"),
        (cf.CfTarget(CF_URL, "cfa_" + "b" * 39, ""), "schijfbeheer_cf_auth"),
    ):
        with pytest.raises(pve.PveError) as e:
            await cf.hosts(bad)
        assert e.value.code == code
    for status, error, code in (
        (403, {"code": "forbidden"}, "schijfbeheer_cf_scope"),
        (404, {"code": "zfs_no_host", "message": "x"}, "schijfbeheer_cf_no_host"),
        (404, {"code": "not_found"}, "schijfbeheer_cf_off"),
        (409, {"code": "zfs_host", "message": "agent offline"}, "schijfbeheer_cf_host"),
        (422, {"code": "zfs_device_in_pool", "message": "in a pool"}, "schijfbeheer_cf_refused"),
        (
            502,
            {"code": "zfs_failed", "message": "exit 1", "output": ["boom"]},
            "schijfbeheer_cf_failed",
        ),
        (500, {}, "schijfbeheer_cf_status"),
    ):
        fake_cf.status, fake_cf.error = status, error
        with pytest.raises(pve.PveError) as e:
            await cf.state(t, "pve1")
        assert e.value.code == code, (status, error)
    with pytest.raises(pve.PveError) as e:
        await cf.state(t, "../etc")
    assert e.value.code == "schijfbeheer_not_found"


def test_zfs_parameters_schoon():
    from app.schijfbeheer import zfs

    assert zfs.clean("pool_add", {"pool": "tank", "devices": ["/dev/sdx"], "extra": "x"}) == {
        "pool": "tank",
        "devices": ["/dev/sdx"],
    }
    for action, params in (
        ("rm", {}),
        ("pool_add", {"devices": "/dev/sdx"}),
        ("arc_max", {"bytes": True}),
        ("arc_max", {"bytes": -1}),
        ("dataset_set", {"props": {"a": 1}}),
        ("snapshot_create", {"recursive": "yes"}),
    ):
        with pytest.raises(pve.PveError):
            zfs.clean(action, params)
    assert zfs.target_of("arc_max", {}, "pve1") == "pve1"
    assert zfs.target_of("snapshot_destroy", {"snapshot": "tank@a"}, "pve1") == "tank@a"
    assert zfs.target_of("dataset_set", {"dataset": "tank/media"}, "pve1") == "tank/media"
    assert zfs.target_of("pool_add", {"pool": "tank"}, "pve1") == "tank"
    # Phase D: moving off TrueNAS
    bind = {"dataset": "oldnas/media", "vmid": 101, "ct_path": "/mnt/media", "read_only": True}
    assert zfs.clean("ct_bind_mount", {**bind, "x": 1}) == bind
    for params in ({"vmid": "101"}, {"read_only": "yes"}, {"ct_path": ["/mnt"]}):
        with pytest.raises(pve.PveError):
            zfs.clean("ct_bind_mount", params)
    assert zfs.target_of("ct_bind_mount", {"vmid": 101}, "pve1") == "101"
    assert zfs.target_of("pool_import", {"pool": "oldnas", "id": "42"}, "pve1") == "oldnas"
    renamed = {"pool": "tank", "new_name": "oldtank"}
    assert zfs.target_of("pool_import", renamed, "pve1") == "oldtank"


async def test_zfs_handeling_met_bevestiging(client, admin, rt, fake, fake_cf):
    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers)
    r = await client.post(
        f"{API}/zfs/nodes/pve1/plan", json={"action": "scrub_start", "params": {}}, headers=headers
    )
    assert r.status_code == 403 and code(r) == "schijfbeheer_writes_off"
    await configure(client, headers, allow_writes=True, cf_url=CF_URL, cf_token=CF_TOKEN)
    status = (await client.get(f"{API}/status", headers=headers)).json()
    assert status["cf"] == {"configured": True, "url": CF_URL} and CF_TOKEN not in str(status)
    r = await client.get(f"{API}/zfs/hosts", headers=headers)
    assert r.json() == {"hosts": [{"node": "pve1", "online": True, "problem": ""}]}
    r = await client.get(f"{API}/zfs/nodes/pve1", headers=headers)
    assert r.status_code == 200 and r.json()["pools"][0]["name"] == "tank"

    r = await client.post(
        f"{API}/zfs/nodes/pve1/plan",
        json={"action": "scrub_start", "params": {"pool": "tank", "junk": 1}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["command"] == "zpool scrub tank" and plan["confirm_labels"] == ["tank"]
    assert plan["warnings"] == ["resilver"] and fake_cf.runs() == []
    assert fake_cf.calls[-1][2] == {
        "action": "scrub_start",
        "params": {"pool": "tank"},
        "dry_run": True,
    }

    def apply(confirm, password="", token=plan["plan"]):
        return client.post(
            f"{API}/apply",
            json={"plan": token, "confirm": confirm, "password": password or PASSWORD},
            headers=headers,
        )

    assert code(await apply(["tonk"])) == "schijfbeheer_confirm"
    assert code(await apply(["tank"], "wrong")) == "schijfbeheer_password"
    # The host changed meanwhile: the dry run gives another command
    fake_cf.command = "zpool scrub tank2"
    r = await apply(["tank"])
    assert r.status_code == 409 and code(r) == "schijfbeheer_plan_changed"
    assert fake_cf.runs() == []
    fake_cf.command = "zpool scrub tank"
    r = await apply(["tank"])
    assert r.status_code == 200, r.text
    assert r.json() == {
        "ok": True,
        "kind": "zfs",
        "action": "scrub_start",
        "command": "zpool scrub tank",
        "output": ["done"],
    }
    assert fake_cf.runs() == [
        {"action": "scrub_start", "params": {"pool": "tank"}, "dry_run": False}
    ]
    # A ZFS plan is not a Proxmox plan and the other way around
    assert fake.writes == []
    r = await client.get("/api/v1/admin/security/events?kind=disk_change", headers=headers)
    assert [e["detail"] for e in r.json()["events"]] == [
        "zpool scrub tank",
        "FAILED zpool scrub tank (schijfbeheer_plan_changed)",
    ]


async def test_snapshotschema(client, admin, settings, rt, fake, fake_cf):
    from datetime import UTC, datetime, timedelta

    from app.schijfbeheer import snapshots

    headers, _ = admin
    await enable(client, headers)
    await configure(client, headers, allow_writes=True, cf_url=CF_URL, cf_token=CF_TOKEN)
    body = {"node": "pve1", "dataset": "tank/media", "every": "daily", "keep": 2}
    r = await client.post(
        f"{API}/snapshot-schedules", json={**body, "password": "wrong"}, headers=headers
    )
    assert r.status_code == 401
    for bad in ({"every": "yearly"}, {"keep": 0}, {"dataset": "x y"}):
        r = await client.post(
            f"{API}/snapshot-schedules", json={**body, **bad, "password": PASSWORD}, headers=headers
        )
        assert r.status_code == 422, bad
    r = await client.post(
        f"{API}/snapshot-schedules", json={**body, "password": PASSWORD}, headers=headers
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    r = await client.post(
        f"{API}/snapshot-schedules", json={**body, "password": PASSWORD}, headers=headers
    )
    assert r.status_code == 409

    # A manual snapshot never goes away
    fake_cf.snapshots = [{"name": "tank/media@before-move", "created": -1}]
    start = datetime(2026, 12, 20, 3, 0, tzinfo=UTC)
    for day in range(4):
        assert await snapshots.run_once(settings, start + timedelta(days=day)) == 1
    # Not due again the same day
    assert await snapshots.run_once(settings, start + timedelta(days=3, hours=2)) == 0
    names = [s["name"] for s in fake_cf.snapshots]
    assert names == [
        "tank/media@before-move",
        "tank/media@auto-daily-20261222-0300",
        "tank/media@auto-daily-20261223-0300",
    ]
    r = await client.get(f"{API}/snapshot-schedules", headers=headers)
    s = r.json()["schedules"][0]
    assert s["last_error"] is None and s["last_run"].startswith("2026-12-23")

    assert snapshots.to_prune(
        [{"name": "tank/media@auto-hourly-1", "created": 1}, {"name": "tank/media@auto-daily-1"}],
        "tank/media",
        "hourly",
        0,
    ) == ["tank/media@auto-hourly-1"]

    r = await client.delete(f"{API}/snapshot-schedules/{sid}", headers=headers)
    assert r.status_code == 204
    assert (await client.get(f"{API}/snapshot-schedules", headers=headers)).json() == {
        "schedules": []
    }


def test_elke_zfs_actie_mag_ook_naar_clusterforge():
    from app.schijfbeheer import cf, zfs

    assert set(cf.ACTIONS) == set(zfs.PARAMS)
