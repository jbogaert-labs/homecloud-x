# Configuratie

De meeste instellingen staan in de webinterface onder **Beheer**. Serverinstellingen staan in
`/opt/platform/.env` (volledige installatie) of `.env` naast `compose.yaml` (snelle start); na een
wijziging het installatiescript opnieuw draaien, of `docker compose up -d`.

## HTTPS

**Rechtstreeks vanaf internet**: laat je domein (A-record) naar je publieke IP wijzen en stuur
poort **80 en 443** door naar de server. Vul het domein in bij *Beheer → Beveiliging → HTTPS*. Het
platform vraagt zelf een certificaat aan bij Let's Encrypt en vernieuwt het op tijd. *Testmodus*
probeert eerst de testomgeving van Let's Encrypt.

**Achter een reverse proxy** (bv. Nginx Proxy Manager): laat HTTPS leeg in Beheer en zet

```ini
TRUSTED_PROXIES=192.0.2.10       # adres(sen) of subnet van de proxy, met komma's
```

Maak een proxy host naar `http://<server>:<PORT>` met **WebSockets** aan (de editor van office
gebruikt ze). Alleen van die adressen gelooft het platform `X-Forwarded-For`/`-Proto`.

## Eerste beheerder (setup-code)

Zolang er nog geen account is, vraagt het aanmaken van de eerste beheerder een eenmalige
**setup-code**. De installatie toont hem aan het eind; hij staat ook in het log van de app
(`docker compose logs platform`) en `python -m app.cli setup-code` in de container van de app
toont hem opnieuw. Zodra de beheerder bestaat, is hij op. Met `PLATFORM_SETUP_CODE=<code>` kies je
zelf een code. Lokaal inloggen (wachtwoord + 2FA) blijft altijd werken; SSO is alleen een
aanvulling en maakt nooit de eerste beheerder.

## Taal

Iedereen kiest zijn eigen taal in het accountmenu (rechtsboven). De **standaardtaal van de
installatie** (voor wie nog niets koos, en op de inlogpagina) kies je in *Beheer → Overzicht →
Huisstijl → Standaardtaal*, of met `PLATFORM_DEFAULT_LOCALE=nl|en` (`DEFAULT_LOCALE` in de `.env`
van de snelle start). Zonder allebei: de taal van de browser, anders Engels.

## Plugins

*Beheer → Plugins* toont elke plugin met zijn instellingen. Op een nieuwe installatie
staan de stabiele plugins aan en de experimentele uit (zie [Installatie](install.nl.md)); plugins met een download (bv. de editors) installeer je met één klik. Uitzetten wist nooit
gegevens. ROMs spelen uit een bibliotheek Games: zie [Emulators](emulators.nl.md).

### DLNA-mediaserver

De plugin *DLNA-mediaserver* (standaard uit) laat tv's, receivers, versterkers en apps als VLC,
Kodi en BubbleUPnP je films, series en muziek afspelen zonder eigen app. Ze zien de bibliotheken
van één account (instelling *Account*; leeg = de eerste beheerder), alleen vanuit een
privé-netwerk. Er is geen login (DLNA kent dat niet) en geen transcoderen: de tv krijgt het
bestand zoals het is. Een externe `.srt` gaat mee als ondertitel.

Tv's vinden de server via multicast (SSDP, UDP 1900). Dat komt niet door het bridge-netwerk van
Docker: zet de container op het host-netwerk (`network_mode: host`, of macvlan). De HTTP-poort
is standaard 8200. Kondigt de server het verkeerde IP aan, vul dan *Adres* in. In een cluster
kies je met *Alleen op node* één node, anders verschijnt elke node als eigen server.

Sonos speelt geen DLNA-servers af; gebruik daar de muziekbibliotheek via SMB (plugin *SMB*).

## Meldingen bij serverproblemen

Standaard uit; zet `ALERT_WATCH=true` in `.env`. De app kijkt dan elke minuut naar de status van
*Beheer* (database, opslagmap, achtergrondtaken, certificaat). Blijft een probleem 3 minuten, dan
krijgen de beheerders één melding (belletje, push via ntfy, mail via de plugin Mail), en nog één
als het opgelost is. Is de database weg, dan gaat de melding rechtstreeks naar de centrale ntfy
(`NTFY_URL`) en naar `ALERT_MAIL`. Valt de hele server weg, dan kan hij zelf niets melden: maak
bij [healthchecks.io](https://healthchecks.io) of in Uptime Kuma (monitor "Push") een check van
5 minuten en zet die URL in `ALERT_HEARTBEAT_URL`. In een cluster meldt ClusterForge dit; daar
doet de wacht niets.

## Huisstijl

*Beheer → Overzicht → Huisstijl*: een eigen logo, achtergrond van de inlogpagina en accentkleur.

## Belangrijke sleutels in `.env`

| Sleutel | Standaard | Betekenis |
|---|---|---|
| `DATA_ROOT` | `/tank/platform` of `/opt/platform/data/platform` | waar alle data staat |
| `PORT` / `HTTPS_PORT` | `80` / `443` | poorten op de host |
| `TRUSTED_PROXIES` | leeg | adressen van de reverse proxy |
| `SECURE_COOKIES` | `false` | `true` als het via https gaat |
| `PASSKEY_RP_ID` | leeg | het domein van de passkeys (bv. `media.example.com`); leeg = de hostnaam van het verzoek |
| `TIMEZONE` | `Europe/Amsterdam` | tijdzone van de agenda, de meldingen en foto's zonder zone (bv. `Europe/Brussels`); de installatie met één regel vult de zone van de machine in |
| `MAX_UPLOAD_BYTES` | 50 GiB | grootste upload |
| `HEALTH_TOKEN` | leeg | token voor `/health/details` en `/metrics` (monitoring) |
| `ALERT_WATCH` | `false` | meldingen bij serverproblemen (zie hierboven) |
| `ALERT_MAIL` / `ALERT_SMTP` | leeg | mail bij een systeemprobleem naar deze adressen, via deze relay (`host:poort`; leeg = relay van de plugin Mail) |
| `ALERT_HEARTBEAT_URL` | leeg | elke minuut een ping (healthchecks.io, Uptime Kuma) die meldt als alles plat ligt |
| `OFFICE`, `ANALYSE`, `BEELD`, `PLAATSEN`, `ZELFUPDATE` | `aan` | onderdelen (`aan`/`uit`) |
