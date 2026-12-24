"""The API of LibreTranslate for other apps (plugin vertaal-api; docs/tools.md, part 3).

An app that can use a LibreTranslate server gets the address <server>/api/v1/tools/libretranslate
and an app password as its API key. Translating goes through the engine of Translate.

GET  /languages                                        -> [{code, name, targets}] (no key needed)
POST /translate {q, source, target, format, api_key}   -> {translatedText, detectedLanguage?}
POST /detect    {q, api_key}                           -> [{language, confidence}]
GET  /frontend/settings, GET /health                   as LibreTranslate, for clients that look

The body is JSON or a form, as with LibreTranslate. q may be a list with /translate. Errors have
the shape of LibreTranslate: {"error": "..."}, in English, with 400, 403, 429, 502 or 503.
"""

from __future__ import annotations

import json
import re
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.db import Session
from app.models import User
from app.nc.auth import user_of_secret
from app.routers.translate import LANG, MAX_TEXT
from app.security import RateLimiter
from app.translate import engine

router = APIRouter(prefix="/api/v1/tools/libretranslate", tags=["tools"], include_in_schema=False)
Config = Annotated[Settings, Depends(get_settings)]

MAX_ITEMS = 500
AUTO = dict(code="auto", name="Auto Detect")  # noqa: C408 - not an error code
# Per user: a client that translates while you read asks often
limiter = RateLimiter(limit=120, window_seconds=60)
# The list of languages needs no key, so it does not ask the server behind it every time
LANGUAGES_FOR = 300.0
_languages: dict[str, tuple[float, list[dict[str, Any]]]] = {}

FAILED = {
    "translate_off": (503, "Translation is not set up on this server"),
    "translate_unreachable": (503, "The translation server cannot be reached"),
}


class Refused(Exception):
    def __init__(self, status: int, error: str):
        super().__init__(error)
        self.status = status
        self.error = error


def _answer(e: Refused | engine.EngineError) -> JSONResponse:
    if isinstance(e, engine.EngineError):
        status, error = FAILED.get(e.code, (502, "Translation failed"))
    else:
        status, error = e.status, e.error
    return JSONResponse({"error": error}, status_code=status)


async def _body(request: Request) -> dict[str, Any]:
    kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind in ("application/x-www-form-urlencoded", "multipart/form-data"):
        try:
            form = await request.form(max_files=0, max_fields=MAX_ITEMS)
        except HTTPException:
            raise Refused(400, "Invalid request: send JSON or a form") from None
        out: dict[str, Any] = {k: v for k, v in form.items() if isinstance(v, str)}
        many = [v for v in form.getlist("q") if isinstance(v, str)]
        if len(many) > 1:
            out["q"] = many
        return out
    try:
        data = json.loads(await request.body())
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise Refused(400, "Invalid request: send JSON or a form")
    return data


async def _user(request: Request, session: Session, body: dict[str, Any]) -> User:
    key = body.get("api_key")
    if not isinstance(key, str) or not key.strip():
        raise Refused(403, "An API key is needed: use an app password of your account")
    try:
        user = await user_of_secret(request, session, key)
    except HTTPException as e:
        if e.status_code == 429:
            raise Refused(429, "Slowdown: too many failed attempts") from None
        raise Refused(403, "Invalid API key") from None
    try:
        limiter.check(str(user.id))
    except HTTPException:
        raise Refused(429, "Slowdown: too many requests") from None
    return user


def _lang(body: dict[str, Any], field: str, default: str | None = None) -> str:
    value = body.get(field) or default
    if value is None:
        raise Refused(400, f"Invalid request: missing {field} parameter")
    if not isinstance(value, str) or not re.fullmatch(LANG, value):
        raise Refused(400, f"{str(value)[:20]} is not supported")
    return value


def _texts(q: Any) -> list[str]:
    texts = q if isinstance(q, list) else [q]
    if q is None or not texts:
        raise Refused(400, "Invalid request: missing q parameter")
    if len(texts) > MAX_ITEMS or not all(isinstance(t, str) for t in texts):
        raise Refused(400, f"Invalid request: q is a text or a list of at most {MAX_ITEMS} texts")
    if sum(map(len, texts)) > MAX_TEXT:
        raise Refused(400, f"Invalid request: request exceeds text limit ({MAX_TEXT})")
    return texts


async def _supported(motor: Any, key: str) -> list[dict[str, Any]]:
    at, known = _languages.get(key, (0.0, []))
    if not known or time.monotonic() - at > LANGUAGES_FOR:
        known = await motor.languages()
        _languages.clear()
        _languages[key] = (time.monotonic(), known)
    return known


def _name(motor: Any) -> str:
    """The own engine with its models, or the address of the server behind it."""
    pairs = getattr(motor, "pairs", None)
    return repr(sorted(pairs)) if pairs is not None else motor.base


@router.get("/languages")
async def languages(session: Session, settings: Config) -> JSONResponse:
    conf = await engine.load(session, settings)
    await session.commit()
    try:
        motor = engine.pick(settings, conf)
        return JSONResponse(await _supported(motor, _name(motor)))
    except engine.EngineError as e:
        return _answer(e)


@router.post("/translate")
async def translate(request: Request, session: Session, settings: Config) -> JSONResponse:
    try:
        body = await _body(request)
        await _user(request, session, body)
        source = _lang(body, "source", "auto")
        target = _lang(body, "target")
        texts = _texts(body.get("q"))
        fmt = body.get("format") or "text"
        if fmt not in ("text", "html"):
            raise Refused(400, f"{str(fmt)[:20]} format is not supported")
        conf = await engine.load(session, settings)
        await session.commit()
        motor = engine.pick(settings, conf)
        known = {lang["code"]: lang["targets"] for lang in await _supported(motor, _name(motor))}
        if source != "auto" and source not in known:
            raise Refused(400, f"{source} is not supported")
        if target not in known or (
            source not in ("auto", target) and known[source] and target not in known[source]
        ):
            raise Refused(400, f"{target} is not supported")
        done, detected = await motor.translate(texts, source, target, fmt)
        guess = await motor.detect("\n".join(texts)[:2000]) if detected else []
    except Refused as e:
        return _answer(e)
    except engine.EngineError as e:
        engine.STATS.fail("api", e.code)
        return _answer(e)
    engine.STATS.ok("api", sum(map(len, texts)))
    many = isinstance(body.get("q"), list)
    out: dict[str, Any] = {"translatedText": done if many else done[0]}
    if detected:
        one = {"language": detected, "confidence": dict(guess).get(detected, 0.0)}
        out["detectedLanguage"] = [one] * len(texts) if many else one
    if body.get("alternatives"):
        out["alternatives"] = [[] for _ in texts] if many else []
    return JSONResponse(out)


@router.post("/detect")
async def detect(request: Request, session: Session, settings: Config) -> JSONResponse:
    try:
        body = await _body(request)
        await _user(request, session, body)
        q = body.get("q")
        text = "\n".join(_texts(q))
        conf = await engine.load(session, settings)
        await session.commit()
        found = await engine.pick(settings, conf).detect(text)
    except (Refused, engine.EngineError) as e:
        return _answer(e)
    return JSONResponse([{"language": lang, "confidence": value} for lang, value in found])


@router.get("/frontend/settings")
async def frontend_settings() -> dict[str, Any]:
    return {
        "apiKeys": True,
        "keyRequired": True,
        "charLimit": MAX_TEXT,
        "frontendTimeout": 500,
        "suggestions": False,
        "filesTranslation": False,
        "supportedFilesFormat": [],
        "language": {"source": AUTO, "target": {}},
    }


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
