# FELICE FINANCE 0.6.6.0 — согласованные хеши всей исходной версии (08.12.2026)

После исправления ожидаемого хеша `application_top.php` серверный FELICE CONTROL 0.9.80.1 сообщил несовпадение **`classes/schema.php`**. Проблема оказалась системной: исходный ZIP содержит PHP-файлы CRLF, а часть установок CONTROL — LF. Исправлять предположительно по одному файлу нельзя.

## Что исправлено

Полный набор из шести существующих файлов теперь использует контрольные суммы варианта LF той же исходной версии 0.6.5.6.6. Для `application_top.php` это проверенный SHA-256 официального релиза 0.6.5.6.6; для `classes/counterparties.php` и представления контрагента версии LF дополнительно подтверждены `before_sha256` официального обновления 0.6.5.6.7; хеши `classes/schema.php` и `menu.php` вычислены из содержимого исходного ZIP после **единственного преобразования** CRLF→LF. `module_manifest.json` не менял переносы строк.

| Исходный файл | Ожидаемый SHA-256 |
| --- | --- |
| `felice_finance/application_top.php` | `1320af7d8f6866199b1c0fc8582195075eeb3c5919e8d36bb77d35318353045b` |
| `felice_finance/classes/schema.php` | `a839ad12bd29c6b41b32ae497f8e986b6321bccf3fc2bc9555fa26fddcc42345` |
| `felice_finance/menu.php` | `2429c1cb80a9e66e4870bd0d970e6bd48fbb8133d0bfb975d5c1d14c374e6b80` |
| `felice_finance/module_manifest.json` | `e8987b663a9eaeea5804b48d6f6e2bcee0dede553d33ae331d9ad6889626b82d` |
| `felice_finance/classes/counterparties.php` | `f922aa417db1ddff681c5b166d3ed43d10b7c9d90fa8e2fe8ccede783a368bdd` |
| `felice_finance/modules/counterparty/views/index.php` | `46cefdc868cf5b4f0c7a67df1aba3c82a349be2ff23dc1e13851a1e5eddb538d` |

**Важно:** фактические хеши сервера не считывались, поэтому совпадение `schema.php` и `menu.php` с LF-вариантом пока является обоснованным предположением. Если серверный файл имеет дополнительные локальные изменения, пакет его **не перезапишет**. Проверка каждого из шести файлов обязательна; `before_sha256` не отключён. Четыре новых файла зарплаты по-прежнему имеют `before_sha256: null`.

## Что включено

Тот же набор из 10 файлов: изменения контрагента 0.6.5.6.7 и отчёты по эффективности продавцов с предварительным расчётом премии по оплаченной прибыли (0.6.6.0). Все 10 файлов полезной нагрузки **побайтно совпадают** с предыдущим опубликованным релизом; изменён только `felice-control.json` внутри обновления.

## Установка

1. До установки рекомендуется сделать резервную копию БД и каталога `felice_finance`.
2. В **FELICE CONTROL → Финансы** нажмите **«Отменить»** у ранее скачанного пакета.
3. Нажмите **«Проверить обновления Финансы»** — каталог `latest-finance.json` содержит новый URL архива.
4. После успешного контроля файлов подтвердите установку версии **0.6.6.0**.
5. Затем штатно обновите схему FINANCE 22 → 23 в настройках модуля.

## Если контроль снова обнаружит изменённый файл

Повторное изменение манифеста без проверки сервера недопустимо. Вместо серии установок выполните **одну read-only проверку** SHA-256 всех шести файлов в корне CRM, где расположен каталог `plugins/felice_finance`:

```bash
cd /home/dima/sites/lk.felice.ru/plugins || exit 1
sha256sum \
  felice_finance/application_top.php \
  felice_finance/classes/schema.php \
  felice_finance/menu.php \
  felice_finance/module_manifest.json \
  felice_finance/classes/counterparties.php \
  felice_finance/modules/counterparty/views/index.php
```

Команда ничего не изменяет и не раскрывает данные клиентов. По её результату можно подготовить один точный совместимый пакет, не выключая контроль целостности.

**Архив:** `https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/FELICE_FINANCE_v0_6_6_0_BASE6_LF_RECONCILED_ALL.tar.gz`

**SHA-256 архива:** `2b66ff0f77efe8bf8cc3a5100a54fdf58d6cb66f0449423b4c3dd36fac2c6336`

Реальная установка и сверка расчёта на базе CRM в этом окружении не выполнены. Выплаты заработной платы отключены.
