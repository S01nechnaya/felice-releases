# FELICE Server Panel — release history

## 0.16.3-pilot · 21.12.2026
- Aligns the donor helper and panel domain rules so service/default Nginx records do not reject the entire inventory.
- Keeps valid candidates, removes duplicate domain/root pairs and reports an empty result with manual-selection guidance.
- Preserves password/key connections and strict per-site validation before transfer. [Release notes](docs/README_0163_RU.md).

## 0.16.2-pilot · 21.12.2026
- Adds SSH password connections to the site-migration form, verified donor host-key confirmation, encrypted password storage and connection validation before saving.
- Uses the existing background OpenCart 3 transfer, cancellation and resume paths; key-based connections remain supported in advanced settings.
- Supports update from 0.16.0/0.16.1 without reinstalling the server. Original updater apply/rollback paths and module importers were checked against the exact released binaries.
- Real SSH password transport, host-key mismatch rejection, Go/Python/browser checks, both artifact signatures and release payload hashes are verified as described in the [release notes](docs/README_0162_RU.md).
- This is not a universal CMS, mail or Brainy backup importer. Live-site migration and production cutover require separate acceptance.

## 0.8.0-pilot · 11.12.2026
- Adds real SSH donor discovery, OpenCart 3 files/private-storage transfer and MySQL/MariaDB logical dumps. Strict pinned host keys; PHP configs are parsed as data.
- Shared encrypted snapshot engine, durable idempotent jobs, scoped target SQL import, explicit site owners and closed (HTTP 503) deployment. Completed snapshots restore without the donor; standalone recovery CLI verifies, packs and extracts files/SQL.
- Explicit isolated HTTPS preview for a separate test hostname and one client IP; dedicated PHP-FPM, runtime isolation/readiness checks, narrow SELinux rules and descriptor-based file permissions. OCMOD/VQmod retained; default-store URLs adapted; multistore preview refused.
- Post-development refactor bounds streaming/command/UI memory, avoids unrelated inventory, and prevents updater/migration admission races. Downgrade below 0.8.0 is blocked once migrated sites exist.
- Final Go/vet/race, Python, actual SSH/MariaDB, Chromium, real parser and FastCGI tests passed. Signed binary was reconstructed and checked by [CI](https://github.com/S01nechnaya/felice-releases/actions/runs/48769255784) and downloaded again for hash/version verification.
- Test feed updated; Stable unchanged. No live felice.ru migration or AlmaLinux VM acceptance performed. Files/database application consistency, final production cutover, DNS/mail/cron and generic CMS/cross-panel import remain separate work.

## 0.7.8-pilot · 11.12.2026
- Adds read-only/fixture-only Backup tab and a root-agent snapshot pipeline for synthetic OpenCart-shaped data with AES-256-GCM, HMAC-SHA-256 and per-artifact SHA-256 checks.
- Persists encrypted fixture snapshots to a protected local directory; restores only to a short-lived root-private test directory, confirms byte hashes and cleans temporary files. Actual site, database and DNS are unchanged.
- Manifests intentionally use incomplete/unverified consistency to prevent a false production-backup claim. Key material is kept outside the snapshots and never distributed in this repository.
- Refactor performed after feature development: cached HTML templates, lighter Backup tab, no repeated ZIP-extension map allocation, hardened path validation; original 0.7.7 build matched its published hash.
- All Go tests, race tests, vet, Python regression suites, actual manifest JSON Schema checks, offline Ed25519 verification, hash-pinned zstd rebuild and GitHub publishing CI passed.
- Pilot VM installation and UI acceptance remain pending; Stable feed unchanged. Real OpenCart+MariaDB backup/restore and remote migration remain future acceptance stages.

## 0.7.7-pilot · 10.12.2026
- Adds administrator-managed Linux hosting users (fsp-* names) grouped by test/production; users created manually with nologin and no home directory.
- New site creation requires explicit owner/environment selection. No automatic per-site account. Existing sites and owners are untouched.
- One owner may be used for multiple sites in the same environment, with explicit shared-permission disclosure; privileged/unregistered Linux accounts are blocked.
- Adds migration pilot ZIP transfer: bounded static-only files, private temporary staging, per-file SHA-256 re-read, clean removal, no Nginx/DB/DNS/mail modifications. Includes a 2-file demo and an opt-in source exporter.
- Unit tests, WAMM/CSRF access controls, archive security tests, Python exporter integration, Go vet, reproducible binary build, Ed25519 signing and GitHub publishing passed locally/CI.
- VM deployment and behavior must still be verified through Test channel; Stable remains unchanged.

## 0.7.6-pilot · 10.12.2026
- Replaces the misleading 32% animation with four observable update stages.
- On two stable /healthz matches shows verified running version and stops animation; login through WAMM begins automatically after 8 seconds, with a cancel option.
- Distinguishes web-service health from final installed/rolled_back agent status, which requires WAMM reauthentication.
- Does not retransmit update/rollback POST after dropped HTTP. CSRF/WAMM protections unchanged.
- Browser tests cover server disconnect/recovery and rejected actions. Go tests/vet, deterministic binary rebuild and signature verification passed.
- GitHub Actions published verified binary and signed Test feed; Stable unchanged. On-VM acceptance pending.

## 0.7.5-pilot · 10.12.2026
- Adds administrator-only, read-only migration inventory preview via browser-uploaded JSON (max 64KB).
- Validates input schema and content, groups main domains and www aliases and shows nginx/Apache counts, DB-name list and mail/DNS dependencies without presuming DB ownership.
- In-memory processing only; no file persistence, SSH connection, agent-side import or configuration/ DNS/DB/SMTP changes. Existing 2FA, CSRF, CSP and service restart guards preserved.
- Go tests/vet, real private inventory fixture, anti-XSS, CSRF and signed package tests passed locally.
- GitHub CI published SHA-256-verified binary; Test catalog signed with Ed25519; Stable catalog unchanged.
- Pilot VM installation and browser preview acceptance remain pending.

## 0.7.4-pilot · 09.12.2026
- Adds Services tab (read-only systemd active/enabled/substate) with a fixed, safe allowlist.
- Adds Nginx /etc/nginx/conf.d/*.conf server_name discovery on Sites tab, treating external configurations as read-only.
- Excludes symlinks, non-CONF paths and oversize inputs. No actual site health, DNS or TLS claims.
- Distinct root-agent opcodes site_inspect and service_inspect. Existing restart and WAMM/CSRF controls retained.
- Go tests and vet, Python signed updater tests, deterministic binary reconstruction, Ed25519 verification and GitHub publishing CI passed.
- Deployed VM acceptance of 0.7.4 remains pending; Stable feed unchanged.

## 0.7.3-pilot · 09.12.2026
- Replaces withdrawn 0.7.2 with a CSRF-compatible, URL-encoded authenticated update action.
- Preserves update page during service restart, monitors /healthz and provides WAMM login.
- One POST per action and no automatic resend after disconnect. CSP is tightly scoped.
- Go tests, browser install and rollback simulations (including request transport verification) passed.
- GitHub Actions reconstructed and SHA-256 verified the binary; Ed25519-signed Test manifest was published. VM testing remains separate.

## 0.7.2-pilot · 09.12.2026 · WITHDRAWN BEFORE VM ACCEPTANCE
- Initial release had a multipart FormData / CSRF incompatibility, discovered in follow-up tests. It was never the accepted production feed. Superseded by 0.7.3.
- Added restart-safe progress UI for authenticated install and rollback in the Test channel.
- Browser keeps existing update page rendered while systemd restarts, submits one CSRF-protected same-origin request and polls `/healthz` for the expected version.
- Handles lost HTTP response without re-sending the operation, displays connection state and version, and offers WAMM re-login.
- Strict CSP permits only same-origin script/connect on the Updates page; other pages keep `default-src 'none'` and no script permissions.
- Go tests and simulated browser disconnect/reconnect acceptance passed; VM verification remains required.
- For a first upgrade from 0.7.0, its old UI still navigates on POST and may display a one-time network error; fixes apply once 0.7.2 starts the next operation.

## 0.7.1-pilot · 09.12.2026
- Test-channel technical release to validate signed detection, installation, `/healthz` and manual rollback on a clean pilot VM.
- Rebuilt from the separately stored 0.7.0 source with only the executable version constant changed to `0.7.1-pilot`.
- Offline tests passed: Go tests, Python Ed25519 tests, staged installation, manual rollback, and automatic rollback after simulated health-check failure.
- GitHub Actions published and SHA-256 verified the binary. Signed `test.json` points to 0.7.1-pilot; signed `stable.json` stays on 0.7.0-pilot.
- On-VM installation and service health verification still require administrator action; this is not yet a production-accepted release.

## 0.7.0-pilot · 09.12.2026
- Redesigned dark administration interface.
- Separate Stable / Test signed release channels.
- SHA-256 and Ed25519 verification, administrator-confirmed installation.
- Atomic binary replacement and health-check rollback for updates installed through the panel.
- Preserved local HTTPS access on 192.168.0.10:8443, WAMM second factor, CSRF, existing panel and root-agent settings.
- Limited pilot hosting features: Nginx/PHP-FPM sites, MariaDB database provisioning, Let's Encrypt and mail diagnostics.
- Not yet a complete mail-hosting or BrainyCP migration replacement.

Source code and offline signing key are maintained separately from this public binary release repository.
