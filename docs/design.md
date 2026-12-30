# Decisions

Written December 29, 2026, for the rewrite. The product rules come from the requirements document (rev 1.0) and the look from the "Schedmen" design canvas. Prices and limits belong to the networks and can change.

## Asked for by the owner

- Redesign the whole thing and start over where that helps. Security and performance come first.
- Follow the canvas and the requirements document.

## How it is built

One process and one SQLite file. Python 3.14 with Flask and Waitress, and pages made of plain ES modules.

- **Why not PostgreSQL, Redis or a queue service.** One person's posts fit in one file, and SQLite commits survive a power cut. Fewer parts means fewer things to patch. The cost: one computer, so nothing goes out while it is off.
- **Why no front-end framework or build step.** A page loads 20 to 40 KB of script. Nothing has to be compiled, and there is no dependency tree to watch.
- **Two copies on one folder** can't both send. An operating system lock lets one post and save. The other waits and takes over.

### Sending exactly once

A network and our database can't commit together, so exactly-once can't be promised. These rules get as close as each network allows:

1. The intent to send is saved before anything leaves.
2. No clear answer means **"Please check"**, never an automatic repeat.
3. A connection that never opened, or a clear "no", is safe to try again.
4. Bluesky and Threads can be asked. We pick the Bluesky record key ourselves, and a Threads container can only be published once, so repeating with the same key can't make a second post.
5. X and LinkedIn can't be asked with the access we have. The owner looks and decides.

### Security

What we protect: access to the owner's accounts, and unpublished posts. From whom: anyone who can reach the address, other websites open in the same browser, and someone holding a copied backup.

- **Sign-in.** Password hashed with Argon2id. Five tries in 15 minutes per address, and a ceiling for all strangers together. A device that signed in before has its own tries, so strangers can't lock the owner out. A one-time setup code means a stranger who finds a new install can't claim it.
- **Sessions.** Random, stored as a hash, `__Host-` cookie, end after 14 days unused or 60 days in total. Changing the password ends the others.
- **Other websites.** Every change needs our origin, our own header and a matching `Sec-Fetch-Site`. Only the configured host name is answered.
- **Pages.** The content policy allows only our own files. No code may turn text into HTML, and the browser enforces it.
- **Secrets.** Access to networks and app codes are sealed with AES-GCM, tied to their own record. The key is a separate file and is never in a backup. A missing or wrong key stops the start.
- **Files.** Pictures are decoded with limits and saved again without location or camera data. MP4 files are checked for structure, not decoded.
- **Slow visitors.** The supplied proxy settings hold unfinished requests away from Schedmen and keep uploads apart from everything else. A large attack still needs a hosting provider's protection.
- **No fetching of links.** Schedmen never opens addresses from your text, so it can't be used to reach your private network.

Not protected: someone who controls the computer itself, a dishonest network, or a password used elsewhere. There is no second factor yet.

### Choices worth knowing

| Choice | Reason |
| --- | --- |
| Bluesky uses an app password, not OAuth | Works on a private address with no public page. Bluesky calls it legacy but supports it. An app password allows more than posting, so use a separate one. |
| Only bsky.social accounts on Bluesky | Sending a password to any server a name points to would be unsafe. |
| X posts too alike are stopped for 7 days | X forbids the same or nearly the same post, across accounts too. |
| X limit checked again at the moment of sending | Counts are estimates from the price list. X's console has the real bill, so set a limit there too. |
| Threads fetches pictures from us | That is how its API works. Needs a public HTTPS address. Links are signed and end after a short time. |
| Large pictures are made smaller, to 4,096 pixels on the long side | Keeps memory use low on a small server. The original file stays as it was. |
| Editing starts from the plan as it is now | Cancelled, failed and moved parts keep their state. |
| Restoring a backup switches posting off | Anything due since then may already be online. |
| The clock is checked against the networks' own answers | A wrong clock would post at the wrong time. Nothing is sent until it is right. |

## Licence

Schedmen is under the GNU AGPL, version 3. The requirements left this open.

- **It is open source,** so people can check what a program with access to their accounts does.
- **Someone who runs a changed copy for others must share the changes.** With a licence like MIT, a company could sell a closed version and give nothing back.
- **Paid parts stay possible.** The owner holds the copyright and can also offer Schedmen under other terms, for example a hosted version or extra functions. Contributors agree to that in [CONTRIBUTING.md](../CONTRIBUTING.md). The requirements say running it yourself is never a paid extra.
- **What it costs.** Some companies avoid AGPL programs, and what is released under it stays free for everyone.
- **Not chosen:** the Functional Source License and the Business Source License. They forbid competing use, but they aren't open source.

This isn't legal advice. Ask a lawyer before the first paid version.

## Versions and releases

Version 0.1.0 is the first public one, because three of the four networks haven't been tried with real accounts. `main` takes changes through pull requests that pass every check. After a merge, CI checks that commit again and then makes the tag and the release, so a release is always a commit that passed.

Outside tools in CI are pinned to an exact commit or fingerprint. The jobs can only read, except the one that makes the release.

## Browsers

The newest two versions of Chrome, Edge, Firefox and Safari. Text follows the size set in the browser, up to twice as large. Safari needs three small differences, noted in the code: it reports a changed time late, it doesn't move focus to a clicked button, and it loses a click when the button is redrawn under it.

## Different from the canvas or the requirements

- **Four networks, not sixteen.** The requirements ask for these four first. Mastodon, Facebook, Instagram and Reddit are marked optional for later, and the rest appear only on the canvas. The link page says plainly that they aren't in this version. Mastodon comes first, because no company has to approve the app. The [roadmap](../README.md#roadmap) has the order.
- **LinkedIn company pages** are planned for after the first version in the requirements, and need LinkedIn's approval first.
- **Profiles have no picture or letter.** The requirements ask for one, but it only repeated the name in one menu, so it was removed. The database still has its empty column.
- **Links are checked for shape only.** The requirements put opening them after the first version. It would let the server be sent to private addresses, so it needs its own protection first.
- **Animated GIFs are refused.** The requirements don't mention them. Pictures are saved again to remove private details, which would keep only the first frame. An MP4 works instead.
- **No "Use this one" button** when two copies run. Taking over while the other copy is sending could post twice. Stop the other one, and this one takes over by itself.
- **Data from the first version isn't moved over.** It only held practice posts.

## What each network allows

Checked in the official pages on December 29, 2026. Nothing was posted to check it.

- **X.** [280 counted characters](https://docs.x.com/fundamentals/counting-characters), a link counts as 23. [Prices](https://docs.x.com/x-api/getting-started/pricing): $0.015 a post, $0.20 with a link, $0.005 for each picture description. [Automation rules](https://help.x.com/en/rules-and-policies/x-automation). [Media upload](https://docs.x.com/x-api/media/quickstart/media-upload-chunked).
- **Bluesky.** 300 characters, pictures up to 2 MB, 4 per post, video needs a confirmed email. [App passwords](https://atproto.com/guides/sdk-auth), [limits](https://bsky.network/docs/rate-limits/), [record keys](https://atproto.com/specs/record-key).
- **Threads.** 500 characters with emoji counted in bytes, 5 links, [250 posts a day](https://developers.facebook.com/docs/threads/posts/). [Access lasts 60 days](https://developers.facebook.com/docs/threads/get-started/long-lived-tokens/) and is renewed. From March 22, 2027 only public profiles of adults can use it.
- **LinkedIn.** 3,000 characters, 150 posts a day. [Share on LinkedIn](https://learn.microsoft.com/en-us/linkedin/consumer/integrations/self-serve/share-on-linkedin). Access lasts about 60 days and usually can't be renewed, so you sign in again. API version 202611.

## Where the pictures and fonts come from

- The clock drawings come from the owner's design canvas.
- [Onest](https://github.com/simpals/onest) and [Titan One](https://fonts.google.com/specimen/Titan+One), both under the SIL Open Font License. The licence texts are next to the fonts in `schedmen/static/fonts`.
