# FELICE Server Panel — update channels

This directory contains signed **binary-only** releases of FELICE Server Panel. It is independent of HUB, FINANCE, Mail, and Catalog update feeds.

- [Stable channel](stable.json) — administrator-initiated checks and updates.
- [Test channel](test.json) — 0.7.1-pilot, published for the full check → install → health → rollback cycle.
- [Binary 0.7.0-pilot](bin/felice-panel-0.7.0-pilot-linux-amd64) — currently in Stable.
- [Binary 0.7.1-pilot](bin/felice-panel-0.7.1-pilot-linux-amd64) — Test-only technical release, SHA-256 `f68c63183d4f129c3d80665072d9deec26d66c7f5833b1ec111333a3b6b94bcc`.

The installed panel validates the Ed25519 signature of the release payload and the SHA-256 of the downloaded executable. New versions are installed only after administrator confirmation; the previous binary is saved for rollback when an update is applied **through the panel**.

The initial 0.7.0-pilot was installed manually, so its recovery archive remains separately under `/root/felice-panel-backups`. It is not expected to appear as the previous Git-managed release in the update UI.

**Security:** Never commit the release signing private key, passwords, WAMM credentials, database data, user files, or backups. The public verification key ships with the panel. Store the private signing key offline. This repository contains no user data.

0.7.0 is a **pilot**, not a production-ready hosting/mail migration release.

## Test release 0.7.1-pilot (09.12.2026)

- Production **Stable stays on 0.7.0-pilot** until the user completes on-VM acceptance.
- Use the **Test** channel in the current panel: Check updates → confirm `INSTALL` → log back in through WAMM → check 0.7.1-pilot and `/healthz` → confirm `ROLLBACK` → log back in and verify 0.7.0-pilot.
- Only the Go executable version constant was changed in the source-built binary; no website, PHP, database, mail, agent-service or host configuration is modified by this release.
- Offline Go/Python tests, Ed25519 signature verification, exact rebuild of the 0.7.0 baseline and mock installation/rollback/failure-recovery tests passed. **Actual service restarts on the user's VM have not yet been verified.**
- [Successful GitHub publish workflow](https://github.com/S01nechnaya/felice-releases/actions/runs/48345177530). The workflow reconstructed the source-built 0.7.1 executable from a SHA-pinned delta and committed the verified binary. Source archive and signing key remain outside this public repository.
