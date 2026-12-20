#!/usr/bin/env bash
# Lekscan: geen geheimen, interne IP-adressen of hostnamen van het eigen netwerk in dit (publieke)
# repo. Draait in CI op elke PR en push (job "Lekscan") en lokaal:
#
#   tools/lekscan.sh                # gitleaks + het patroon
#   GITLEAKS=uit tools/lekscan.sh   # zonder gitleaks (geen download)
#
# Scant de bestanden die git kent (ook nieuwe, niet genegeerde). Elke regel in .lekscan-allow is
# een regex (GEEN commentaar) tegen "pad:regel:inhoud"; een treffer die er een raakt, telt niet.
# Gebruik in voorbeelden en tests 192.168.0.x/192.168.1.x, 10.0.0.x en example.com.
# LEKSCAN_EXTRA (CI: repo-variabele) voegt eigen woorden toe die zelf niet in het repo mogen staan.
set -euo pipefail

top=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d /tmp/lekscan.XXXXXX)
trap 'rm -rf "$work"' EXIT
PAT='(^|[^0-9])(10\.[0-9]{1,3}|192\.168|172\.(1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}|jbogaert\.be|Jonasz1996'
[ -z "${LEKSCAN_EXTRA:-}" ] || PAT="$PAT|$LEKSCAN_EXTRA"
GL=8.28.0

cd "$top"
git ls-files -co --exclude-standard -z | grep -zvxF .lekscan-allow >"$work/files"

if [ "${GITLEAKS:-aan}" != uit ]; then
  curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GL}/gitleaks_${GL}_linux_x64.tar.gz" \
    | tar xz -C "$work" gitleaks
  mkdir "$work/tree"
  tar -c --null -T "$work/files" | tar -x -C "$work/tree"
  "$work/gitleaks" dir "$work/tree" --config "$top/.gitleaks.toml" --redact --no-banner --exit-code 1 \
    || { echo "FOUT: gitleaks vond mogelijke geheimen" >&2; exit 1; }
fi

xargs -0 grep -nIE "$PAT" <"$work/files" >"$work/hits.txt" || true
rc=0
grep -vEf .lekscan-allow "$work/hits.txt" >"$work/hits2.txt" || rc=$?
[ "$rc" -le 1 ] || { echo "FOUT: .lekscan-allow bevat een ongeldige regex" >&2; exit 1; }
if [ -s "$work/hits2.txt" ]; then
  echo "FOUT: interne IP's/hostnamen ($(wc -l <"$work/hits2.txt") regels):" >&2
  head -50 "$work/hits2.txt" >&2
  exit 1
fi
echo "Lekscan schoon ($(tr -cd '\0' <"$work/files" | wc -c) bestanden)"
