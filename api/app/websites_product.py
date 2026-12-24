"""Price and stock of a product page (plugin `websites`, kind "product"; docs/websites.md).

Standard library only, and always run in a process of its own (app/apart.py). In this order:

1. the filter of the user, when there is one: the first number in that part of the page;
2. schema.org as JSON-LD (`<script type="application/ld+json">`), what most shops publish;
3. schema.org as microdata (`itemprop="price"`);
4. the meta tags of Open Graph (`product:price:amount`).

The result is kept as text without a language (`12.99 EUR`, `InStock`), so the differences between
two versions read the same in Dutch and English. The page shows the facts in words.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from app import websites_text as wt

SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP", "zł": "PLN", "chf": "CHF", "kr": "SEK"}
IN_STOCK = {"instock", "instoreonly", "onlineonly", "limitedavailability", "in stock"}
OUT_OF_STOCK = {"outofstock", "soldout", "discontinued", "backorder", "preorder", "out of stock"}
NUMBER = re.compile(r"-?\d[\d.,'\u00a0\u202f ]*")
MAX_DEPTH = 12


@dataclass
class Facts:
    name: str = ""
    price: float | None = None
    currency: str = ""
    stock: bool | None = None

    def found(self) -> bool:
        return self.price is not None or self.stock is not None


def number(text: Any) -> float | None:
    """The first number in a text, written the European or the English way: `1.234,56`,
    `1,234.56`, `12,-`, `€ 9`. One separator followed by exactly three digits counts as a
    thousands separator (`1.299` is 1299)."""
    if isinstance(text, bool):
        return None
    if isinstance(text, int | float):
        return float(text)
    m = NUMBER.search(str(text or "")[:2000])
    if m is None:
        return None
    raw = re.sub(r"['\u00a0\u202f ]", "", m.group(0)).rstrip(".,")
    dot, comma = raw.rfind("."), raw.rfind(",")
    if dot >= 0 and comma >= 0:
        decimal = "." if dot > comma else ","
        raw = raw.replace("," if decimal == "." else ".", "").replace(decimal, ".")
    elif dot >= 0 or comma >= 0:
        sep = "." if dot >= 0 else ","
        head, _, tail = raw.rpartition(sep)
        thousands = raw.count(sep) > 1 or (len(tail) == 3 and head.lstrip("-") not in ("", "0"))
        raw = raw.replace(sep, "") if thousands else raw.replace(sep, ".")
    try:
        return float(raw)
    except ValueError:
        return None


def plain(value: Any) -> float | None:
    """A price in structured data: a dot is the decimal point there (`1.299` is 1.299)."""
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    return number(value)


def currency_in(text: str) -> str:
    low = text.lower()
    code = re.search(r"\b(eur|usd|gbp|chf|pln|sek|dkk|nok|czk|jpy|cad|aud)\b", low)
    if code:
        return code.group(1).upper()
    return next((c for s, c in SYMBOLS.items() if s in low), "")


def stock_of(value: Any) -> bool | None:
    word = str(value or "").strip().rstrip("/").rsplit("/", 1)[-1].lower()
    if word in IN_STOCK:
        return True
    if word in OUT_OF_STOCK:
        return False
    return None


# --- JSON-LD --------------------------------------------------------------------------------------


def _is(item: dict, *kinds: str) -> bool:
    t = item.get("@type")
    names = t if isinstance(t, list) else [t]
    return any(str(n).rsplit("/", 1)[-1] in kinds for n in names)


def _walk(value: Any, depth: int = 0):
    if depth > MAX_DEPTH:
        return
    if isinstance(value, list):
        for v in value:
            yield from _walk(v, depth + 1)
    elif isinstance(value, dict):
        yield value
        for v in value.values():
            if isinstance(v, dict | list):
                yield from _walk(v, depth + 1)


def _from_offers(product: dict) -> Facts:
    out = Facts(name=str(product.get("name") or "")[:300])
    stock: list[bool] = []
    prices: list[tuple[float, str]] = []
    for offer in _walk([product.get("offers"), product.get("hasVariant")]):
        cur = str(offer.get("priceCurrency") or "")
        for key in ("lowPrice", "price"):
            price = plain(offer[key]) if offer.get(key) not in (None, "") else None
            if price is not None:
                prices.append((price, cur))
                break
        found = stock_of(offer.get("availability"))
        if found is not None:
            stock.append(found)
    if prices:
        out.price, out.currency = min(prices)
        out.currency = out.currency or next((c for _, c in prices if c), "")
    if stock:
        out.stock = any(stock)
    return out


def _json_ld(root: wt.El) -> Facts:
    for el in wt.descendants(root):
        if el.tag != "script" or "ld+json" not in el.attrs.get("type", "").lower():
            continue
        try:
            data = json.loads("".join(c for c in el.children if isinstance(c, str)), strict=False)
        except (ValueError, RecursionError):
            continue
        for item in _walk(data):
            if _is(item, "Product", "ProductGroup", "IndividualProduct", "ProductModel"):
                facts = _from_offers(item)
                if facts.found():
                    return facts
    return Facts()


# --- microdata and meta tags ----------------------------------------------------------------------


def _value(el: wt.El) -> str:
    return el.attrs.get("content") or el.attrs.get("href") or wt.element_text([el])


def _tags(root: wt.El) -> Facts:
    out = Facts()
    for el in wt.descendants(root):
        prop = el.attrs.get("itemprop", "").lower()
        meta = (el.attrs.get("property") or el.attrs.get("name") or "").lower()
        if out.price is None and (
            prop in ("price", "lowprice")
            or (el.tag == "meta" and meta in ("product:price:amount", "og:price:amount"))
        ):
            value = _value(el)
            out.price = plain(value)
            out.currency = out.currency or currency_in(value)
        elif prop == "pricecurrency" or meta in ("product:price:currency", "og:price:currency"):
            out.currency = _value(el).strip().upper()[:3] or out.currency
        elif out.stock is None and (
            prop == "availability" or meta in ("product:availability", "og:availability")
        ):
            out.stock = stock_of(_value(el))
    return out


def facts(root: wt.El, flt: str = "") -> tuple[Facts, bool]:
    """The facts, and whether the filter found something."""
    found = _json_ld(root)
    tags = _tags(root)
    if found.price is None:
        found.price, found.currency = tags.price, tags.currency
    if found.stock is None:
        found.stock = tags.stock
    selector = wt.compile_filter(flt)
    if selector is not None:
        els = wt.select(root, selector)
        if not els:
            return found, False
        text = wt.element_text(els)
        found.price = number(text)
        found.currency = currency_in(text) or found.currency
    return found, True


def money(price: float, currency: str) -> str:
    return f"{price:.2f} {currency}".strip()


def as_text(f: Facts) -> str:
    lines = [f.name]
    if f.price is not None:
        lines.append(money(f.price, f.currency))
    if f.stock is not None:
        lines.append("InStock" if f.stock else "OutOfStock")
    return "\n".join(line for line in lines if line)


def read(body: str, flt: str) -> dict[str, Any]:
    """For app/apart.py: the same answer as websites_text.read, with the facts."""
    root = wt.parse_html(body)
    f, matched = facts(root, flt)
    title = f.name or wt.page_title(root)
    return {
        "text": as_text(f),
        "title": title,
        "matched": matched,
        "facts": asdict(f) if f.found() else None,
    }
