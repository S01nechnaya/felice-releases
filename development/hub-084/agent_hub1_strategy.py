"""FELICE HUB 1.0: verified managerial goals for marketing and saved inventory data.

Only drafts based on previously validated management results. Never performs I/O,
new API reads, account joins, advertising changes, or stock transactions.
"""
SCHEMA = 'felice.management.priorities.v1'

def _records(result, kinds):
    return [r for r in result['evidence']['records']
            if r.get('kind') in kinds and isinstance(r.get('data'), dict)
            and r.get('evidence_id')]

def build(result, pair, steps, refs, draft):
    scope=result['execution']['request_scope']
    domain=scope['domain']
    evidence=result['evidence']
    items=[]; stats=[]; limitations=[]
    if domain=='avito':
        contacts=pair(result,'contacts')
        spend=pair(result,'spend')
        views=pair(result,'views')
        stats=[v for v in (contacts,spend,views) if v]
        if contacts:
            delta=contacts['delta']
            state='выросло' if delta>0 else 'снизилось' if delta<0 else 'не изменилось'
            headline='Авито: количество обращений выбранного аккаунта %s (%s → %s). Это основной маркетинговый KPI.'%(
                state,contacts['before'],contacts['after'])
            if spend:
                headline+=' Расходы %s → %s ₽.'%(spend['before'],spend['after'])
                if contacts['before']>0 and contacts['after']>0:
                    headline+=' Стоимость обращения %.2f → %.2f ₽.'%(
                        spend['before']/contacts['before'],spend['after']/contacts['after'])
            if views:headline+=' Просмотры %s → %s.'%(views['before'],views['after'])
        else:
            headline='Авито: достоверное количество обращений для сравнения периодов пока не подтверждено.'
        limitations.append('Классификация качества обращений — дополнительная аналитика, не условие подсчёта обращений аккаунта.')
        proof=[ref for metric in stats for ref in metric['evidence_refs']]
        basis=steps(result,{'avito.metrics_quality','avito.items_saved','avito.item_metrics_saved'})
        if contacts and contacts['delta']>0:
            items.append(draft('avito_preserve_lead_growth',
                'Сохранить текущие настройки до проверки причин роста обращений; подготовить улучшения объявлений без автоматического увеличения расходов.',
                'Количество обращений аккаунта выросло, но причинность и влияние отдельных объявлений ещё не доказаны.',
                'Список проверяемых улучшений с измерением числа обращений.',
                'Объект, аккаунт, исходные настройки и число обращений подтверждены; списания отсутствуют.',
                proof+refs(result,{'listing'}),basis))
        elif contacts and contacts['delta']<0:
            items.append(draft('avito_restore_leads',
                'Предложить конкретные улучшения объявлений и услуг после проверки статусов, расходов и источников снижения обращений.',
                'Подтверждённое количество обращений выбранного аккаунта снизилось.',
                'Проект по объявлениям с лимитом расходов и проверкой следующего периода обращений.',
                'Доказан аккаунт и исходное изменение обращений, стоимость услуги проверяется до одобрения.',
                proof+refs(result,{'listing'}),basis))
        else:
            items.append(draft('avito_prove_contacts',
                'Восстановить подтверждённое покрытие основного счётчика обращений выбранного аккаунта.',
                'Не установлено надёжное количество обращений в обоих периодах.',
                'Два сопоставимых периода обращений либо точная причина недоступности.',
                'Неполнота не заменена нулём; аккаунты не смешаны.',proof,basis))
        if any(s.get('status') in ('partial','unavailable','error')
               for s in result['execution']['steps']
               if s.get('capability') in ('avito.item_metrics_saved','avito.collection_diagnostics_saved')):
            items.append(draft('avito_item_checkpoints',
                'Масштабировать проверку объявлений партиями, не блокируя достоверные обращения аккаунта.',
                'Показатели отдельных объявлений имеют ограничения покрытия.',
                'Проверенная доля объявлений и предметные варианты изменений без ложного полного рейтинга.',
                'Отдельные объявления ранжируются лишь при доказанном покрытии.',
                refs(result,{'saved_data_diagnostic'}),
                steps(result,{'avito.item_metrics_saved','avito.collection_diagnostics_saved'})))
        items.append(draft('avito_dialogue_learning',
            'Изучить сохранённые диалоги выбранного аккаунта и подготовить менеджеру черновики ответов.',
            'Помощь менеджеру полезна, но влияние на обращения пока не измерено.',
            'Размеченные черновики и исправления менеджера для последующего утверждаемого обучения.',
            'Клиентам автоматически ничего не отправлено, разные аккаунты не смешаны.',
            refs(result,{'listing'}),steps(result,{'avito.items_saved'})))
    elif domain=='direct':
        headline=('Директ: число подтверждённых обращений из рекламы пока не получено из проверенных читателей. '
                  'Рекламные конверсии и цели Метрики не подменяют обращения.')
        limitations.append('Для основного KPI нужен подтверждённый источник заявки, квиза или звонка; FINANCE и оплата не требуются.')
        evidence_refs=refs(result,{'site_binding'})
        items.append(draft('direct_count_leads',
            'Выделить подтверждённые обращения из Директа — заявки сайта, квиз и атрибутированные звонки; исключить доказанные технические дубли.',
            'Доступные метрики не содержат согласованного счётчика обращений.',
            'Обращения по дням и их стоимость при подтверждённых расходах.',
            'Источник, дата, событие и рекламная привязка проверены; достижения любых целей не присвоены обращениям.',
            evidence_refs,steps(result,{'direct.metrics_saved','metrica.binding_saved','metrica.metrics_saved'})))
        query_rows=_records(result,{'search_query'})
        sites=_records(result,{'site_binding'})
        kitchen_site=any('kitchen.felice.ru' in str(x['data'].get('site') or '').lower() for x in sites)
        suspects=[]
        for row in query_rows:
            data=row['data']
            if (kitchen_site and 'кухн' in str(data.get('campaign_name') or '').casefold()
                    and any(w in str(data.get('query_text') or '').casefold()
                            for w in ('петл','фурнитур','доводчик','направляющ','ручки для мебели'))):
                suspects.append(row)
        if suspects:
            chosen=suspects[0]['data']
            items.append(draft('direct_hardware_query_candidate',
                'Подготовить к согласованию запрос «%s» кампании %s как вероятно нецелевой для изготовления кухонь.'%(
                    str(chosen.get('query_text') or '')[:90],
                    str(chosen.get('campaign_external_id') or '')[:40]),
                'Сохранён запрос по фурнитуре в кухонной кампании; эффект исключения неизвестен.',
                'Проверенная минус-фраза с контекстом, расходами и оценкой риска.',
                'Менеджер проверил кампанию, ключевую фразу, смысл запроса и отсутствие случайного исключения покупателей.',
                [r['evidence_id'] for r in suspects[:8]],steps(result,{'direct.queries_saved'})))
        elif query_rows:
            items.append(draft('direct_search_queries',
                'Составить предметный проект корректировки запросов по сохранённой кампании и расходам, не исключая запросы только из-за нулевых конверсий.',
                'Запросы сохранены, но их связь с реальными обращениями не доказана.',
                'Проект релевантных и нецелевых фраз с точными ID кампаний.',
                'Для каждой исключаемой фразы указан контекст и одобрение менеджера.',
                [r['evidence_id'] for r in query_rows[:10]],steps(result,{'direct.queries_saved'})))
        if not any(s.get('status')=='ok' for s in result['execution']['steps']
                   if s.get('capability')=='direct.metrics_saved'):
            items.append(draft('direct_daily_coverage',
                'Диагностировать отсутствие дневных агрегатов Директа, не подменяя их строками поисковых запросов.',
                'Подтверждённая дневная статистика кампаний отсутствует или неполна.',
                'Область недоступности, период и причина по выбранному аккаунту.',
                'Дни с отсутствующими значениями не превращены в нули.',
                evidence_refs,steps(result,{'direct.metrics_saved'})))
    elif domain=='sales':
        lines=_records(result,{'accounting_sale_line'})
        headline=('Аналитик продаж HUB: прочитано товарных строк: %d; их полнота и складская принадлежность ограничены. '
                  'Сигналы и прогноз закупок исследуются по истории с 1 сентября 2026 года.'%len(lines))
        limitations.append('Строки продаж не являются полным журналом складских движений; поступления и перемещения надо учитывать отдельно.')
        items.append(draft('sales_goods_signals',
            'Проверить спрос, остатки, поступления и перемещения по выбранным товарам и складам; выявить предварительные сигналы для закупок.',
            'Неполная выборка учётных строк не доказывает потребность в закупке.',
            'Сигналы с артикулом, складом, периодом, остатком и основанием.',
            'Перемещения не объявлены спросом; покрытие и источник показаны.',
            refs(result,{'accounting_sale_line'}),steps(result,{'sales.lines_saved','sales.metrics'})))
        items.append(draft('sales_forecast_foundation',
            'Подготовить проверяемый базовый прогноз расхода товаров с 1 сентября 2026 года с учётом доступной истории.',
            'Полнота движения по конкретным складам пока не доказана.',
            'Прогноз и оценка неопределённости с последующей сверкой с фактом.',
            'Неподтверждённые остатки или сроки поставки не заменены придуманным значением.',
            refs(result,{'accounting_sale_line'}),steps(result,{'sales.lines_saved'})))
    elif domain=='inventory':
        stocks=_records(result,{'stock_snapshot'})
        zero=[r for r in stocks if r['data'].get('quantity')==0]
        missing=[r for r in stocks if r['data'].get('quantity') is None]
        headline=('Аналитик продаж HUB: сохранённые остатки по товарам/складам: %d; нулевых: %d, неизвестных: %d. '
                  'Это снимок, а не подтверждённый прогноз закупок.'%(len(stocks),len(zero),len(missing)))
        limitations.append('Без полной истории товарных движений нельзя оценить фактическую скорость расхода по складу.')
        if zero:
            record=zero[0]['data']
            items.append(draft('inventory_zero_stock',
                'Проверить нулевой остаток товара %s на складе %s и спрос перед формированием проекта закупки.'%(
                    str(record.get('product_id') or '')[:30],str(record.get('warehouse') or '')[:30]),
                'Сохранённый снимок показывает нулевой остаток, но актуальность и потребность требуют проверки.',
                'Подтверждённый риск дефицита по конкретному товару и складу.',
                'Есть подтверждённый остаток и обоснование расхода, автоматическая закупка не создавалась.',
                [r['evidence_id'] for r in zero[:8]],steps(result,{'inventory.stock_saved'})))
        if missing:
            items.append(draft('inventory_unknown_stock',
                'Проверить неизвестные остатки и не подменять отсутствие поля нулём.',
                'Сохранённый снимок не содержит значения части остатков.',
                'Перечень проблемных товаров/складов с основанием.',
                'Нет фиктивного дефицита и несанкционированной складской записи.',
                [r['evidence_id'] for r in missing[:8]],steps(result,{'inventory.stock_saved'})))
        items.append(draft('inventory_historical_demand',
            'Исследовать товарные движения с сентября 2026 года по складу, отделив расход от перемещений и возвратов.',
            'Текущая выборка строк продаж — лишь часть движения.',
            'Исходные ряды для первого проверяемого прогноза по закупкам.',
            'Нет выдуманной скорости расходования или количества закупки.',
            refs(result,{'partial_stock_movement','stock_snapshot'}),
            steps(result,{'inventory.movements_saved','inventory.stock_saved'})))
    else:
        headline='Результаты ограничены доступными сохранёнными доказательствами.'
    for index,item in enumerate(items[:3],1):
        item['priority']=index
    return {'schema':SCHEMA,'domain':domain,'scope_hash':result['execution']['scope_hash'],
            'headline':headline,'account_comparisons':stats[:3],'limitations':limitations[:3],
            'priorities':items[:3],'read_only':True,'external_writes_performed':False,
            'causal_effect_established':False}
