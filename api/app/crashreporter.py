"""Crashreporter (Beheer → Crashreporter, Jonas 19/12): fouten van de server en de web-app bewaren,
bekijken, exporteren en als bug melden op GitHub.

Wat er bewaard wordt:
- server: elke logregel van niveau ERROR of hoger (log.exception, een onverwerkte fout in een
  verzoek via uvicorn, een taak van asyncio die crasht) en onverwerkte fouten in threads;
- web: onverwerkte fouten en promises in de browser van een ingelogde gebruiker (POST
  /api/v1/crashreporter/client), alleen als "fouten uit de browser" aan staat.

Alles staat in data_dir/crashreporter: config.json (aan/uit) en crashes.jsonl (één JSON per regel,
de nieuwste onderaan). Het bestand blijft klein: boven MAX_ENTRIES regels gaat de oudste helft weg.
In een cluster heeft elke node zijn eigen bestand; elke regel zegt van welke node hij is.

Geheimen gaan eruit voor ze op schijf komen (tokens in adressen, Bearer-headers, wachtwoorden in
key=value). Dezelfde fout die binnen REPEAT_SECONDS terugkomt, telt mee bij de vorige melding in
het geheugen (repeats) in plaats van het bestand vol te schrijven.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
import traceback
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import __version__

log = logging.getLogger("platform.crashreporter")

MAX_ENTRIES = 500
MAX_TEXT = 20_000
REPEAT_SECONDS = 60.0
KINDS = ("server", "web")

SECRETS = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1***"),
    (
        re.compile(
            r"(?i)((?:token|sig|key|md5|shardkey|password|passwd|wachtwoord|secret|session|"
            r"apikey|api_key|access_token|refresh_token|cookie)[\"']?\s*[=:]\s*[\"']?)[^&\s\"',}]+"
        ),
        r"\1***",
    ),
    (re.compile(r"([?&](?:code|state)=)[^&\s\"']+"), r"\1***"),
    (re.compile(r"((?:^|[\s\"'(])/[sob]/)[^/?#\s\"']+"), r"\1***"),
    (re.compile(r"(/api/v1/stream/+)[^/?\s\"']+"), r"\1***"),
    (re.compile(r"(://)[^/@\s:]+:[^/@\s]+@"), r"\1***:***@"),
]


def hide(text: str) -> str:
    for pattern, repl in SECRETS:
        text = pattern.sub(repl, text)
    return text


def _clip(value: Any, limit: int = MAX_TEXT) -> str:
    text = hide(str(value or ""))
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Reporter:
    """De crashlogs van deze node. Eén per proces (REPORTER); install() zet hem aan het werk."""

    def __init__(self) -> None:
        self.dir: Path | None = None
        self.node = "local"
        self.config: dict[str, bool] = {"enabled": True, "client": True}
        self._lock = threading.Lock()
        self._recent: dict[str, tuple[float, str]] = {}
        self.repeats: dict[str, int] = {}
        self._busy = threading.local()

    # --- bestanden ---------------------------------------------------------------------------

    @property
    def file(self) -> Path | None:
        return self.dir / "crashes.jsonl" if self.dir else None

    def configure(self, data_dir: Path, node: str) -> None:
        self.dir = data_dir / "crashreporter"
        self.node = node
        try:
            raw = json.loads((self.dir / "config.json").read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in self.config:
                    if isinstance(raw.get(key), bool):
                        self.config[key] = raw[key]
        except (OSError, ValueError):
            pass

    def save_config(self, **changes: bool) -> dict[str, bool]:
        for key, value in changes.items():
            if key in self.config and isinstance(value, bool):
                self.config[key] = value
        if self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "config.json.tmp"
            tmp.write_text(json.dumps(self.config), encoding="utf-8")
            tmp.replace(self.dir / "config.json")
        return dict(self.config)

    # --- vastleggen --------------------------------------------------------------------------

    def record(
        self,
        kind: str,
        message: str,
        *,
        detail: str = "",
        source: str = "",
        level: str = "ERROR",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Eén crash bewaren. None als de crashreporter uit staat of het een herhaling is."""
        if not self.config["enabled"] or self.file is None:
            return None
        if getattr(self._busy, "on", False):  # een fout tijdens het wegschrijven zelf
            return None
        self._busy.on = True
        try:
            message = _clip(message, 2000)
            detail = _clip(detail)
            last_line = detail.strip().splitlines()[-1] if detail.strip() else ""
            fingerprint = f"{kind}|{source}|{message[:200]}|{last_line[:200]}"
            now = time.monotonic()
            with self._lock:
                seen = self._recent.get(fingerprint)
                if seen and now - seen[0] < REPEAT_SECONDS:
                    self.repeats[seen[1]] = self.repeats.get(seen[1], 0) + 1
                    return None
                entry: dict[str, Any] = {
                    "id": uuid.uuid4().hex[:12],
                    "time": datetime.now(UTC).isoformat(timespec="seconds"),
                    "kind": kind,
                    "level": level,
                    "node": self.node,
                    "version": __version__,
                    "source": _clip(source, 200),
                    "message": message,
                    "detail": detail,
                }
                for key, value in (extra or {}).items():
                    entry[key] = _clip(value, 500)
                self._recent[fingerprint] = (now, entry["id"])
                if len(self._recent) > 1000:
                    self._recent = {
                        k: v for k, v in self._recent.items() if now - v[0] < REPEAT_SECONDS
                    }
                self._append(entry)
                return entry
        except OSError:
            return None
        finally:
            self._busy.on = False

    def _append(self, entry: dict[str, Any]) -> None:
        assert self.file is not None
        self.file.parent.mkdir(parents=True, exist_ok=True)
        with self.file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        # Af en toe inkorten: boven MAX_ENTRIES blijft de nieuwste helft
        if self.file.stat().st_size > MAX_ENTRIES * 2000:
            lines = self.file.read_text(encoding="utf-8").splitlines()
            if len(lines) > MAX_ENTRIES:
                self._rewrite(lines[-(MAX_ENTRIES // 2) :])

    def _rewrite(self, lines: list[str]) -> None:
        assert self.file is not None
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        tmp.replace(self.file)

    # --- lezen -------------------------------------------------------------------------------

    def entries(self, limit: int = MAX_ENTRIES) -> list[dict[str, Any]]:
        """De crashes, de nieuwste eerst."""
        if self.file is None or not self.file.exists():
            return []
        out: list[dict[str, Any]] = []
        with self._lock:
            try:
                lines = self.file.read_text(encoding="utf-8").splitlines()
            except OSError:
                return []
        for line in reversed(lines[-MAX_ENTRIES:]):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("id"):
                entry["repeats"] = self.repeats.get(entry["id"], 0)
                out.append(entry)
            if len(out) >= limit:
                break
        return out

    def clear(self) -> int:
        with self._lock:
            count = 0
            if self.file is not None and self.file.exists():
                count = sum(1 for _ in self.file.open(encoding="utf-8"))
                self.file.unlink()
            self._recent.clear()
            self.repeats.clear()
            return count


REPORTER = Reporter()


class CrashHandler(logging.Handler):
    """Logregels van ERROR en hoger naar de crashreporter."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(log.name):
            return
        try:
            message = record.getMessage()
            detail = ""
            if record.exc_info and record.exc_info[1] is not None:
                detail = "".join(traceback.format_exception(*record.exc_info))
            elif record.stack_info:
                detail = record.stack_info
            REPORTER.record(
                "server",
                message,
                detail=detail,
                source=f"{record.name} ({record.pathname.rsplit('/', 1)[-1]}:{record.lineno})",
                level=record.levelname,
            )
        except Exception:  # noqa: BLE001 - een logger mag nooit zelf crashen
            pass

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: N802 - API van logging
        pass


_handler: CrashHandler | None = None


def install(data_dir: Path, node: str) -> None:
    """De crashreporter aanzetten voor dit proces. Meer keren aanroepen kan (tests)."""
    global _handler
    REPORTER.configure(data_dir, node)
    if _handler is not None:
        return
    _handler = CrashHandler()
    root = logging.getLogger()
    if not root.handlers:
        # Without any handler, Python prints warnings and errors through logging.lastResort.
        # Our handler on the root would switch that off, and the container log would lose
        # every warning of the app (such as "mediaworker niet bereikbaar"). Keep it explicitly.
        root.addHandler(logging.lastResort)
    # De wortel (alles wat doorgeeft) en uvicorn, dat zelf niet doorgeeft (propagate False):
    # "Exception in ASGI application" komt via uvicorn.error
    for name in ("", "uvicorn"):
        logging.getLogger(name).addHandler(_handler)

    previous_thread_hook = threading.excepthook

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None and not isinstance(args.exc_value, SystemExit):
            REPORTER.record(
                "server",
                f"Onverwerkte fout in thread {args.thread.name if args.thread else '?'}: "
                f"{args.exc_type.__name__}: {args.exc_value}",
                detail="".join(
                    traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
                ),
                source="threading",
                level="CRITICAL",
            )
        previous_thread_hook(args)

    threading.excepthook = thread_hook

    previous_hook = sys.excepthook

    def hook(exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        if not issubclass(exc_type, KeyboardInterrupt):
            REPORTER.record(
                "server",
                f"Onverwerkte fout: {exc_type.__name__}: {exc}",
                detail="".join(traceback.format_exception(exc_type, exc, tb)),
                source="sys",
                level="CRITICAL",
            )
        previous_hook(exc_type, exc, tb)

    sys.excepthook = hook


def install_label(mode: str, self_update: bool) -> str:
    """De keuze "Installation" van .github/ISSUE_TEMPLATE/bug_report.yml, of "" als onbekend."""
    if mode == "cluster":
        return "ClusterForge cluster"
    if self_update:
        return "install.sh (single server)"
    return ""


def report_text(info: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    """De export als platte tekst, klaar om in een bugmelding te plakken."""
    lines = [
        "Crashreport",
        "===========",
        *(f"{key}: {value}" for key, value in info.items() if value not in ("", None)),
        f"crashes: {len(entries)}",
        "",
    ]
    for e in entries:
        repeats = f" (+{e['repeats']}x herhaald)" if e.get("repeats") else ""
        head = f"[{e.get('time')}] {e.get('kind')} {e.get('level')} {e.get('id')}"
        lines.append(f"--- {head}{repeats}")
        lines.append(f"node: {e.get('node')}  versie: {e.get('version')}  bron: {e.get('source')}")
        for key in ("url", "user_agent"):
            if e.get(key):
                lines.append(f"{key}: {e[key]}")
        message, detail = str(e.get("message", "")), str(e.get("detail") or "")
        if not detail.startswith(message):  # een stack van de browser begint met de melding
            lines.append(message)
        if detail:
            lines.append(str(e["detail"]).rstrip())
        lines.append("")
    return "\n".join(lines)
