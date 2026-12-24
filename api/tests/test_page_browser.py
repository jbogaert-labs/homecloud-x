"""The page browser (infra/page-browser/page_browser.py): the parts without Chromium. The whole
service with a real browser is in e2e/test_page_browser.py."""

from __future__ import annotations

import http.server
import importlib.util
import socket
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "page-browser" / "page_browser.py"


@pytest.fixture(scope="module")
def pb():
    spec = importlib.util.spec_from_file_location("page_browser", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_which_addresses(pb):
    for ip in ("93.184.216.34", "2606:4700::1111"):
        assert pb.allowed(ip, False) and pb.allowed(ip, True)
    for ip in ("192.168.1.5", "10.0.0.5", "100.64.0.1", "::ffff:192.168.1.5", "fd00::1"):
        assert not pb.allowed(ip, False) and pb.allowed(ip, True), ip
    for ip in ("127.0.0.1", "169.254.169.254", "::1", "0.0.0.0", "::ffff:127.0.0.1", "224.0.0.1"):
        assert not pb.allowed(ip, False) and not pb.allowed(ip, True), ip
    assert not pb.allowed("shop.example.com", True)


def ask_proxy(proxy, text: str) -> bytes:
    with socket.create_connection(proxy.server_address, 5) as s:
        s.sendall(text.encode())
        out = b""
        while data := s.recv(65536):
            out += data
        return out


def test_the_proxy_checks_every_connection(pb, monkeypatch):
    seen = []

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append((self.path, dict(self.headers)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"hello")

        def log_message(self, *args):
            pass

    site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    port = site.server_address[1]
    proxy = pb.Proxy(False)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    try:
        get = f"GET http://127.0.0.1:{port}/a?b=1 HTTP/1.1\r\nProxy-Connection: a\r\n\r\n"
        assert ask_proxy(proxy, get).startswith(b"HTTP/1.1 502")
        assert ask_proxy(proxy, f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n").startswith(
            b"HTTP/1.1 502"
        )
        assert proxy.refused == {"127.0.0.1"} and seen == []
        monkeypatch.setattr(pb, "allowed", lambda ip, lan: True)
        assert ask_proxy(proxy, get).endswith(b"hello")
        path, headers = seen[0]
        assert path == "/a?b=1" and headers["Connection"] == "close"
        assert "Proxy-Connection" not in headers
    finally:
        proxy.shutdown()
        site.shutdown()


def test_what_it_accepts(pb):
    good = pb.check_ask({"url": "https://example.com/", "steps": [{"do": "scroll"}], "lan": "yes"})
    assert good["lan"] is False and good["headers"] == {}
    for bad in (
        None,
        {"url": "file:///etc/passwd"},
        {"url": "https://example.com", "headers": {"a": 1}},
        {"url": "https://example.com", "steps": ["click"]},
    ):
        assert pb.check_ask(bad) is None
    assert pb._cookies({"cookie": "a=1; b=x=y"}, "https://example.com") == [
        {"name": "a", "value": "1", "url": "https://example.com"},
        {"name": "b", "value": "x=y", "url": "https://example.com"},
    ]
