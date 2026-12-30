# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0.0, a new minor version may change settings or stored data, and its entry says what to do.

## 0.1.0, December 29, 2026

The first release.

- **Write once, post to four networks.** Schedmen posts to X, Bluesky, Threads and LinkedIn. Each network can have its own text, pictures and time, and you see how the post will look before it goes out.
- **It tells you the truth about every post.** A post is planned, sent, stopped or waiting for you. When a network doesn't answer, Schedmen asks you to look instead of posting twice.
- **Your computer, your data.** One person owns it, and it runs with Docker or plain Python. Access to your accounts is stored locked, with the key kept apart from the backups that are made every night.
- **No surprise bills from X.** The price of a post shows before you plan it, and posting to X stops at your monthly limit.
- **Practice mode** lets you try everything with made-up accounts. Nothing is sent.

What to know before you start:

- Only a text post to Bluesky was tried with a real account. X, Threads, LinkedIn, pictures and video were tested against stand-ins. Send something harmless to each network first.
- X, Threads and LinkedIn need you to register your own app with them once. Settings, Network setup shows the steps.
- There is no second step at sign-in yet. Use a long password and https on a server.
