#!/usr/bin/env bash
# Leak scan: no secrets, internal IP addresses or hostnames of the home network in this (public)
# repo. Runs in CI on every PR and push (job "Lekscan") and locally:
#
#   tools/lekscan.sh                # gitleaks + the pattern
#   GITLEAKS=uit tools/lekscan.sh   # without gitleaks (no download)
#
# Scans the files git knows (also new, not ignored ones). Every line in .lekscan-allow is a regex
# (NO comments) matched against "path:line:content"; a hit that matches one does not count.
# Use 192.168.0.x/192.168.1.x, 10.0.0.x and example.com in examples and tests.
# LEKSCAN_EXTRA (CI: repo variable) adds words of your own that may not be in the repo themselves.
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
    || { echo "ERROR: gitleaks found possible secrets" >&2; exit 1; }
fi

xargs -0 grep -nIE "$PAT" <"$work/files" >"$work/hits.txt" || true
rc=0
grep -vEf .lekscan-allow "$work/hits.txt" >"$work/hits2.txt" || rc=$?
[ "$rc" -le 1 ] || { echo "ERROR: .lekscan-allow contains an invalid regex" >&2; exit 1; }
if [ -s "$work/hits2.txt" ]; then
  echo "ERROR: internal IPs/hostnames ($(wc -l <"$work/hits2.txt") lines):" >&2
  head -50 "$work/hits2.txt" >&2
  exit 1
fi
echo "Leak scan clean ($(tr -cd '\0' <"$work/files" | wc -c) files)"
