#!/usr/bin/env python3
"""Prepare reversible HUB route changes from a detached CRM plugins snapshot.

Reads six pinned code files. Never executes PHP, installs a plugin, edits the
snapshot, follows plugin symlinks or collects configuration, receipts or data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile


MENU = 'felice_hub/menu.php'
CONTROL = 'felice_hub/modules/control_center/actions/index.php'
UPDATES = 'felice_hub/modules/updates/actions/index.php'
TOP = 'felice_hub/modules/updates/module_top.php'
ENTRY = 'felice_control/modules/control_center/actions/index.php'

# Exact file bytes, including CRLF in the original updates module.
BEFORE = {
    # FELICE_CONTROL_v0_9_80_1_CATALOG_BOOTSTRAP
    'felice_hub/classes/control_v0975.php': '8f76f72d55754d98ea9464f81fa49060236efb33a68438b9f6bb12b5c7bc1509',
    CONTROL: '04c9f6577c9ac06c42e591290410ef74599c504784966622e9e3e27e31599eae',
    'felice_hub/modules/control_center/views/index.php': '64c84c3538ee2308556f1c46d6904d4534f2e682cee75bfa5646eb62e785f2e0',
    # FELICE_HUB_v0_9_75_1_CONTROL_MENU_FIX
    MENU: '5d5c068bbe20fb522f591d19dcecdae17e01e8be710740605bdc46fe4ab85e42',
    # Original HUB updates module
    UPDATES: 'f9bc60248a0e71486d4362af35b2d5cb5013b9ff32bc73df80e93d654a674c8f',
    TOP: 'bb7eafb6ef174a8d88c25eed736bb9d5a8891b22eada822c3009c2589b5058bb',
}
# The CRM 3.7.2 snapshot also contains this pair with LF line endings.
UPDATES_LF = {
    UPDATES: '64ac0976cbc77a12a8b52dd771f4d29cd11a1dcb521cad285b0a5719c4eaa6ff',
    TOP: 'a617bc4b77f4217c5eee02a8d78b01512eed919a18d7066b31a947451caf6466',
}
AFTER_MENU = '5ea847cc4479080d8a3860d3e60729e6ada8a88529311997ba8f3849bb9dc540'


def available(parent):
    # Match the CRM plugin loader's exact, comma-separated names.
    return (b"defined('AVAILABLE_PLUGINS') && is_string(AVAILABLE_PLUGINS)\n"
            b"    && in_array('felice_control', explode(',', AVAILABLE_PLUGINS), true)\n"
            b"    && is_file(" + parent + b" . '/" + ENTRY.encode() + b"')")


# CRM loads updates/module_top.php before the action. Remove the old updater
# include there as well. Each action can enforce the same guard independently.
GUARD = rb"""<?php
if (!isset($app_user) || !is_array($app_user)
    || !in_array($app_user['group_id'] ?? null, [0, '0'], true)
    || !((is_int($app_user['id'] ?? null) && $app_user['id'] > 0)
         || (is_string($app_user['id'] ?? null) && preg_match('~\A[1-9][0-9]*\z~D', $app_user['id'])))) {
    http_response_code(403);
    exit('Forbidden');
}
"""
REDIRECT = GUARD + b"""if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET') {
    header('Allow: GET');
    http_response_code(405);
    exit('Open FELICE Control to submit a new request.');
}
if (!(""" + available(b'dirname(__DIR__, 4)') + b""")) {
    http_response_code(503);
    exit('FELICE Control is unavailable.');
}
header('Location: ' . url_for('felice_control/control_center/index', 'section=hub'), true, 302);
exit;
"""
REPLACEMENTS = {TOP: GUARD, CONTROL: REDIRECT, UPDATES: REDIRECT}

README = """Переход ХАБа на отдельный FELICE Control

Только для изолированных копий plugins. Этот набор не устанавливает центр.
В checksums.json приведены SHA-256 до и после перехода относительно plugins.
Сверяйте результат исходным инструментом из проверенной ревизии проекта.

1. Проверьте копию командой python3 tools/transition.py --plugins КОПИЯ --check before.
2. На второй копии с проверенным felice_control сравните каждый из четырёх
   файлов restore/ с оригиналом и замените только их содержимое одноимёнными
   файлами forward/. Сохраните права и владельцев. Не заменяйте каталог ХАБа.
3. Выполните python3 tools/transition.py --plugins ВТОРАЯ_КОПИЯ --check after.
   Проверьте отдельно, что felice_control зарегистрирован в AVAILABLE_PLUGINS.
   Оба старых GET для администратора (felice_hub/control_center/index и
   felice_hub/updates/index) ведут в felice_control/control_center/index?section=hub.
   POST отклоняется (405). Без регистрации или файла новой точки входа
   GET возвращает 503, прежние пункты меню остаются видимыми.
4. Для возврата сначала проверьте состояние after. Если центр уже недоступен,
   вручную сверьте все шесть хешей after. При расхождениях остановитесь.
   Верните содержимое четырёх файлов из restore/, уберите отдельно добавленный
   felice_control с тестовой копии и повторите проверку before.

Эти действия касаются маршрутов и меню. Конфигурация, история, квитанции,
пакеты модулей и база данных сохраняются. Установка требует отдельного согласования.
"""


def sha(content):
    return hashlib.sha256(content).hexdigest()


def after_hashes():
    return {**BEFORE, MENU: AFTER_MENU,
            **{name: sha(data) for name, data in REPLACEMENTS.items()}}


def regular_file(root, name):
    path = root / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f'Expected a regular file without links: {name}')
    return path


def check(plugins, state):
    if plugins.is_symlink() or state not in ('before', 'after'):
        raise ValueError('Expected a detached plugins directory and before/after state')
    root = plugins.resolve(strict=True)
    expected = BEFORE if state == 'before' else after_hashes()
    files = {}
    for name, digest in expected.items():
        path = regular_file(root, name)
        with path.open('rb') as stream:
            data = stream.read(65537)
        accepted = {digest}
        if state == 'before' and name in UPDATES_LF:
            accepted.add(UPDATES_LF[name])
        if len(data) > 65536 or sha(data) not in accepted:
            raise ValueError(f'Unexpected SHA-256: {name}')
        files[name] = data
    if state == 'after':
        regular_file(root, ENTRY)
    return files


def patch_menu(menu):
    # Only the two existing admin links change. The ACL and HUB submenu stay intact.
    prefix = b'    if($admin)$sub[]='
    if menu.count(prefix) != 2:
        raise ValueError('Unexpected admin links')
    return menu.replace(prefix, b"    if($admin && !(" +
                        available(b'dirname(__DIR__)') + b"))$sub[]=")


def build(plugins, output):
    original = check(plugins, 'before')
    forward = {**REPLACEMENTS, MENU: patch_menu(original[MENU])}
    if sha(forward[MENU]) != AFTER_MENU:
        raise ValueError('Unexpected result of menu transition')

    parent = output.parent.resolve(strict=True)
    temp = Path(tempfile.gettempdir()).resolve()
    root = plugins.resolve(strict=True)
    if (output.name in ('', '..') or (temp != parent and temp not in parent.parents)
            or root == parent or root in parent.parents):
        raise ValueError('Use a new temporary directory outside the plugins snapshot')
    dest = parent / output.name
    dest.mkdir(mode=0o700, exist_ok=False)
    try:
        for name, data in forward.items():
            for folder, content in [('forward', data), ('restore', original[name])]:
                path = dest / folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        hashes = {'before': {name: sha(data) for name, data in original.items()},
                  'after': after_hashes()}
        (dest / 'checksums.json').write_text(
            json.dumps(hashes, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        (dest / 'README.txt').write_text(README, encoding='utf-8')
    except BaseException:
        shutil.rmtree(dest)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plugins', required=True, type=Path, help='Detached plugins directory')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path, help='New directory under the system temp directory')
    mode.add_argument('--check', choices=('before', 'after'), help='Verify only, without writing')
    args = parser.parse_args()
    try:
        if args.check:
            check(args.plugins, args.check)
            print(f'OK: {args.check}')
        else:
            build(args.plugins, args.output)
            print(f'Prepared offline files: {args.output}')
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
