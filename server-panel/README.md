# FELICE Server Panel — update channels

This directory contains signed **binary-only** releases of FELICE Server Panel. It is independent of HUB, FINANCE, Mail, and Catalog update feeds.

- [Stable channel](stable.json) — administrator-initiated checks and updates.
- [Test channel](test.json) — candidate releases for pilot testing.
- [Binary 0.7.0-pilot](bin/felice-panel-0.7.0-pilot-linux-amd64) — Linux amd64 executable verified against signed manifests.

The installed panel validates the Ed25519 signature of the release payload and the SHA-256 of the downloaded executable. New versions are installed only after administrator confirmation; the previous binary is saved for rollback when an update is applied **through the panel**.

The initial 0.7.0-pilot was installed manually, so its recovery archive remains separately under `/root/felice-panel-backups`. It is not expected to appear as the previous Git-managed release in the update UI.

**Security:** Never commit the release signing private key, passwords, WAMM credentials, database data, user files, or backups. The public verification key ships with the panel. Store the private signing key offline. This repository contains no user data.

0.7.0 is a **pilot**, not a production-ready hosting/mail migration release.
