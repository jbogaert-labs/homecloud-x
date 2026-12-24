# Paginabrowser (plugin Websites volgen)

[English](README.md) · Nederlands

Opent webpagina's die hun inhoud pas met JavaScript tonen, voor de plugin Websites volgen. Chromium
draait in een eigen container, naast het platform of op een andere machine (amd64 en arm64). Zonder
deze container blijft de rest van de plugin gewoon werken.

```bash
cp .env.example .env            # PAGE_BROWSER_TOKEN invullen
docker compose up -d --build
```

Daarna in het platform: Beheer → Plugins → Websites volgen, met het adres
`http://<deze machine>:8650` en hetzelfde token. De keuze "In een browser openen" verschijnt dan in
het formulier van een website.

- Elke pagina krijgt een nieuwe browser zonder geschiedenis of cookies, in een proces met een
  tijdslimiet van 75 seconden. De container bewaart niets.
- De browser bereikt het internet alleen via een proxy die je eigen netwerk weigert, behalve voor
  een beheerder die "Alleen adressen op internet" uitzette.
- Zet de poort niet open naar het internet.
- In de log staat "Chromium runs without its own sandbox" als de machine geen user namespaces
  toelaat, bijvoorbeeld in sommige LXC-containers. Het werkt, met een beschermlaag minder. Op
  Ubuntu 24.04 laat `sysctl kernel.apparmor_restrict_unprivileged_userns=0` ze toe.
- `seccomp.json` komt van [Playwright](https://github.com/microsoft/playwright) (Apache-2.0): het
  standaardprofiel van Docker plus user namespaces.

Meer: [docs/websites.md](../../docs/websites.md).
