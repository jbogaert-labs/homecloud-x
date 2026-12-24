"""Reads the followed websites from another tool (plugin `websites`; docs/websites.md).

- the backup of changedetection.io (.zip): `<uuid>/watch.json` and `<uuid>/tag.json` (current
  versions) or `url-watches.json` (older ones); also those JSON files by themselves;
- a text file with one address per line.

The file comes from a user, so this runs in a process of its own (app/apart.py) with limits on
what a zip may unpack to. ValueError with a code: `import` (nothing we can read in it).
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

MAX_MEMBER = 20 * 1024 * 1024
MAX_TOTAL = 60 * 1024 * 1024
MAX_FILES = 5000
MAX_ITEMS = 2000
STEPS = {
    "click element": "click",
    "click element if exists": "click",
    "enter text in field": "type",
    "wait for seconds": "wait",
    "wait for text": "",
    "scroll down": "scroll",
}


class ImportFailed(ValueError):
    code = "import"


def _minutes(between: Any) -> int | None:
    if not isinstance(between, dict):
        return None
    total = 0
    for unit, factor in (("weeks", 10080), ("days", 1440), ("hours", 60), ("minutes", 1)):
        value = between.get(unit)
        total += int(value) * factor if isinstance(value, int | float) else 0
    return total or None


def _lines(value: Any) -> str:
    return "\n".join(str(v) for v in value if v) if isinstance(value, list) else str(value or "")


def _steps(value: Any) -> list[dict[str, str]]:
    out = []
    for step in value if isinstance(value, list) else []:
        if not isinstance(step, dict):
            continue
        kind = STEPS.get(str(step.get("operation") or "").strip().lower())
        if kind:
            out.append(
                {
                    "do": kind,
                    "selector": str(step.get("selector") or ""),
                    "text": str(step.get("optional_value") or ""),
                }
            )
    return out


def _watch(w: dict[str, Any], tags: dict[str, str]) -> dict[str, Any]:
    names = [tags.get(str(t), "") for t in w.get("tags") or [] if isinstance(t, str)]
    filters = w.get("include_filters") or w.get("css_filter") or ""
    flt = next((f for f in filters if f), "") if isinstance(filters, list) else str(filters)
    headers = w.get("headers") if isinstance(w.get("headers"), dict) else {}
    backend = str(w.get("fetch_backend") or "")
    steps = _steps(w.get("browser_steps"))
    between = w.get("time_between_check")
    return {
        "url": str(w.get("url") or ""),
        "title": str(w.get("title") or w.get("page_title") or ""),
        "tag": next((n for n in names if n), "") or str(w.get("tag") or ""),
        "interval_min": None if w.get("time_between_check_use_default") else _minutes(between),
        "filter": re.sub(r"^css:", "", str(flt)),
        "ignore": _lines(w.get("ignore_text")),
        "words": _lines(w.get("trigger_text")),
        "gone": _lines(w.get("text_should_not_be_present")),
        "kind": "product" if w.get("processor") == "restock_diff" else "text",
        "headers": {str(k): str(v) for k, v in headers.items()},
        "browser": bool(steps) or any(x in backend for x in ("webdriver", "playwright", "browser")),
        "steps": steps,
        "paused": bool(w.get("paused")),
        "notify": not w.get("notification_muted"),
    }


def _from_store(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The old single file: every website and every label in one JSON document."""
    settings = data.get("settings") if isinstance(data.get("settings"), dict) else {}
    application = settings.get("application")
    known = application.get("tags") if isinstance(application, dict) else None
    tags = {
        str(k): str(v.get("title") or "")
        for k, v in (known.items() if isinstance(known, dict) else [])
        if isinstance(v, dict)
    }
    watching = data.get("watching")
    items = watching.values() if isinstance(watching, dict) else [data] if data.get("url") else []
    return [_watch(w, tags) for w in items if isinstance(w, dict) and w.get("url")]


def _from_zip(data: bytes) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    tags: dict[str, str] = {}
    watches: list[dict[str, Any]] = []
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        wanted = [
            i
            for i in z.infolist()
            if i.filename.rsplit("/", 1)[-1] in ("watch.json", "tag.json", "url-watches.json")
        ]
        for info in wanted[:MAX_FILES]:
            with z.open(info) as f:
                raw = f.read(MAX_MEMBER + 1)
            total += len(raw)
            if len(raw) > MAX_MEMBER or total > MAX_TOTAL:
                raise ImportFailed("too big")
            try:
                value = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(value, dict):
                continue
            parts = info.filename.split("/")
            if parts[-1] == "url-watches.json":
                out += _from_store(value)
            elif parts[-1] == "tag.json":
                key = str(value.get("uuid") or (parts[-2] if len(parts) > 1 else ""))
                tags[key] = str(value.get("title") or "")
            elif value.get("url"):
                watches.append(value)
    return out + [_watch(w, tags) for w in watches]


def read(data: bytes) -> list[dict[str, Any]]:
    """For app/apart.py: the websites in this file, as websites.create takes them."""
    if data[:2] == b"PK":
        try:
            items = _from_zip(data)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError) as e:
            raise ImportFailed("zip") from e
    else:
        text = data.decode("utf-8-sig", errors="replace")
        if text.lstrip()[:1] == "{":
            try:
                value = json.loads(text)
            except ValueError as e:
                raise ImportFailed("json") from e
            items = _from_store(value)
        else:
            urls = (line.strip().split()[0] for line in text.splitlines() if line.strip())
            items = [{"url": u} for u in urls if re.match(r"https?://", u, re.IGNORECASE)]
    if not items:
        raise ImportFailed("empty")
    return items[:MAX_ITEMS]
