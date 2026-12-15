# OpenCart Club Edition integration fixtures

These are unchanged files from [mpn2005/ocClub3](https://github.com/mpn2005/ocClub3/tree/a6c7f713aa7bddd684097dad7c19f1dee74475ab), pinned to commit `a6c7f713aa7bddd684097dad7c19f1dee74475ab`.

`sources.json` records each original source URL and Git blob SHA. Test setup checks those hashes before using the fixtures. `license.txt` is the upstream GPLv3 license in its original encoding; the JavaScript and CSS retain their upstream notices.

- `installer.php` and `installer.twig` are the native admin extension installer. The PHP integration test runs the actual controller after the actual module XML has been applied.
- `modification.php` is the native OCMOD controller. The PHP integration test calls its unchanged `refresh()` against an isolated temporary installation, instead of reimplementing XML search and replacement.
- `jquery-2.1.1.min.js`, `bootstrap.min.js`, `bootstrap.css`, and `stylesheet.css` support the browser test of the actual native upload interface and the adjacent GitHub entry.

Only test boundaries such as models, URL generation, settings storage, and template rendering are stubbed. These fixtures never enter the release payload and are never copied over shop core files.
