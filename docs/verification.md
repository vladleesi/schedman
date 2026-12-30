# What was tested

For version 0.1.0, December 29, 2026. The same checks run on GitHub for every pull request, and again on `main` before a release. No automatic test contacts a real network. By hand, one post went to Bluesky, and Bluesky confirmed it.

## Automatic checks

| Check | What it covers |
| --- | --- |
| Python tests on Linux, Windows and macOS | Every state a post can be in, crashes and silence while sending, two workers at once, wrong clocks, spending limit, sign-in limits, requests from other websites, linking, renewal, files, backup, restore, lost keys, deletion |
| Browser tests in Chrome, Firefox and Safari's engine | Setting up, linking, writing, planning, undoing, editing, problems, settings. Every screen at 1440, 390 and 320 pixels, light and dark, with no sideways scrolling, no broken picture, no errors in the console and no accessibility problem that axe finds (WCAG 2.2 A and AA). Nothing sticks out of its place at 11 widths from 320 to 1700 pixels |
| Reading and moving around | Every main screen with text twice as large, in Chrome. Signing in and answering a question with the keyboard alone, in Chrome and Firefox |
| Page weight, in Chrome | A first visit on a phone-sized screen stays under a limit for scripts, styles, fonts, drawings and requests. The page doesn't jump, and the main content shows within 2.5 seconds |
| Speed | The limits in the table below, with 5,500 posts |
| Docker image | Built and used behind the supplied proxy with https: certificate, security headers, setup, no root, memory limit, backup, stop and restore |
| Linux service | The steps for a server without Docker, as written in [Running Schedmen](operations.md) |
| Security scans | Unsafe patterns in the code, mistakes in the workflows, secrets in any commit, and known vulnerabilities in packages and in the image. |
| CodeQL | GitHub's search for security mistakes in the Python, the JavaScript and the workflows. GitHub runs it apart from the checks above, once `main` has the code. Before 0.1.0 it ran on a computer |
| Character counts | The page and the server count the same examples the same way |

The browser tests need a computer that isn't busy. With four at a time on a busy one, some ran out of time before the program had started.

To show that the tests can fail, 37 mistakes were put into copies of the code one at a time, such as sending again after silence or accepting a request from another site. The tests noticed each one.

## Security

A separate review tried to break in and found no way around sign-in, no way to run code in the page and no leak of secrets. It found ten weaknesses that could stop posting, lose data or lock the owner out. All are fixed and have a test, except these two, which were measured instead:

- 600 unfinished requests through the supplied proxy settings, with Caddy 2.11.9: other visitors still got an answer in under 0.05 seconds.
- The largest pictures need at most 362 MB of memory in total.

Known problems in packages: Pillow 13.0.0 has one advisory, [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9), of moderate severity. It is about `ImageMath`, which Schedmen doesn't use, and a check stops anyone from adding it. The repair comes with Pillow 13.1.0, planned for January 2, 2027. The owner accepted the advisory until January 9, 2027. After that day the check fails until Pillow is updated.

## Speed

With 5,000 old posts, 500 planned ones and 20 accounts, on a desktop computer. Run `python -m tests.benchmark` for your own.

| Measured | Result | Goal |
| --- | --- | --- |
| Slowest page data, 95 of 100 times | 101 ms | 300 ms |
| 60 posts due at the same second, 95 of 100 | 0.32 s late | 5 s |
| The same, 99 of 100 | 0.42 s late | 30 s |
| Posts sent early | none | none |
| Memory with nothing to do | 95 MB | |

A first visit to Today loads about 88 KB in 19 requests, more than half of it fonts. On a phone-sized screen with a processor slowed 4 times and a slow mobile connection, the main content showed after 1.7 to 3.2 seconds, depending on how slow the connection was set. A server with one processor will be slower than this computer.

Chrome's Lighthouse gave 100 of 100 for accessibility on the sign-in page, Today, Calendar, Write and Settings, on phone and computer, and 96 to 100 for best practices. Its search score is low because the pages ask search engines to stay away.

## Not tested

- **Posting to X, Threads and LinkedIn, and pictures or video on Bluesky.** It needs accounts and app codes that only the owner can give. Post something harmless to each network first, and compare the time and the text.
- **A public address.** The certificate in the tests comes from the proxy itself, not from the internet.
- **Real phones, Safari itself and screen readers.** Only simulated screen sizes and Safari's engine.
- **A computer that goes to sleep** in the middle of sending.
- **Weeks of running.**
