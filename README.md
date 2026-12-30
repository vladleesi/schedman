<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.webp">
    <img src="docs/images/hero-light.webp" width="900" alt="Schedmen. Write a post once. It goes out by itself, on time. A red alarm clock with a moustache runs with a letter in its hand.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/vladleesi/schedman/releases/latest"><img src="https://img.shields.io/github/v/release/vladleesi/schedman?style=flat-square&label=release&color=6D3DF2&labelColor=1A1424" alt="Newest release"></a>
  <a href="https://github.com/vladleesi/schedman/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/vladleesi/schedman/release.yml?branch=main&style=flat-square&label=checks&labelColor=1A1424" alt="Checks on the main branch"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-AGPL--3.0-FF6B4A?style=flat-square&labelColor=1A1424" alt="Licence: AGPL-3.0"></a>
</p>

Schedmen plans your posts for **X, Bluesky, Threads and LinkedIn** and runs on your own computer or server. One person owns it. No company in between sees your posts or your passwords.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/write-dark.webp">
    <img src="docs/images/write-light.webp" width="900" alt="The page for a new post in three steps: write it, check how it looks on each network, choose when it goes out.">
  </picture>
</p>

## What it does

Write, check, choose a time. Then you can close the browser: Schedmen sends the post itself, as long as the computer it runs on is on.

<table>
  <tr>
    <td width="50%" valign="top">
      <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/drafts-dark.webp"><img src="docs/images/drafts-light.webp" width="224" alt=""></picture>
      <br><b>Write once</b><br>One text for all, or a different one for each network. You see how it will look.
    </td>
    <td width="50%" valign="top">
      <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/next-dark.webp"><img src="docs/images/next-light.webp" width="224" alt=""></picture>
      <br><b>It goes by itself</b><br>Pick a time, or a time for each network. Move, pause or cancel until it leaves.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/check-dark.webp"><img src="docs/images/check-light.webp" width="224" alt=""></picture>
      <br><b>No posting twice</b><br>When a network doesn't answer, Schedmen asks you to look. It never guesses.
    </td>
    <td width="50%" valign="top">
      <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/prices-dark.webp"><img src="docs/images/prices-light.webp" width="224" alt=""></picture>
      <br><b>You set the limit</b><br>X charges for each post. You see the price first, and posting to X stops at your limit.
    </td>
  </tr>
</table>

## Start

You need [Docker](https://docs.docker.com/get-started/get-docker/). In a terminal:

```sh
git clone --branch v0.1.0 https://github.com/vladleesi/schedman.git
cd schedman
docker compose up -d --build
docker compose logs schedmen
```

Open exactly [http://127.0.0.1:8787](http://127.0.0.1:8787) and type the setup code from the last command. It works once, and nobody can sign up after you.

Then **copy the master key to a safe place**, apart from your backups. A backup without it still has your posts, but every account must be linked again.

```sh
docker compose cp schedmen:/key/master.key ./master.key
```

<details>
<summary><b>Without Docker</b>, with Python 3.14</summary>

Linux and macOS:

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m schedmen serve
```

Windows, in PowerShell:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m schedmen serve
```

The master key is `data/schedmen/master.key`.

</details>

<details>
<summary><b>Just try it</b>, without posting anything</summary>

Practice mode uses made-up accounts and contacts no network. It needs its own data folder.

```sh
SCHEDMEN_PRACTICE=1 SCHEDMEN_DATA=data/practice .venv/bin/python -m schedmen serve
```

```powershell
$env:SCHEDMEN_PRACTICE="1"; $env:SCHEDMEN_DATA="data/practice"; .\.venv\Scripts\python.exe -m schedmen serve
```

</details>

## Good to know

- **It has to be on when a post is due.** A laptop that sleeps misses posts. For real work use an always-on computer or a [small server](docs/operations.md).
- **Bluesky takes minutes** to link, with an app password. X, Threads and LinkedIn need you to register your own app with them once. Settings, Network setup has the steps.
- **X costs about $0.015 a post**, or $0.20 with a link. You pay X, not us.
- **This is an early version.** Only a text post to Bluesky was tried with a real account. Send something harmless to each network first. [What was tested, and what wasn't](docs/verification.md).

## Roadmap

| When | Network | Good to know |
| --- | --- | --- |
| **Now** | X, Bluesky, Threads, LinkedIn | Only Bluesky was tried with a real account so far |
| **Next** | Mastodon | Works with any server, no company has to approve it |
| **Later** | Facebook Pages, Instagram | An app registered with Meta. Instagram only lets professional accounts post this way |
| **Later** | Reddit | Its own title and community for each post |

There are no dates yet. Miss a network? [Open an issue](https://github.com/vladleesi/schedman/issues).

## More

- [Running it](docs/operations.md): on a server with https, settings, backups, updates and problems
- [Decisions](docs/design.md): how it is built, how it protects your accounts, and why
- [Changes](CHANGELOG.md): what is new in each version
- [Contributing](CONTRIBUTING.md): how to run the checks and send a change
- [Security](SECURITY.md): how to report a problem privately

## Licence

[GNU AGPL, version 3](LICENSE). Use it for anything, also at work. If you change it and let others use it over a network, give them your changed code too. The fonts have [their own licence](schedmen/static/fonts).

X, Bluesky, Threads and LinkedIn belong to their owners. Schedmen isn't made or approved by them.
