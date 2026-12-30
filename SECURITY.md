# Security

## Report a problem

Please don't open a public issue. Use [Report a vulnerability](https://github.com/vladleesi/schedman/security/advisories/new), which only the maintainer can see. Say what you did, what happened and which version you used. Leave out real passwords, keys and tokens.

Schedmen is made by one person, so there is no promised answer time. You are welcome to be named in the release that fixes it.

## Which versions get fixes

The newest release. There are no fixes for older ones.

## If someone may have got into yours

1. Take away Schedmen's access on each network's own site, and make new app codes there.
2. Run `reset-password`. It signs out every device.
3. Rebuild the server and bring back a backup from before.

What Schedmen protects, and what it can't, is in [Decisions](docs/design.md#security).
