#!/usr/bin/env python3
"""Integrate approved HUB 1.0 business-goal layer into exact 0.9.83.1 source.

Fail closed on mismatched baseline. Never contacts Avito/Direct/CRM/FINANCE.
"""
from pathlib import Path
import hashlib
import json
import shutil
import sys

BASE_WORKER='47ff6d6c34a794e8a62bf3d5cb16fcc66e5571739ce7458a121a3af29ea4c826'
VERSION='0.9.84'
BASE='0.9.83.1'

def sha(raw): return hashlib.sha256(raw).hexdigest()

def replace_once(text,before,after):
    if text.count(before)!=1:
        raise AssertionError('Expected exactly one original code block: '+before[:65])
    return text.replace(before,after,1)

def write_json(p,value):
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main(repo,candidate):
    root=candidate/'felice_private'
    app=root/'hub/app'
    assert sha((app/'unified_agent.py').read_bytes())==BASE_WORKER,'Source is not published 0.9.83.1'
    module=json.loads((root/'module_manifest.json').read_text())
    manifest=json.loads((app/'agent_release_manifest.json').read_text())
    assert module['version']==BASE and manifest['release_version']==BASE
    shutil.copyfile(repo/'development/hub-084/agent_hub1_strategy.py',app/'agent_hub1_strategy.py')

    p=app/'agent_management_priorities.py';s=p.read_text(encoding='utf-8')
    start=s.index('def build_priorities(result):')
    end=s.index('\ndef validate_priorities(result):',start)
    s=s[:start]+'''def build_priorities(result):
    from agent_hub1_strategy import build
    return build(result, _pair, _steps, _refs, _draft)

'''+s[end:]
    p.write_text(s,encoding='utf-8')

    p=app/'agent_management.py';s=p.read_text(encoding='utf-8')
    s=replace_once(s,
        "'sales': ['sales.metrics', 'sales.lines_saved', 'sales.payment_availability']",
        "'sales': ['sales.metrics', 'sales.lines_saved']")
    p.write_text(s,encoding='utf-8')

    p=app/'agent_management_readers.py';s=p.read_text(encoding='utf-8')
    phrases={
     'Рекламная конверсия не подтверждает обращение, качество CRM-лида или оплату; полнота импорта не доказана.':
      'Рекламная конверсия не подтверждает самостоятельное обращение; полнота импорта не доказана.',
     'Достижение цели Метрики не является подтверждённым обращением, CRM-лидом или оплатой.':
      'Достижение цели Метрики не является подтверждённым обращением без проверки события и источника.',
     'Достижения каждой цели и счётчика сохранены раздельно; это не подтверждение качества обращения или оплаты.':
      'Достижения каждой цели и счётчика сохранены раздельно; это не подтверждение обращения без проверки события.',
     'Выборка учётных строк; полнота периода и факт оплаты не подтверждены.':
      'Выборка товарных строк: полнота периода, склад и остальные виды движений не подтверждены.',
     'Учётный оборот не означает оплаченные продажи. Нулевая или неизвестная себестоимость исключена из прибыли по известной себестоимости.':
      'Учётный оборот не доказывает полный расход товара или спрос конкретного склада. Нулевая или неизвестная себестоимость исключена из расчётов по известной себестоимости.',
     'отрицательные строки учитываются как наблюдения возвратов, без переименования в оплату.':
      'отрицательные строки учитываются как наблюдения возвратов, а не новый спрос.',
    }
    for old,new in phrases.items():s=replace_once(s,old,new)
    # Legacy payment_availability remains callable for old case provenance but is not
    # a required reader in any new sales plan. New strategy never invokes it.
    p.write_text(s,encoding='utf-8')

    p=app/'agent_business_cross.py';s=p.read_text(encoding='utf-8')
    changes={
     "if re.search(r'\\b(?:продаж\\w*|crm|финанс\\w*|finance|ддс)\\b', positive):":
      "if re.search(r'\\b(?:продаж\\w*|товар\\w*|склад\\w*|закуп\\w*|inventory|sales|аналитик\\s+продаж)\\b', positive):",
     "labels={'avito':'Авито','direct':'Директ / Метрика','sales':'Продажи / CRM'}":
      "labels={'avito':'Авито','direct':'Директ / Метрика','sales':'Аналитик продаж'}",
     "    lines = ['Сквозной управленческий анализ FELICE — только сохранённые данные.',\n             'Данные нескольких источников проверены независимо. Связь между рекламным обращением, лидом и оплаченной продажей пока не подтверждена.']":
      "    lines = ['Сквозной управленческий анализ FELICE — только сохранённые данные.',\n"
      "             'Основной KPI маркетинга — обращения Авито и подтверждённые обращения из Директа. '\n"
      "             'Аналитик продаж отдельно исследует товарные движения, остатки и закупки. FELICE FINANCE не используется.']",
     "        lines.append(labels[domain] + ': ' + headline)":
      "        if headline.casefold().startswith(labels[domain].casefold() + ':'):\n"
      "            headline = headline[len(labels[domain])+1:].strip()\n"
      "        lines.append(labels[domain] + ': ' + headline)",
     "        lines.append('Проверено шагов: %d из %d; результат %s.' % (\n                    stat['verified_steps'], stat['total_steps'], stat['status']))":
      "        lines.append('Завершено читателей со статусом ok/empty: %d из %d; частичных чтений: %d; результат %s. '\n"
      "                    'Это не доказательство полноты всех метрик.' % (stat['verified_steps'],\n"
      "                    stat['total_steps'], stat['partial_steps'], stat['status']))",
     "            lines.append('Ограничение: доступный набор продаж — фурнитура и материалы; заказы кухонь и оплаты ДДС этим чтением не подтверждены.')":
      "            lines.append('Товарный набор HUB: фурнитура и материалы. Полнота складских движений, актуальных остатков и прогноз закупок этим чтением не доказана.')",
     "        'avito': ('Подтвердить классификацию обращений по кухням и полноту сохранённых данных.',\n                  'Нет достаточной основы для оценки целевых лидов мебели.'),":
      "        'avito': ('Проверить количество обращений выбранного аккаунта и подготовить улучшения объявлений.',\n                  'Основной KPI — обращения аккаунта, детализация по изделиям вторична.'),",
     "        'direct': ('Уточнить покрытие кампаний, поисковых запросов и целей Метрики.',\n                   'Нельзя приравнивать цели и рекламные конверсии к реальным заявкам.'),":
      "        'direct': ('Проверить количество обращений из Директа и релевантность сохранённых запросов.',\n                   'Цели Метрики и рекламные конверсии нельзя автоматически назвать обращениями.'),",
     "        'sales': ('Подключить разрешённое доказательство ДДС и нужный набор мебельных заказов.',\n                  'Учётный набор фурнитуры/материалов не подтверждает продажи кухонь.')}":
      "        'sales': ('Исследовать товарные движения с 1 сентября 2026 года, сигналы дефицита и потребность в закупках.',\n                  'Неполная выборка продаж фурнитуры/материалов не является полным складским журналом.')}",
     "    proposals = []\n    for domain, result in run_by_domain.items():":
      "    lines.append('Проекты решений по направлениям. Порядок перечисления не является доказанным рейтингом экономической важности.')\n"
      "    proposals = []\n    for domain, result in run_by_domain.items():",
     "        candidate = {'domain': domain, 'priority': len(proposals)+1,":
      "        candidate = {'domain': domain, 'priority': len(proposals)+1,\n"
      "                     'ranking_status': 'domain_order_only',",
     "    lines.append('Внешние действия не выполнены: объявления, кампании, клиентские сообщения, CRM и ДДС не изменены.')\n    lines.append('Без доказанной связи идентификаторов между источниками не вычисляются оплаченная конверсия, ROI/ROMI или прибыль по кухням.')":
      "    lines.append('Внешние действия не выполнены: объявления, кампании, клиентские сообщения, товарные остатки и складские движения не изменены.')\n"
      "    lines.append('Обращения Авито и Директа учитываются раздельно; для их общей суммы пока нет проверенной дедупликации. '\n"
      "                 'Прогноз закупок требует истории движений по конкретным товарам и складам с сентября 2026 года.')",
    }
    for old,new in changes.items():s=replace_once(s,old,new)
    # A Direct management reader also queries its linked Metrica counter.
    # Pin Metrica before ANY child reader runs even when the user writes only
    # "Директ": the guard must never accept an unpinned implicit source.
    s=replace_once(s,
        "if 'direct' in domains and re.search(r'\\bметрик\\w*\\b', agent_contracts.positive_request(text)):",
        "if 'direct' in domains:")
    p.write_text(s,encoding='utf-8')

    p=app/'agent_cross_guard.py';s=p.read_text(encoding='utf-8')
    s=replace_once(s,
        "if 'direct' in domains and re.search(r'\\bметрик\\w*\\b',agent_contracts.positive_request(original)):",
        "if 'direct' in domains:")
    p.write_text(s,encoding='utf-8')

    p=app/'unified_agent.py';s=p.read_text(encoding='utf-8')
    s=replace_once(s,'VERSION = "0.9.83.1"','VERSION = "0.9.84"')
    p.write_text(s,encoding='utf-8')
    module.update(version=VERSION,release=VERSION,agent=VERSION,requires_agent_restart=True,
        hub1_approved_strategy_0_9_84={
           'marketing_kpi':'confirmed_contacts','inventory_learning_from':'2026-09-01',
           'sales_analytics_source':'HUB','felice_finance_dependency':False,
           'external_writes':False,'supported_actions':'draft_only'})
    write_json(root/'module_manifest.json',module)
    manifest.update(release_version=VERSION,base_versions=[BASE],
                    hub1_approved_strategy_0_9_84={
                        'avito_kpi':'account_contacts','direct_kpi':'confirmed_ad_contacts_only',
                        'sales':'inventory_stock_movements_and_procurement_signals',
                        'no_finance_or_dds':True,'new_api_calls':False,'external_writes':False})
    comps,front={},{}
    for folder in ('felice_hub','felice_private'):
        for f in sorted((candidate/folder).rglob('*')):
            if not f.is_file() or f.is_symlink() or f.suffix not in ('.php','.py','.json') or '__pycache__' in f.parts:continue
            key=f.relative_to(candidate).as_posix()
            if key=='felice_private/hub/app/agent_release_manifest.json':continue
            row={'sha256':sha(f.read_bytes()),'size':f.stat().st_size}
            if key.startswith('felice_private/'):comps[key.removeprefix('felice_private/')]=row
            else:front[key]=row
    manifest.update(components=comps,frontend_components=front)
    write_json(app/'agent_release_manifest.json',manifest)
    sys.path.insert(0,str(app))
    import release_acceptance
    integrity,m,files=release_acceptance.check_integrity(str(candidate))
    assert integrity['status']=='PASSED',integrity
    checks=release_acceptance.check_python_and_version(str(candidate),m,files)
    assert all(x['status']=='PASSED' for x in checks),checks
    print('HUB_084_INTEGRATION_OK',integrity['checked_files'],sha((app/'unified_agent.py').read_bytes()))

if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
