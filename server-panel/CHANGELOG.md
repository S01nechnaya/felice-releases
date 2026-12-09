# FELICE Server Panel — release history

## 0.7.0-pilot · 09.12.2026
- Redesigned dark administration interface.
- Separate Stable / Test signed release channels.
- SHA-256 and Ed25519 verification, administrator-confirmed installation.
- Atomic binary replacement and health-check rollback for updates installed through the panel.
- Preserved local HTTPS access on 192.168.0.10:8443, WAMM second factor, CSRF, existing panel and root-agent settings.
- Limited pilot hosting features: Nginx/PHP-FPM sites, MariaDB database provisioning, Let's Encrypt and mail diagnostics.
- Not yet a complete mail-hosting or BrainyCP migration replacement.

Source code and offline signing key are maintained separately from this public binary release repository.
