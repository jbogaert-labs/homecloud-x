"""The page browser (infra/page-browser) with a real Chromium: a page that fills itself with
JavaScript, the steps, headers and cookies, the picture, and the addresses it refuses."""

from __future__ import annotations

import base64
import http.server
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "infra" / "page-browser" / "page_browser.py"
TOKEN = "a-token-for-the-test"  # noqa: S105
PAGE = b"""<!doctype html><title>Shop</title><div id=out>loading</div>
<button id=ok>OK</button><input id=q><script>
fetch('/data').then(r => r.json()).then(d => { document.getElementById('out').textContent = d.t })
document.getElementById('ok').onclick = () => {
  const p = document.createElement('p'); p.id = 'more'
  p.textContent = 'found ' + document.getElementById('q').value; document.body.append(p) }
</script>"""


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        kind, status, body = "text/html", 200, PAGE
        if self.path == "/data":
            kind = "application/json"
            told = [self.headers.get("Cookie"), self.headers.get("X-Shop")]
            body = json.dumps({"t": f"price 12 {told}"}).encode()
        elif self.path == "/file":
            kind, body = "application/zip", b"PK"
        elif self.path != "/":
            status = 404
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def own_address() -> str:
    """An address of this machine that is not loopback (the browser refuses loopback always)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


@pytest.fixture(scope="module")
def site():
    server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://{own_address()}:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def ask():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "PAGE_BROWSER_TOKEN": TOKEN, "PAGE_BROWSER_PORT": str(port)}
    proc = subprocess.Popen([sys.executable, str(SCRIPT)], env=env)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(f"{base}/health", timeout=2)
            break
        except OSError:
            time.sleep(0.2)

    def call(body: dict, token: str = TOKEN) -> tuple[int, dict]:
        request = urllib.request.Request(
            f"{base}/render",
            json.dumps(body).encode(),
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    yield call
    proc.terminate()
    proc.wait(10)


def test_a_page_with_javascript_and_steps(ask, site):
    steps = [
        {"do": "type", "selector": "#q", "text": "bike"},
        {"do": "click", "selector": "#ok"},
        {"do": "wait", "selector": "#more"},
        {"do": "wait", "text": "0,2"},
        {"do": "scroll"},
    ]
    headers = {"Cookie": "seen=1", "X-Shop": "be"}
    status, got = ask({"url": f"{site}/", "lan": True, "steps": steps, "headers": headers})
    assert status == 200, got
    assert "price 12 ['seen=1', 'be']" in got["html"] and "found bike" in got["html"]
    assert base64.b64decode(got["shot"])[:3] == b"\xff\xd8\xff"


def test_what_goes_wrong(ask, site):
    assert ask({"url": f"{site}/"}, "wrong")[0] == 401
    cases = [
        ({"url": f"{site}/"}, "private"),
        ({"url": "http://127.0.0.1:8651/", "lan": True}, "private"),
        ({"url": f"{site}/gone", "lan": True}, "status_404"),
        ({"url": f"{site}/file", "lan": True}, "kind"),
        ({"url": "http://nowhere.invalid/", "lan": True}, "unreachable"),
        (
            {"url": f"{site}/", "lan": True, "steps": [{"do": "wait", "text": "soon"}]},
            "step_1",
        ),
    ]
    for body, code in cases:
        assert ask(body) == (422, {"error": code}), body
