"""Manual, offline navigation smoke test. Requires PHP CLI and Playwright Python.

    python3 tests/browser_smoke.py [--screenshots /path/to/ui-qa]

Set CHROMIUM_EXECUTABLE_PATH to use an existing local Chromium binary.
The test never submits a form or calls the real CRM.
"""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

from playwright.sync_api import sync_playwright


SOURCE = Path(__file__).resolve().parents[1] / "plugins"
ROUTE = "index.php?module=felice_control/control_center/index"
SECTIONS = {
    "hub": "ХАБ", "finance": "Финансы", "mail": "Почта",
    "messengers": "Мессенджеры", "catalog": "Каталог", "other": "Другие плагины",
}

# Keep the router fixed. The query string must never select a file to include.
STUB = r'''<?php
session_start();
$_SESSION['app_logged_users_id'] = 17;
define('AVAILABLE_PLUGINS', 'felice_control,felice_messengers,felice_finance,example_local');
define('IS_AJAX', false);
$persona = $_GET['persona'] ?? 'admin';
$app_user = $persona === 'guest' ? [] : ['id' => 17, 'group_id' => $persona === 'admin' ? 0 : 3];
function url_for($route, $params = '') {
    return 'index.php?module=' . $route . ($params === '' ? '' : '&' . $params);
}
$app_plugin_menu = [];
require __DIR__ . '/plugins/felice_control/menu.php';
$fixtureMenu = $app_plugin_menu['menu'] ?? [];
header('X-Fixture-Menu: ' . count($fixtureMenu));
$fixtureDir = __DIR__ . '/plugins/felice_control/modules/control_center';
if (isset($_GET['module'])) {
    if ($_GET['module'] !== 'felice_control/control_center/index') { http_response_code(404); exit; }
    require $fixtureDir . '/actions/index.php';
}
?><!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,">
<style>body{margin:12px;font:14px Arial,sans-serif}
#fixture-menu{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:12px}</style>
</head><body>
<div id="fixture-menu">
<?php foreach ($fixtureMenu as $fixtureItem): ?>
    <strong><?=htmlspecialchars($fixtureItem['title'])?></strong>
    <?php foreach ($fixtureItem['submenu'] as $fixtureLink): ?>
        <a href="<?=htmlspecialchars($fixtureLink['url'], ENT_QUOTES, 'UTF-8')?>"><?=htmlspecialchars($fixtureLink['title'])?></a>
    <?php endforeach; ?>
<?php endforeach; ?>
</div>
<?php if (isset($_GET['module'])) require $fixtureDir . '/views/index.php'; ?>
</body></html>
'''


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def fixture(site):
    crm = site / "crm"
    plugins = crm / "plugins"
    for name in ("felice_control", "felice_messengers"):
        shutil.copytree(SOURCE / name, plugins / name)
    action = plugins / "felice_finance/modules/dashboard/actions/index.php"
    action.parent.mkdir(parents=True)
    action.touch()
    (plugins / "felice_finance/module_manifest.json").write_text('{"version":"0.0.1"}')
    (plugins / "example_local").mkdir()
    (plugins / "example_local/menu.php").touch()
    (crm / "index.php").write_text(STUB, encoding="utf-8")
    return crm


@contextmanager
def serve(crm):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        address = reserve.getsockname()
    host = "%s:%s" % address
    log = crm.parent / "server.log"
    with log.open("wb") as stream:
        process = subprocess.Popen([
            "php", "-d", "session.save_path=" + str(crm.parent), "-d", "display_errors=1",
            "-d", "allow_url_fopen=0", "-d", "disable_functions=curl_exec,curl_multi_exec,"
            "fsockopen,pfsockopen,stream_socket_client,gethostbynamel,dns_get_record",
            "-S", host, "-t", str(crm),
        ], cwd=crm, stdout=stream, stderr=stream)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("PHP stopped before startup")
                try:
                    with socket.create_connection(address, timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.03)
            else:
                raise TimeoutError("PHP startup timeout")
            yield "http://" + host + "/"
        except Exception:
            print(log.read_text(errors="replace")[-2000:])
            raise
        finally:
            process.terminate()
            process.wait(timeout=5)


def exercise(browser, origin, screenshots):
    errors = []
    context = browser.new_context(service_workers="block")
    context.set_default_timeout(5000)

    def local_only(route):
        req = route.request
        if req.url.startswith(origin) and req.method == "GET":
            route.continue_()
        else:
            errors.append(f"Unexpected {req.method} {req.url}")
            route.abort()

    def no_socket(ws):
        errors.append("Unexpected WebSocket " + ws.url)
        ws.close()

    context.route("**/*", local_only)
    context.route_web_socket("**/*", no_socket)
    page = context.new_page()
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    links = {key: f"{origin}{ROUTE}&section={key}" for key in SECTIONS}
    for role in ("guest", "member"):
        for url in links.values():
            response = page.goto(url + "&persona=" + role)
            check(response.status == 403 and response.headers.get("x-fixture-menu") == "0"
                  and not page.locator(".fcc").count(), f"Access for {role} at {url}: {response.status}")

    for width in (390, 1280):
        page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
        page.goto(origin + ROUTE)
        check(page.locator(".fcc h2").inner_text() == "Модули CRM", "Independent Control landing")
        check(page.locator(".fcc .fc-record").count() == 6, "All branches on landing")
        check(page.evaluate("document.documentElement.scrollWidth") <= width, "Overview overflow")
        if screenshots:
            page.screenshot(path=screenshots / f"home-{width}.png", full_page=True)
        page.goto(origin + "index.php")
        menu = page.locator("#fixture-menu a")
        check(menu.all_inner_texts() == list(SECTIONS.values()), "Missing or reordered CRM links")
        for selector in ("#fixture-menu a", ".fcc nav a"):
            for index, (key, label) in enumerate(SECTIONS.items()):
                anchors = page.locator(selector)
                check(anchors.count() == len(SECTIONS), f"{width}px: expected six links in {selector}")
                link = anchors.nth(index)
                check(link.evaluate("a => a.href") == links[key], f"{selector}: wrong link for {key}")
                with page.expect_response(links[key]) as pending:
                    link.click()
                response = pending.value
                page.wait_for_load_state("load")
                check(response.status == 200 and page.url == links[key], f"Navigation failed: {page.url}")
                # Check source HTML, not the DOM where '&' and '&amp;' are indistinguishable.
                html = response.text().split('id="fixture-menu">', 1)[-1].split("</div>", 1)[-1]
                check(not re.search(r'href\s*=\s*["\'][^"\']*&section=', html, re.I),
                      f"{key}: unescaped section in href")
                check(not re.search(r"(?:Warning|Fatal error|Notice|Deprecated):", page.locator("body").inner_text()),
                      f"{key}: PHP diagnostic in page")
                title = page.locator(".fcc h2").first
                check(title.is_visible() and label.casefold() in title.inner_text().casefold(),
                      f"{width}px: expected section heading {label}")
                if screenshots and selector == ".fcc nav a":
                    page.screenshot(path=screenshots / f"{key}-{width}.png", full_page=True)
                actual = page.evaluate("document.documentElement.scrollWidth")
                check(actual <= width, f"{key}: horizontal overflow {actual}px at {width}px")
                if key == "other":
                    check("example_local" in page.locator(".fcc").inner_text(), "Missing local plugin")
                check(not errors, str(errors))
        print(f"OK {width}px: CRM and Control navigation without HUB")
    context.close()
    check(not errors, str(errors))
    print("OK guest/member denials and local requests only")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path, metavar="DIR")
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fcc-browser-") as temp, sync_playwright() as pw:
        crm = fixture(Path(temp))
        chromium = os.getenv("CHROMIUM_EXECUTABLE_PATH")
        if not chromium and not Path(pw.chromium.executable_path).exists():
            chromium = shutil.which("chromium") or shutil.which("chromium-browser")
        browser = pw.chromium.launch(headless=True, executable_path=chromium)
        try:
            with serve(crm) as origin:
                exercise(browser, origin, args.screenshots)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
