"""Website changes, the extensions of 0075 (plugin websites): price and stock, conditions, own
headers, the page browser and taking over from changedetection.io."""

from __future__ import annotations

import base64
import io
import json
import zipfile

import httpx
import pytest
from sqlalchemy import select

from app import websites as ws
from app import websites_import as wi
from app import websites_product as wp
from app import websites_text as wt
from app.models import Notification, WebSnapshot, WebWatch
from tests.factories import maker
from tests.test_websites import API, rt  # noqa: F401 - rt is a fixture

pytestmark = pytest.mark.anyio
JPEG = b"\xff\xd8\xff\xe0picture"


def shop(price: str, stock: str) -> str:
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "BreadcrumbList"},
            {
                "@type": ["Product"],
                "name": "Lamp",
                "offers": {
                    "@type": "AggregateOffer",
                    "offers": [
                        {"price": price, "priceCurrency": "EUR", "availability": stock},
                        {"price": "99.00", "priceCurrency": "EUR"},
                    ],
                },
            },
        ],
    }
    ld = json.dumps(data)
    return (
        f'<title>Lamp | Shop</title><script type="application/ld+json">{ld}</script>'
        f'<p class="now">Nu € {price}</p>'
    )


@pytest.fixture
def web(monkeypatch):
    """shop.test, and the page browser at http://192.168.1.50:8650."""
    state = {"html": "<p>x</p>", "asked": [], "browser": [], "answer": None}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "192.168.1.50":
            state["browser"].append((request.headers["authorization"], json.loads(request.content)))
            if state["answer"] is not None:
                return state["answer"]
            shot = base64.b64encode(JPEG).decode()
            return httpx.Response(200, json={"html": state["html"], "url": "", "shot": shot})
        if request.url.host != "shop.test":
            return httpx.Response(404)
        state["asked"].append(dict(request.headers))
        return httpx.Response(200, text=state["html"], headers={"content-type": "text/html"})

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(ws.httpx, "AsyncClient", client)
    return state


def test_numbers():
    for text, value in {
        "€ 1.234,56": 1234.56,
        "$1,234.56": 1234.56,
        "12,-": 12,
        "1.299": 1299,
        "0.125": 0.125,
        "9,95 per stuk": 9.95,
        "1 299,00 €": 1299,
        "1.234.567": 1234567,
        "-5": -5,
    }.items():
        assert wp.number(text) == value, text
    assert wp.number("geen prijs") is None and wp.number(True) is None
    assert wp.plain("1.299") == 1.299 and wp.plain("1.299,00") == 1299


def test_facts_of_a_product():
    def facts(html: str, flt: str = ""):
        return wp.facts(wt.parse_html(html), flt)[0]

    f = facts(shop("12.50", "https://schema.org/InStock"))
    assert (f.name, f.price, f.currency, f.stock) == ("Lamp", 12.5, "EUR", True)
    assert wp.as_text(f) == "Lamp\n12.50 EUR\nInStock"
    # A filter goes before what the shop publishes
    assert (
        facts(shop("12.50", "OutOfStock").replace("Nu € 12.50", "Nu £ 8,25"), ".now").price == 8.25
    )
    f = facts(
        '<div itemscope><span itemprop="price" content="7.00">7</span>'
        '<meta itemprop="priceCurrency" content="usd">'
        '<link itemprop="availability" href="http://schema.org/SoldOut"></div>'
    )
    assert (f.price, f.currency, f.stock) == (7, "USD", False)
    f = facts('<meta property="product:price:amount" content="3,5">')
    assert f.price == 3.5
    broken = '<script type="application/ld+json">{"@type": "Product", "offers": [</script>'
    assert not facts(broken).found()


def test_when_to_notify():
    def rules(**given):
        return ws.clean_rules({**ws.RULES, **given})

    assert rules() is None and ws.wants(None, ("a", None), ("b", None))
    words = rules(words="korting\nsale")
    assert ws.wants(words, ("a", None), ("a\nNu met KORTING", None))
    assert not ws.wants(words, ("met korting\na", None), ("met korting\nb", None))
    gone = rules(gone="uitverkocht")
    assert ws.wants(gone, ("Uitverkocht", None), ("Bestel", None))
    assert not ws.wants(gone, ("Bestel", None), ("Koop", None))
    low = rules(below=10)
    assert ws.wants(low, ("Nu € 12", None), ("Nu € 10,00", None))
    assert not ws.wants(low, ("Nu € 9\na", None), ("Nu € 9\nb", None))
    price = {"price": 9.0, "stock": True}
    assert ws.wants(low, ("", {"price": 12.0}), ("", price))
    assert not ws.wants(rules(above=10), ("", {"price": 12.0}), ("", price))
    stock = rules(stock=True)
    assert ws.wants(stock, ("", {"stock": False}), ("", price))
    assert not ws.wants(stock, ("", {"stock": None}), ("", price))


async def notes(settings) -> list[str]:
    async with maker(settings)() as session:
        rows = await session.scalars(select(Notification).where(Notification.kind == "website"))
        return [n.params["title"] for n in rows.all()]


async def test_follow_a_price(client, admin, settings, rt, web):  # noqa: F811
    headers, _ = admin
    web["html"] = shop("30.00", "OutOfStock")
    body = {"url": "http://shop.test/lamp", "kind": "product", "below": 20, "stock": True}
    w = (await client.post(API, json=body, headers=headers)).json()
    assert w["title"] == "Lamp" and w["below"] == 20 and w["stock"] is True
    assert w["facts"] == {"name": "Lamp", "price": 30.0, "currency": "EUR", "stock": False}

    async def check(price: str, stock: str) -> dict:
        web["html"] = shop(price, stock)
        return (await client.post(f"{API}/{w['id']}/check", headers=headers)).json()

    assert (await check("25.00", "OutOfStock"))["changes"] == 1
    assert await notes(settings) == []
    await check("25.00", "InStock")
    await check("19.90", "InStock")
    assert await notes(settings) == ["Lamp (25.00 EUR)", "Lamp (19.90 EUR)"]
    snaps = (await client.get(f"{API}/{w['id']}/snapshots", headers=headers)).json()["items"]
    assert [s["facts"]["price"] for s in snaps] == [19.9, 25, 25, 30]
    # Emptying a condition works too, the others stay
    r = await client.patch(f"{API}/{w['id']}", json={"below": None}, headers=headers)
    assert r.json()["below"] is None and r.json()["stock"] is True
    web["html"] = "<p>nothing to buy</p>"
    r = await client.post(f"{API}/{w['id']}/check", headers=headers)
    assert r.json()["last_error"] == "no_product"


async def test_own_headers_stay_secret(client, admin, settings, rt, web):  # noqa: F811
    headers, _ = admin
    body = {"url": "http://shop.test/", "headers": {"Cookie": "session=very-secret"}}
    w = (await client.post(API, json=body, headers=headers)).json()
    assert web["asked"][-1]["cookie"] == "session=very-secret"
    assert w["headers"] == body["headers"]
    async with maker(settings)() as session:
        row = await session.scalar(select(WebWatch))
        assert row.private and "very-secret" not in json.dumps(row.private)
    for bad in ({"Host": "x"}, {"X-A": "a\r\nb: c"}, {"a b": "c"}):
        r = await client.patch(f"{API}/{w['id']}", json={"headers": bad}, headers=headers)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "websites_headers"
    r = await client.patch(f"{API}/{w['id']}", json={"headers": {}}, headers=headers)
    assert r.json()["headers"] == {}


async def test_page_browser(client, admin, settings, rt, web):  # noqa: F811
    headers, _ = admin
    steps = [{"do": "click", "selector": "#ok", "text": ""}]
    body = {"url": "http://shop.test/app", "browser": True, "steps": steps}
    w = (await client.post(API, json=body, headers=headers)).json()
    assert w["last_error"] == "browser_missing" and web["asked"] == []
    options = {"browser_url": "http://192.168.1.50:8650", "browser_token": "t" * 20}
    r = await client.put(
        "/api/v1/admin/plugins/websites/options", json={"values": options}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert (await client.get(API, headers=headers)).json()["browser"] is True

    w = (await client.post(f"{API}/{w['id']}/check", headers=headers)).json()
    assert w["last_error"] is None and w["steps"] == steps
    token, asked = web["browser"][-1]
    assert token == "Bearer " + "t" * 20
    assert asked == {"url": body["url"], "headers": {}, "steps": steps, "lan": False}
    [snap] = (await client.get(f"{API}/{w['id']}/snapshots", headers=headers)).json()["items"]
    assert snap["shot"] is True
    r = await client.get(f"{API}/{w['id']}/snapshots/{snap['id']}/shot", headers=headers)
    assert r.content == JPEG and r.headers["content-type"] == "image/jpeg"

    for answer, code in (
        (httpx.Response(422, json={"error": "step_1"}), "step_1"),
        (httpx.Response(422, json={"error": "<b>"}), "browser_down"),
        (httpx.Response(401, json={"error": "token"}), "browser_token"),
        (httpx.Response(200, text="hello"), "browser_down"),
    ):
        web["answer"] = answer
        r = await client.post(f"{API}/{w['id']}/check", headers=headers)
        assert r.json()["last_error"] == code


async def test_only_the_last_pictures_stay(client, admin, settings, rt, web, monkeypatch):  # noqa: F811
    headers, _ = admin
    monkeypatch.setattr(ws, "KEEP_SHOTS", 2)
    w = (await client.post(API, json={"url": "http://shop.test/"}, headers=headers)).json()
    async with maker(settings)() as session:
        row = await session.scalar(select(WebWatch))
        for n in range(4):
            session.add(WebSnapshot(watch_id=row.id, sha256=str(n), text=str(n), shot=JPEG))
            await session.commit()
        await ws._trim(session, row.id)
    snaps = (await client.get(f"{API}/{w['id']}/snapshots", headers=headers)).json()["items"]
    assert [s["shot"] for s in snaps] == [True, True, False, False, False]


def backup() -> bytes:
    out = io.BytesIO()
    watch = {
        "url": "http://shop.test/a",
        "title": None,
        "page_title": "A shop",
        "tags": ["t1"],
        "time_between_check": {"weeks": None, "hours": 3, "minutes": 30},
        "include_filters": ["css:#price"],
        "ignore_text": ["Updated"],
        "trigger_text": ["sale"],
        "headers": {"Cookie": "a=1"},
        "processor": "text_json_diff",
        "fetch_backend": "html_webdriver",
        "browser_steps": [
            {"operation": "Goto site"},
            {"operation": "Click element", "selector": "#ok", "optional_value": ""},
        ],
    }
    odd = {"url": "http://shop.test/b", "include_filters": ["jq:.price"], "paused": False}
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("changedetection.json", "{}")
        z.writestr("11/watch.json", json.dumps(watch))
        z.writestr("22/watch.json", json.dumps({**odd, "processor": "restock_diff"}))
        z.writestr("22/123.txt", "old version")
        z.writestr("t1/tag.json", json.dumps({"uuid": "t1", "title": "Shops"}))
    return out.getvalue()


async def test_take_over(client, admin, rt, web):  # noqa: F811
    headers, _ = admin
    r = await client.post(f"{API}/import", content=backup(), headers=headers)
    assert r.json() == {"added": 2, "skipped": 0, "unfiltered": 1}, r.text
    a, b = sorted((await client.get(API, headers=headers)).json()["items"], key=lambda w: w["url"])
    assert (a["title"], a["tag"], a["interval_min"]) == ("A shop", "Shops", 210)
    assert (a["filter"], a["ignore"], a["words"]) == ("#price", "Updated", "sale")
    assert a["headers"] == {"Cookie": "a=1"} and a["browser"] and not a["paused"]
    assert a["steps"] == [{"do": "click", "selector": "#ok", "text": ""}]
    # A filter we do not know: added without it, and paused so nothing wrong is reported
    assert b["kind"] == "product" and b["filter"] == "" and b["paused"]
    r = await client.post(f"{API}/import", content=backup(), headers=headers)
    assert r.json()["added"] == 0 and r.json()["skipped"] == 2
    text = b"http://shop.test/c\n# note\nhttps://shop.test/d  label\n"
    r = await client.post(f"{API}/import", content=text, headers=headers)
    assert r.json()["added"] == 2
    for bad in (b"PK\x03\x04broken", b"{}", b"nothing here", b"{"):
        r = await client.post(f"{API}/import", content=bad, headers=headers)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "websites_import"


def test_the_old_single_file():
    old = {
        "watching": {"1": {"url": "https://a.example.com", "tag": "Old", "tags": ["x"]}},
        "settings": {"application": {"tags": {"x": {"title": "New"}}}},
    }
    [w] = wi.read(json.dumps(old).encode())
    assert w["url"] == "https://a.example.com" and w["tag"] == "New" and w["interval_min"] is None
