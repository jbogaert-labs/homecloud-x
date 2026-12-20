# Working in this repo

- This is the source of all development (since 20/12; the old private dev repo is an archive).
  PRs go to `main`. CI is free on this public repo: let the full CI run.
- Language (Jonas 20/12): everything public on GitHub is in **English**: `CHANGELOG.md`,
  `apps/CHANGELOG.md`, release notes, PR titles and descriptions, commit messages, issues and
  comments, and new docs and code comments. The app itself stays fully bilingual: every
  user-facing string in both `nl` and `en` (`npm run check:i18n -- --strict` in CI). Some older
  internal notes in `docs/` are still in Dutch.
- No AI attribution (Jonas 20/12): commits, PR descriptions and release notes carry no
  `Co-Authored-By` line, no `Claude-Session` link and no "Generated with Claude Code" line. Old
  commits and PRs stay as they are (never rewrite history for this).
- This repo is PUBLIC. Never secrets, internal IP addresses, hostnames of the home network or
  names of family members in code, tests or docs. Use 192.168.0.x/192.168.1.x, 10.0.0.x and
  example.com. The CI job Lekscan (`tools/lekscan.sh`) enforces this; exceptions only on purpose
  in `.lekscan-allow` (one regex per line, no comments) or `.gitleaks.toml` (test data).
- Internal design notes in `docs/` are outside the docs site (`exclude_docs` in `mkdocs.yml`); the
  site pages are `docs/<page>.md` (EN) + `docs/<page>.nl.md` (NL).
- Work lists: `BACKLOG.md` and `apps/BACKLOG.md`.
- Only Jonas makes releases (web interface); `release.yml` runs only on a published release.
