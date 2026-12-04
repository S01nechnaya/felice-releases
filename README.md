# FELICE releases

Public **code-only** update repository for FELICE Control Center. Never commit customer data, database dumps, CRM tokens, secrets, or credentials.

## Independent update catalogs

| Component | Catalog | State |
| --- | --- | --- |
| HUB / Agent | [latest-hub.json](latest-hub.json) | Agent 0.9.80 |
| FINANCE | [latest-finance.json](latest-finance.json) | 0.6.5.6.7 |
| Mail | [latest-mail.json](latest-mail.json) | 0.2.50.2 for 0.2.50 FULL_PERFORMANCE |
| Catalog | [latest-catalog.json](latest-catalog.json) | 0.10.36 for 0.10.35 PARTIAL_INVENTORY |

Control Center **0.9.78.1** provides four separate Check Update buttons, per-channel pending packages, individual saved catalog URLs, and per-module rollback. Catalog shows its installed version without executing the Catalog plugin.

To enable the Catalog channel in an existing Control Center, paste this direct archive URL into the release-link field and select Check Update, followed by Install:

`https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/FELICE_CONTROL_v0_9_78_1_CATALOG_CHANNEL.tar.gz`

The older interface identifies this bootstrap as **HUB**, because it uses the native package format. The package replaces only three Control files; HUB/Agent files, their private manifest and installed Agent version are preserved. The verified sequence is Control 0.9.75.2 on HUB 0.9.78 → Control 0.9.78.1 → Catalog 0.10.35 to 0.10.36. Refresh the page after installing Control, then use the new Catalog panel. See [Control installation notes](releases/FELICE_CONTROL_v0_9_78_1_NOTES.md).

For convenience the controller-specific feed is [latest-control.json](latest-control.json). The original [latest.json](latest.json) **remains the legacy FINANCE feed** so older installations continue working. Do not change it to HUB, Mail or Catalog.

Each channel's manifest includes a code-only HTTPS URL; published feed SHA-256 is checked when present, and individual files are integrity-checked by the installer. FINANCE, Mail and Catalog generic packages support before-file SHA-256 safeguards. Catalog additionally checks its base release and the version in its payload. Installations are **explicitly approved by an administrator**, never automatic. Packages are **not digitally signed**: SHA-256 detects tampering relative to the feed, but the feed must be trusted.

**HUB / Agent:** 0.9.80 checks that a management proposal has the correct scope, real evidence and visible expected result, completion criteria and next step. One prohibition parser and the actual execution policy govern request handling and diagnostics. Evidence collection is reviewed against the original historical periods; it is not measured as advertising impact or marked as completed automatically. Older untyped decisions are preserved, and new typed proposals use separate cards. Targets HUB 0.9.79.1. After installation use **Службы Хаба → FELICE Agent → Чистый перезапуск с проверкой** to verify the running version and code SHA. All CI gates passed, including native MariaDB, PHP and Chromium. See [release notes](docs/MANAGEMENT_RELEASE_0_9_80.md), [checks](releases/FELICE_HUB_v0_9_80_CHECKS.json), [successful CI](https://github.com/S01nechnaya/felice-releases/actions/runs/47313489401) and [the underlying management workflow](docs/MANAGEMENT_RELEASE_0_9_79.md). Production installation and data availability remain separate checks.

**Mail:** 0.2.50.2 is a `felice.control.v1` TAR.GZ update for the verified **0.2.50 FULL_PERFORMANCE** build. Exact source-file SHA-256 checks remain required. It preserves the installed `index.php` and synchronization optimizations while adding thread-wide bulk actions. See [release notes](releases/FELICE_MAIL_v0_2_50_2_NOTES.md). Refresh the Mail page with Ctrl+F5 after installation. Do not point the feed to an unsupported ZIP archive.

**FINANCE:** 0.6.5.6.7 shows the specific orders counted by the counterparty financial-check warning. The card includes native order links and reasons, independent of the current balance filter, with record permissions and separate general loading errors. Install over verified 0.6.5.6.6. Financial totals and the existing quantity-first return window are preserved; no automation code changes are needed. See [release notes](releases/FELICE_FINANCE_v0_6_5_6_7_NOTES.md) and [verification](releases/FELICE_FINANCE_v0_6_5_6_7_CHECKS.json).

**Catalog:** 0.10.36 replaces the counted warehouse's cells with the inventory result in native product field 27/247 while preserving other warehouses. Uncounted rows remain untouched. Includes the unchanged latest revision action V7; updating plugin files does not edit CRM automation code. The guarded TAR.GZ targets the verified 0.10.35 PARTIAL_INVENTORY build; a full manual ZIP is also available. See [Catalog release notes](releases/FELICE_CATALOG_v0_10_36_NOTES.md) and [verification](releases/FELICE_CATALOG_v0_10_36_CONTROL_CHECKS.json).

