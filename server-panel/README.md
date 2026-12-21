# FELICE Server Panel — update channels

This directory contains signed **binary-only** releases of FELICE Server Panel. It is independent of HUB, FINANCE, Mail, and Catalog update feeds.

- [Stable channel](stable.json) — administrator-initiated checks and updates.
- [Test channel](test.json) — signed pilot updates. [0.16.3-pilot release notes](docs/README_0163_RU.md): robust site discovery beside service/default virtual hosts.
- [Binary 0.7.0-pilot](bin/felice-panel-0.7.0-pilot-linux-amd64) — currently in Stable.
- [Binary 0.7.1-pilot](bin/felice-panel-0.7.1-pilot-linux-amd64) — first confirmed full update/rollback cycle on the pilot VM.
- [Binary 0.7.2-pilot](bin/felice-panel-0.7.2-pilot-linux-amd64) — **withdrawn before VM acceptance**, replaced due to multipart/CSRF mismatch; not in any active feed.
- [Binary 0.7.3-pilot](bin/felice-panel-0.7.3-pilot-linux-amd64) — installed and verified on the pilot VM by the owner; rollback target for 0.7.4.
- [Binary 0.7.4-pilot](bin/felice-panel-0.7.4-pilot-linux-amd64) — server panel / service inventory verified by the owner on the pilot VM.
- [Binary 0.7.5-pilot](bin/felice-panel-0.7.5-pilot-linux-amd64) — responds with the expected version on the pilot VM; final update status not evidenced by the screenshot.
- [Binary 0.7.6-pilot](bin/felice-panel-0.7.6-pilot-linux-amd64) — previous Test release and rollback target for 0.7.7.
- [Binary 0.7.7-pilot](bin/felice-panel-0.7.7-pilot-linux-amd64) — previous Test and rollback target for 0.7.8.
- [Binary 0.7.8-pilot](bin/felice-panel-0.7.8-pilot-linux-amd64) — previous Test; SHA-256 `cfcb4f95063d9da709841e3450c8322894c9bb28d413fd6614c14aac5f207283`.

- [Binary 0.8.0-pilot](bin/felice-panel-0.8.0-pilot-linux-amd64) — historical Test release; first real donor migration adapter.
- [Binary 0.16.2-pilot](bin/felice-panel-0.16.2-pilot-linux-amd64) — SSH password connections and pinned donor host keys. [Signed module](modules/panel-test-0162/FELICE_Module_Panel_0.16.2_TEST.tar.gz).

- [Binary 0.16.3-pilot](bin/felice-panel-0.16.3-pilot-linux-amd64) — fixes donor inventory filtering. [Signed module](modules/panel-test-0163/FELICE_Module_Panel_0.16.3_TEST.tar.gz).

The installed panel validates the Ed25519 signature of the release payload and the SHA-256 of the downloaded executable. New versions are installed only after administrator confirmation; the previous binary is saved for rollback when an update is applied **through the panel**.

The initial 0.7.0-pilot was installed manually, so its recovery archive remains separately under `/root/felice-panel-backups`. It is not expected to appear as the previous Git-managed release in the update UI.

**Security:** Never commit the release signing private key, passwords, WAMM credentials, database data, user files, or backups. The public verification key ships with the panel. Store the private signing key offline. This repository contains no user data.

0.7.0 is a **pilot**, not a production-ready hosting/mail migration release.

## Test release 0.7.1-pilot (09.12.2026)

- Production **Stable stays on 0.7.0-pilot** until the user completes on-VM acceptance.
- Use the **Test** channel in the current panel: Check updates → confirm `INSTALL` → log back in through WAMM → check 0.7.1-pilot and `/healthz` → confirm `ROLLBACK` → log back in and verify 0.7.0-pilot.
- Only the Go executable version constant was changed in the source-built binary; no website, PHP, database, mail, agent-service or host configuration is modified by this release.
- Offline Go/Python tests, Ed25519 signature verification, exact rebuild of the 0.7.0 baseline and mock installation/rollback/failure-recovery tests passed. The owner subsequently confirmed on-VM installation and rollback screenshots.
- [Successful GitHub publish workflow](https://github.com/S01nechnaya/felice-releases/actions/runs/48345177530). The workflow reconstructed the source-built 0.7.1 executable from a SHA-pinned delta and committed the verified binary. Source archive and signing key remain outside this public repository.

## Test release 0.7.3-pilot (09.12.2026)

- **Test feed** now advertises 0.7.3-pilot. The **Stable feed remains at 0.7.0-pilot**.
- 0.7.2 was never accepted on the VM. During additional testing we found its client used multipart FormData while the existing CSRF checker expected URL-encoded POST; the Test feed was rolled back to 0.7.1 and corrected 0.7.3 was built and signed.
- 0.7.3 uses URLSearchParams(new FormData(form)), preserving CSRF validation and keeping the update page in the browser while systemd restarts the server. It submits **only one** POST and polls /healthz until it sees the expected version.
- After reconnect, the UI offers a WAMM login. It does not claim installation success solely from lack of errors and never invents percentage progress.
- **Initial upgrade from installed 0.7.0-pilot** may still show one last ERR_CONNECTION_CLOSED, because its old page does not include the new behavior. Reopen local HTTPS; subsequent actions initiated on 0.7.3 show progress.
- Go security/form tests and mocked Chromium install+rollback disconnect tests passed locally, plus offline signed installation/rollback smoke tests on the code-equivalent candidate. The owner confirmed 0.7.3 installation and re-entry through WAMM; display of the intermediate progress screen has not been separately evidenced.
- [Verified GitHub publishing CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48358658457).
- No changes to sites, PHP, MariaDB, Nginx, mail, agent-service configuration or WAMM credentials.

## Test release 0.7.4-pilot (09.12.2026)

- **Test feed** now advertises 0.7.4-pilot. **Stable remains at 0.7.0-pilot.**
- New **Services** tab shows systemd unit status, startup state and substate for only a fixed set of service names: FELICE Panel / Agent, Nginx, PHP-FPM, MariaDB, Postfix, Dovecot and Felice certificate renew timer.
- New **Nginx site configuration inventory** on the Sites tab discovers valid `server_name` entries from regular `/etc/nginx/conf.d/*.conf` files, distinguishes panel-managed sites from other configurations, and never enables changes to those external sites.
- Discovery is **read-only**, caps number/size of files, ignores symlinks, never reads site contents, credentials or configuration bodies into the web UI. It is not a DNS, HTTP or certificate health check.
- New typed root-agent calls `site_inspect` and `service_inspect`; the existing restart allowlist and CSRF/WAMM protections are unchanged.
- Go tests, Go vet, Python signing/updater tests and byte-for-byte reconstruction from the verified 0.7.3 binary passed locally. Ed25519 signature was verified offline with the pinned public key.
- [Successful GitHub publish workflow](https://github.com/S01nechnaya/felice-releases/actions/runs/48365676184).
- The owner subsequently confirmed pilot VM installation and showed both service and site inventory pages. No site migrations, new hosting roles or mail hosting activation are included.

## Test release 0.7.5-pilot (10.12.2026)

- **Test feed** initially advertised 0.7.5-pilot. **Stable remains at 0.7.0-pilot.**
- New **Migration** tab (/manage?tab=migration) accepts a privately held felice-legacy-inventory/v1 JSON file from the administrator's browser over existing local HTTPS, with WAMM session and CSRF validation. Input size is capped at 64 KB.
- Preview groups www aliases with base domains, counts Apache/Nginx configurations, lists database **names without assigning ownership**, and flags DNS and mail dependencies as requiring separate planning.
- The file is parsed in memory for the request, never saved to the VM or public repository, and never forwarded to the root agent. **It does not migrate websites, databases, SMTP/IMAP, certificates, DNS, settings, credentials or cron.**
- Go tests/vet, private fixture checks, signed manifest verification and reproducible 0.7.4 base hash passed locally. No production secrets or inventory report are stored in GitHub.
- [Verified GitHub publishing CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48391206062). 0.7.5 VM installation and browser acceptance remain separate checks.

## Test release 0.7.6-pilot (10.12.2026)

- **Test feed** advertises 0.7.6-pilot; **Stable remains at 0.7.0-pilot**.
- Fixes the misleading update overlay which previously kept showing a sweeping 32% progress indicator after two successful /healthz checks.
- Replaces fictional percentage progress with four visible, factual stages: single CSRF-protected update command, restart/reconnect, two stable /healthz responses for target version, and WAMM login/record verification.
- After expected version is observed twice, progress animations stop; the UI presents the verified running version and an 8-second cancellable redirect to /login. The server-side final status installed/rolled_back must still be confirmed after WAMM.
- Lost POST responses are **never retried**; authentication/CSRF failures are shown as explicit warnings. Existing root-agent, updater, signature checks and site/service configuration are unchanged.
- **Important upgrade edge case:** the 0.7.5 → 0.7.6 operation starts using the old 0.7.5 overlay. New behavior applies to an operation initiated from **installed 0.7.6+**. Do not retry an installation solely because the previous overlay is paused; use the WAMM login button to verify state.
- Go tests/vet, browser Chromium simulations for reconnect and CSRF rejection, deterministic 0.7.5 base rebuild, offline Ed25519 verification, hash-pinned zstd reconstruction and [GitHub publishing CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48476485488) succeeded. Production VM acceptance is pending.

## Test release 0.7.7-pilot (10.12.2026)

- **Test feed** now advertises 0.7.7-pilot, and **Stable stays on 0.7.0-pilot**.
- New **Site Users** tab: an administrator creates named system users (e.g. `fsp-test`, `fsp-prod`) manually, with noninteractive `/sbin/nologin`, no password or home directory and no panel/SSH login.
- Creating a site now **requires an existing registered site owner** and a matching test/production environment. No per-domain `useradd`; existing managed sites keep their original owners and files unchanged.
- One user may own several sites, intentionally sharing UID/file access between those sites. Keep test and production under different users. Privileged and arbitrary OS accounts are forbidden; deleting users and changing owners of existing sites are reserved for later verified workflows.
- Migration tab adds a **self-contained two-file test** and a safe ZIP upload check. Uploaded static-only files are verified against a SHA-256 manifest in a private temporary directory and removed. No files are published to Nginx or copied to existing sites, and no DB, mail, DNS or TLS changes are made.
- Optional [static pilot exporter](tools/export_static_pilot.py) permits a source-server operator to select public files explicitly. The source server is not accessed by the panel in this release.
- Source and [Russian release notes](docs/RELEASE_077_RU.md) are kept separately from the public binary repository, including the private Ed25519 signing key and customer data.
- Local Go tests/vet, Python exporter tests, Python→Go real ZIP acceptance, offline Ed25519 signature verification, deterministic zstd reconstruction and [GitHub publishing CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48508572488) passed. **Pilot VM installation and smoke-test acceptance are pending.**

## Test release 0.7.8-pilot (11.12.2026)

- Adds Backup tab with a working **synthetic-only** encrypted snapshot pipeline, AES-256-GCM objects, HMAC-signed manifest, SHA-256 verification, private on-disk retention and isolated temporary restore verification. It explicitly **does not back up the live felice.ru site or database**.
- The synthetic `felice-snapshot/v1` manifest is intentionally `incomplete`/`unverified`, not a usable disaster-recovery backup. The root-only test encryption key lives outside the snapshot directory.
- Full refactor after feature implementation: precompiled templates (dashboard/login/admin), backup page avoids expensive service inventory, static ZIP extension verification no longer allocates a new map for each file; strict private path/symlink/permission checks.
- Go tests/vet/race, Python signed updater/exporter tests, JSON Schema verification of actual generated manifest and [GitHub verified binary publisher](https://github.com/S01nechnaya/felice-releases/actions/runs/48746743260) passed. The pilot VM installation and user-side acceptance remain pending.
- [Release notes](docs/RELEASE_078_RU.md) and [QA protocol](docs/QA_078_RU.md). Stable 0.7.0-pilot unchanged. No SSH, site file extraction, database backup, cron or production restore was enabled.

## Test release 0.8.0-pilot (11.12.2026)

- **Test now advertises 0.8.0-pilot; Stable remains 0.7.0-pilot.** This is the first actual SSH donor transfer and OpenCart 3 restore release. [Quick start](docs/START_080_RU.md), [operations](docs/README_080_RU.md), [release notes](docs/RELEASE_080_RU.md), [QA](docs/QA_080_RU.md).
- Connects with a dedicated panel SSH identity and a manually verified/pinned server host key. Discovers or accepts a site root; reads front/admin configs without executing PHP; captures public files, private storage and a real logical database dump.
- Streams encrypted full snapshots with authenticated AES-GCM frames, SHA-256 and a HMAC manifest. Durable jobs survive browser closure; completed objects can be reused after interruption. Partial objects restart from the beginning.
- Restores to new files, a new database and a scoped database user, adapting supported OpenCart paths/credentials. Requires an explicitly selected registered Linux owner. Existing target resources are not overwritten.
- The first result is a registered **closed site (HTTP 503)**. An explicit test-only preview uses a distinct hostname, one allowed client IP, a separate short-lived TLS certificate and restricted PHP-FPM service. Runtime checks fail closed. No production cutover, DNS, cron or mail activation.
- Snapshots can be captured without deployment, restored again without the donor, or verified/packed/extracted by the standalone binary. Save the recovery key separately. Full cross-panel snapshot import UI, scheduled/incremental backup and PITR are not included.
- First adapter: OpenCart 3, mysqli, local donor MySQL/MariaDB, literal configs and ordinary tables. Unsupported database objects, links and generated PHP containing donor absolute paths stop the workflow. OCMOD/VQmod are retained; only the cloned default-store URL settings are adapted for preview. Multistore preview requires a separate plan.
- Files and SQL are not captured as one atomic application point. A mixed-engine dump requires explicit permission for real READ locks. Production transfer requires a final consistent cutover window and acceptance.
- Refactor separates SSH, streaming, jobs, restore and recovery; bounds memory/output/UI payloads; avoids unrelated service polling. Shared update/migration admission prevents concurrent replacement; downgrade below 0.8.0 is blocked after migrated sites exist.
- Final Go tests and race run passed (196 unique leaf cases each), vet and Python regressions passed. Real SSH/MariaDB transfer, scoped import and lock behavior passed; Chromium flows, real config parsers and FastCGI ping passed. **Actual AlmaLinux systemd/SELinux enforcement and the live felice.ru application are not yet accepted.**
- [Publishing CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48769255784) reconstructed, SHA-256 verified and version-checked the 9,080,984-byte executable. Its downloaded bytes were independently verified. SHA-256: `9476c2833a2258d0a0c88f833cf8d80c94ff84dee9732ef563f62b7fc028a055`. Release payload signed with the existing Ed25519 key.
