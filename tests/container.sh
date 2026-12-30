#!/usr/bin/env bash
# Builds the image, runs it behind the supplied proxy with https, and uses it the way an owner would.
# Everything lives in its own Compose project and is removed at the end. Needs ports 80, 443 and 8787.
set -euo pipefail
cd "$(dirname "$0")/.."
export SCHEDMEN_ORIGIN=https://localhost SCHEDMEN_BEHIND_PROXY=1 SCHEDMEN_PRACTICE=1
work=$(mktemp -d)
compose() { docker compose --project-name schedmen-test --profile public "$@"; }
finish() {
  code=$?
  if [ "$code" -ne 0 ]; then compose logs --tail 80 || true; fi
  compose down --volumes --timeout 95 >/dev/null 2>&1 || true
  rm -rf "$work"
  exit "$code"
}
trap finish EXIT
say() { echo "- $*"; }

compose up --detach --build --wait --wait-timeout 180
say "image built, app and proxy are up"

for _ in $(seq 30); do
  if compose exec -T proxy cat /data/caddy/pki/authorities/local/root.crt > "$work/root.crt" 2>/dev/null; then break; fi
  sleep 1
done
# The certificate is really checked, against the proxy's own authority.
site() { curl --silent --show-error --max-time 20 --cacert "$work/root.crt" --cookie "$work/jar" --cookie-jar "$work/jar" "$@"; }
site --fail --retry 10 --retry-all-errors --retry-delay 1 https://localhost/health > /dev/null
say "https answers with a valid certificate"

site --dump-header "$work/head" --output "$work/page" https://localhost/
for header in "strict-transport-security: max-age=31536000" "content-security-policy: default-src 'none'" \
  "x-content-type-options: nosniff" "x-frame-options: DENY" "referrer-policy: no-referrer"; do
  grep --quiet --ignore-case --fixed-strings "$header" "$work/head" || { echo "Missing: $header"; cat "$work/head"; exit 1; }
done
say "security headers reach the visitor"

code=$(compose logs schedmen | sed -n 's/.*Setup code: \([^ ]*\).*/\1/p' | tail -n 1)
test -n "$code"
setup() { site --output "$work/answer" --write-out '%{http_code}' -H "Origin: $1" -H 'X-Schedmen: 1' --json "{\"code\":\"$code\",\"email\":\"me@example.com\",\"password\":\"three random words\",\"zone\":\"UTC\"}" https://localhost/api/setup; }
test "$(setup https://evil.example)" = 403
test "$(setup https://localhost)" = 200
grep --quiet '__Host-schedmen' "$work/jar"
site --fail https://localhost/api/me > /dev/null
say "another website is refused, the owner gets in"

test "$(compose exec -T schedmen id -u)" = 10001
if compose exec -T schedmen touch /app/x 2>/dev/null; then echo "The app can change its own files"; exit 1; fi
limit=$(compose exec -T schedmen cat /sys/fs/cgroup/memory.max)
test "$limit" = $((768 * 1024 * 1024))
say "runs without root, can't change itself, memory limit is on"

compose exec -T schedmen python -m schedmen check
compose exec -T schedmen python -m schedmen backup
file=$(compose exec -T schedmen sh -c 'ls /backups/schedmen-*.sqlite | tail -n 1')
started=$SECONDS
compose stop --timeout 90 schedmen
test $((SECONDS - started)) -lt 30
compose run --rm -T schedmen restore "$file"
compose up --detach --wait --wait-timeout 60
site --fail --retry 10 --retry-all-errors --retry-delay 1 https://localhost/health > /dev/null
test "$(site --output /dev/null --write-out '%{http_code}' https://localhost/api/me)" = 401
say "stops quickly, a backup comes back, and old sign-ins don't"
