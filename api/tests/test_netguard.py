"""Addresses a user typed in (app/netguard.py): only an admin may point the platform at the
own network. Without that check any user could make the server probe the home network
through the ntfy client or a wger import."""

from __future__ import annotations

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
