#!/usr/bin/env bash
# Follows "On a server without Docker" in docs/operations.md on a throwaway machine. It changes system folders and
# users, so it only runs in CI.
set -euo pipefail
if [ "${CI:-}" != true ]; then echo "Only for CI. It installs a system service." >&2; exit 1; fi
cd "$(dirname "$0")/.."
finish() { if [ "$1" -ne 0 ]; then sudo journalctl -u schedmen -n 60 --no-pager; fi; }
trap 'finish $?' EXIT

python=$(python -c 'import sys; print(sys.executable)')
sudo install -d /opt/schedmen
sudo cp -r schedmen deploy requirements.txt /opt/schedmen
cd /opt/schedmen
sudo useradd --system --home-dir /var/lib/schedmen --shell /usr/sbin/nologin schedmen
sudo "$python" -m venv .venv
sudo .venv/bin/python -m pip install --quiet --disable-pip-version-check --only-binary=:all: -r requirements.txt
sudo install -d -m 700 -o schedmen -g schedmen /etc/schedmen /var/lib/schedmen /var/backups/schedmen
sudo install -m 644 deploy/schedmen.env.example /etc/schedmen/schedmen.env
# shellcheck disable=SC2046 # Each line of the file is one setting.
as_owner() { sudo -u schedmen env $(sudo grep -v '^#' /etc/schedmen/schedmen.env | xargs) SCHEDMEN_DATA=/var/lib/schedmen .venv/bin/python -m schedmen "$@"; }
as_owner check
sudo test -s /etc/schedmen/master.key
echo "- the check makes the master key where the service looks for it"
sudo install -m 644 deploy/schedmen.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now schedmen

for _ in $(seq 30); do if curl --silent --fail http://127.0.0.1:8787/health; then break; fi; sleep 1; done
curl --silent --fail http://127.0.0.1:8787/health > /dev/null
echo "- the service answers"
sudo journalctl -u schedmen --no-pager | grep 'Setup code:' > /dev/null
as_owner backup
sudo sh -c 'ls /var/backups/schedmen/schedmen-*.sqlite' > /dev/null
echo "- a backup lands in the backup folder"
sudo systemctl restart schedmen
sleep 3
curl --silent --fail --retry 10 --retry-all-errors --retry-delay 1 http://127.0.0.1:8787/health > /dev/null
systemctl is-active schedmen
systemctl show schedmen -p NRestarts | grep --quiet '=0$'
echo "- it survives a restart"
