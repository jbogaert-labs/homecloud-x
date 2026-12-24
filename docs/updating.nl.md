# Bijwerken

## Releases

Versies volgen [semantic versioning](https://semver.org): `MAJOR.MINOR.PATCH`. Elke release heeft
notities op GitHub en in [`CHANGELOG.md`](https://github.com/jbogaert-labs/homecloud-x/blob/main/CHANGELOG.md).
*Beheer → Over & updates* toont je versie (met commit en builddatum), kijkt of er nieuwe releases
zijn en toont hun notities.

![Over & updates](assets/screenshots/updates-nl.png)

## Met één klik (volledige installatie, zonder ClusterForge)

Open de release in *Beheer → Over & updates* en druk op **Bijwerken naar vX.Y.Z**. Daarna:

1. komt er een back-up van de database en de instellingen;
2. wordt de nieuwe versie gebouwd en gestart (het platform is een paar minuten weg);
3. volgt een controle (healthcheck);
4. bij een fout zet de server automatisch de vorige versie en de back-up terug.

Bovenaan staat *Nieuw sinds …*: de release-notities van alle versies tussen de jouwe en de
nieuwste, oudste eerst, met de knop eronder. Tijdens de update toont de pagina elke stap en het
logboek **live** (elke 2 seconden wat erbij kwam; ook terwijl het platform even herstart). Het werk doet een kleine dienst op de host
(`platform-zelfupdate.path`) die alleen een versietag aanneemt; de code komt altijd van de
git-bron van je server.

Met de hand, zoals vroeger: het installatiescript opnieuw draaien (nieuwste versie), of een vaste
versie met `curl … | PLATFORM_SRC_REF=v0.10.1 bash`.

## Installatie met één regel

Draai hetzelfde commando opnieuw; je `.env` en data blijven:

```bash
curl -fsSL https://docs.jbogaert.be/homecloud-x/install.sh | bash
```

Op Windows: `irm https://docs.jbogaert.be/homecloud-x/install.ps1 | iex`. Met de hand: `docker compose pull && docker compose up -d`
in de map met `compose.yaml` (`/opt/media`). Bijwerken met één klik in de app hoort bij de volledige
installatie. Op één versie blijven: `PLATFORM_IMAGE=ghcr.io/jbogaert-labs/media:0.10.1` in `.env`
(vanaf 0.10.2 bestaan de tags ook met een `v`, zoals `v0.10.2`).

## Met ClusterForge

**Niet via het platform bijwerken**: de pagina toont "Beheerd door ClusterForge" zonder knop, met
de exacte stappen en de nieuwste tag ingevuld:

1. *Databases → platform → Dumps → Dump nu*, en wacht tot de dump goed is.
2. *Clusters → je cluster → Specificatie → Wijzigen… → Versie*: de tag → *Toepassen*.
3. *Commando's → Platform bijwerken* en *Platform terug*: de tag in het scriptadres → *Bewaren*.
4. *Commando's → Platform bijwerken → Uitvoeren…* op alle nodes. Zegt het `NOG NIET KLAAR`, nog eens.
5. Herlaad de pagina met Ctrl+Shift+R.

Niet doen, anders kan het cluster beschadigen:

- geen losse node bijwerken (geen `install.sh`, `zelfupdate.sh`, `git pull` of
  `docker compose pull` op een node zelf);
- geen nodes met verschillende versies samen laten draaien: een nieuwe versie kan de database
  bijwerken (migraties) en een oude node schrijft daarna in een vorm die niet meer klopt;
- de dump niet overslaan: zonder dump is er geen weg terug als een migratie misloopt.

Terug naar de vorige versie: *Commando's → Platform terug* op het hele cluster. ClusterForge werkt
zichzelf bij met zijn eigen zelfupdate.
