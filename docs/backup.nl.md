# Back-up

Alle data staat in **één map**: `DATA_ROOT` (`/tank/platform`, of `/opt/platform/data/platform`
zonder `/tank`; bij de snelle start het Docker-volume `platform-data`). Daarin staan de database
(`platform.db`), je bestanden en de instellingen die het platform zelf bijhoudt.

## Wat je bewaart

| Wat | Waar | Hoe |
|---|---|---|
| Data en database | `DATA_ROOT` | een snapshot (ZFS/LVM/Proxmox), of een kopie zoals hieronder |
| Serverinstellingen | `/opt/platform/.env` | mee kopiëren; er staan sleutels en wachtwoorden in |
| Sleutels van gezichten (optioneel) | `/opt/platform/sleutels/gezichten` | alleen als je gezichten gebruikt; bewust buiten `DATA_ROOT` |

Een snapshot van `DATA_ROOT` is een geldige back-up: de database overleeft een snapshot zoals een
stroomstoring. Bewaar minstens één kopie op **een andere machine** (regel 3-2-1).

**Kopiëren zonder snapshot** (rsync, restic, tar): `platform.db` verandert terwijl je kopieert, en de
laatste wijzigingen staan in `platform.db-wal`. Een gewone kopie van een draaiend platform kan dus
onbruikbaar zijn. Stop het platform tijdens de kopie, of kopieer in deze volgorde:

1. Maak een kloppende kopie van de database; het platform draait door:
   `docker compose --env-file /opt/platform/.env exec -T platform python -m app.cli db-backup`
   (in `/opt/platform/src/infra/single`). Ze komt in `DATA_ROOT/backup/platform-<revisie>-<tijd>.db`.
2. Kopieer pas daarna `DATA_ROOT`, zonder `platform.db`, `platform.db-wal` en `platform.db-shm`.

Eerst de database, dan de bestanden: dan zit elk bestand dat de database kent in de kopie. In deze
databasekopie zitten geen gezichten en geen beeldindex; na het terugzetten zoekt het platform ze
opnieuw. Personen die je met de hand samenvoegde of benoemde, moet je soms opnieuw doen. In een
snapshot zit alles.

## Automatische vangnetten

- Vóór elke update kopieert het installatiescript de database naar `DATA_ROOT/backup`.
- De zelfupdate met één klik kopieert ook `platform.db`, `.env` en de huidige versie naar
  `DATA_ROOT/backup/zelfupdate-<tijd>/` (de laatste 3 blijven) en zet ze zelf terug als de update
  mislukt.

Dat is een vangnet voor updates, **geen** back-up: het staat op dezelfde schijf.

## Terugzetten

1. Stop het platform: `cd /opt/platform/src/infra/single && docker compose --env-file /opt/platform/.env stop platform`.
2. Zet `DATA_ROOT` (en `.env`) terug uit je back-up. Met een kopie van `db-backup`: zet die als
   `platform.db` in `DATA_ROOT`, en haal `platform.db-wal` en `platform.db-shm` ernaast weg. Die
   horen bij de oude database.
3. Draai het installatiescript opnieuw; het start de versie die in `/opt/platform/src` staat.
4. Kijk na of de database en de bestanden kloppen:
   `docker compose --env-file /opt/platform/.env exec -T platform python -m app.cli blobs-check`.
   *Ontbreekt* wil zeggen dat de bestanden ouder zijn dan de database: die bestanden gaan niet open.
   Bestanden op schijf *zonder verwijzing* nemen alleen ruimte in; `blobs-check --opzij` verplaatst
   ze naar `DATA_ROOT/blobs-los` en wist niets.

Probeer het terugzetten af en toe op een andere machine, bijvoorbeeld elke maand. Pas dan weet je
dat de back-up werkt.

## Installatie met één regel

De data staat in het Docker-volume `media_platform-data` (de mapnaam, `media`, plus
`platform-data`; `docker volume ls` toont het), de instellingen in `/opt/media/.env`. Een kopie als
tar-archief, terwijl het platform even stilstaat:

```bash
cd /opt/media
docker compose stop platform
docker run --rm -v media_platform-data:/data:ro -v "$PWD":/backup alpine \
  tar czf /backup/platform-data-$(date +%F).tar.gz -C /data .
docker compose start platform
```

Bewaar dat archief en `.env` op een andere machine. Terugzetten:

```bash
cd /opt/media
docker compose stop platform
docker run --rm -v media_platform-data:/data -v "$PWD":/backup alpine \
  sh -c 'find /data -mindepth 1 -delete && tar xzf /backup/platform-data-<datum>.tar.gz -C /data'
docker compose up -d
```

Logboek: `cd /opt/media && docker compose logs platform`.

## Cluster

In een cluster maakt ClusterForge dumps van de database (*Databases → platform → Dumps*) en zet
ze terug. In een dump zitten **geen bestanden**: die staan in SeaweedFS. Replicatie is ook geen
back-up, want een verwijdering of een beschadigd bestand wordt mee gerepliceerd. Bewaar dus allebei,
in deze volgorde:

1. De dump van de database.
2. Daarna de map van het platform op SeaweedFS, naar een machine buiten het cluster.
3. Kopieer ook de dump van de node af, samen met de instellingen en de sleutels.

Zet dat elke maand terug in een aparte omgeving en draai daar `python -m app.cli blobs-check`.
