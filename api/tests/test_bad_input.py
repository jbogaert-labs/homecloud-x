"""Input that a database or the file system cannot take gives 4xx, never 500.

A NUL character, a lone UTF-16 surrogate ("\\ud800" in JSON) or a 20,000-character address in
the login, and a NUL in a path (/%00), each ended in an internal server error.
"""

import json

import pytest


@pytest.mark.anyio
@pytest.mark.parametrize(
    "email, password",
    [
        ("a\x00@example.com", "geheim-wachtwoord"),
        ("a@example.com", "geheim\x00wachtwoord"),
        ("\ud800@example.com", "geheim-wachtwoord"),
        ("a@example.com", "geheim\udfffwachtwoord"),
        ("a" * 7_000 + "@example.com", "geheim-wachtwoord"),  # under the body limit: 422
        ("a" * 20_000 + "@example.com", "geheim-wachtwoord"),  # over it: 413
        ("a@example.com", "x" * 20_000),
    ],
    ids=["nul-email", "nul-pw", "surrogate-email", "surrogate-pw", "long", "longer", "long-pw"],
)
async def test_login_with_input_the_database_cannot_take(client, email, password):
    # json.dumps escapes a lone surrogate as \\ud800, as a browser or script would send it
    body = json.dumps({"email": email, "password": password})
    r = await client.post(
        "/api/v1/auth/login", content=body, headers={"content-type": "application/json"}
    )
    assert 400 <= r.status_code < 500, r.text


@pytest.mark.anyio
async def test_login_body_has_a_limit(client):
    body = b'{"email": "a@example.com", "password": "x", "device": "' + b"y" * 100_000 + b'"}'
    r = await client.post(
        "/api/v1/auth/login", content=body, headers={"content-type": "application/json"}
    )
    assert r.status_code == 413, r.text


@pytest.mark.anyio
@pytest.mark.parametrize("path", ["/%00", "/a%00b", "/assets/%00.js", "/api/v1/files/%00"])
async def test_nul_in_the_path(client, settings, path):
    settings.web_dist.mkdir(parents=True, exist_ok=True)
    (settings.web_dist / "index.html").write_text("<html>app</html>")
    r = await client.get(path)
    assert r.status_code in (400, 401, 404, 422), (path, r.status_code, r.text)


@pytest.mark.anyio
async def test_a_lone_surrogate_elsewhere_gives_400(client, admin):
    """Elsewhere too, text that UTF-8 cannot encode ends in invalid_input, not 500: pydantic
    refuses it in most fields (422), errors.bad_text catches what gets past (400)."""
    headers, _ = admin
    root_id = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    r = await client.post(
        f"/api/v1/files/{root_id}/folders",
        content=json.dumps({"name": "map\udc80"}),
        headers={**headers, "content-type": "application/json"},
    )
    assert r.status_code in (400, 422), r.text
    assert r.json()["detail"]["code"] == "invalid_input"


@pytest.mark.anyio
async def test_bad_text_handler():
    from starlette.requests import Request

    from app import errors

    request = Request({"type": "http", "headers": [], "method": "GET", "path": "/"})
    r = await errors.bad_text(request, _encode_error())
    assert r.status_code == 400
    assert json.loads(r.body)["detail"]["code"] == "invalid_input"


def _encode_error() -> UnicodeEncodeError:
    try:
        "x\udc80".encode()
    except UnicodeEncodeError as e:
        return e
    raise AssertionError
