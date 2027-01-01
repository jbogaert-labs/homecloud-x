# Release checklist

Only the maintainer makes releases, in the GitHub web interface. Nothing in this repo creates a release or
a tag by itself.

## How the repo is set up

- **Source = `jbogaert-labs/homecloud-x`** (20/12): all development happens in this public repo
  (free CI, images built right away). The old private development repo is an archive: no export
  any more, no `publiceer.yml`, `.publicignore` or `.release-allow`.
- **Leak scan** on every PR and push (CI job Lekscan, locally `tools/lekscan.sh`): gitleaks
  (exceptions for test data in `.gitleaks.toml`) + the pattern for internal addresses and host
  names (exceptions in `.lekscan-allow`, one regex per line against `path:line:content`, NO
  comments). In examples and tests use 192.168.0.x/192.168.1.x, 10.0.0.x and example.com. Own
  words that may not be in the repo themselves: repo variable `LEKSCAN_EXTRA` (regex).
- Everything public is in **English** (CHANGELOG, release notes, PRs, docs, commits); the app
  itself stays bilingual NL/EN (`npm run check:i18n -- --strict`).
- What does NOT belong in this repo (stays in the archive): the homelab inventory and secrets.
  Internal design notes in `docs/` are fine, without real addresses (the leak scan guards that);
  they are in `exclude_docs` and do not go on the site.
- The platform fetches the client apps from the `clients` release of this repo (`clients_repo`).
  An Android app only gets there once the signing key is in this repo's secrets; until then an
  installation keeps the Android app it already has.

## Before a release

1. Version in `api/app/__init__.py`, `api/pyproject.toml` and `web/package.json`.
2. `CHANGELOG.md` with the section `[x.y.z]`; `tools/release/notes.py vx.y.z` gives the release
   notes.
3. CI green on `main`.

## The release 

1. Publish the release in the web interface (tag `vx.y.z`, notes from `CHANGELOG.md`).
2. `.github/workflows/release.yml` runs only on `release: types: [published]`: it builds the image
   `ghcr.io/jbogaert-labs/media` (tags `x.y.z`, `vx.y.z`, `x.y`, `vx.y` and `latest`) and the
   docs to GitHub Pages (`docs.jbogaert.be/homecloud-x/`).
3. The one-line installs (`docs/install.sh` for Linux and `docs/install.ps1` for Windows, via
   `https://docs.jbogaert.be/homecloud-x/install.sh` and `.../install.ps1`) fetch `deploy/compose.yaml`
   from main and the image `ghcr.io/jbogaert-labs/media:latest`.

## Fixed rules

- 1-line install (14/12): requirements table in the README and docs/install(.nl).md, based
  on measurements (14/12), with the same values as the scripts: without optional parts 2/4 cores,
  1/4 GB RAM, 10/20 GB + files (install.ps1: 4/8 GB RAM for Windows itself); with everything 2/4
  cores, 4/8 GB, 30/50 GB.
- Docs site EN + NL (14/12): `docs/<page>.md` (EN) and `docs/<page>.nl.md` (NL),
  `mkdocs.yml` in the root (material + mkdocs-static-i18n, suffix, no navigation.instant),
  site_url `https://docs.jbogaert.be/homecloud-x/`, repo_url `https://github.com/jbogaert-labs/homecloud-x`.
  `mkdocs build --strict` runs in CI (job Docs). Documentation link at the top of both READMEs.
- README (14/12, design approved by the maintainer): `README.md` + `README.nl.md` follow the concept of the
  GitHub start page (logo, badges, links, screenshots, early-stage warning, features, quick start,
  requirements, other ways, docs, security, support, About, licence). The security badges
  (Scorecard, CodeQL, Best Practices) stay an HTML comment until after the pentest round. Do not
  change the About sentence. Screenshots in `docs/assets/screenshots/` come from a demo server
  with made-up data and the fake providers of the tests (`tools/demo/demo.sh`; never real names,
  mail addresses, domains or IPs). No own `FUNDING.yml`: the organisation's applies.
- Licence AGPL-3.0 (`LICENSE`), chosen 13/12.
- Security reviews (22/12): release notes and docs call them "a separate AI-assisted security
  review", never "external" or "independent". No human third party has audited the project yet
  (also in `SECURITY.md`).
- Release source of the plugin `updates`: `jbogaert-labs/homecloud-x` by default.
