# Werken in dit repo

- Dit is de bron van alle ontwikkeling (sinds 20/12; de oude privé-dev-repo is archief). PR's gaan
  naar `main`. CI is gratis op dit publieke repo: laat de volledige CI draaien.
- Dit repo is PUBLIEK. Nooit geheimen, interne IP-adressen, hostnamen van het eigen netwerk of
  namen van familieleden in code, tests of docs. Gebruik 192.168.0.x/192.168.1.x, 10.0.0.x en
  example.com. De CI-job Lekscan (`tools/lekscan.sh`) bewaakt dat; uitzonderingen alleen bewust in
  `.lekscan-allow` (regex, geen commentaar) of `.gitleaks.toml` (testdata).
- Interne ontwerpnotities in `docs/` zijn Nederlands en staan buiten de docs-site (`exclude_docs`
  in `mkdocs.yml`); de sitepagina's zijn `docs/<pagina>.md` (EN) + `docs/<pagina>.nl.md` (NL).
- Werklijsten: `BACKLOG.md` en `apps/BACKLOG.md`.
- Releases maakt alleen Jonas (webinterface); `release.yml` draait enkel op een gepubliceerde
  release.
