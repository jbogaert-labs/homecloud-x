"""Een grens aan de body van de tools-routes, vóór de router hem leest.

FastAPI (python-multipart) zet een upload eerst helemaal op schijf en roept pas dan de route
aan; de grens in de route (bijv. 500 MB bij de PDF-tools) komt dus te laat om een upload van
50 GB tegen te houden. Deze middleware weigert meteen met 413 too_large: op Content-Length als
die er is, anders telt ze de bytes terwijl ze binnenkomen (chunked) en stopt ze daar.

De grenzen zijn die van de routes plus 1 MB voor de multipart-koppen en de andere velden.

Daarnaast krijgt elk antwoord van de tools dat geen JSON is (een PDF, een SVG, een zip, een
afbeelding) `Content-Security-Policy: sandbox`, zoals downloads uit Bestanden: opent iemand
zo'n resultaat rechtstreeks, dan draait er geen script op de oorsprong van het platform.
"""

from __future__ import annotations

import json

from starlette.requests import Request

from app import errors
from app.config import get_settings

MB = 1024 * 1024
PREFIX = "/api/v1/tools/"
LIMITS = (  # langste voorvoegsel eerst
    ("/api/v1/tools/pdf/", 501 * MB),  # pdf_tools.MAX_BYTES
    ("/api/v1/tools/convert/", 201 * MB),  # convert_tools.MAX_BYTES
    ("/api/v1/tools/media/", 4097 * MB),  # media_convert.MAX_UPLOAD
    ("/api/v1/tools/ocr", 51 * MB),  # ocr_tools.MAX_BYTES
    ("/api/v1/tools/translate", 51 * MB),  # translate.MAX_PDF (docx 20 MB, tekst 2 MB)
)
DEFAULT = 1 * MB  # snelkoppelingen, QR, archieven (alleen JSON)


# A few kB for routes that take a small JSON body before anyone is logged in: an address, a
# password and a 2FA code fit many times over, a 100 kB body gets 413 before it is parsed
KB = 1024
EXACT = {
    "/api/v1/auth/login": 8 * KB,
}


def limit_for(path: str) -> int | None:
    if path in EXACT:
        return EXACT[path]
    if not path.startswith(PREFIX):
        return None
    for prefix, limit in LIMITS:
        if path.startswith(prefix):
            return limit
    return DEFAULT


def _body(limit: int) -> bytes:
    most = f"{limit // MB} MB" if limit >= MB else f"{limit // KB} kB"
    return json.dumps(
        {"detail": {"message": f"Te groot (hooguit {most})", "code": "too_large"}}
    ).encode()


def _sandboxed(start: dict) -> dict:
    """Een antwoord dat geen JSON is: CSP sandbox erbij (tenzij de route zelf een CSP zet)."""
    headers = list(start.get("headers") or [])
    names = {k.lower() for k, _ in headers}
    kind = dict((k.lower(), v) for k, v in headers).get(b"content-type", b"")
    if b"content-security-policy" in names or kind.startswith(b"application/json"):
        return start
    return {**start, "headers": [*headers, (b"content-security-policy", b"sandbox")]}


class ToolsBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        limit = limit_for(scope["path"]) if scope["type"] == "http" else None
        if limit is None:
            return await self.app(scope, receive, send)

        async def refuse():
            body = _body(limit)
            await send(
                {
                    "type": "http.response.start",
                    "status": 413,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"connection", b"close"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})

        length = dict(scope.get("headers") or []).get(b"content-length")
        if length is not None:
            try:
                too_big = int(length) > limit
            except ValueError:
                too_big = True
            if too_big:
                return await refuse()

        seen = 0
        refused = False

        async def counted():
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    refused = True
                    await refuse()
                    return {"type": "http.disconnect"}  # de route ziet een afgebroken upload
            return message

        async def guarded_send(message):
            if refused:  # na onze 413 stuurt de route niets meer
                return
            if message["type"] == "http.response.start":
                message = _sandboxed(message)
            await send(message)

        await self.app(scope, counted, guarded_send)


# Every other route: what Starlette holds in memory (request.body(), so every JSON body) or
# parses as a form before a dependency can refuse the caller. Routes that read request.stream()
# themselves (uploads) keep their own limits. Without a valid access token a few MB is plenty,
# also for clients with an app password or a share link; the largest JSON body of the web app is
# a question to the assistant with images.
ANONYMOUS = 4 * MB
LOGGED_IN = 256 * MB


def _logged_in(request: Request) -> bool:
    """Only the signature and the expiry: the route itself still checks the account."""
    from app.security import valid_access_token

    kind, _, token = request.headers.get("authorization", "").partition(" ")
    if kind.lower() != "bearer" or not token:
        return False
    overrides = getattr(request.scope.get("app"), "dependency_overrides", {})
    return valid_access_token(overrides.get(get_settings, get_settings)(), token.strip())


def _too_large():
    return errors.fail(413, "too_large", "Te groot", headers={"Connection": "close"})


class _Capped:
    """Counts what comes in; past the small limit only a valid login may go on."""

    def __init__(self, request: Request, logged_in: int | None):
        self.request = request
        self.receive = request._receive
        self.limit = ANONYMOUS
        self.logged_in = logged_in
        self.checked = False
        self.seen = 0
        length = request.headers.get("content-length", "")
        if length.isdecimal():
            self.check(int(length))

    def check(self, size: int) -> None:
        if self.limit is None or size <= self.limit:
            return
        if not self.checked:
            self.checked = True
            if _logged_in(self.request):
                self.limit = self.logged_in
                return self.check(size)
        raise _too_large()

    async def __call__(self):
        message = await self.receive()
        if message["type"] == "http.request":
            self.seen += len(message.get("body", b""))
            self.check(self.seen)
        return message


_body_of = Request.body
_form_of = Request._get_form


async def _limited_body(self: Request) -> bytes:
    if not hasattr(self, "_body"):
        self._receive = _Capped(self, LOGGED_IN)
    return await _body_of(self)


async def _limited_form(self: Request, **options):
    if self._form is None and not hasattr(self, "_body"):
        kind = self.headers.get("content-type", "").partition(";")[0].strip().lower()
        # Files of a multipart form go to disk, and the route (or LIMITS) bounds them
        self._receive = _Capped(self, None if kind == "multipart/form-data" else ANONYMOUS)
    return await _form_of(self, **options)


def install() -> None:
    """On Request itself: FastAPI reads the body before it runs any dependency, so there is no
    later point where a route or router could still refuse it."""
    Request.body = _limited_body
    Request._get_form = _limited_form
