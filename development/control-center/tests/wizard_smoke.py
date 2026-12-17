"""Round-trip a locally built wizard ZIP on disposable CRM fixtures, via Chromium.

    python3 tests/wizard_smoke.py --archive /path/to/transition.zip [--screenshots /path/to/screens]

FELICE_TRANSITION_PLUGINS points to a detached legacy snapshot. Only six code
files checked by transition.check() are copied. The default router and users are fixtures. FCC_CRM_SNAPSHOT_ZIP optionally
exercises the original route parser, menu loader, action and view dispatch.
Run only with the trusted ZIP built from this checkout, never a third-party ZIP.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile

from playwright.sync_api import sync_playwright

from browser_smoke import ROUTE, SECTIONS, check, serve

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import transition as tx


WIZARD = "index.php?module=felice_transition/wizard/index"
INBOX = "index.php?module=felice_messengers/inbox/index"
OLD = ["index.php?module=felice_hub/" + name + "/index" for name in ("control_center", "updates")]
WIZARD_FILES = {
    "plugins/felice_transition/" + name for name in (
        "classes/config.php", "classes/engine.php", "classes/payload.php",
        "modules/wizard/actions/index.php", "modules/wizard/views/index.php",
    )
}
CONFIG = b"<?php\n// preserve this comment\ndefine('AVAILABLE_PLUGINS','felice_hub,example_local');\n"

# Dispatch only the fixed routes used below. PHP request state is rebuilt on
# every visit. In particular we read the actual modified plugin registration.
ROUTER = r'''<?php
session_start();
require __DIR__.'/config/server.php';
define('DIR_FS_CATALOG', __DIR__.'/');
define('IS_AJAX', false);
define('CFG_2STEP_VERIFICATION_ENABLED', 1);
define('CFG_ENABLE_GUEST_LOGIN', 1);
define('CFG_GUEST_LOGIN_USER', 29);
$persona = $_GET['persona'] ?? 'admin';
$app_user = $persona === 'anonymous' ? [] : ['id'=>$persona === 'guest' ? 29 : 17,
    'group_id'=>$persona === 'member' ? 5 : 0];
$_SESSION['app_logged_users_id'] = $app_user['id'] ?? null;
$two_step_verification_info = ['is_checked'=>$persona !== 'pending'];
$_SESSION['two_step_verification_info'] = $two_step_verification_info;
$app_module_action = '';
function url_for($route, $params='', $hide_session=false) {
    return 'index.php?module='.$route.($params === '' ? '' : '&'.$params);
}
$fixtureRoutes = [
    'felice_transition/wizard/index'=>'felice_transition/modules/wizard',
    'felice_control/control_center/index'=>'felice_control/modules/control_center',
    'felice_messengers/inbox/index'=>'felice_messengers/modules/inbox',
    'felice_hub/control_center/index'=>'felice_hub/modules/control_center',
    'felice_hub/updates/index'=>'felice_hub/modules/updates',
];
$fixtureRoute = $_GET['module'] ?? '';
if (!isset($fixtureRoutes[$fixtureRoute])) {http_response_code(404); exit;}
$fixtureDir = __DIR__.'/plugins/'.$fixtureRoutes[$fixtureRoute];
if (!is_file($fixtureDir.'/actions/index.php')) {http_response_code(404); exit;}
[$fixturePlugin,$app_module,$app_action] = explode('/',$fixtureRoute);
$app_plugin_path = 'plugins/'.$fixturePlugin.'/';
if (is_file($fixtureDir.'/module_top.php')) require $fixtureDir.'/module_top.php';
$app_plugin_menu = [];
foreach (explode(',', AVAILABLE_PLUGINS) as $fixtureName) {
    if (!in_array($fixtureName,['felice_hub','example_local','felice_control','felice_messengers'],true)) {
        http_response_code(500); exit('Unexpected plugin registration');
    }
    $fixtureMenu = __DIR__.'/plugins/'.$fixtureName.'/menu.php';
    if (is_file($fixtureMenu)) require $fixtureMenu;
}
require $fixtureDir.'/actions/index.php';
?><!doctype html><html lang="ru"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:,"><style>body{margin:12px;font:14px Arial,sans-serif}
#fixture-menu{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:12px}
#fixture-menu a{color:#326675;text-decoration:none}</style></head>
<body><nav id="fixture-menu">
<?php foreach ($app_plugin_menu['menu'] ?? [] as $fixtureItem): ?>
<a href="<?=htmlspecialchars($fixtureItem['url'], ENT_QUOTES, 'UTF-8')?>"><?=htmlspecialchars($fixtureItem['title'])?></a>
<?php endforeach; ?>
</nav><?php require $fixtureDir.'/views/index.php'; ?></body></html>
'''


def snapshot(folder):
    result = {}
    for path in sorted(folder.rglob("*")):
        check(not path.is_symlink(), f"Unexpected link {path.name}")
        if path.is_file():
            result[path.relative_to(folder).as_posix()] = (
                hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mode & 0o777)
    return result


def route_fixture(crm):
    """Use only hash-checked dispatch code. Never use live settings, session or database."""
    source = os.environ.get('FCC_CRM_SNAPSHOT_ZIP')
    if not source:
        return ROUTER
    with zipfile.ZipFile(source) as z:
        def code(name, digest):
            data = z.read(name)
            check(tx.sha(data) == digest, f"Unverified router file {name}")
            return data.decode().splitlines()
        loader = code('includes/plugins_menu.php', 'bbcac53224fa366d1d73040ff2db9771f687428ee884a871b6b6dbcb9ace6aa7')
        (crm/'includes').mkdir()
        (crm/'includes/plugins_menu.php').write_text('\n'.join(loader)+'\n')
        route = code('includes/application_top.php', '0ca8f8d461f38ec7a8753b1ed14f9c982462870cf7f596a108f6ae4df885db08')
        action = code('index.php', '438b61fce3e18a07557784f922703f51d61ca9080ca6d57cccbbf9bb688c0d3b')
        view = code('template/layout.php', 'f10aaa1746dc00352a581f353598178ee63824bf55c111775bc3c767c569c2b8')
    start = ROUTER.index('[$fixturePlugin,')
    end = ROUTER.index('?><!doctype')
    dispatch = '\n'.join(route[164:190]+action[18:32])
    template = '\n'.join(view[180:185])
    return (ROUTER[:start]+dispatch+'\n'+ROUTER[end:]).replace("require $fixtureDir.'/views/index.php';",template+'\n')


def fixture(site, archive, sources):
    crm = site / "crm"
    plugins = crm / "plugins"
    private = site / "felice_private"
    for rel, data in sources.items():
        dest = plugins / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    (plugins / "example_local").mkdir()
    (plugins / "example_local/menu.php").write_bytes(b"<?php // unrelated plugin\n")
    (plugins / "example_local/marker.txt").write_bytes(b"untouched")
    (plugins / "felice_hub/modules/dashboard/actions").mkdir(parents=True)
    (plugins / "felice_hub/modules/dashboard/actions/index.php").write_bytes(b"<?php // stub\n")
    (crm / "config").mkdir()
    (crm / "config/server.php").write_bytes(CONFIG)
    (crm / "config/server.php").chmod(0o640)
    (crm / "index.php").write_text(route_fixture(crm), encoding="utf-8")
    (private / ".felice_updater/control").mkdir(parents=True)
    (private / "module_manifest.json").write_text(json.dumps({"release": "0.9.84"}))
    (private / ".felice_updater/control/feeds_v2.json").write_text("{}")
    with zipfile.ZipFile(archive) as package:
        paths = package.namelist()
        check(len(paths) == len(WIZARD_FILES) and set(paths) == WIZARD_FILES,
              "Archive must contain only the five wizard files")
        for rel in WIZARD_FILES:
            check(package.getinfo(rel).file_size < 2 * 1024 * 1024, "Unexpected wizard file size")
            path = crm / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(package.read(rel))
    return crm, private


def exercise(browser, site, archive, sources, width, screenshots):
    early = tx.CONTROL not in sources
    crm, private = fixture(site, archive, sources)
    plugins = crm / "plugins"
    original = snapshot(crm)
    protected = snapshot(private)
    errors = []
    posts = []
    context = browser.new_context(service_workers="block", viewport={"width": width, "height": 900})
    context.set_default_timeout(5000)
    with serve(crm) as origin:
        wizard = origin + WIZARD

        def local_only(route):
            request = route.request
            if request.url.startswith(origin) and request.method == 'GET':
                route.continue_()
            elif request.method == 'POST' and request.url == wizard:
                posts.append(request.url)
                route.continue_()
            else:
                errors.append(f"Unexpected {request.method} {request.url}")
                route.abort()

        def no_socket(ws):
            errors.append("Unexpected WebSocket " + ws.url)
            ws.close()

        context.route("**/*", local_only)
        context.route_web_socket("**/*", no_socket)
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def inspect(name):
            body = page.locator("body").inner_text()
            check(not re.search(r"(?:Warning|Fatal error|Notice|Deprecated|Parse error):", body),
                  f"PHP diagnostic at {name}: {body[:500]}")
            check(page.evaluate("document.documentElement.scrollWidth") <= width,
                  f"Horizontal overflow at {name} ({width}px)")
            check(not errors, str(errors))
            if screenshots and not early:
                page.screenshot(path=screenshots / f"wizard-{name}-{width}.png", full_page=True)

        def post(button):
            with page.expect_response(lambda response: response.request.method == 'POST') as pending:
                button.click()
            check(pending.value.status in (302, 303), f"Wizard POST status {pending.value.status}")
            page.wait_for_load_state("load")
            check(page.url == wizard, "Wizard must return to the same fixed route")
            check(page.locator('.fct').count() == 1, "Missing wizard after POST")

        for persona in ('anonymous', 'guest', 'member', 'pending'):
            response = page.goto(wizard + "&persona=" + persona)
            check(response.status == 403 and not page.locator('.fct').count(), f"Unexpected access for {persona}")
        check(page.goto(wizard).status == 200 and page.locator('.fct').count() == 1, "Missing wizard")
        inspect("ready")
        check(snapshot(crm) == original and snapshot(private) == protected, "GET must not mutate files")
        apply = page.get_by_role("button", name="Перейти на новую архитектуру", exact=True)
        check(apply.count() == 1, "Wizard not ready: " + page.locator('.fct').inner_text()[:750])
        post(apply)
        inspect("applied")
        expected = CONFIG.replace(b"felice_hub,example_local", b"felice_hub,example_local,felice_control,felice_messengers")
        check((crm / "config/server.php").read_bytes() == expected,
              "Unexpected registration: " + page.locator('.fct').inner_text()[:750])
        if early:
            check(not (plugins/tx.CONTROL).exists() and (plugins/tx.UPDATES).read_bytes() == tx.REDIRECT,
                  "Wrong early HUB routing")
        else:
            tx.check(plugins, "after")
        check(page.locator('#fixture-menu a').all_inner_texts() == ["ХАБ", "FELICE Control", "Мессенджеры"],
              "Registered menu not available exactly once")
        open_center = page.get_by_role("link", name="Открыть Контрол-центр", exact=True)
        with page.expect_response(origin + ROUTE) as landing:
            open_center.click()
        page.wait_for_load_state("load")
        check(landing.value.status == 200 and page.locator('.fcc .fc-record').count() == 6,
              "Wizard did not open the full Control home")
        inspect("overview")
        for old in (OLD[1:] if early else OLD):
            response = page.goto(origin + old)
            prior = response.request.redirected_from
            check(response.status == 200 and prior and prior.url == origin + old
                  and page.url == origin + ROUTE + "&section=hub", f"Incorrect legacy redirect {old}")
        for key, title in SECTIONS.items():
            dest = origin + ROUTE + "&section=" + key
            link = page.locator(f'.fcc nav a[href$="section={key}"]')
            with page.expect_response(dest) as pending:
                link.click()
            page.wait_for_load_state("load")
            check(pending.value.status == 200 and page.url == dest and title in page.locator('.fcc h2').inner_text(),
                  f"Could not open {key}")
            inspect(key)
        check(page.goto(origin + INBOX).status == 200 and page.locator("#fm-inbox").count() == 1,
              "Messenger plugin not available")
        inspect("inbox")
        check(page.goto(wizard).status == 200, "Cannot return to transition")
        form = page.locator('form:has(input[name="operation"][value="restore"])')
        check(form.count() == 1, "Missing restore action")
        enclosing = form.locator("xpath=ancestor::details[not(@open)]/summary")
        if enclosing.count():
            enclosing.first.click()
        form.locator('input[type="checkbox"][name="confirm"][value="yes"]').check()
        post(form.locator("button"))
        inspect("restored")
        if not early:
            check(tx.check(plugins, "before") == sources, "Original legacy files were not restored")
        check(snapshot(crm) == original, "CRM files or file permissions changed after round-trip")
        check(not any((plugins / name).exists() for name in ("felice_messengers","felice_control")),
              "Newly installed plugin directories remain after rollback")
        after = snapshot(private)
        check(all(after.get(p) == digest for p, digest in protected.items()), "Private files were modified")
        check(posts == [wizard, wizard], "Unexpected state-changing requests")
        context.close()
        check(not errors, str(errors))
    print(f"OK {width}px: 4 denials, GET, apply, {1 if early else 2} redirects, 6 sections, inbox, restore, no external traffic")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    source = os.environ.get("FELICE_TRANSITION_PLUGINS")
    if not source:
        parser.error("Provide FELICE_TRANSITION_PLUGINS pointing to a detached legacy fixture")
    originals = tx.check(Path(source), "before")
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        chromium = os.getenv("CHROMIUM_EXECUTABLE_PATH")
        if not chromium and not Path(pw.chromium.executable_path).exists():
            chromium = shutil.which("chromium") or shutil.which("chromium-browser")
        browser = pw.chromium.launch(headless=True, executable_path=chromium)
        try:
            for width in (390, 1280):
                with tempfile.TemporaryDirectory(prefix="fcc-transition-") as temp:
                    exercise(browser, Path(temp), args.archive, originals, width, args.screenshots)
            source = os.environ.get('FCC_CRM_SNAPSHOT_ZIP')
            if source:
                with zipfile.ZipFile(source) as z:
                    early = {rel:z.read('plugins/'+rel) for rel in (tx.MENU,tx.TOP,tx.UPDATES)}
                check(tx.sha(early[tx.MENU])=='e8319f5c36a8a419b702630b1b539fc232a9984ab2d438beaff5d225ee7b65e1',
                      'Unverified early HUB menu')
                for rel in [tx.TOP,tx.UPDATES]:
                    check(tx.sha(early[rel]) == tx.UPDATES_LF[rel], 'Unverified early HUB entry')
                with tempfile.TemporaryDirectory(prefix="fcc-early-") as temp:
                    exercise(browser, Path(temp), args.archive, early, 1280, None)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
