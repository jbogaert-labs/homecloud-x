#!/usr/bin/env bash
# Zelfupdate van een installatie ZONDER ClusterForge (plugin updates, docs/updates.md).
#
# install.sh zet dit script neer als $PLATFORM_ROOT/zelfupdate.sh, met een systemd-pad-eenheid
# (platform-zelfupdate.path) die <data>/updates/aanvraag.json in de gaten houdt. Die aanvraag
# schrijft de app (Beheer → Over & updates → Bijwerken); ze bevat alleen een tag. De code komt
# altijd van de git-remote van deze server, nooit van een adres uit de aanvraag.
#
# Stappen, met de stand in <data>/updates/status.json en de uitvoer in <data>/updates/laatste.log:
#   1. voorbereiden: de tag ophalen en nakijken (een tag die er niet is, een oudere versie of een
#                    ontbrekende handtekening, zie getekend: afgebroken, niets veranderd)
#   2. backup:       .env en de commit van nu naar $PLATFORM_ROOT/backup/zelfupdate-<tijd>/ (van
#                    root, 700), een volledige kopie van platform.db naar
#                    <data>/backup/zelfupdate-<tijd>/ (de laatste 3 blijven bewaard)
#   3. bijwerken:    install.sh van de NIEUWE versie met PLATFORM_SRC_REF=<tag>
#   4. controle:     /health moet binnen de tijd antwoorden en de code moet op de tag staan
#   5. terugrollen:  bij een fout in 3 of 4: app stoppen, .env en platform.db terugzetten en
#                    install.sh van de VORIGE commit draaien. Lukt ook dat niet: "mislukt".
#
# Veiligheid: dit script draait als root, maar <data> (en dus <data>/updates en <data>/backup) is
# van de app. Alles daarin leest en schrijft het als de app-gebruiker (as_app, uid 10001): een
# symlink die de app daar neerzet, laat root dan niets anders overschrijven of chownen. Wat bij
# het terugrollen terug moet in .env komt uit de map van root, nooit uit <data>.
#
# Voor tests: PLATFORM_ROOT, ZELFUPDATE_HEALTH_TRIES en ZELFUPDATE_HEALTH_SLEEP.
set -euo pipefail

PLATFORM_ROOT=${PLATFORM_ROOT:-/opt/platform}
SRC=$PLATFORM_ROOT/src
ENV_FILE=$PLATFORM_ROOT/.env
HEALTH_TRIES=${ZELFUPDATE_HEALTH_TRIES:-90}
HEALTH_SLEEP=${ZELFUPDATE_HEALTH_SLEEP:-2}
TAG_RE='^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'
KEEP=3
APP_UID=10001
LOG=$PLATFORM_ROOT/.zelfupdate.log
SIGNERS=$PLATFORM_ROOT/update-signers

# Een commando als de app-gebruiker (als root), anders gewoon (tests, of al die gebruiker)
as_app() {
  if [ "$(id -u)" = 0 ]; then
    setpriv --reuid="$APP_UID" --regid="$APP_UID" --clear-groups -- "$@"
  else
    "$@"
  fi
}

# publish <bestand in <data>/updates>: stdin daarheen, als de app-gebruiker, via een rename
publish() {
  as_app sh -c 'umask 022; cat >"$1.part" && mv -f "$1.part" "$1"' publish "$1"
}

# Een waarde uit .env, zonder het bestand te sourcen
env_value() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1; }

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# status <state> <stap>: alles wat erin komt is nagekeken (tag met TAG_RE, commits hex)
status() {
  local einde=""
  STAP=$2
  case "$1" in bezig) ;; *) einde=$(now) KLAAR=1 ;; esac
  printf '{"state":"%s","stap":"%s","van":"%s","naar":"%s","begin":"%s","einde":"%s"}\n' \
    "$1" "$2" "${OLD:-}" "${TAG:-}" "$BEGIN" "$einde" | publish "$U/status.json"
  [ -f "$LOG" ] && publish "$U/laatste.log" <"$LOG"
  return 0
}

# De taal van het log (Beheer → Over & updates): INSTALL_LANG, anders de standaardtaal van het
# platform (DEFAULT_LOCALE in .env), anders Nederlands. install.sh krijgt dezelfde taal mee.
taal() {
  case "${INSTALL_LANG:-$(env_value DEFAULT_LOCALE 2>/dev/null || true)}" in
    en | en[_-]*) TAAL=en ;;
    *) TAAL='nl' ;;
  esac
  export INSTALL_LANG=$TAAL
}
nl_en() { if [ "${TAAL:-nl}" = nl ]; then printf '%s' "$1"; else printf '%s' "$2"; fi; }
zeg() { nl_en "$1" "$2"; printf '\n'; }
stap() { printf '\n== %s (%s)\n' "$(nl_en "$1" "$2")" "$(now)"; }

health() {
  local port i
  port=$(env_value PORT)
  for ((i = 0; i < HEALTH_TRIES; i++)); do
    if curl -fs -o /dev/null "http://127.0.0.1:${port:-80}/health"; then return 0; fi
    sleep "$HEALTH_SLEEP"
  done
  return 1
}

# Staat er een update-signers (van root; het formaat van allowed_signers in ssh-keygen(1)), dan moet
# de tag of zijn commit ondertekend zijn met een sleutel daaruit. Zonder dat bestand: geen controle.
getekend() {
  [ -e "$SIGNERS" ] || return 0
  local signed=(git -C "$SRC" -c gpg.format=ssh -c "gpg.ssh.allowedSignersFile=$SIGNERS" -c gpg.minTrustLevel=fully)
  "${signed[@]}" verify-tag "$1" 2>/dev/null || "${signed[@]}" verify-commit "$2" 2>/dev/null
}

compose() {
  docker compose --project-directory "$SRC/infra/single" --env-file "$ENV_FILE" \
    -f "$SRC/infra/single/compose.yaml" "$@"
}

app_container() {
  docker ps -q --filter label=com.docker.compose.project=platform \
    --filter label=com.docker.compose.service=platform | head -n 1
}

# Een volledige kopie van platform.db (ook de gezichten): via de draaiende app met
# sqlite3.backup (klopt ook terwijl er geschreven wordt). Draait de app niet, dan een gewone kopie,
# met de -wal erbij: na een crash staan de laatste wijzigingen alleen daar.
backup_db() {
  local dest=$1 cid
  [ -f "$DATA_ROOT/platform.db" ] || { zeg "Geen platform.db in $DATA_ROOT" "No platform.db in $DATA_ROOT"; return 1; }
  cid=$(app_container)
  if [ -n "$cid" ]; then
    docker exec -i "$cid" python -I -c '
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
ok = dst.execute("PRAGMA quick_check").fetchone()[0]
dst.close()
sys.exit(0 if ok == "ok" else 1)
' /data/platform.db "/data/backup/$(basename "$dest")/platform.db" </dev/null
  else
    as_app cp -p "$DATA_ROOT/platform.db" "$dest/platform.db"
    if as_app test -s "$DATA_ROOT/platform.db-wal"; then
      as_app cp -p "$DATA_ROOT/platform.db-wal" "$dest/platform.db-wal"
    fi
  fi
  as_app test -s "$dest/platform.db"
}

# restore <map van root> <map in data>: .env uit de map van root, de database als de app-gebruiker
restore() {
  local rb=$1 b=$2
  compose stop -t 60 platform </dev/null || true
  cp -p "$rb/env" "$ENV_FILE"
  # shellcheck disable=SC2016 # $1 en $2 zijn van de shell van as_app
  as_app sh -c '
    [ -f "$1/platform.db" ] || exit 0
    umask 077
    cp "$1/platform.db" "$2/.platform.db.terug" &&
      rm -f "$2/platform.db-wal" "$2/platform.db-shm" "$2/platform.db-journal" &&
      mv -f "$2/.platform.db.terug" "$2/platform.db" || exit 1
    [ ! -f "$1/platform.db-wal" ] || cp "$1/platform.db-wal" "$2/platform.db-wal"' restore "$b" "$DATA_ROOT"
}

# De nieuwste $KEEP back-ups van de zelfupdate blijven (in de map van root en in data)
opruimen() {
  local oud
  find "$PLATFORM_ROOT/backup" -mindepth 1 -maxdepth 1 -type d -name 'zelfupdate-*' -printf '%f\n' 2>/dev/null |
    sort -r | tail -n +$((KEEP + 1)) | while read -r oud; do rm -rf -- "${PLATFORM_ROOT:?}/backup/$oud"; done
  # shellcheck disable=SC2016 # $1 en $2 zijn van de shell van as_app
  as_app sh -c '
    find "$1" -mindepth 1 -maxdepth 1 -type d -name "zelfupdate-*" -printf "%f\n" 2>/dev/null |
      sort -r | tail -n +"$2" | while read -r oud; do rm -rf -- "$1/$oud"; done' opruimen \
    "$DATA_ROOT/backup" $((KEEP + 1))
}

main() {
  local req origin new tmp_new tmp_old b rb t rc=0
  taal
  DATA_ROOT=$(env_value DATA_ROOT)
  [ -n "$DATA_ROOT" ] || { zeg "Geen DATA_ROOT in $ENV_FILE" "No DATA_ROOT in $ENV_FILE"; exit 1; }
  U=$DATA_ROOT/updates
  req=$U/aanvraag.json
  exec 9>"$PLATFORM_ROOT/.zelfupdate.lock"
  flock -n 9 || exit 0
  if [ "$(id -u)" = 0 ] && ! command -v setpriv >/dev/null; then
    echo "zelfupdate: setpriv ontbreekt (util-linux); niets gedaan" >&2
    exit 1
  fi
  as_app test -f "$req" || exit 0
  TAG=$(as_app cat "$req" | sed -n 's/.*"tag"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
  as_app rm -f -- "$req"
  BEGIN=$(now) OLD="" STAP=voorbereiden KLAAR=""
  # Het log in de map van root; status() zet een kopie in <data>/updates (als de app-gebruiker)
  exec >"$LOG" 2>&1
  # Stopt het script zonder eindstatus (een fout die set -e afbreekt, systemd die stopt), dan
  # "mislukt" bij de stap van dat moment: anders bleef de status op "bezig" staan en weigerde de
  # app elke nieuwe update. Een signaal wordt een exit, zodat ook dan deze trap loopt.
  trap 'rc=$?; rm -f "${tmp_new:-}" "${tmp_old:-}"; [ -n "$KLAAR" ] || status mislukt "$STAP"; exit $rc' EXIT
  trap 'exit 143' TERM INT HUP
  if ! [[ $TAG =~ $TAG_RE ]]; then
    TAG=""
    zeg "Ongeldige tag in de aanvraag." "Invalid tag in the request."
    status afgebroken voorbereiden
    exit 1
  fi

  stap "Voorbereiden: $TAG" "Preparing: $TAG"
  status bezig voorbereiden
  OLD=$(git -C "$SRC" rev-parse HEAD)
  origin=$(git -C "$SRC" remote get-url origin)
  zeg "Nu: $OLD, bron: $origin" "Now: $OLD, source: $origin"
  if ! git -C "$SRC" fetch -q --force --tags origin ||
    ! new=$(git -C "$SRC" rev-parse --verify -q "refs/tags/$TAG^{commit}"); then
    zeg "Tag $TAG niet gevonden bij $origin. Er is niets veranderd." "Tag $TAG not found at $origin. Nothing has changed."
    status afgebroken voorbereiden
    exit 1
  fi
  if [ "$new" = "$OLD" ]; then
    zeg "Deze installatie staat al op $TAG." "This installation is already on $TAG."
    status gelukt controle
    exit 0
  fi
  if ! git -C "$SRC" merge-base --is-ancestor "$OLD" "$new"; then
    zeg "$TAG bouwt niet verder op de versie van nu: een oudere of andere versie. Er is niets veranderd; kan het echt niet anders, gebruik dan install.sh met PLATFORM_SRC_REF." "$TAG does not build on the current version: it is an older or a different one. Nothing has changed; if you really need it, use install.sh with PLATFORM_SRC_REF."
    status afgebroken voorbereiden
    exit 1
  fi
  if ! getekend "$TAG" "$new"; then
    zeg "$TAG is niet ondertekend met een sleutel uit $SIGNERS. Er is niets veranderd." "$TAG is not signed with a key from $SIGNERS. Nothing has changed."
    status afgebroken voorbereiden
    exit 1
  fi
  tmp_new=$(mktemp) tmp_old=$(mktemp)
  git -C "$SRC" show "$new:infra/single/install.sh" >"$tmp_new"
  git -C "$SRC" show "$OLD:infra/single/install.sh" >"$tmp_old"

  stap "Back-up" "Backup"
  status bezig backup
  t=zelfupdate-$(date -u +%Y%m%dT%H%M%SZ)
  rb=$PLATFORM_ROOT/backup/$t b=$DATA_ROOT/backup/$t
  install -d -m 700 "$PLATFORM_ROOT/backup" "$rb"
  cp -p "$ENV_FILE" "$rb/env"
  printf '%s\n' "$OLD" >"$rb/commit"
  if ! as_app sh -c 'umask 077; mkdir -p "$1" && mkdir "$2"' backup "$DATA_ROOT/backup" "$b" ||
    ! backup_db "$b"; then
    zeg "De back-up van de database lukte niet. Er is niets veranderd." "The database backup failed. Nothing has changed."
    as_app rm -rf -- "$b" || true
    rm -rf -- "$rb"
    status afgebroken backup
    exit 1
  fi
  zeg "Back-up in $rb en $b" "Backup in $rb and $b"

  stap "Bijwerken naar $TAG ($new)" "Updating to $TAG ($new)"
  status bezig bijwerken
  PLATFORM_REPO=$origin PLATFORM_SRC_REF=$new PLATFORM_ROOT=$PLATFORM_ROOT bash "$tmp_new" </dev/null || rc=$?

  # 3: de app draait, maar een extra dienst (mediaworker, office, …) startte niet; install.sh
  # zegt welke. Dat is geen reden om terug te rollen: de vorige versie had hetzelfde probleem.
  if [ "$rc" = 3 ]; then
    zeg "Let op: install.sh van $TAG meldt een dienst die niet startte (zie hierboven)." "Note: install.sh of $TAG reports a service that did not start (see above)."
    rc=0
  fi
  if [ "$rc" = 0 ]; then
    stap "Controle" "Check"
    status bezig controle
    if health && [ "$(git -C "$SRC" rev-parse HEAD)" = "$new" ]; then
      zeg "Gelukt: $TAG draait." "Done: $TAG is running."
      status gelukt controle
      opruimen
      exit 0
    fi
    zeg "De controle na het bijwerken faalde." "The check after updating failed."
  else
    zeg "install.sh van $TAG stopte met code $rc." "install.sh of $TAG stopped with code $rc."
  fi

  stap "Terugrollen naar $OLD" "Rolling back to $OLD"
  status bezig terugrollen
  restore "$rb" "$b"
  if PLATFORM_REPO=$origin PLATFORM_SRC_REF=$OLD PLATFORM_ROOT=$PLATFORM_ROOT bash "$tmp_old" </dev/null && health; then
    zeg "De vorige versie draait weer, met de database en .env van vóór de update." "The previous version runs again, with the database and .env from before the update."
    status teruggerold terugrollen
    exit 1
  fi
  zeg "Terugrollen lukte niet. Back-up: $rb (env, commit) en $b (platform.db)." "Rolling back failed. Backup: $rb (env, commit) and $b (platform.db)."
  status mislukt terugrollen
  exit 1
}

# Alles in main en pas daarna uitvoeren: bash leest dit bestand dan in één keer, ook als
# install.sh het tijdens de update vervangt.
main "$@"
