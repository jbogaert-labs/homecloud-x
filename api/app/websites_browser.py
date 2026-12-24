"""Pages that only show their content with JavaScript (plugin `websites`; docs/websites.md).

The platform itself runs no browser. The page browser (`infra/page-browser`) is a small container
that opens one page in a clean Chromium, runs the steps of the user (click, type, wait, scroll) and
sends back the HTML and a picture. The admin sets its address and token in the plugin options.

The same rule as for a plain request holds inside that container: without `lan` every connection
of the browser goes through a proxy that only connects to public addresses it resolved itself.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Any

import httpx

from app import plugins

PLUGIN = "websites"
TIMEOUT = 100.0
MAX_ANSWER = 16 * 1024 * 1024
MAX_SHOT = 2 * 1024 * 1024
STEP_KINDS = ("click", "type", "wait", "scroll")
CODES = {"unreachable", "private", "kind", "too_big", "too_slow"}


class BrowserError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Rendered:
    html: str
    url: str
    shot: bytes | None


def config() -> tuple[str, str]:
    opts = plugins.options_of(plugins.current(), PLUGIN)
    return str(opts.get("browser_url") or "").rstrip("/"), str(opts.get("browser_token") or "")


def available() -> bool:
    return all(config())


def _code(body: Any, status: int) -> str:
    """The error of the page browser; anything it should not say becomes browser_down."""
    code = str(body.get("error") or "") if isinstance(body, dict) else ""
    if status == 401:
        return "browser_token"
    if code in CODES:
        return code
    kind, _, n = code.partition("_")
    if kind in ("status", "step") and n.isdigit() and len(n) <= 3:
        return code
    return "browser_down"


async def render(
    url: str, *, headers: dict[str, str], steps: list[dict[str, str]], lan: bool
) -> Rendered:
    base, token = config()
    if not base or not token:
        raise BrowserError("browser_missing")
    ask = {"url": url, "headers": headers, "steps": steps, "lan": lan}
    try:
        async with (
            httpx.AsyncClient(timeout=TIMEOUT) as client,
            client.stream(
                "POST", f"{base}/render", json=ask, headers={"Authorization": f"Bearer {token}"}
            ) as r,
        ):
            raw = bytearray()
            async for chunk in r.aiter_bytes():
                raw += chunk
                if len(raw) > MAX_ANSWER:
                    raise BrowserError("too_big")
            status = r.status_code
    except httpx.HTTPError as e:
        raise BrowserError("browser_down") from e
    try:
        body = httpx.Response(200, content=bytes(raw)).json()
    except ValueError:
        body = None
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("html"), str):
        raise BrowserError(_code(body, status))
    try:
        shot = base64.b64decode(str(body.get("shot") or ""), validate=True)
    except (binascii.Error, ValueError):
        shot = b""
    # Only a JPEG is kept: the page shows it as image/jpeg
    good = shot[:3] == b"\xff\xd8\xff" and len(shot) <= MAX_SHOT
    return Rendered(body["html"], str(body.get("url") or url), shot if good else None)
