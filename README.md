# FELICE releases

Public **code-only** update repository for FELICE Control Center. Never commit customer data, database dumps, CRM tokens, secrets, or credentials.

## Independent update catalogs

| Component | Catalog | State |
| --- | --- | --- |
| HUB / Agent | [latest-hub.json](latest-hub.json) | Agent 0.9.76 |
| FINANCE | [latest-finance.json](latest-finance.json) | 0.6.5.6.6 |
| Mail | [latest-mail.json](latest-mail.json) | 0.2.50.2 for 0.2.50 FULL_PERFORMANCE |

Control Center **0.9.75.2** provides three separate Check Update buttons, per-channel pending packages, individual saved catalog URLs, and per-module rollback.

To upgrade an existing Control Center 0.9.75.1 **before** updating Agent, paste this direct archive URL into the old "Ссылка на релиз HUB, FINANCE или Mail" field and select Check Update, followed by Install:

`https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/FELICE_HUB_v0_9_75_2_CONTROL_THREE_CHANNELS.tar.gz`

For convenience the controller-specific feed is [latest-control.json](latest-control.json). The original [latest.json](latest.json) **remains the legacy FINANCE feed** so older installations continue working. Do not change it to HUB or Mail.

Each channel's manifest includes a code-only HTTPS URL; published feed SHA-256 is checked when present, and individual files are integrity-checked by the installer. FINANCE and Mail generic packages support before-file SHA-256 safeguards. Installations are **explicitly approved by an administrator**, never automatic. Packages are **not digitally signed**: SHA-256 detects tampering relative to the feed, but the feed must be trusted.

**Mail:** 0.2.50.2 is a `felice.control.v1` TAR.GZ update for the verified **0.2.50 FULL_PERFORMANCE** build. Exact source-file SHA-256 checks remain required. It preserves the installed `index.php` and synchronization optimizations while adding thread-wide bulk actions. See [release notes](releases/FELICE_MAIL_v0_2_50_2_NOTES.md). Refresh the Mail page with Ctrl+F5 after installation. Do not point the feed to an unsupported ZIP archive.

**FINANCE:** 0.6.5.6.6 allows entering return quantities immediately: nonempty input selects the item and clearing the field removes it from the return. Manual checkbox selection remains available in the movable, resizable window. Install over verified 0.6.5.6.5. The existing PHP action stays compatible and both process JavaScript fields stay empty. See [release notes](releases/FELICE_FINANCE_v0_6_5_6_6_NOTES.md). Native permissions, return validation, retry protection and expected-before-file checks are preserved.





