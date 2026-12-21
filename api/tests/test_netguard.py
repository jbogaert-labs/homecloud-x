"""Addresses a user typed in (app/netguard.py): only an admin may point the platform at the
own network. Without that check any user could make the server probe the home network
through the ntfy client or a wger import."""

from __future__ import annotations

import httpcore
import httpx
import pytest

from app import netguard
from app import ntfy_client as nc
from app.main import app
from app.plugins import runtime
from app.workouts import wger
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "localhost", "192.168.1.20", "10.0.0.3", "169.254.169.254", "[::1]", "fd00::1"],
)
async def test_an_address_in_the_own_network_is_refused(host):
    with pytest.raises(netguard.Refused):
        await netguard.check_host(host)


async def test_a_public_address_passes():
    await netguard.check_host("9.9.9.9")


async def test_an_admin_gets_no_check():
    assert netguard.hooks(True) == {}
    assert netguard.hooks(False)["request"]


async def test_every_request_is_checked_also_a_redirect():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "9.9.9.9":
            return httpx.Response(302, headers={"Location": "http://192.168.1.1/admin"})
        return httpx.Response(200, text="router admin page")

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        event_hooks=netguard.hooks(False),
    ) as client:
        with pytest.raises(netguard.Refused):
            await client.get("http://9.9.9.9/")


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
async def lotte(client, admin, settings):
    """A user who is no admin."""
    async with maker(settings)() as session:
        await create_user(session, "lotte@example.com", display_name="Lotte")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "lotte@example.com", "password": PASSWORD}
    )
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def reached(monkeypatch):
    """Records every request that would have left the server."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"healthy": True})

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(nc.httpx, "AsyncClient", client)
    monkeypatch.setattr(wger, "transport", lambda: httpx.MockTransport(handler))
    return seen


async def test_a_user_cannot_add_an_ntfy_server_in_the_own_network(client, lotte, rt, reached):
    body = {"name": "Router", "url": "http://192.168.1.1:8080"}
    r = await client.post("/api/v1/ntfy-client/servers", json=body, headers=lotte)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "ntfy_lan"
    assert reached == []
    state = (await client.get("/api/v1/ntfy-client", headers=lotte)).json()
    assert [s for s in state["servers"] if not s.get("builtin")] == []


async def test_an_admin_can_add_an_ntfy_server_in_the_own_network(client, admin, rt, reached):
    headers, _ = admin
    body = {"name": "Home", "url": "http://192.168.1.1:8080"}
    r = await client.post("/api/v1/ntfy-client/servers", json=body, headers=headers)
    assert r.status_code == 201, r.text
    assert [str(q.url) for q in reached] == ["http://192.168.1.1:8080/v1/health"]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/api/v1/workouts/overnemen/wger", "workouts_wger"),
        ("/api/v1/voeding/overnemen/wger", "voeding_wger"),
    ],
)
async def test_a_user_cannot_import_from_a_wger_in_the_own_network(
    client, lotte, rt, reached, path, code
):
    body = {"url": "http://10.0.0.3:8000", "key": "key"}
    r = await client.post(path, json=body, headers=lotte)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == code
    assert "eigen netwerk" in r.json()["detail"]["message"]
    assert reached == []


# --- the pinned transport (security review MP-03, MP-05) -----------------------------------------


@pytest.fixture
def local_server():
    """A small HTTP server on 127.0.0.1 that answers "intern"."""
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - the stdlib name
            body = b"intern"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.3",
        "100.64.0.1",  # shared address space (carrier-grade NAT, Tailscale)
        "169.254.169.254",
        "::ffff:127.0.0.1",  # IPv4-mapped
        "2002:7f00:1::1",  # 6to4 of 127.0.0.1
        "64:ff9b::a00:1",  # NAT64 of 10.0.0.1
        "fd00::1",
        "224.0.0.1",
        "0.0.0.0",
    ],
)
def test_not_public(address):
    assert not netguard.public(address)


def test_public():
    assert netguard.public("9.9.9.9") and netguard.public("2620:fe::fe")


async def test_the_transport_refuses_the_own_network_and_admins_may(local_server):
    async with httpx.AsyncClient(transport=netguard.transport(False)) as client:
        with pytest.raises(netguard.Refused):
            await client.get(local_server)
    async with httpx.AsyncClient(transport=netguard.transport(True)) as client:
        assert (await client.get(local_server)).text == "intern"


async def test_the_transport_connects_to_the_address_it_checked(monkeypatch):
    """DNS rebinding: a name answers with a public address for the check and an internal one
    later. The transport resolves once and connects to the address it checked."""
    answers = iter([[(2, 1, 6, "", ("9.9.9.9", 80))], [(2, 1, 6, "", ("127.0.0.1", 80))]])

    async def resolve(host, port, **kw):
        return next(answers)

    monkeypatch.setattr(netguard.anyio, "getaddrinfo", resolve)
    seen = []

    async def connect(host, port, **kw):
        seen.append(host)
        raise httpcore.ConnectError("test: no network")

    backend = netguard._Backend()
    monkeypatch.setattr(backend._inner, "connect_tcp", connect)
    with pytest.raises(httpcore.ConnectError):
        await backend.connect_tcp("rebind.example.com", 80)
    assert seen == ["9.9.9.9"]
    # The second answer (internal) is refused before any connection
    with pytest.raises(netguard.Refused):
        await backend.connect_tcp("rebind.example.com", 80)
    assert seen == ["9.9.9.9"]
