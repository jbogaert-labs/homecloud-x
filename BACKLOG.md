# Backlog

Open work for the platform. Every item becomes one PR to `main` with green CI. What Jonas has to
do himself (credentials, anything that cannot be undone) is listed separately at the bottom.

The work lists of the old private development repo (playback, the self-driven backlog rounds,
the Tools rounds) are finished and stay in the archive repo; only what is still open is here.

## Open

| # | Kind | Item | Status |
|---|------|------|--------|
| 1 | integration | **SSO: groups from Authentik.** When logging in via Authentik, take the groups (claim `groups`) over as platform groups, so sharing with a group also works for SSO users. Today the claim is only used to allow or refuse login (`_check_group` in `api/app/routers/auth_oidc.py`). | open |
| 2 | feature | **Translate documents.** `.docx`/`.odt` via office to text and back, on the Translate tool (see `docs/tools.md`, part 3). | open |
| 3 | feature | **Own translation engine.** OPUS-MT models in the analysis container, so LibreTranslate can go (`docs/tools.md`, part 3). Needs new models in `models.lock`. | waiting for Jonas |

## For Jonas

- Own translation engine (item 3): agree to new models and to the analysis being on in the
  cluster.
- Client app signing secrets in this repo: see `apps/BACKLOG.md`.
