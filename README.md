# FELICE releases

Public distribution channel for FELICE Control Center. This repository contains installable **code-only** updates, not customer data, database dumps or credentials.

FELICE Control Center: save this HTTPS feed URL once:

`https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest.json`

Then select **Проверить обновления** followed by **Установить** only after reviewing the release. Installation is not automatic. Packages are not digitally signed; SHA-256 integrity and expected-before-file checks apply.

Current package: **FELICE FINANCE 0.6.5.6.1**. Compatible 3-file revision that **does not overwrite customized `includes/layout_bottom.php`**. It defers customer-wide reconciliation from the order widget to a link to the existing client page. The server verifies each previous file's SHA-256 and refuses mismatches. No DB migrations are included.

Previous package **FINANCE 0.6.5.6** remains in the `releases/` folder only for audit/history. Do not retry it on servers with a customized `layout_bottom.php`.
