# Contributing

Bug reports and ideas are welcome in [issues](https://github.com/vladleesi/schedman/issues). For anything about security, see [SECURITY.md](SECURITY.md) first. Before a larger change, open an issue, because some choices are deliberate and written down in [Decisions](docs/design.md).

## Where things are

| Where | What |
| --- | --- |
| `schedmen/web.py` | Every address, and the checks in front of them |
| `schedmen/posts.py` | Drafts, planning, editing and what can be done with a post |
| `schedmen/worker.py` | The only place that sends. States, retries and recovery |
| `schedmen/networks.py`, `link.py` | What each network wants, sign-in and renewal |
| `schedmen/store.py`, `schema.sql` | SQLite, sealing and the key |
| `schedmen/static/` | The pages. Plain ES modules, no build step |

## Your change

1. Branch from `main` and open a pull request. `main` only takes changes that way.
2. Add a test that fails without your change.
3. Run the checks for what you touched:

   ```sh
   python -m pip install --only-binary=:all: -r requirements.txt -r tests/requirements.txt
   python -m unittest discover -s tests -t .
   ruff check schedmen tests .github
   python -m tests.benchmark
   cd tests/browser
   npm ci --ignore-scripts
   npx --no-install playwright test
   ```

   The browser tests need Node 22 or newer and Chrome. Set `BROWSER_CHANNEL=msedge` for Edge. For Firefox or Safari's engine, run `npx --no-install playwright install firefox webkit` once and set `BROWSER=firefox` or `BROWSER=webkit`.

4. Use made-up names and accounts. No test may contact a real network.

GitHub runs all of this again, with a Docker image, a Linux service and scans for secrets and known vulnerabilities.

## Packages

`requirements.in` lists what Schedmen uses directly. The command at its top makes `requirements.txt`, with every package and its fingerprint. A new package needs a good reason.

Renovate lists new versions and known vulnerabilities in the Dependency Dashboard issue. It opens no pull requests by itself.

## Releases

Changes for a release gather on a branch such as `release/0.2.0`. It sets the version in `schedmen/__init__.py` and adds a dated entry to `CHANGELOG.md`. After the merge into `main`, GitHub checks that commit again, tags it and publishes the release.

## Licence of your change

Schedmen is under the [GNU AGPL, version 3](LICENSE). By sending a change you confirm that you may give it, that it can be used under that licence, and that the owner of Schedmen may also offer it under other terms, including paid ones. You keep the copyright to your work.
