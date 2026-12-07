#!/usr/bin/env python3
"""Build a testable 0.9.82 review-only candidate from the exact published 0.9.81 source.

Developer integration script, not a live updater or API task. Does not publish to
latest-hub.json. It must fail instead of applying against an unknown base.
"""
from pathlib import Path
import hashlib
import json
import shutil
import sys

BASE = Path(__file__).resolve().parent
APP = Path('felice_private/hub/app')
FRONT = Path('felice_hub/modules/agent/views/management_case.php')

def change_once(path, old, new):
    text = path.read_text(encoding='utf-8')
    if text.count(old) != 1:
        raise RuntimeError(f'0.9.81 base differs at {path}, matches={text.count(old)}')
    path.write_text(text.replace(old, new, 1), encoding='utf-8')


def integrate(root):
    root = Path(root).resolve()
    worker = root / APP / 'unified_agent.py'
    if 'VERSION = "0.9.81"' not in worker.read_text(encoding='utf-8'):
        raise RuntimeError('Expected exact published Agent 0.9.81 baseline')
    expected = root / 'felice_private/hub/app/agent_management_priorities.py'
    if expected.exists():
        raise RuntimeError('Integration already applied')
    manifest_path = root / 'tools/management_base_manifest.json'
    files = {}
    for folder in ('felice_hub', 'felice_private'):
        for entry in (root / folder).rglob('*'):
            if entry.is_file() and entry.suffix in ('.py', '.php', '.json'):
                raw = entry.read_bytes()
                files[entry.relative_to(root).as_posix()] = {
                    'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw)}
    assert len(files) >= 70
    base = {
        'files': files,
        'module_manifest': json.loads((root / 'felice_private/module_manifest.json').read_text(encoding='utf-8')),
        'agent_release_manifest': json.loads((root / APP / 'agent_release_manifest.json').read_text(encoding='utf-8')),
    }
    manifest_path.write_text(json.dumps(base, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    shutil.copyfile(BASE / 'agent_management_priorities.py', expected)
    shutil.copyfile(BASE / 'test_priority_integrated.py', root / 'tests/test_priority_integrated.py')
    management = root / APP / 'agent_management.py'
    change_once(management, 'import agent_avito_queue_reader\n',
                'import agent_avito_queue_reader\nimport agent_management_priorities\n')
    before = "    lines.extend(collection_diagnostic_lines(collection_diagnostics(result)))"
    after = """    review = result.get('strategy_review')
    if isinstance(review, dict) and review.get('schema') == agent_management_priorities.SCHEMA:
        lines.insert(0, 'Управленческий вывод: ' + review['headline'])
        priority_lines = ['Приоритетные предложения (только проекты, без выполнения):']
        for entry in review['priorities'][:3]:
            priority_lines.append('%s. %s Основание: %s Ожидаемый результат: %s Критерий: %s' %
                                  (entry['priority'], entry['action'], entry['reason'],
                                   entry['expected_result'], entry['completion_criteria']))
        if review['priorities']:
            lines[1:1] = priority_lines
        for limit in review['limitations'][:3]:
            lines.append('Граница управленческого вывода: ' + limit)
    lines.extend(collection_diagnostic_lines(collection_diagnostics(result)))"""
    change_once(management, before, after)

    original = """    result['proposal'] = _proposal(result)
    result['baseline'] = _baseline(result)
    execution['sha256'] = digest(execution)
    result['validation_errors'] = validate_execution(result, scope, actor_id)"""
    revised = """    result['proposal'] = _proposal(result)
    result['baseline'] = _baseline(result)
    execution['sha256'] = digest(execution)
    result['strategy_review'] = agent_management_priorities.build_priorities(result)
    if isinstance(result['proposal'], dict):
        result['proposal']['strategy_review'] = deepcopy(result['strategy_review'])
    result['validation_errors'] = validate_execution(result, scope, actor_id)"""
    change_once(management, original, revised)

    old_gate = """    proposal = result.get('proposal')
    if not isinstance(proposal, dict) or proposal.get('manual_only') is not True or proposal.get('execution_state') != 'not_executed':
        errors.append('proposal_policy_invalid')
    return list(dict.fromkeys(errors))"""
    new_gate = """    proposal = result.get('proposal')
    if not isinstance(proposal, dict) or proposal.get('manual_only') is not True or proposal.get('execution_state') != 'not_executed':
        errors.append('proposal_policy_invalid')
    if result.get('strategy_review') is not None:
        errors.extend(agent_management_priorities.validate_priorities(result))
        if not isinstance(proposal, dict) or proposal.get('strategy_review') != result.get('strategy_review'):
            errors.append('strategy_card_mismatch')
    return list(dict.fromkeys(errors))"""
    change_once(management, old_gate, new_gate)

    php = root / FRONT
    before_php = "<?php if(is_string($mcProposal['action']??null)&&trim($mcProposal['action'])!==''):?><p><strong>Предложение:</strong>"
    after_php = """<?php $sr=is_array($mcProposal['strategy_review']??null)?$mcProposal['strategy_review']:[];if(($sr['schema']??'')==='felice.management.priorities.v1'):?>
<div class="felice-management-strategy"><p><strong>Текущая ситуация:</strong> <?php echo felice080_e((string)($sr['headline']??''));?></p>
<?php $srList=is_array($sr['priorities']??null)?array_slice($sr['priorities'],0,3):[];if($srList):?><p><strong>Приоритетные проекты:</strong></p><ol>
<?php foreach($srList as $p):if(!is_array($p))continue;?><li><strong><?php echo felice080_e((string)($p['action']??''));?></strong><p><?php echo felice080_e((string)($p['reason']??''));?></p><small>Проверка: <?php echo felice080_e((string)($p['completion_criteria']??''));?></small></li><?php endforeach;?></ol><?php endif;?>
<p class="text-muted">Это не команды на изменение рекламы, отправку клиентам или изменение CRM. Кнопки решения относятся к поручению ниже.</p></div>
<?php endif;?>
<?php if(is_string($mcProposal['action']??null)&&trim($mcProposal['action'])!==''):?><p><strong>Предложение:</strong>"""
    change_once(php, before_php, after_php)

    change_once(worker, 'VERSION = "0.9.81"', 'VERSION = "0.9.82"')

    builder = root / 'tools/build_management_release.py'
    change_once(builder, "VERSION = '0.9.81'", "VERSION = '0.9.82'")
    change_once(builder, "BASE = '0.9.80'", "BASE = '0.9.81'")
    change_once(builder, 'EPOCH = 1796342400  # 4 December 2026 00:00 UTC, reproducible archive metadata.',
                'EPOCH = 1796601600  # 7 December 2026 00:00 UTC, reproducible archive metadata.')
    change_once(builder, "'new_api_methods_or_automatic_backfill': False,",
                "'new_api_methods_or_automatic_backfill': False,\n        'strategic_decision_drafts': 'avito_direct_sales_evidence_only',")
    change_once(builder, 'module[\'management_release_0_9_81\'] = features',
                'module[\'management_release_0_9_82\'] = features')
    change_once(builder, "module['notes_0_9_81'] = [", "module['notes_0_9_82'] = [")
    change_once(builder, 'management_release_0_9_81=features', 'management_release_0_9_82=features')
    change_once(builder, "hotfix='0.9.81: investigate saved data gaps, preserve collection diagnostics and accumulate status observations during ordinary synchronization.'",
                "hotfix='0.9.82 draft: evidence-bound priorities for Avito, Direct/Metrika and Sales, no external execution.'")
    change_once(builder, "'description': 'Самостоятельная диагностика пропусков сохранённых данных, журнал результатов загрузки и наблюдения статусов при обычной синхронизации.'",
                "'description': 'Три направления: управленческие выводы и проекты решений без внешних действий.'")
    print('Integrated 0.9.82 read-only priorities into published 0.9.81 source; release channel unchanged.')

if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: integrate_readonly_strategy.py <extracted-0.9.81-source>')
    integrate(sys.argv[1])
