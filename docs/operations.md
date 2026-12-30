# Running Schedmen

For your own computer, the [README](../README.md) is enough. This page is for a server, backups and problems.

## What you need

One small always-on Linux server: 1 processor, 1 GB of memory, 25 GB of disk. DigitalOcean lists one for [$6 a month](https://www.digitalocean.com/pricing/droplets). You also need a domain name that points to it, with ports 80 and 443 open. Keep 8787 closed. X charges separately for each post, see [the prices](https://docs.x.com/x-api/getting-started/pricing).

Pictures and videos stay on disk while a draft or post uses them, and once more in the backups. Schedmen warns when space runs low.

## On a server with Docker

1. Get the newest [release](https://github.com/vladleesi/schedman/releases/latest) onto the server and create a file named `.env` next to `compose.yaml`:

   ```sh
   SCHEDMEN_ORIGIN=https://social.example.org
   SCHEDMEN_BEHIND_PROXY=1
   ```

2. Start it. Caddy gets the certificate by itself.

   ```sh
   docker compose --profile public up -d --build
   docker compose logs schedmen
   ```

3. Open your address and type the setup code from the log.
4. Copy the master key somewhere safe:

   ```sh
   docker compose cp schedmen:/key/master.key ./master.key
   ```

## On a server without Docker

You need Python 3.14 and [Caddy](https://caddyserver.com/docs/install). Copy the project to `/opt/schedmen`, owned by your administrator. Leave out `data/`.

```sh
cd /opt/schedmen
sudo useradd --system --home-dir /var/lib/schedmen --shell /usr/sbin/nologin schedmen
sudo python3.14 -m venv .venv
sudo .venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
sudo install -d -m 700 -o schedmen -g schedmen /etc/schedmen /var/lib/schedmen /var/backups/schedmen
sudo install -m 644 deploy/schedmen.env.example /etc/schedmen/schedmen.env
sudoedit /etc/schedmen/schedmen.env
sudo -u schedmen env $(sudo grep -v '^#' /etc/schedmen/schedmen.env | xargs) SCHEDMEN_DATA=/var/lib/schedmen .venv/bin/python -m schedmen check
sudo install -m 644 deploy/schedmen.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now schedmen
sudo journalctl -u schedmen -n 20
```

The `check` step also makes the master key, because the service itself can't write to `/etc`.

For Caddy, copy [the Caddyfile](../deploy/Caddyfile) to `/etc/caddy/Caddyfile` and replace `{$SCHEDMEN_ORIGIN}` with your address. Then:

```sh
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

If you use another proxy, it must overwrite `X-Forwarded-For`, keep the `Host` header, limit slow requests and keep addresses out of its log. They can hold sign-in codes.

## Settings

Nothing here is needed on your own computer. A name with a typo stops the start.

| Setting | Meaning | Unless you change it |
| --- | --- | --- |
| `SCHEDMEN_ORIGIN` | The exact address you open | `http://127.0.0.1:8787` |
| `SCHEDMEN_BEHIND_PROXY` | `1` when a proxy sits in front. Needed for https | `0` |
| `SCHEDMEN_DATA` | Folder for posts and files | `data/schedmen` |
| `SCHEDMEN_KEY_FILE` | The master key | `master.key` in the data folder |
| `SCHEDMEN_BACKUPS` | Folder for backups | `backups` in the data folder |
| `SCHEDMEN_BACKUPS_KEEP` | How many to keep, `0` keeps all | `7` |
| `SCHEDMEN_BACKUP_HOUR` | Hour of the nightly backup, on the server's clock | `3` |
| `SCHEDMEN_MAX_UPLOAD_MB` | Largest file | `200` |
| `SCHEDMEN_HOST`, `SCHEDMEN_PORT` | Where it listens | `127.0.0.1`, `8787` |
| `SCHEDMEN_PRACTICE` | `1` for made-up accounts that contact nobody | `0` |
| `SCHEDMEN_LINKEDIN_VERSION` | LinkedIn's API version. Each one ends after about a year | `202611` |

## Linking networks

Settings, Network setup has the steps and the address to copy for each network. The return address is always your own address plus `/link/x`, `/link/threads` or `/link/linkedin`.

| Network | Where | Good to know |
| --- | --- | --- |
| X | [Developer console](https://console.x.com) | Buy credits and set a spending limit there as well. |
| Bluesky | An app password, made in Bluesky's settings | Leave access to direct messages off. Video needs a confirmed email. |
| Threads | [Meta's developer page](https://developers.facebook.com/apps) | Add yourself as a tester and accept the invitation in Threads. Pictures need a public https address. |
| LinkedIn | [LinkedIn's developer page](https://www.linkedin.com/developers/apps) | Add "Share on LinkedIn" and "Sign In with LinkedIn using OpenID Connect". |

## Backups

One is made every night, and an update appears in Schedmen when that fails. It holds posts, history, pictures, and network access in sealed form. **It doesn't hold the master key**, so keep a copy of the key somewhere else.

A backup on the same disk is lost with the disk. Copy the backup folder to another place every day, for example with [restic](https://restic.readthedocs.io/).

To make one now:

```sh
python -m schedmen backup
```

With Docker, put `docker compose exec schedmen` in front. With systemd, use the long line from the install steps, with `backup` in place of `check`.

### Bringing one back

Stop Schedmen first. Two copies must never run from the same backup, or posts could go out twice.

```sh
docker compose stop schedmen
docker compose run --rm schedmen restore /backups/schedmen-20261231-030000.sqlite
docker compose --profile public up -d
```

Leave out `--profile public` on your own computer. With systemd, stop the service, use the long line from the install steps with `restore` and the file, and start it again.

Afterwards posting is off. Anything that was due since the backup says "Please check", because it may already be online. Look at those posts, then turn posting on. The replaced database stays next to the new one as `before-restore-….sqlite`.

On a new server, put the master key in place before you restore. With Docker:

```sh
docker compose run --rm -T --entrypoint sh schedmen -c 'umask 077; cat > /key/master.key' < master.key
```

## Other commands

| Command | What it does |
| --- | --- |
| `check` | Checks the settings, the key and the database |
| `reset-password` | Sets a new password and signs out every device |
| `new-key` | For a lost master key. Posts stay, and every account must be linked again |

Stop Schedmen before `new-key`. The others also work while it runs. With Docker, put `docker compose exec schedmen python -m schedmen` in front, and for `new-key` `docker compose run --rm schedmen`.

## Updating

1. Make a backup and copy it away.
2. Read [what changed](../CHANGELOG.md), then replace the project files with the new release, but not `data/` or `.env`.
3. Docker: `docker compose --profile public up -d --build`. Without Docker: install `requirements.txt` again and restart the service.

A post that is being sent gets up to 90 seconds to finish.

## When something is wrong

- **Is it running?** `/health` answers 200 while the part that sends is alive, and 503 when it has stopped. Watch it from another place, because Schedmen can't tell you that it is off. It doesn't show whether you paused posting.
- **"Open Schedmen at its own address"** means the address in the browser differs from `SCHEDMEN_ORIGIN`. `localhost` and `127.0.0.1` are different addresses.
- **"This computer's clock is … slow"** can stop posting until the time is right. Turn on time sync (`timedatectl set-ntp true`).
- **"Another Schedmen is running"** means a second copy uses the same folder. Stop the one you don't want.
- **Too many tries** lasts 15 minutes. A device you signed in with before keeps its own tries.
- **Someone got in?** Take away access on each network's own site, make new app codes there, run `reset-password`, then rebuild the server.
