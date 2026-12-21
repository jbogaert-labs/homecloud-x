# Network tests (plugins `netwerk-snelheid` and `netwerk-sitecheck`)

A new tab **Network** in the top menu (7-12). Both plugins are on by default; not for guests.

Since 7-12 (Jonas: "both tabs may be merged into 1") **Network** is one page (`/netwerk`,
`netwerk/NetwerkPage.tsx`) with the speed test and the site check below each other, each only when
its plugin is on. The old addresses show the same page.

## Speed test (`/netwerk/snelheid`)

Like OpenSpeedTest, but built in: the browser measures how fast it talks to this server.

- Ping and jitter: 12 empty requests in a row (`GET /api/v1/netwerk/snelheid/ping`).
- Download: 4 requests at once, for 8 seconds, random bytes (not compressible).
- Upload: 4 loops that send blocks of 4 MB, for 8 seconds.
- Every measurement is stored with device, IP address and a name of your own (e.g. "Wifi attic").

Note: behind a proxy (NPM, Cloudflare) you measure the whole path, including the proxy. For the
LAN: open the platform directly on its IP.

## Site check (`/netwerk/sitecheck`)

Like Web-Check: the **server** checks a website (`app/netwerk/sitecheck.py`):

DNS (A/AAAA/MX/NS/TXT/CAA, DNSSEC, SPF/DMARC) via DNS-over-HTTPS, IP with reverse DNS and ASN,
HTTP with the redirect chain, time to first byte, cookies, security headers (with a score),
whether HTTP redirects to HTTPS, the certificate (issuer, validity, SANs, TLS version), page and
technology (title, meta, Open Graph, generator, recognised software), robots.txt / sitemap /
security.txt, known ports, and the domain via RDAP (registrar, registration and expiry date).

Options (Admin → Plugins): `doh_url` (Cloudflare by default) and `ports` (port check on/off).
Only an admin may check internal addresses (LAN, localhost). Every report is stored (the last
200 per user).
