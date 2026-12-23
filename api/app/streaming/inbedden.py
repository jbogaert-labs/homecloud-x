"""Mag een site in een kader op de pagina van media (plugin streaming, docs/streaming.md)?

Een browser zegt een pagina niet waarom een kader leeg blijft, dus kijkt de server het vooraf na:
één GET van het adres (Stremio Web, een eigen dienst) en dan de headers `X-Frame-Options` en
`Content-Security-Policy: frame-ancestors`. Zegt een van de twee nee, dan opent de web-app de
dienst in een eigen venster. Alleen adressen die de beheerder invulde, nooit iets van een
gebruiker; 10 minuten onthouden.
"""

from __future__ import annotations

import time

import httpx

CHECK_TTL_S = 600.0
_checked: dict[tuple[str, str], tuple[float, bool]] = {}


def _ancestors(csp: str) -> list[str] | None:
    """De bronnen van frame-ancestors, of None als de CSP er geen heeft."""
    for directive in csp.split(";"):
        words = directive.strip().split()
        if words and words[0].lower() == "frame-ancestors":
            return [w.lower() for w in words[1:]]
    return None


def _matches(source: str, page: str, site: str) -> bool:
    if source == "*":
        return True
    if source in ("https:", "http:"):
        return page.startswith(source + "//")
    if source == "'self'":
        return page == site
    if source.startswith("*."):
        host = page.split("://", 1)[-1]
        return host.endswith(source[1:])
    if "://" in source and source.split("://", 1)[1].startswith("*."):
        scheme, rest = source.split("://", 1)
        return page.startswith(scheme + "://") and page.split("://", 1)[1].endswith(rest[1:])
    return source.rstrip("/") == page


def allows(headers: httpx.Headers, page: str, site: str) -> bool:
    """Laten deze antwoordheaders van `site` een kader toe op de pagina met origin `page`?
    frame-ancestors gaat voor X-Frame-Options (zoals in de browser)."""
    csp = ", ".join(headers.get_list("content-security-policy"))
    found = _ancestors(csp) if csp else None
    if found is not None:
        return any(_matches(s, page.lower(), site.lower()) for s in found if s != "'none'")
    xfo = headers.get("x-frame-options", "").strip().lower()
    if not xfo or xfo == "allowall":
        return True
    if xfo == "sameorigin":
        return page.lower() == site.lower()
    return False


async def embeddable(url: str, page: str, site: str, now: float | None = None) -> bool:
    """Mag `url` (op origin `site`) ingebed in de pagina met origin `page`? Antwoordt de site
    niet, dan nee (de web-app opent haar dan in een eigen venster)."""
    t = time.monotonic() if now is None else now
    key = (url, page)
    hit = _checked.get(key)
    if hit is not None and t - hit[0] < CHECK_TTL_S:
        return hit[1]
    try:
        headers = await _headers(url)
        ok = headers is not None and allows(headers, page, site)
    except httpx.HTTPError:
        ok = False
    _checked[key] = (t, ok)
    return ok


async def _headers(url: str) -> httpx.Headers | None:
    async with httpx.AsyncClient(timeout=4.0, follow_redirects=True, max_redirects=3) as client:
        r = await client.get(url, headers={"accept": "text/html"})
        return r.headers if r.status_code < 400 else None


def clear() -> None:
    _checked.clear()
