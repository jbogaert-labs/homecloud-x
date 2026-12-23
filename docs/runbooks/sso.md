# Logging in via Authentik (SSO)

Next to the own password, the login screen can show a button **Log in with Authentik** (OpenID
Connect, authorization code with PKCE). The own accounts keep working; SSO is an extra way to the
same account. The code is in `api/app/routers/auth_oidc.py`, the screen in `/beheer` → Security.

## Setup

1. In Authentik: **Applications → Providers → Create → OAuth2/OpenID Provider**.
   - Client type: *Confidential*.
   - Redirect URI: the one from /beheer → Security → Log in via Authentik, for example
     `https://media.example.com/api/v1/auth/oidc/callback`.
   - Scopes: `openid`, `email` and `profile` (the default).
   - Signing key: a certificate (RS256). Without signing key Authentik signs with HS256 and the
     client secret; that works too.
2. **Applications → Create**: an application with that provider. To restrict it, bind a group or
   use the field "Only for this group" in the platform (claim `groups`).
3. In the platform: /beheer → Security → Log in via Authentik. Fill in the **issuer** (in
   Authentik: "OpenID Configuration Issuer", for example
   `https://auth.example.com/application/o/platform/`), the client ID and the secret. Saving
   checks whether the provider's discovery is reachable (otherwise 503 sso_unreachable).
4. Behind Nginx Proxy Manager with a different address than the server itself sees: fill in
   **Address of the platform** (`https://media.example.com`), so the redirect URI matches.

## How a login finds an account

Principle: SSO is an **addition**, not a replacement. Logging in with e-mail address, password
and 2FA always keeps working (for the apps and API clients, and when Authentik or the proxy is
down), and SSO never turns that off.

- Only the **link** counts (the account in Authentik, `sub`, row `auth_oidc_links` in the table
  `setting`). A different e-mail address in Authentik does not give a different account.
- An existing account **never links by itself**. An SSO login with the e-mail address of an
  existing account that is not linked yet gives `sso_not_linked`: the user logs in with their
  password, goes to **Account → Log in via Authentik → Link**, confirms with their password (and
  2FA code) and then logs in at Authentik. Unlinking is in the same place. The security log shows
  `sso_linked` and `sso_unlinked`.
- With "Create new accounts" an unknown (verified) address creates an **ordinary user**, never
  an admin, and only when there is no account with that address yet. Such an account can **set a
  password itself** under Account without knowing the current one (it has none yet), so ordinary
  login works too. Unlinking is possible only after that.
- The platform's 2FA does not apply to SSO: turn on MFA in Authentik.
- A blocked account stays blocked.
- When an app (Android, desktop) logs in via SSO, the platform first shows a confirmation page
  ("Log in to the app as ...?") before the code goes back to the app. "No" sends the app
  `error=sso_cancelled`; the page expires after 5 minutes.

Links from before this rule (the first login then linked by e-mail address) stay.

## Problems

The callback sends back to `/?sso=<code>`; the login screen adds a sentence. The app log has
`inloggen via OIDC: <code>`.

| Code | Meaning |
|------|-----------|
| sso_failed | The provider refused, the token was wrong (signature, issuer, client ID, nonce) or the provider was unreachable. Does the issuer match exactly (with `/` at the end)? |
| sso_unknown | No account with that e-mail address, and "Create new accounts" is off. |
| sso_not_linked | There is an account with that e-mail address, but it is not linked. The user links it themselves under Account. |
| sso_taken | (linking) That Authentik account is already attached to another account here. |
| sso_email | No (verified) e-mail address in the token. Scope `email` on? Or turn on "trust". |
| sso_group | Not in the group of "Only for this group". |
| sso_expired | The cookie with the state was missing or older than 10 minutes (other window, or cookies blocked). |

Undoing a link: the user does it themselves under Account, or `UPDATE setting SET value = value -
'<sub>' WHERE key = 'auth_oidc_links';` (PostgreSQL).
