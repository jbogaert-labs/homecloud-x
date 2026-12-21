# Home Assistant and Own homepage (plugins `home-assistant` and `homepage`)

Request from Jonas (bugfix round 8/12, point 18): show Home Assistant
(homeassistant.example.com) in media. Decision (6-12, repeated 8-12): **HA SSO stays completely
separate**. Nothing of SSO for other apps in this repo; media only embeds Home Assistant or links
to it, and logging in happens on the Home Assistant side (also with the SSO button there).

The same building block also shows an **own homepage** (an own start page, e.g. a Homepage
dashboard or another website).

## What the plugins do

| Plugin | Menu | Page | Option |
|---|---|---|---|
| `home-assistant` (Home Assistant) | Home, at the top | `/home-assistant` | *Address of Home Assistant* |
| `homepage` (Own homepage) | Start | `/homepage` | *Address of the homepage* |

- Both **off by default** (Admin → Plugins), category integration, not for guests.
- The page shows the site full width in an iframe, with **Reload** and **Open in own window**
  (always available, also when embedding does not work).
- `GET /api/v1/home-assistant` and `GET /api/v1/homepage` give `{url}` (empty when the admin has
  not filled anything in yet; the page then points to Admin → Plugins). Guests: 403 `guest`.
- The platform makes **no connection** to the site and logs in nowhere: the user's browser loads
  the site directly.

## The CSP

The web app only allows embedded pages that are in `frame-src`. As long as one of these plugins
is on and has a valid http(s) address, the server adds **only the origin** of that address
(`plugins.frame_sources`, `main.web_csp`; `Plugin.frame_option` in the catalogue). An address with
a login in it, an invalid port or characters that do not belong in a host name does not count.
Without such a plugin the CSP is exactly that of `web/nginx.conf` (test `test_csp_nginx.py`).

The CSP belongs to the loaded document. Whoever just turned on the plugin or changed the address
still has the old one in an open tab; if the browser blocks the frame because of that, the page
reloads once by itself (at most once per 30 s, then a message).

The iframe has a `sandbox`: the site runs in its own origin (scripts, login, forms, pop-ups,
downloads), but may only navigate the platform tab away after a click of the user.

## Setting up Home Assistant

1. **Allow embedding.** Home Assistant sends `X-Frame-Options` by default, then the frame stays
   empty ("refused to connect"). From Home Assistant 2026.8: **Settings → System → Network**,
   under *HTTP server* turn off **Send X-Frame-Options**. Before that: in `configuration.yaml`

   ```yaml
   http:
     use_x_frame_options: false
   ```

   and restart Home Assistant. If the proxy (Nginx Proxy Manager) itself sets no
   `X-Frame-Options` or `frame-ancestors`, that is enough.
2. **Use an https address.** Media runs via https: the browser does not show an `http://` address
   embedded (mixed content); the page says so. Open in own window does work.
3. Turn on the plugin **Home Assistant** at Admin → Plugins and fill in the address, e.g.
   `https://homeassistant.example.com` (a path is allowed: `/lovelace/thuis`).

If Home Assistant's proxy itself sends `frame-ancestors`, put media's address in it.

## Logging in (button Log in)

Authentik deliberately refuses to be embedded (`X-Frame-Options: DENY`, against clickjacking) and
that stays so. Because of that Home Assistant's SSO button does not work inside the frame (Jonas
8-12). Media and Home Assistant under the same domain (example.com) are the same site for the
browser, so window and frame share Home Assistant's login. Therefore:

1. If you see the login screen in the frame, click **Log in** (at the top, next to Reload). Home
   Assistant's login opens in a separate window (`window.open`, name `platform-ha-login`), in the
   middle of media. Media shows "Log in in the window that just opened...".
2. Log in there as always (also with SSO). Let Home Assistant remember your login: only then does
   the frontend store it in the browser (`hassTokens`) and does the frame see it.
3. The window closes by itself when the Home Assistant helper is installed
   (`infra/home-assistant/`), otherwise you close it yourself. Media then reloads the frame and
   Home Assistant is there, logged in.

Media only checks whether the window is still open (`window.closed`), listens for the helper's
message (`postMessage` with only `{type: "platform-ha-ingelogd"}`, only from Home Assistant's
origin) and also reloads the frame when you come back to media while the window is open. If the
login passes a site with `Cross-Origin-Opener-Policy`, media sees the window "close" on the way;
the frame then also reloads the next time you come back to media (within 10 minutes). Media reads
nothing from Home Assistant and knows no tokens: there is no SSO code in media. If the browser
blocks the window, media says so (allow pop-ups, or Open in own window).

Not embedded: the microphone (Assist with voice) and other browser permissions; use Open in own
window for those.

## Own homepage

Turn on the plugin **Own homepage** and fill in the https address. The site must allow embedding
(no `X-Frame-Options: DENY/SAMEORIGIN` and no `frame-ancestors` that excludes media). Links on the
homepage with `target="_blank"` open a new tab; `target="_top"` replaces the media tab after a
click.

## Testing

- `api/tests/test_inbedden.py`: manifest, `origin_of` (also attempts to break open the CSP
  header), the CSP and ETag with the plugin on and off, the API (off = 404, guest = 403).
- `web/src/inbedden/embed.test.ts`: mixed content and origins, position of the login window,
  which message means "login done".
- `e2e/test_inbedden.py`: two fake sites; Home → Home Assistant shows the first in the frame; a
  different address while the app is open: one reload, then the second. A fake Home Assistant for
  Log in: with the helper (window closes by itself), without (close yourself) and an SSO step with
  `Cross-Origin-Opener-Policy` (reload on coming back).
