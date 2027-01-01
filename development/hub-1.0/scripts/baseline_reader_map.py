#!/usr/bin/env python3
"""Map published 0.9.84 read-only reader call signatures in GitHub CI.

Prints source-code-only excerpts from the public 0.9.84 release, never SQL
results, secrets, credentials or application runtime data. No server/API.
"""
from __future__ import annotations

import ast
import tarfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[3] / 'releases/FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz'
TARGETS = {
    'felice_private/hub/app/agent_management_readers.py': {
        'ReadSession', 'result', '_daily_metrics', 'direct_metrics', 'direct_queries',
        'metrica_metrics', 'inventory_stock', 'inventory_movements',
        'account_identity', 'sales_lines', 'avito_items', 'avito_item_metrics',
        '_scope_record', 'metrica_binding', 'direct_campaigns', 'direct_settings',
    },
    'felice_private/hub/app/agent_management.py': {
        'run', 'handle', 'read', 'execute', 'propose', 'build', 'management_execute',
        'READER', 'READERS', 'READ_STEPS', 'SOURCES', '_draft', '_proposal', '_priorities'
    },
    'felice_private/hub/app/agent_hub1_strategy.py': {'build', '_records'},
}


def examine() -> None:
    with tarfile.open(PACKAGE, 'r:gz') as archive:
        for path, targets in TARGETS.items():
            candidates = [m for m in archive.getmembers() if m.isfile() and (m.name.lstrip('./') == path or m.name.endswith('/' + path))]
            if len(candidates) != 1:
                raise RuntimeError(f'Unsafe/missing published source {path}')
            f = archive.extractfile(candidates[0])
            assert f is not None
            src = f.read().decode('utf-8')
            lines = src.splitlines()
            tree = ast.parse(src, path)
            print('===', path, len(lines), 'lines ===')
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in targets:
                    print(f'--- {node.name} [{node.lineno}:{node.end_lineno}] ---')
                    # Intentionally limit the largest handlers. Full contents remain in archive.
                    maxlines = 150 if node.name != 'ReadSession' else 185
                    fragment = lines[node.lineno-1:min(node.end_lineno, node.lineno+maxlines-1)]
                    print('\n'.join(f'{node.lineno + k}: {line}' for k, line in enumerate(fragment)))
                    if node.end_lineno-node.lineno+1 > maxlines:
                        print(f'... truncated {node.end_lineno - node.lineno + 1 - maxlines} middle lines')
                        print('--- tail ---')
                        for k in range(max(node.end_lineno-25, node.lineno+maxlines),node.end_lineno+1):
                            print(f'{k}: {lines[k-1]}')
            if 'agent_management.py' in path:
                print('--- dispatch references ---')
                for i, line in enumerate(lines, start=1):
                    if 'agent_management_readers' in line or 'READERS' in line or 'direct_metrics(' in line or 'inventory_movements(' in line:
                        print(f'{i}: {line[:260]}')


if __name__ == '__main__':
    examine()