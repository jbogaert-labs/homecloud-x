"""Online-test 13/12: met Accept-Language: en gaf de API toch Nederlandse foutmeldingen."""

import pytest

pytestmark = pytest.mark.anyio


async def test_foutmelding_in_de_taal_van_de_client(client):
    nl = await client.get("/api/v1/auth/me")
    assert nl.status_code == 401
    assert nl.json()["detail"]["message"] == "Niet ingelogd"
    en = await client.get("/api/v1/auth/me", headers={"Accept-Language": "en-GB,en;q=0.9"})
    assert en.json()["detail"] == {"code": "not_logged_in", "message": "You are not logged in"}
    # De hoogste q telt, niet de eerste
    mixed = await client.get("/api/v1/auth/me", headers={"Accept-Language": "en;q=0.2, nl"})
    assert mixed.json()["detail"]["message"] == "Niet ingelogd"


async def test_inloggen_en_validatie_in_het_engels(client):
    en = {"Accept-Language": "en"}
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": "niemand@example.org", "password": "fout-fout-fout"},
        headers=en,
    )
    assert r.status_code == 401
    assert r.json()["detail"]["message"] != "E-mailadres of wachtwoord klopt niet"
    r = await client.post("/api/v1/auth/login", json={}, headers=en)
    assert r.status_code == 422
    assert r.json()["detail"]["message"] == 'Invalid input for "email": this field is required'


async def test_zonder_taal_de_taal_van_de_installatie(client, admin, monkeypatch):
    """Review 22/12: a script or app without Accept-Language got Dutch errors from an English
    installation. Without a language the installation's default decides, English if unset."""
    from app import errors
    from app.config import get_settings

    headers, _ = admin
    monkeypatch.setattr(errors, "installation_locale", [None])
    monkeypatch.setattr(get_settings(), "default_locale", "")
    r = await client.get("/api/v1/auth/me")
    assert r.json()["detail"]["message"] == "You are not logged in"
    r = await client.get("/api/v1/auth/me", headers={"Accept-Language": "*"})
    assert r.json()["detail"]["message"] == "You are not logged in"
    monkeypatch.setattr(get_settings(), "default_locale", "nl")
    assert (await client.get("/api/v1/auth/me")).json()["detail"]["message"] == "Niet ingelogd"
    # The admin's choice in Branding wins over PLATFORM_DEFAULT_LOCALE
    await client.put("/api/v1/admin/branding", json={"locale": "en"}, headers=headers)
    assert (await client.get("/api/v1/auth/me")).json()["detail"]["message"] == (
        "You are not logged in"
    )
    # A browser's own language still wins
    r = await client.get("/api/v1/auth/me", headers={"Accept-Language": "nl-BE"})
    assert r.json()["detail"]["message"] == "Niet ingelogd"
