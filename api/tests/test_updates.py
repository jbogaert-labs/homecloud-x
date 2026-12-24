"""Plugin updates (app/updates.py, routers/updates.py): versies vergelijken, releases van een
nep-GitHub, de knop alleen zonder ClusterForge en met de updater van install.sh, en de aanvraag
die de host oppikt."""

from __future__ import annotations

import json

import pytest

from app import __version__, updates
from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
API = "/api/v1/updates"


def test_manifest():
    p = catalog.by_id()["updates"]
    assert p.builtin and p.default_on and p.migrations == ()
    assert p.routers == ("app.routers.updates:router",) and p.menu == "systeem"
    keys = {o.key for o in p.options}
    assert {"releases", "docs_url", "sponsor_url", "koffie_url", "clusterforge_url"} <= keys
    # Jonas 14/12: de twee knoppen staan standaard ingevuld (leegmaken haalt ze weg)
    defaults = {o.key: o.default for o in p.options}
    assert defaults["sponsor_url"] == "https://github.com/sponsors/Jonasz1996"
    assert defaults["koffie_url"] == "https://buymeacoffee.com/jbogaertlabs"


def test_semver_en_bron():
    assert updates.newer("v99.0.0") and not updates.newer("0.0.1")
    assert updates.newer("1.0.0", "1.0.0-rc.1") and not updates.newer("1.0.0-rc.1", "1.0.0")
    assert updates.semver("clients") is None and not updates.newer("clients")
    assert updates.repo_of("https://github.com/org/repo.git") == "org/repo"
    assert updates.repo_of("org/repo") == "org/repo"
    assert updates.repo_of("org/repo; rm -rf /") == ""
    assert updates.safe_url("javascript:alert(1)") == "" and updates.safe_url("https://x.be/a")
    assert updates.TAG_RE.match("v1.2.3") and not updates.TAG_RE.match("--upload-pack=x")


RELEASES = [
    {"tag_name": "clients", "name": "apps", "body": "", "draft": False, "prerelease": False},
    {"tag_name": "v0.1.0", "name": "oud", "body": "", "draft": False, "prerelease": False},
    {"tag_name": "v99.1.0-rc.1", "name": "rc", "body": "", "draft": False, "prerelease": True},
    {
        "tag_name": "v99.0.0",
        "name": "Nieuw",
        "body": "## Nieuw\n- iets",
        "draft": False,
        "prerelease": False,
        "html_url": "https://github.com/o/r/releases/tag/v99.0.0",
        "published_at": "2026-12-13T10:00:00Z",
    },
    {"tag_name": "v100.0.0", "name": "draft", "body": "", "draft": True, "prerelease": False},
]


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def nep(monkeypatch):
    calls = []

    async def fetch(url, params=None):
        calls.append(url)
        return RELEASES

    updates.reset_cache()
    monkeypatch.setattr(updates, "fetch_json", fetch)
    yield calls
    updates.reset_cache()


async def test_commit_is_een_hash_niet_de_tag(settings):
    """Webcheck 20/12: ClusterForge set PLATFORM_COMMIT to the tag (v0.10.0) and About & updates
    showed that as the commit. A hash from the image or versie.json wins over a tag; a tag is
    only shown when nothing better is known."""
    sha = "1282173" + "a" * 33
    s = settings.model_copy(update={"commit": "v0.10.0", "build_commit": sha})
    assert updates.commit_of(s, {}) == sha
    s = settings.model_copy(update={"commit": "v0.10.0", "build_commit": ""})
    assert updates.commit_of(s, {"commit": "ABCDEF1"}) == "abcdef1"
    assert updates.commit_of(s, {}) == "v0.10.0"
    s = settings.model_copy(update={"commit": "deadbeef", "build_commit": sha})
    assert updates.commit_of(s, {}) == "deadbeef"
    s = settings.model_copy(update={"commit": "", "build_commit": ""})
    assert updates.commit_of(s, {}) == ""


async def test_overzicht_en_releases(client, admin, rt, nep, settings):
    headers, _ = admin
    r = await client.get(API, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == __version__ and body["managed_by"] is None
    assert body["self_update"] is False
    assert body["coffee_url"] == "https://buymeacoffee.com/jbogaertlabs"
    assert body["sponsor_url"] == "https://github.com/sponsors/Jonasz1996"
    assert body["docs_url"].startswith("https://github.com/")

    # De commit en builddatum uit versie.json van install.sh (zonder PLATFORM_COMMIT)
    if not settings.commit:
        updates.updates_dir(settings).mkdir(parents=True, exist_ok=True)
        (updates.updates_dir(settings) / "versie.json").write_text(
            '{"commit": "abc123", "build_date": "2026-12-13T12:00:00Z"}', encoding="utf-8"
        )
        body = (await client.get(API, headers=headers)).json()
        assert body["commit"] == "abc123" and body["build_date"] == "2026-12-13T12:00:00Z"

    r = await client.get(f"{API}/releases", headers=headers)
    data = r.json()
    tags = [x["tag"] for x in data["releases"]]
    assert tags == ["v99.0.0", "v0.1.0"]  # geen clients, geen draft, geen voorversie
    assert data["latest"]["tag"] == "v99.0.0" and "## Nieuw" in data["latest"]["notes"]
    # Uit de cache
    await client.get(f"{API}/releases", headers=headers)
    assert len(nep) == 1
    await client.get(f"{API}/releases", params={"vernieuwen": 1}, headers=headers)
    assert len(nep) == 2


async def test_zelfupdate_alleen_met_updater(client, admin, rt, nep, settings):
    headers, _ = admin
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates_no_updater"

    d = updates.updates_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    (d / "updater.json").write_text(
        json.dumps({"versie": 1, "origin": "https://github.com/x/y.git"})
    )
    r = await client.get(API, headers=headers)
    assert r.json()["self_update"] is True and r.json()["origin_differs"] is True

    r = await client.post(f"{API}/start", json={"tag": "v5.0.0"}, headers=headers)
    assert r.status_code == 404  # geen release
    r = await client.post(f"{API}/start", json={"tag": "--x"}, headers=headers)
    assert r.status_code == 422
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 202, r.text
    req = json.loads((d / "aanvraag.json").read_text())
    assert req["tag"] == "v99.0.0" and req["door"]
    # Een tweede keer: er loopt al een
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates_running"

    (d / "aanvraag.json").unlink()
    (d / "status.json").write_text(json.dumps({"state": "teruggerold", "naar": "v99.0.0"}))
    (d / "laatste.log").write_text("regel 1\nregel 2\n")
    r = await client.get(API, headers=headers)
    assert r.json()["status"]["state"] == "teruggerold" and r.json()["running"] is False
    r = await client.get(f"{API}/log", headers=headers)
    assert r.json()["lines"] == ["regel 1", "regel 2"]


async def test_cluster_beheerd_door_clusterforge(client, admin, rt, nep, settings, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(settings, "mode", "cluster")
    d = updates.updates_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    (d / "updater.json").write_text("{}")
    r = await client.get(API, headers=headers)
    assert r.json()["managed_by"] == "clusterforge" and r.json()["self_update"] is False
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates_managed"


async def test_alleen_beheerder(client, rt):
    r = await client.get(API)
    assert r.status_code == 401


@pytest.mark.anyio
async def test_bezig_of_aanvraag_verloopt(settings):
    """Bugaudit M3: een status "bezig" of een aanvraag die blijft liggen (herstart tijdens de
    update, de systemd-eenheid draait niet) blokkeerde elke nieuwe update voor altijd."""
    import os
    import time

    d = updates.updates_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    st = d / "status.json"
    st.write_text(json.dumps({"state": "bezig", "stap": "backup"}))
    assert updates.running(settings) is True
    old = time.time() - updates.STALE_S - 60
    os.utime(st, (old, old))
    assert updates.running(settings) is False
    req = d / "aanvraag.json"
    req.write_text("{}")
    assert updates.running(settings) is True
    os.utime(req, (old, old))
    assert updates.running(settings) is False


async def test_fetch_json_volgt_hernoemde_repo(monkeypatch):
    """A renamed repo answers 301 with the new address: follow it on the same API host only."""
    import httpx

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/repos/oud/media/releases":
            return httpx.Response(
                301,
                headers={"location": "https://api.github.com/repositories/7/releases?per_page=30"},
            )
        if request.url.path == "/repositories/7/releases":
            return httpx.Response(200, json=[{"tag_name": "v1.0.0"}])
        if request.url.path == "/repos/oud/weg/releases":
            return httpx.Response(301, headers={"location": "https://elders.example.com/x"})
        return httpx.Response(404)

    monkeypatch.setattr(updates, "_transport", httpx.MockTransport(handler))
    data = await updates.fetch_json(
        "https://api.github.com/repos/oud/media/releases", {"per_page": 30}
    )
    assert data == [{"tag_name": "v1.0.0"}]
    assert seen[-1] == "https://api.github.com/repositories/7/releases?per_page=30"

    with pytest.raises(updates.BronFout, match="HTTP 301"):
        await updates.fetch_json("https://api.github.com/repos/oud/weg/releases")
    assert not any("elders" in u for u in seen)


@pytest.mark.parametrize(
    "value",
    [
        "jbogaert-labs/media",
        "https://github.com/jbogaert-labs/media.git",
        "Jbogaert-Labs/Media",
        "jbogaert-labs/homecloud-x",
    ],
)
def test_vroegere_naam_van_de_repo(value):
    """A saved option or git remote with the earlier name means the same repo."""
    assert updates.repo_of(value) == "jbogaert-labs/homecloud-x"


async def test_vroegere_naam_is_geen_andere_bron(settings):
    """An install cloned before the rename must not say that its source differs."""
    d = updates.updates_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    (d / "updater.json").write_text(
        json.dumps({"versie": 1, "origin": "https://github.com/jbogaert-labs/media.git"})
    )
    o = updates.overview(settings, {})
    assert o["releases_repo"] == "jbogaert-labs/homecloud-x"
    assert o["origin_differs"] is False
