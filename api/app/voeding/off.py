"""Open Food Facts: zoeken op naam en op streepjescode (open data, geen sleutel).

Alleen de velden die we bewaren: naam, merk, code, de waarden per 100 g en een portie. Open Food
Facts vraagt een eigen User-Agent; we sturen een vaste naam, nooit gegevens van de gebruiker.
"""

from __future__ import annotations

from typing import Any

import httpx

BASE = "https://world.openfoodfacts.org"
UA = "PlatformVoeding/1.0 (zelf gehost)"
TIMEOUT = httpx.Timeout(15.0, connect=6.0)
FIELDS = (
    "code,product_name,product_name_nl,product_name_en,brands,nutriments,"
    "serving_size,serving_quantity,nutriscore_grade,ingredients_analysis_tags"
)
# With a filter on, more products are asked for: the filter is applied here, on what came back
PAGE = 25
PAGE_FILTERED = 100


class OffError(Exception):
    """Een vaste reden voor de gebruiker."""


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie."""
    return None


def _f(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x >= 0 else None


def _analysis(p: dict[str, Any], what: str) -> bool | None:
    """Vegan or vegetarian according to the analysis of the ingredients: True, False, or None
    when Open Food Facts does not know (maybe, unknown, no ingredients)."""
    tags = p.get("ingredients_analysis_tags")
    tags = tags if isinstance(tags, list) else []
    if f"en:{what}" in tags:
        return True
    if f"en:non-{what}" in tags:
        return False
    return None


def nutriscore(v: Any) -> str:
    """ "a" to "e", or "" (unknown, not applicable)."""
    v = str(v or "").strip().lower()
    return v if v in ("a", "b", "c", "d", "e") else ""


def product(p: dict[str, Any]) -> dict[str, Any] | None:
    """Een product van Open Food Facts → onze velden (None als er geen naam of kcal is)."""
    n = p.get("nutriments") if isinstance(p.get("nutriments"), dict) else {}
    name = str(
        p.get("product_name_nl") or p.get("product_name") or p.get("product_name_en") or ""
    ).strip()
    kcal = _f(n.get("energy-kcal_100g"))
    if kcal is None and _f(n.get("energy_100g")) is not None:
        kcal = round((_f(n.get("energy_100g")) or 0) / 4.184, 1)  # kJ → kcal
    if not name or kcal is None:
        return None
    unit_g = _f(p.get("serving_quantity"))
    vegan = _analysis(p, "vegan")
    return {
        "name": name[:200],
        "brand": str(p.get("brands") or "").split(",")[0].strip()[:120],
        "barcode": str(p.get("code") or "")[:32],
        "kcal": round(kcal, 1),
        "protein": _f(n.get("proteins_100g")) or 0.0,
        "carbs": _f(n.get("carbohydrates_100g")) or 0.0,
        "sugar": _f(n.get("sugars_100g")),
        "fat": _f(n.get("fat_100g")) or 0.0,
        "sat_fat": _f(n.get("saturated-fat_100g")),
        "fiber": _f(n.get("fiber_100g")),
        "salt": _f(n.get("salt_100g")),
        "unit_name": str(p.get("serving_size") or "")[:40] if unit_g else "",
        "unit_g": unit_g if unit_g and unit_g <= 5000 else None,
        "source": "off",
        "source_id": str(p.get("code") or "")[:64],
        "nutriscore": nutriscore(p.get("nutriscore_grade")),
        "vegan": vegan,
        # What is vegan is vegetarian too
        "vegetarian": True if vegan else _analysis(p, "vegetarian"),
    }


async def _get(path: str, params: dict[str, Any]) -> Any:
    try:
        async with httpx.AsyncClient(transport=transport(), timeout=TIMEOUT) as c:
            r = await c.get(BASE + path, params=params, headers={"User-Agent": UA})
    except httpx.TimeoutException as exc:
        raise OffError("Open Food Facts antwoordt niet op tijd") from exc
    except httpx.HTTPError as exc:
        raise OffError("Open Food Facts is niet bereikbaar") from exc
    if r.status_code == 404:
        return None
    if r.status_code >= 300:
        raise OffError(f"Open Food Facts gaf HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise OffError("onverwacht antwoord van Open Food Facts") from exc


def matches(item: Any, vegan: bool, vegetarian: bool, score: str) -> bool:
    """Whether a food item (a dict or a FoodItem) passes the filters: vegan, vegetarian, and a
    Nutri-Score of at most `score` ("b" = A or B). What is unknown does not pass."""

    def get(key: str) -> Any:
        return item.get(key) if isinstance(item, dict) else getattr(item, key, None)

    if vegan and get("vegan") is not True:
        return False
    if vegetarian and get("vegetarian") is not True and get("vegan") is not True:
        return False
    if score:
        have = nutriscore(get("nutriscore"))
        if not have or have > score:
            return False
    return True


async def search(
    q: str, lang: str = "nl", *, vegan: bool = False, vegetarian: bool = False, score: str = ""
) -> list[dict[str, Any]]:
    filtered = vegan or vegetarian or bool(score)
    data = await _get(
        "/cgi/search.pl",
        {
            "search_terms": q,
            "search_simple": 1,
            "action": "process",
            "json": 1,
            "page_size": PAGE_FILTERED if filtered else PAGE,
            "fields": FIELDS,
            "lc": lang,
        },
    )
    rows = data.get("products") if isinstance(data, dict) else None
    out = []
    for p in rows if isinstance(rows, list) else []:
        if isinstance(p, dict) and (x := product(p)) is not None:
            if matches(x, vegan, vegetarian, score):
                out.append(x)
    return out[:PAGE]


async def barcode(code: str) -> dict[str, Any] | None:
    data = await _get(f"/api/v2/product/{code}.json", {"fields": FIELDS})
    if not isinstance(data, dict) or not isinstance(data.get("product"), dict):
        return None
    return product(data["product"])
