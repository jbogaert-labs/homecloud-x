#!/usr/bin/env python3
"""The page browser: opens one web page in Chromium and sends back the HTML and a picture.

For the plugin "Website changes" (docs/websites.md), for pages that only show their content with
JavaScript. Runs on its own (infra/page-browser/compose.yaml), never on the internet. Only the
standard library and Playwright.

    GET  /health                           → {"ok": true, "version", "sandbox"}
    POST /render  Authorization: Bearer …  {url, headers, steps, lan}
                                           → {html, url, shot}  (shot: a JPEG as base64)
                                           → 4xx/5xx {"error": code}

Codes: unreachable, private, kind (not a web page), too_big, too_slow, status_<n>, step_<n>.

How a page is kept in its place:

- Every page gets a process of its own with a time limit, and a clean browser profile. Nothing
  stays behind for the next page.
- The browser has no network of its own: everything goes through a small proxy in that process.
  Without `lan` the proxy only connects to public addresses, which it resolves itself and then
  connects to (so a name that changes its answer gets nowhere). With `lan` the own network is
  allowed, but never this container itself or link-local addresses (cloud metadata).
- Chromium runs in its own sandbox when the container allows that (seccomp.json), as a user
  without rights.
"""

from __future__ import annotations

import base64
import contextlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import select
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit

VERSION = "1.0.0"
TOKEN = os.environ.get("PAGE_BROWSER_TOKEN", "")
PORT = int(os.environ.get("PAGE_BROWSER_PORT", "8650"))
PARALLEL = int(os.environ.get("PAGE_BROWSER_PARALLEL", "2"))
EXECUTABLE = os.environ.get("PAGE_BROWSER_CHROMIUM") or None
WAIT_TURN_S = 15
PAGE_S = 60  # for the page and its steps
KILL_S = 75  # after this the process goes, whatever it does
STEP_MS = 10_000
MAX_ASK = 256 * 1024
MAX_HTML = 5 * 1024 * 1024
MAX_SHOT = 2 * 1024 * 1024
WIDTH, HEIGHT, MAX_HEIGHT = 1280, 900, 4000
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, file=sys.stderr, flush=True)


# --- which addresses ------------------------------------------------------------------------------


def _unwrap(ip: Any) -> list[Any]:
    """The address and the IPv4 address wrapped in it (the same as api/app/netguard.py)."""
    out = [ip]
    if ip.version == 6:
        out += [a for a in (ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())) if a is not None]
        if any(ip in net for net in NAT64):
            out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return out


def allowed(text: str, lan: bool) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    for a in _unwrap(ip):
        if a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified:
            return False
        if not lan and (not a.is_global or a.is_reserved):
            return False
    return True


class Refused(OSError):
    pass


def connect(host: str, port: int, lan: bool) -> socket.socket:
    infos = socket.getaddrinfo(host.strip("[]"), port, type=socket.SOCK_STREAM)
    found = list(dict.fromkeys(str(i[4][0]) for i in infos))
    if not found or not all(allowed(ip, lan) for ip in found):
        raise Refused(host)
    last: OSError | None = None
    for ip in found:
        try:
            return socket.create_connection((ip, port), 15)
        except OSError as e:
            last = e
    raise last or OSError(host)


# --- the proxy ------------------------------------------------------------------------------------


def _pipe(a: socket.socket, b: socket.socket) -> None:
    other = {a: b, b: a}
    while True:
        ready, _, _ = select.select([a, b], [], [], 60)
        if not ready:
            return
        for s in ready:
            data = s.recv(65536)
            if not data:
                return
            other[s].sendall(data)


class Proxy(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, lan: bool):
        self.lan = lan
        self.refused: set[str] = set()
        self.dead: set[str] = set()  # no such name, or nothing answers
        super().__init__(("127.0.0.1", 0), ProxyHandler)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class ProxyHandler(socketserver.StreamRequestHandler):
    server: Proxy
    rbufsize = 0  # what follows the head is for the other side

    def _head(self) -> bytes:
        head = b""
        while b"\r\n\r\n" not in head:
            data = self.connection.recv(1) if len(head) < 65536 else b""
            if not data:
                return b""
            head += data
        return head

    def handle(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            self._handle()

    def _handle(self) -> None:
        self.connection.settimeout(60)
        first, _, rest = self._head().partition(b"\r\n")
        method, target, version = first.decode("latin-1").split(" ", 2)
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
        else:
            parts = urlsplit(target)
            if parts.scheme != "http" or not parts.hostname:
                raise ValueError(target)
            host, port = parts.hostname, str(parts.port or 80)
        try:
            up = connect(host, int(port), self.server.lan)
        except OSError as e:
            why = self.server.refused if isinstance(e, Refused) else self.server.dead
            why.add(host.strip("[]").lower())
            self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            return
        with up:
            if method == "CONNECT":
                self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n")
            else:
                # One request per connection, so the next one is checked again
                path = target.split("/", 3)[3] if target.count("/") > 2 else ""
                keep = [
                    line
                    for line in rest.split(b"\r\n")
                    if line and not re.match(rb"(proxy-|connection:|keep-alive:)", line, re.I)
                ]
                head = [f"{method} /{path} {version}".encode("latin-1"), *keep]
                up.sendall(b"\r\n".join([*head, b"Connection: close"]) + b"\r\n\r\n")
            _pipe(self.connection, up)


# --- one page (in its own process) ----------------------------------------------------------------


class PageError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _run_steps(page: Any, steps: list[dict[str, str]], left: Any) -> None:
    from playwright.sync_api import Error

    for n, step in enumerate(steps, 1):
        kind, selector, text = step["do"], step.get("selector") or "", step.get("text") or ""
        try:
            if kind == "click":
                page.locator(selector).first.click(timeout=left(STEP_MS))
            elif kind == "type":
                page.locator(selector).first.fill(text, timeout=left(STEP_MS))
            elif kind == "wait" and selector:
                page.locator(selector).first.wait_for(timeout=left(STEP_MS * 2))
            elif kind == "wait":
                page.wait_for_timeout(left(min(30.0, float(text.replace(",", "."))) * 1000))
            elif kind == "scroll":
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(left(1000))
        except (Error, ValueError) as e:
            raise PageError(f"step_{n}") from e


def _cookies(headers: dict[str, str], url: str) -> list[dict[str, str]]:
    raw = next((v for k, v in headers.items() if k.lower() == "cookie"), "")
    pairs = (p.strip().partition("=") for p in raw.split(";") if "=" in p)
    return [{"name": k, "value": v, "url": url} for k, _, v in pairs if k]


def render(ask: dict[str, Any], sandbox: bool) -> dict[str, Any]:
    from playwright.sync_api import Error, TimeoutError, sync_playwright

    url, headers, end = ask["url"], ask.get("headers") or {}, time.monotonic() + PAGE_S
    host = (urlsplit(url).hostname or "").lower()
    extra = {k: v for k, v in headers.items() if k.lower() != "cookie"}

    def left(want_ms: float) -> float:
        rest = (end - time.monotonic()) * 1000
        if rest <= 0:
            raise PageError("too_slow")
        return min(want_ms, rest)

    proxy = Proxy(bool(ask.get("lan")))
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=EXECUTABLE,
            chromium_sandbox=sandbox,
            proxy={"server": proxy.address, "bypass": "<-loopback>"},
            args=[
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                "--disable-quic",
                "--disable-dev-shm-usage",
            ],
        )
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            locale="nl-BE",
            accept_downloads=False,
            service_workers="block",
        )
        # Without this Chromium says that it is a headless one, and some shops then show nothing
        agent = context.new_page().evaluate("navigator.userAgent").replace("Headless", "")
        context.set_extra_http_headers({"User-Agent": agent})
        if cookies := _cookies(headers, url):
            context.add_cookies(cookies)
        if extra:

            def add(route: Any, request: Any) -> None:
                same = (urlsplit(request.url).hostname or "").lower() == host
                route.continue_(headers={**request.headers, **extra} if same else None)

            context.route("**/*", add)
        page = context.new_page()
        page.on("dialog", lambda d: d.dismiss())
        try:
            answer = page.goto(url, wait_until="domcontentloaded", timeout=left(30_000))
        except TimeoutError as e:
            raise PageError("too_slow") from e
        except Error as e:
            if "Download is starting" in str(e):
                raise PageError("kind") from e
            raise PageError("private" if host in proxy.refused else "unreachable") from e
        if answer is None:
            raise PageError("unreachable")
        if answer.status == 502 and host in proxy.refused:
            raise PageError("private")
        if answer.status == 502 and host in proxy.dead:
            raise PageError("unreachable")
        if answer.status >= 400:
            raise PageError(f"status_{answer.status}")
        kind = answer.headers.get("content-type", "text/html").split(";")[0].strip().lower()
        if not (kind.startswith("text/") or "json" in kind or "xml" in kind):
            raise PageError("kind")

        def settle(want_ms: int) -> None:
            with contextlib.suppress(TimeoutError):
                page.wait_for_load_state("networkidle", timeout=left(want_ms))

        settle(10_000)
        _run_steps(page, ask.get("steps") or [], left)
        if ask.get("steps"):
            settle(5_000)
        html = page.content()
        if len(html.encode()) > MAX_HTML:
            raise PageError("too_big")
        shot = b""
        with contextlib.suppress(Error):
            tall = int(page.evaluate("document.documentElement.scrollHeight") or HEIGHT)
            clip = {"x": 0, "y": 0, "width": WIDTH, "height": max(1, min(tall, MAX_HEIGHT))}
            shot = page.screenshot(
                type="jpeg", quality=55, full_page=True, clip=clip, timeout=left(10_000)
            )
        out = {"html": html, "url": page.url}
        out["shot"] = base64.b64encode(shot).decode() if len(shot) <= MAX_SHOT else ""
        browser.close()
        return out


def child() -> None:
    ask = json.load(sys.stdin)
    try:
        answer = render(ask, ask["sandbox"])
    except PageError as e:
        answer = {"error": e.code}
    sys.stdout.write(json.dumps(answer))


def in_process(ask: dict[str, Any], kill_s: float = KILL_S) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if k != "PAGE_BROWSER_TOKEN"}
    proc = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--child"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env, start_new_session=True,
    )  # fmt: skip
    try:
        out, err = proc.communicate(json.dumps(ask).encode(), timeout=kill_s)
    except subprocess.TimeoutExpired:
        return {"error": "too_slow"}
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    try:
        return json.loads(out)
    except ValueError:
        log(f"the browser stopped: {err.decode(errors='replace')[-1500:]}")
        return {"error": "browser"}


# --- the service ----------------------------------------------------------------------------------


def check_ask(ask: Any) -> dict[str, Any] | None:
    """The question, or None when it is not one of ours."""
    if not isinstance(ask, dict) or not isinstance(ask.get("url"), str):
        return None
    if not re.match(r"https?://[^\s/]", ask["url"], re.IGNORECASE):
        return None
    headers, steps = ask.get("headers") or {}, ask.get("steps") or []
    if not isinstance(headers, dict) or not isinstance(steps, list):
        return None
    if not all(isinstance(v, str) for pair in headers.items() for v in pair):
        return None
    if not all(isinstance(s, dict) and isinstance(s.get("do"), str) for s in steps):
        return None
    return {"url": ask["url"], "headers": headers, "steps": steps, "lan": ask.get("lan") is True}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "page-browser"
    sys_version = ""
    timeout = 30
    turns = threading.BoundedSemaphore(max(1, PARALLEL))
    sandbox = True

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - the name http.server asks for
        if self.path == "/health":
            self._send(200, {"ok": True, "version": VERSION, "sandbox": self.sandbox})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        given = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(given, f"Bearer {TOKEN}".encode()):
            self._send(401, {"error": "token"})
            return
        length = self.headers.get("Content-Length", "")
        if self.path != "/render" or not length.isdigit() or int(length) > MAX_ASK:
            self._send(400, {"error": "request"})
            return
        try:
            ask = check_ask(json.loads(self.rfile.read(int(length))))
        except ValueError:
            ask = None
        if ask is None:
            self._send(400, {"error": "request"})
            return
        if not self.turns.acquire(timeout=WAIT_TURN_S):
            self._send(503, {"error": "too_slow"})
            return
        try:
            answer = in_process({**ask, "sandbox": self.sandbox})
        finally:
            self.turns.release()
        self._send(422 if "error" in answer else 200, answer)

    def log_message(self, *args: Any) -> None:
        """No addresses in the log: they say what someone follows."""


def sandbox_works() -> bool:
    """Try the sandbox of Chromium once: not every container host allows it."""
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as p:
            p.chromium.launch(executable_path=EXECUTABLE, chromium_sandbox=True).close()
    except Error:
        return False
    return True


def main() -> None:
    if len(TOKEN) < 16:
        sys.exit("PAGE_BROWSER_TOKEN needs at least 16 characters, e.g. `openssl rand -hex 24`")
    Handler.sandbox = sandbox_works()
    if not Handler.sandbox:
        log("Chromium runs without its own sandbox: this host does not allow it (see README.md)")
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)  # noqa: S104
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    log(f"page browser {VERSION} on port {PORT}")
    server.serve_forever()


if __name__ == "__main__":
    child() if "--child" in sys.argv else main()
