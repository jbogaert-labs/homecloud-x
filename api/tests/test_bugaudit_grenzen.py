"""Randwaarden die een 500 gaven, geven nu een 422 of gewoon een antwoord (bugaudit L5)."""

import pytest

pytestmark = pytest.mark.anyio


async def test_zoeken_en_fotos_met_randwaarden(client, admin):
    headers, _ = admin
    for path in ("/api/v1/search", "/api/v1/photos", "/api/v1/photos/months"):
        r = await client.get(path, params={"place": 9223372036854775808}, headers=headers)
        assert r.status_code == 422, (path, r.text)
    # Een echte plaats-id gebruikt 48 bits (GeoNames-id en regio, migratie 0013): geen 422
    for path in ("/api/v1/photos", "/api/v1/photos/months"):
        r = await client.get(path, params={"place": 2**47 + 5}, headers=headers)
        assert r.status_code == 200, (path, r.text)
    r = await client.get("/api/v1/search", params={"q": "x", "from": "0001-01-01"}, headers=headers)
    assert r.status_code < 500, r.text
