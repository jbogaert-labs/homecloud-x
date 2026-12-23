"""What the outer layer of the app answers: unexpected errors, tokens and If-None-Match."""

import httpx
import pytest

from app import etag
from app.main import Edge, app

pytestmark = pytest.mark.anyio


@pytest.fixture
async def broken():
    async def inner(scope, receive, send):
        raise RuntimeError("secret detail")

    async def outer(scope, receive, send):
        scope["app"] = app
        await Edge(inner)(scope, receive, send)

    transport = httpx.ASGITransport(app=outer, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_an_unexpected_error_is_json_with_the_security_headers(broken):
    r = await broken.get("/api/v1/x", headers={"accept-language": "en"})
    assert r.status_code == 500 and "secret" not in r.text
    assert r.json()["detail"] == {
        "message": "Something went wrong on the server",
        "code": "internal_error",
    }
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


async def test_the_error_still_reaches_the_log():
    async def inner(scope, receive, send):
        raise RuntimeError("boom")

    async def nothing(message=None):
        return {"type": "http.request"}

    scope = {"type": "http", "path": "/", "method": "GET", "headers": [], "app": app}
    with pytest.raises(RuntimeError, match="boom"):
        await Edge(inner)(scope, nothing, nothing)


async def test_tokens_are_not_stored(client, admin):
    r = await client.post("/api/v1/auth/refresh")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"


def test_a_weakened_etag_still_matches():
    assert etag.matches('W/"abc"', '"abc"') and etag.matches('"x", "abc"', '"abc"')
    assert etag.matches("*", '"abc"')
    assert not etag.matches(None, '"abc"') and not etag.matches('"ab"', '"abc"')
