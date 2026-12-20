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

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api2/json")
        self.calls.append(f"{request.method} {path}")
        if self.down:
            raise httpx.ConnectError("refused", request=request)
        if request.headers.get("authorization") != f"PVEAPIToken={TOKEN_ID}={SECRET}":
            return httpx.Response(401, json={"data": None, "message": "authentication failure"})
        if request.method != "GET":
            return httpx.Response(405)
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
    assert p.menu == "systeem" and p.migrations == () and p.tasks == ()
    assert {o.key for o in p.options} == {"url", "token_id", "token_secret", "fingerprint"}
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
