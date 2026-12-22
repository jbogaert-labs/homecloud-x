"""Bookmarks (plugin bladwijzers; app/bladwijzers.py, routers/bladwijzers.py, migration 0073).
The web pages are faked with an httpx.MockTransport."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select, update

from app import bladwijzers as B
from app import netguard
from app import websites as ws
from app import websites_text as wt
from app.db import get_engine
from app.main import app
from app.models import Base, Bookmark, User
from app.plugins import catalog, runtime
from tests.factories import maker
from tests.test_files import new_user
from tests.test_migration_0006 import migrate
from tests.test_migration_0007 import settings_at

pytestmark = pytest.mark.anyio
API = "/api/v1/bladwijzers"

PAGE = """<!doctype html><html><head><title>Bread - site</title>
<meta property="og:title" content="Baking &amp; bread"><script>alert(1)</script></head><body>
<nav>Home About</nav><article><h1>Baking bread</h1><p>Take <b>flour</b> and
water.</p><ul><li>500 g flour</li><li>Yeast</li></ul><pre>a
  b</pre><blockquote>Patience.</blockquote>%s</article><footer>Cookies</footer></body></html>""" % (
    "<p>" + "Knead the dough well. " * 20 + "</p>"
)

NETSCAPE = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<TITLE>Bookmarks</TITLE><H1>Bookmarks</H1>
<DL><p>
  <DT><H3 ADD_DATE="1700000000">Cooking</H3>
  <DL><p>
    <DT><A HREF="https://a.test/soup" ADD_DATE="1700000000" TAGS="food,soup">Soup &amp; more</A>
    <DD>Grandma's
    <DT><H3>Baking</H3>
    <DL><p>
      <DT><A HREF="https://a.test/cake">Cake</A>
    </DL><p>
  </DL><p>
  <DT><A HREF="https://a.test/top">Top</A>
  <DT><A HREF="javascript:alert(1)">Script</A>
</DL><p>
"""


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def web(monkeypatch):
    state = {"status": 200, "body": PAGE, "seen": [], "lan": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "shop.test":
            return httpx.Response(404)
        state["seen"].append(request.url.path)
        if request.url.path == "/pdf":
            return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
        kind = {"content-type": "text/html"}
        return httpx.Response(state["status"], text=state["body"], headers=kind)

    real = httpx.AsyncClient

    def transport(allow_lan, **kw):
        state["lan"].append(allow_lan)
        return httpx.MockTransport(handler)

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(netguard, "transport", transport)
    monkeypatch.setattr(ws.httpx, "AsyncClient", client)
    return state


async def folder(client, headers, name, **more) -> str:
    r = await client.post(f"{API}/mappen", json={"name": name, **more}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def add(client, headers, url, **more) -> dict:
    r = await client.post(API, json={"url": url, **more}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def listed(client, headers, **params) -> list[str]:
    r = await client.get(API, params=params, headers=headers)
    assert r.status_code == 200, r.text
    return sorted(i["url"].rsplit("/", 1)[1] for i in r.json()["items"])


async def me(client, headers) -> str:
    return (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]


def test_manifest():
    p = catalog.by_id()["bladwijzers"]
    assert p.builtin and p.default_on and p.migrations == ("0073",)
    assert p.tasks == ("app.bladwijzers:loop",)


def test_the_copy_is_text_only():
    c = B.read_copy(PAGE, "text/html")
    assert c.title == "Baking & bread"
    kinds = [(b["k"], b["t"]) for b in c.blocks]
    assert kinds[:6] == [
        ("h", "Baking bread"),
        ("p", "Take flour and water."),
        ("li", "500 g flour"),
        ("li", "Yeast"),
        ("pre", "a\n  b"),
        ("quote", "Patience."),
    ]
    assert "alert" not in c.text and "Cookies" not in c.text and "Home About" not in c.text
    assert B.read_copy("plain", "text/plain").blocks == [{"k": "pre", "t": "plain"}]


def test_the_same_page_has_the_same_key():
    key = B.url_key("https://www.a.test/x/")
    assert key == B.url_key("http://a.test/x#part") != B.url_key("https://a.test/x?p=2")
    assert B.clean_tags(["#Food", " food ", "a  b", ""]) == ["Food", "a b"]
    for bad in ("javascript:alert(1)", "ftp://a.test", "https://", "a.test"):
        with pytest.raises(B.BookmarkError):
            B.clean_url(bad)


def test_import_formats():
    items = B.parse_import(NETSCAPE)
    assert [(i.title, i.path) for i in items] == [
        ("Soup & more", ("Cooking",)),
        ("Cake", ("Cooking", "Baking")),
        ("Top", ()),
        ("Script", ()),
    ]
    assert items[0].tags == ["food", "soup"] and items[0].note == "Grandma's"
    assert items[0].at == datetime.fromtimestamp(1700000000, UTC)
    linkwarden = {
        "collections": [
            {"id": 1, "name": "Unorganized", "links": [{"id": 5, "url": "https://a.test/1"}]},
            {
                "id": 2,
                "name": "Child",
                "parentId": 3,
                "links": [
                    {
                        "id": 6,
                        "name": "Two",
                        "url": "https://a.test/2",
                        "description": "d",
                        "tags": [{"name": "x"}],
                        "createdAt": "2025-01-02T03:04:05.000Z",
                    }
                ],
            },
            {"id": 3, "name": "Parent", "links": []},
        ],
        "pinnedLinks": [{"id": 6}],
    }
    one, two = B.parse_import(json.dumps(linkwarden))
    assert one.path == () and not one.pinned
    assert two.path == ("Parent", "Child") and two.pinned and two.tags == ["x"]
    assert two.at.year == 2025
    for bad in ("", "hello", "{}", "[1]", '{"collections": 3}'):
        with pytest.raises(B.BookmarkError):
            B.parse_import(bad)


async def test_save_copy_search_and_check_again(client, admin, settings, rt, web):
    headers, _ = admin
    b = await add(client, headers, "https://shop.test/bread", tags=["Food"], note="50% off")
    assert b["title"] == "" and b["saved_at"] is None
    await B.run_round(settings)
    b = (await client.get(f"{API}/{b['id']}", headers=headers)).json()
    assert b["title"] == "Baking & bread" and b["saved_at"] and b["error"] is None
    assert b["blocks"][0] == {"k": "h", "t": "Baking bread"}

    await add(client, headers, "https://shop.test/pdf", title="Manual_1")
    await B.run_round(settings)
    # In the saved text, in the note (% and _ are ordinary characters), and every word counts
    assert await listed(client, headers, q="knead FLOUR") == ["bread"]
    assert await listed(client, headers, q="50%") == ["bread"]
    assert await listed(client, headers, q="l_1") == ["pdf"]
    assert await listed(client, headers, q="dough manual") == []
    assert await listed(client, headers, tag="food") == ["bread"]
    assert await listed(client, headers, tag="foo") == []

    # A page without text (PDF) is not a broken link; a page that is gone is
    assert await listed(client, headers, show="broken") == []
    web["status"] = 404
    async with maker(settings)() as s:
        await s.execute(update(Bookmark).values(next_check_at=B.now() - timedelta(minutes=1)))
        await s.commit()
    await B.run_round(settings)
    assert await listed(client, headers, show="broken") == ["bread"]
    b = (await client.get(f"{API}/{b['id']}", headers=headers)).json()
    assert b["error"] == "status_404" and b["blocks"], "the saved copy stays"
    n = len(web["seen"])
    await B.run_round(settings)
    assert len(web["seen"]) == n, "not due: not fetched"

    # A new copy on request; another address starts again
    web.update(status=200, body=PAGE.replace("Baking bread", "Second"))
    assert (await client.post(f"{API}/{b['id']}/opnieuw", headers=headers)).status_code == 204
    await B.run_round(settings)
    b = (await client.get(f"{API}/{b['id']}", headers=headers)).json()
    assert b["blocks"][0]["t"] == "Second" and b["error"] is None
    r = await client.patch(
        f"{API}/{b['id']}", json={"url": "https://shop.test/new"}, headers=headers
    )
    assert r.json()["saved_at"] is None


async def test_duplicates_and_bad_input(client, admin, rt, web):
    headers, _ = admin
    a = await add(client, headers, "https://shop.test/a", title="First")
    r = await client.post(API, json={"url": "http://www.shop.test/a/"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["params"] == {"title": "First"}
    r = await client.post(API, json={"url": "javascript:alert(1)"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bookmark_url"
    b = await add(client, headers, "https://shop.test/b")
    r = await client.patch(f"{API}/{b['id']}", json={"url": a["url"]}, headers=headers)
    assert r.status_code == 409


async def test_folders(client, admin, rt, web):
    headers, _ = admin
    top = await folder(client, headers, "Top", color="#1d5fd1")
    sub = await folder(client, headers, "Sub", parent_id=top)
    await add(client, headers, "https://shop.test/loose")
    in_top = await add(client, headers, "https://shop.test/top", folder_id=top, pinned=True)
    await add(client, headers, "https://shop.test/sub", folder_id=sub)
    assert await listed(client, headers, folder=top) == ["sub", "top"]
    assert await listed(client, headers, folder=sub) == ["sub"]
    assert await listed(client, headers, folder="none") == ["loose"]
    assert await listed(client, headers, show="pinned") == ["top"]
    side = (await client.get(f"{API}/mappen", headers=headers)).json()
    assert (side["total"], side["unsorted"], side["pinned"]) == (3, 1, 1)
    r = await client.patch(f"{API}/mappen/{top}", json={"parent_id": sub}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bookmark_loop"
    r = await client.post(f"{API}/mappen", json={"name": "x", "color": "red"}, headers=headers)
    assert r.json()["detail"]["code"] == "bookmark_color"

    bulk = {"ids": [in_top["id"]], "action": "tag", "tags": ["one", "two"]}
    assert (await client.post(f"{API}/bulk", json=bulk, headers=headers)).json() == {"done": 1}
    await client.post(
        f"{API}/bulk", json={**bulk, "action": "untag", "tags": ["ONE"]}, headers=headers
    )
    tags = (await client.get(f"{API}/mappen", headers=headers)).json()["tags"]
    assert tags == [{"name": "two", "count": 1}]

    # Deleting a folder keeps the links, unless asked otherwise
    assert (await client.delete(f"{API}/mappen/{sub}", headers=headers)).status_code == 204
    assert await listed(client, headers, folder="none") == ["loose", "sub"]
    r = await client.delete(f"{API}/mappen/{top}?met_inhoud=true", headers=headers)
    assert r.status_code == 204
    assert await listed(client, headers) == ["loose", "sub"]


async def test_sharing(client, admin, settings, rt, web):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    tom = await new_user(client, headers, "tom@example.nl")
    eva_id = await me(client, eva)
    top = await folder(client, headers, "Shared")
    sub = await folder(client, headers, "Below", parent_id=top)
    b = await add(client, headers, "https://shop.test/a", folder_id=sub)
    await add(client, headers, "https://shop.test/private")
    one = f"{API}/{b['id']}"
    assert (await client.get(one, headers=eva)).status_code == 404

    member = f"{API}/mappen/{top}/leden/{eva_id}"
    assert (await client.put(member, json={}, headers=eva)).status_code == 404
    assert (await client.put(member, json={}, headers=headers)).status_code == 204
    # Also what is in the folder below, but nothing else, and only to look at
    assert await listed(client, eva) == ["a"]
    assert await listed(client, tom) == []
    names = (await client.get(f"{API}/mappen", headers=eva)).json()["folders"]
    assert [(f["name"], f["own"], f["can_edit"]) for f in names] == [
        ("Below", False, False),
        ("Shared", False, False),
    ]
    assert (await client.patch(one, json={"title": "x"}, headers=eva)).status_code == 403
    assert (await client.delete(one, headers=eva)).status_code == 403
    bulk = {"ids": [b["id"]], "action": "delete"}
    assert (await client.post(f"{API}/bulk", json=bulk, headers=eva)).json() == {"done": 0}
    r = await client.post(API, json={"url": "https://shop.test/e", "folder_id": top}, headers=eva)
    assert r.status_code == 403

    # With edit: change and add (it belongs to the owner of the folder), not the folder itself
    await client.put(member, json={"can_edit": True}, headers=headers)
    assert (await client.patch(one, json={"title": "x"}, headers=eva)).status_code == 200
    await add(client, eva, "https://shop.test/e", folder_id=top)
    assert await listed(client, headers) == ["a", "e", "private"]
    assert (await client.patch(one, json={"folder_id": None}, headers=eva)).status_code == 403
    for method, path in (
        ("DELETE", f"/mappen/{top}"),
        ("GET", f"/mappen/{top}/delen"),
        ("POST", f"/mappen/{top}/link"),
    ):
        assert (await client.request(method, API + path, headers=eva)).status_code == 403

    # Leaving is possible yourself, for someone else it is not
    assert (await client.delete(member, headers=tom)).status_code == 404
    assert (await client.delete(member, headers=eva)).status_code == 204
    assert await listed(client, eva) == []


async def test_own_network_only_for_the_admin_who_added_it(
    client, admin, settings, rt, web, monkeypatch
):
    """Someone who may edit an admin's shared folder must not reach the own network through it."""
    headers, _ = admin
    monkeypatch.setattr(B, "_options", lambda: {"alleen_internet": False})
    eva = await new_user(client, headers, "eva@example.nl")
    top = await folder(client, headers, "Shared")
    await client.put(
        f"{API}/mappen/{top}/leden/{await me(client, eva)}",
        json={"can_edit": True},
        headers=headers,
    )
    b = await add(client, headers, "https://shop.test/admin", folder_id=top)
    await B.run_round(settings)
    assert web["lan"][-1] is True
    await add(client, eva, "https://shop.test/eva", folder_id=top)
    await B.run_round(settings)
    assert web["lan"][-1] is False
    # Changing the address of the admin's bookmark does not help either
    await client.patch(f"{API}/{b['id']}", json={"url": "https://shop.test/x"}, headers=eva)
    await B.run_round(settings)
    assert web["lan"][-1] is False
    monkeypatch.setattr(B, "_options", lambda: {})
    await add(client, headers, "https://shop.test/again")
    await B.run_round(settings)
    assert web["lan"][-1] is False


async def test_public_link(client, admin, rt, web):
    headers, _ = admin
    top = await folder(client, headers, "Public")
    sub = await folder(client, headers, "Hidden", parent_id=top)
    await add(client, headers, "https://shop.test/a", folder_id=top, note="n")
    await add(client, headers, "https://shop.test/b", folder_id=sub)
    url = (await client.post(f"{API}/mappen/{top}/link", headers=headers)).json()["public_url"]
    token = url.removeprefix("/b/")
    assert len(token) == 32
    r = await client.post(f"{API}/publiek", json={"token": token})
    assert r.json() == {
        "name": "Public",
        "items": [{"url": "https://shop.test/a", "title": "", "note": "n", "tags": []}],
        "total": 1,
        "more": False,
    }
    assert (await client.delete(f"{API}/mappen/{top}/link", headers=headers)).status_code == 204
    assert (await client.post(f"{API}/publiek", json={"token": token})).status_code == 404


async def test_import_and_export(client, admin, settings, rt, web):
    headers, _ = admin
    r = await client.post(f"{API}/import", json={"text": NETSCAPE}, headers=headers)
    assert r.json() == {"added": 3, "skipped": 0, "invalid": 1}
    r = await client.post(f"{API}/import", json={"text": NETSCAPE}, headers=headers)
    assert r.json() == {"added": 0, "skipped": 3, "invalid": 1}
    side = (await client.get(f"{API}/mappen", headers=headers)).json()
    ids = {f["name"]: f for f in side["folders"]}
    assert ids["Baking"]["parent_id"] == ids["Cooking"]["id"]
    r = await client.get(f"{API}/export", headers=headers)
    assert "attachment" in r.headers["content-disposition"]
    again = {(i.url, i.title, i.path, tuple(i.tags), i.note) for i in B.parse_import(r.text)}
    want = {
        (i.url, i.title, i.path, tuple(i.tags), i.note)
        for i in B.parse_import(NETSCAPE)
        if i.url.startswith("http")
    }
    assert again == want
    r = await client.post(f"{API}/import", json={"text": "no bookmarks"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bookmark_import"


async def test_guest_off_and_user_gone(client, admin, settings, rt, web):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    await add(client, eva, "https://shop.test/a")
    async with maker(settings)() as s:
        user = await s.get(User, uuid.UUID(await me(client, eva)))
        await s.delete(user)
        await s.commit()
        assert (await s.scalars(select(Bookmark))).all() == []
    r = await client.post("/api/v1/admin/plugins/bladwijzers/disable", headers=headers)
    assert r.status_code == 200
    assert (await client.get(API, headers=headers)).status_code == 404


def test_deep_html_does_not_fail():
    root = wt.parse_html("<div>" * 200 + "deep" + "</div>" * 200)
    assert B.blocks_of(root) is not None


async def test_the_models_match_the_migration(tmp_path):
    """And back to 0072 and up again works."""
    settings = settings_at(tmp_path, "db")
    await migrate(settings, command.upgrade, "head")

    def diff(connection):
        options = {"compare_type": True, "compare_server_default": False}
        context = MigrationContext.configure(connection, opts=options)
        return [c for c in compare_metadata(context, Base.metadata) if "bookmark" in repr(c)]

    async with get_engine(settings).connect() as conn:
        assert await conn.run_sync(diff) == []
    await migrate(settings, command.downgrade, "0072")
    await migrate(settings, command.upgrade, "head")
    async with get_engine(settings).connect() as conn:
        assert await conn.run_sync(diff) == []
