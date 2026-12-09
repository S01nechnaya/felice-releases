# FELICE Server Panel — update channels

This directory contains signed **binary-only** releases of FELICE Server Panel. It is independent of HUB, FINANCE, Mail, and Catalog update feeds.

- [Stable channel](stable.json) — administrator-initiated checks and updates.
- [Test channel](test.json) — 0.7.3-pilot, CSRF-safe restart progress and rollback screen.
- [Binary 0.7.0-pilot](bin/felice-panel-0.7.0-pilot-linux-amd64) — currently in Stable.
- [Binary 0.7.1-pilot](bin/felice-panel-0.7.1-pilot-linux-amd64) — first confirmed full update/rollback cycle on the pilot VM.
- [Binary 0.7.2-pilot](bin/felice-panel-0.7.2-pilot-linux-amd64) — **withdrawn before VM acceptance**, replaced due to multipart/CSRF mismatch; not in any active feed.
- [Binary 0.7.3-pilot](bin/felice-panel-0.7.3-pilot-linux-amd64) — signed Test candidate, SHA-256 `dfced791621dfe6f5e0000570ce5a4327397c29cbde78bee72758fdd1117ecf7`.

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

## Test release 0.7.3-pilot (09.12.2026)

- **Test feed** now advertises 0.7.3-pilot. The **Stable feed remains at 0.7.0-pilot**.
- 0.7.2 was never accepted on the VM. During additional testing we found its client used multipart FormData while the existing CSRF checker expected URL-encoded POST; the Test feed was rolled back to 0.7.1 and corrected 0.7.3 was built and signed.
- 0.7.3 uses URLSearchParams(new FormData(form)), preserving CSRF validation and keeping the update page in the browser while systemd restarts the server. It submits **only one** POST and polls /healthz until it sees the expected version.
- After reconnect, the UI offers a WAMM login. It does not claim installation success solely from lack of errors and never invents percentage progress.
- **Initial upgrade from installed 0.7.0-pilot** may still show one last ERR_CONNECTION_CLOSED, because its old page does not include the new behavior. Reopen local HTTPS; subsequent actions initiated on 0.7.3 show progress.
- Go security/form tests and mocked Chromium install+rollback disconnect tests passed locally, plus offline signed installation/rollback smoke tests on the code-equivalent candidate. **Real VM UI verification remains open.**
- [Verified GitHub publishing CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48358658457).
- No changes to sites, PHP, MariaDB, Nginx, mail, agent-service configuration or WAMM credentials.
