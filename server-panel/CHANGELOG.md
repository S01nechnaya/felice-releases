# FELICE Server Panel — release history

## 0.7.2-pilot · 09.12.2026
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
