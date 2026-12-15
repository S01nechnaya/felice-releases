# OpenCart native installer fixture

`install.php` is an unmodified copy of the OpenCart 3.0.3.8 controller from
<https://github.com/opencart/opencart/blob/3.0.3.8/upload/admin/controller/marketplace/install.php>.

Upstream Git blob SHA-1: `d397ea5d1411e497aa971ad547da3b9920f0ecd0`.
The regression test verifies this identity before executing the actual `move()` method.

Copyright belongs to the OpenCart contributors. The upstream GPL version 3
license is included unchanged as `license.txt`, from
<https://github.com/opencart/opencart/blob/3.0.3.8/license.txt>.
License Git blob SHA-1: `3e946e616c65d0d05a3b8549029583d8b8faa71a`.

This test stubs only the surrounding controller registry, permissions, language,
response, URL builder and extension-path database recorder. It extracts the
actual release ZIP into a temporary staging directory and calls the unchanged
upstream implementation. No shop database or live website is used.

The positive case checks every installed payload file against the release
manifest, including overwriting an older module file. The negative control adds
the previously shipped `catalog/view/stylesheet` path to a copy of that ZIP and
proves that the native installer rejects it before writing any destination.
This fixture is not included in the distributable module ZIP.
