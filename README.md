# FELICE releases

Public **code-only** update repository for FELICE Control Center. Never commit customer data, database dumps, CRM tokens, secrets, or credentials.

## Independent update catalogs

| Component | Catalog | State |
| --- | --- | --- |
| HUB / Agent | [latest-hub.json](latest-hub.json) | Agent 0.9.81 |
| FINANCE | [latest-finance.json](latest-finance.json) | 0.6.6.2 |
| Mail | [latest-mail.json](latest-mail.json) | 0.2.50.2 for 0.2.50 FULL_PERFORMANCE |
| Catalog | [latest-catalog.json](latest-catalog.json) | 0.10.38 for 0.10.37 |

Control Center **0.9.80.1** provides four separate Check Update buttons, per-channel pending packages, individual saved catalog URLs, and per-module rollback. Catalog shows its installed version without executing the Catalog plugin.

To enable the Catalog channel on HUB **0.9.79.1 or 0.9.80**, install Control **0.9.80.1**. The field **"Адрес каталога обновлений"** accepts a **JSON feed**, not a TAR.GZ archive.

1. In the existing **ХАБ** panel, temporarily set its feed to `https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-control.json`, click **Сохранить адрес**, then **Проверить обновления ХАБ** and install the verified **0.9.80.1** package.
2. Refresh the page. Return the **ХАБ** feed to `https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-hub.json` and save it.
3. Use the new **Каталог** panel to check and install Catalog **0.10.36**.

The bootstrap uses the native HUB package format but replaces only three Control files. It preserves HUB/Agent files, their private manifest and the installed Agent version. Existing downgrade checks remain enabled. The former Control 0.9.78.1 bootstrap is older than HUB 0.9.79.1/0.9.80 and is not the package to install on those versions. See [the corrected Control installation instructions](releases/FELICE_CONTROL_v0_9_80_1_NOTES.md).

For convenience the controller-specific feed is [latest-control.json](latest-control.json). The original [latest.json](latest.json) **remains the legacy FINANCE feed** so older installations continue working. Do not change it to HUB, Mail or Catalog.

Each channel's manifest includes a code-only HTTPS URL; published feed SHA-256 is checked when present, and individual files are integrity-checked by the installer. FINANCE, Mail and Catalog generic packages support before-file SHA-256 safeguards. Catalog additionally checks its base release and the version in its payload. Installations are **explicitly approved by an administrator**, never automatic. Packages are **not digitally signed**: SHA-256 detects tampering relative to the feed, but the feed must be trusted.

**HUB / Agent:** 0.9.81 investigates saved Avito data gaps: available history ranges, incomplete item metrics, expense breakdown attempts, synchronization logs and the saved collection queue. Findings and the next step are visible in the answer and decision card, including a repeated review of the original periods. Ordinary synchronization records status observations from reads it already performs and preserves previous expense evidence after a failed optional write. Current observations do not reconstruct historical events; no new API method or automatic backfill is added. Targets HUB 0.9.80. Use the HUB feed `https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-hub.json`, then **Службы Хаба → FELICE Agent → Чистый перезапуск с проверкой** to verify the running version and code SHA. All CI gates passed, including native MariaDB, PHP and Chromium. See [release notes](docs/MANAGEMENT_RELEASE_0_9_81.md), [checks](releases/FELICE_HUB_v0_9_81_CHECKS.json), [successful CI](https://github.com/S01nechnaya/felice-releases/actions/runs/47327215058) and [the underlying management workflow](docs/MANAGEMENT_RELEASE_0_9_79.md). Production installation and data availability remain separate checks.

**Mail:** 0.2.50.2 is a `felice.control.v1` TAR.GZ update for the verified **0.2.50 FULL_PERFORMANCE** build. Exact source-file SHA-256 checks remain required. It preserves the installed `index.php` and synchronization optimizations while adding thread-wide bulk actions. See [release notes](releases/FELICE_MAIL_v0_2_50_2_NOTES.md). Refresh the Mail page with Ctrl+F5 after installation. Do not point the feed to an unsupported ZIP archive.

**FINANCE:** The **0.6.6.2** CSRF payment-window fix has a corrected strict source-hash package for the **LF line-ending variant** of the existing `modules/payment/actions/form.php` and `submit.php`. The previous package expected CRLF from a source ZIP; the server has not yet been individually hashed. This is a safe, exact-hash compatibility attempt, not a bypass: if either deployed file differs, the installer refuses to overwrite it. **No code changes** relative to the original 0.6.6.2; only two preinstall SHA-256 values in `felice-control.json` changed. The other three manifest entries and protections are identical. Package: [LF compatibility TAR.GZ](releases/FELICE_FINANCE_v0_6_6_2_PAYMENT_TOKEN_LF_COMPAT.tar.gz). [Release notes](releases/FELICE_FINANCE_v0_6_6_2_LF_COMPAT_NOTES.md) · [Checks](releases/FELICE_FINANCE_v0_6_6_2_LF_COMPAT_CHECKS.json). Source version remains 0.6.6.1 and schema 23; no payment retry or auto-payout is added. Recheck a fresh package in CONTROL before manual install. Production behavior is still unverified.

**Catalog:** 0.10.38 restores lost native revision invoice lines from a prepared inventory without recounting items or touching native storage locations (27/247), weights (27/717) or stock. The new **«Вернуть в начало»** action accepts the original fully emptied, unposted revision or another empty, unposted revision. It uses saved deltas and unit costs, blocks already posted or partly linked documents, and updates revision-line references in one transaction. Targets exact Catalog 0.10.37 with before-file SHA-256 checks; existing revision PHP action V7 remains unchanged. See [release notes](releases/FELICE_CATALOG_v0_10_38_NOTES.md) and [checks](releases/FELICE_CATALOG_v0_10_38_CHECKS.json).

