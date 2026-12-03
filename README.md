# FELICE releases

Public distribution channel for FELICE Control Center. This repository contains installable **code-only** updates, not customer data, database dumps or credentials.

FELICE Control Center: save this HTTPS feed URL once:

`https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest.json`

Then select **Проверить обновления** followed by **Установить** only after reviewing the release. Installation is not automatic. Releases are not digitally signed; SHA-256 integrity checks are performed by the installer but do not authenticate the publisher.

Current package: **FELICE FINANCE 0.6.5.6**, a targeted update from FINANCE 0.6.5.5 to defer expensive customer-wide reconciliation until requested. The server verifies each previous file's SHA-256 and refuses mismatches. No DB migrations are included.
