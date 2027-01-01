"""Every outgoing connection goes through app/netguard.py, or is on the list below with the reason
why its address cannot be chosen by a user (or by an answer from elsewhere)."""

import ast
import socket
import ssl
from pathlib import Path

import httpx
import pytest

from app import mail, netguard
from app.iptv import logos, m3u, refresh, upstream
from app.youtube import helper

pytestmark = pytest.mark.anyio
APP = Path(__file__).resolve().parents[1] / "app"
OPENS = {
    "httpx.AsyncClient", "httpx.Client", "httpx.get", "httpx.post", "httpx.stream",
    "httpx.request", "httpx.AsyncHTTPTransport", "httpx.HTTPTransport",
    "asyncio.open_connection", "socket.create_connection", "loop.create_connection",
    "smtplib.SMTP", "smtplib.SMTP_SSL", "imaplib.IMAP4", "imaplib.IMAP4_SSL", "ftplib.FTP",
    "ftplib.FTP_TLS", "urlopen", "urllib.request.urlopen", "asyncssh.connect",
}  # fmt: skip


def calls(path: Path) -> list[tuple[int, str]]:
    """The calls in this file that open a connection without netguard: (line, name)."""
    text = path.read_text()
    out = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            if name in OPENS and "netguard." not in ast.unparse(node):
                out.append((node.lineno, name))
    return out


ALLOWED = {
    # an address the admin set in the settings
    **dict.fromkeys(
        """
        arr/settings.py assistent.py assistent_laden.py boeken/usenet.py camera.py
        camera_clip.py routers/camera.py certs.py chromium/host.py gaming.py jarvis.py
        media/status.py meldingen.py ntfy.py ntfy_media.py office/oo/client.py office/tunnel.py
        opnsense/client.py printserver/cups.py routers/auth_oidc.py rustdesk.py
        schijfbeheer/cf.py schijfbeheer/proxmox.py sport/tiles.py streaming/inbedden.py
        systeemwacht.py thuis/verbruik.py translate/engine.py virusscan.py websites_browser.py
        youtube/service.py
        """.split(),
        "an address the admin set in the settings",
    ),
    # an import or test that only an admin can start
    **dict.fromkeys(
        """
        boeken/readarr.py routers/printserver.py thuis/cookbook.py thuis/importeren.py
        """.split(),
        "an import or test that only an admin can start",
    ),
    # a fixed service on the internet
    **dict.fromkeys(
        """
        afval.py arr/bronnen/podnapisi.py boeken/lists.py boeken/openlibrary.py client_fetch.py
        media/listenbrainz.py muziekherkenning/bronnen.py navigatie/net.py plugins/install.py
        routers/admin.py routers/mac_vendor.py taken/overnemen.py translate/local_fetch.py
        updates.py voeding/off.py weer/bron.py youtube/artist.py youtube/helper.py
        """.split(),
        "a fixed service on the internet",
    ),
    # a self-test or load test against the app itself
    **dict.fromkeys(
        """
        analyse/worker/selftest.py media/loadtest.py media/worker/selftest.py
        """.split(),
        "a self-test or load test against the app itself",
    ),
    "dlna/server.py": "only back to the device that subscribed (_first_event)",
    "downloader/fetch.py": "the FTP client gets a socket from netguard.connect",
    "extern/ftp.py": "extern.connect passes the address that extern.guard checked",
    "extern/nfs.py": "extern.connect passes the address that extern.guard checked",
    "extern/sftp.py": "extern.connect passes the address that extern.guard checked",
    "extern/smb.py": "extern.connect passes the address that extern.guard checked",
    "extern/webdav.py": "extern.connect passes the address that extern.guard checked",
    "media/providers/http.py": "a list of services with their hosts; checks every address itself",
    "netwerk/sitecheck.py": "the transport comes from _guarded, the sockets get a checked ip",
    "ondertekenen/work.py": "the timestamp service from the settings of the admin",
    "sport/fittrackee.py": "the transport comes from transport(), which is netguard.transport",
    "sync/engine.py": "_open connects to checked addresses; the other one is a node of the cluster",
}


def test_every_outgoing_connection_is_guarded_or_explained():
    found = {}
    for path in sorted(APP.rglob("*.py")):
        if path.name != "netguard.py" and (got := calls(path)):
            found[str(path.relative_to(APP))] = got
    new = {f: got for f, got in found.items() if f not in ALLOWED}
    assert not new, "use app/netguard.py, or add the module to ALLOWED with the reason"
    assert not set(ALLOWED) - set(found), "no longer needed in ALLOWED"


@pytest.fixture
def rebind(monkeypatch):
    """Every name points to a server in the own network; no connection may be tried."""
    real = socket.getaddrinfo

    def resolve(host, port, *a, **k):
        if host == "public.example.com":
            return [(2, 1, 6, "", ("9.9.9.9", port or 0))]
        return real("127.0.0.1", port, *a, **k)

    tried = []

    def connect(address, *a, **k):
        tried.append(address)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "create_connection", connect)
    return tried


def test_connect_in_a_thread(rebind):
    with pytest.raises(netguard.Refused):
        netguard.connect("intern.example.com", 25, 5, False)
    assert rebind == []
    with pytest.raises(ConnectionRefusedError):
        netguard.connect("intern.example.com", 25, 5, True)
    with pytest.raises(ConnectionRefusedError):
        netguard.connect("public.example.com", 25, 5, False)
    assert rebind == [("intern.example.com", 25), ("9.9.9.9", 25)]


def test_sync_transport(rebind):
    with httpx.Client(transport=netguard.sync_transport()) as client:
        with pytest.raises(netguard.Refused):
            client.get("http://intern.example.com/")
    assert rebind == []


@pytest.mark.parametrize("port", [143, 993])
def test_mail(rebind, port):
    a = mail.Account(
        "1", "", "a@example.com", "imap.example.com", port, "relay.example.com", 25, "u", "p"
    )
    for go in (lambda: mail._imap(a), lambda: mail._smtp(a.smtp_host, 25, "none")):
        with pytest.raises(mail.MailError):
            go()
    with pytest.raises(mail.MailError):
        mail._smtp(a.smtp_host, 465, "tls")
    assert rebind == []
    a.relay_host = "Relay.example.com"
    assert a.lan(a.smtp_host) and not a.lan(a.imap_host)
    with pytest.raises(mail.MailError):
        mail._smtp(a.smtp_host, 25, "none", a.lan(a.smtp_host))
    assert rebind == [("relay.example.com", 25)]


def test_smtp_over_tls_checks_the_name(monkeypatch):
    """The socket goes to the checked address, the certificate is for the name."""
    seen = {}

    class Context(ssl.SSLContext):
        def wrap_socket(self, sock, server_hostname=None, **kw):
            seen["name"] = server_hostname
            raise OSError

    monkeypatch.setattr(
        mail.ssl, "create_default_context", lambda: Context(ssl.PROTOCOL_TLS_CLIENT)
    )
    monkeypatch.setattr(netguard, "connect", lambda *a: seen.setdefault("to", a[:2]))
    with pytest.raises(mail.MailError):
        mail._smtp("smtp.example.com", 465, "tls")
    assert seen == {"to": ("smtp.example.com", 465), "name": "smtp.example.com"}


async def test_iptv_only_reaches_the_own_network_for_an_own_list(settings):
    entry = m3u.parse("#EXTM3U\n#EXTINF:-1,Een\nhttp://127.0.0.1:9/a.ts\n").entries[0]
    for lan in (True, False):
        sealed = refresh.seal_stream(settings, entry, lan)
        assert refresh.unseal_stream(settings, sealed) == ("http://127.0.0.1:9/a.ts", None, lan)
    assert await refresh.in_lan("http://192.168.1.5:9981/playlist")
    assert not await refresh.in_lan("http://9.9.9.9/playlist")
    with pytest.raises(refresh.FetchError, match="eigen netwerk"):
        await refresh.fetch_text("http://127.0.0.1:9/list.m3u", allow_lan=False)
    key = refresh.logo_key("http://127.0.0.1:9/logo.png")
    assert await logos.fetch(settings, key, "http://127.0.0.1:9/logo.png", allow_lan=False) is None
    with pytest.raises(upstream.UpstreamError):
        async for _ in upstream.read("http://127.0.0.1:9/a.ts", None, allow_lan=False):
            pass


async def test_a_list_from_the_own_network_really_comes_from_there(monkeypatch):
    """The name of the list is looked up twice; only its own network address is used."""
    answers: list[list[str]] = []
    asked: list[str] = []

    async def lookup(host, port, **kw):
        found = answers.pop(0)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0)) for ip in found]

    async def connect(self, host, port, **kw):
        asked.append(host)
        raise netguard.httpcore.ConnectError("closed")

    monkeypatch.setattr(netguard.anyio, "getaddrinfo", lookup)
    monkeypatch.setattr(netguard.httpcore.AnyIOBackend, "connect_tcp", connect)
    # In the own network for the check, somewhere else for the connection
    answers[:] = [["192.168.0.9"], ["9.9.9.9"]]
    with pytest.raises(refresh.FetchError):
        await refresh.fetch_list("http://tv.example.com/list.m3u")
    assert asked == [] and answers == []
    # A name with both (IPv6 at home is often public): the address in the own network
    answers[:] = [["9.9.9.9", "192.168.0.9"], ["9.9.9.9", "192.168.0.9"]]
    with pytest.raises(refresh.FetchError):
        await refresh.fetch_list("http://tv.example.com/list.m3u")
    assert asked == ["192.168.0.9"]
    # Outside: nothing in the own network, also when the answer changes
    asked.clear()
    answers[:] = [["9.9.9.9"], ["192.168.0.9"]]
    with pytest.raises(refresh.FetchError):
        await refresh.fetch_list("http://tv.example.com/list.m3u")
    assert asked == []


def test_the_video_helper_stays_out_of_the_own_network():
    from yt_dlp.downloader.external import FFmpegFD

    real = socket.getaddrinfo
    try:
        with helper._internet_only(True):
            with pytest.raises(socket.gaierror):
                socket.create_connection(("127.0.0.1", 9), 1)
            with pytest.raises(ValueError):
                FFmpegFD._call_downloader(None, "x", {})
            assert socket.getaddrinfo("9.9.9.9", 80)
        with helper._internet_only(False), pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", 9), 1)
    finally:
        socket.getaddrinfo = real
