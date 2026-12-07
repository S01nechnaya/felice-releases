"""Business acceptance for approved FELICE HUB 1.0, using real saved-data readers.

No Avito/Direct API, financial system, warehouse writes or server credentials.
"""
from pathlib import Path
import sys
import unittest
from copy import deepcopy
from unittest.mock import patch
APP=Path(__file__).resolve().parents[1]/'felice_private'/'hub'/'app'
sys.path.insert(0,str(APP))

import agent_management as management
import agent_business_cross as cross
import agent_tool_adapters as adapters
import unified_agent as agent
from test_management_execution import database, actor, request, setup_avito, broker_callback
from test_management_host import ManagementHostTests


class ApprovedHub1KpiTests(unittest.TestCase):
    def setUp(self):
        self.con=database()
        self.addCleanup(self.con.close)

    def test_avito_contacts_primary_even_if_listing_metric_unknown(self):
        setup_avito(self.con)
        req=request('avito')
        totals={(req['periods'][0]['from'],'contacts'):13,
                (req['periods'][1]['from'],'contacts'):58,
                (req['periods'][0]['from'],'spend'):4843.56,
                (req['periods'][1]['from'],'spend'):10592.96}
        out=management.run_management(self.con,req,'',actor(),
              {'avito.metrics_quality':broker_callback(actor(),totals=totals,confirmed=True)})
        headline=out['strategy_review']['headline']
        self.assertIn('13 → 58',headline)
        self.assertIn('основной маркетинговый KPI',headline)
        self.assertIn('Стоимость обращения',headline)
        self.assertNotIn('CRM-лид',headline)
        contacts=next(p for p in out['strategy_review']['account_comparisons'] if p['name']=='contacts')
        self.assertEqual(contacts['delta'],45)
        self.assertEqual(management.validate_execution(out,management.scope_for_request(req),actor()['user_id']),[])

    def test_direct_metrica_goal_not_counted_as_ad_lead(self):
        self.con.execute('INSERT INTO hub_accounts VALUES(?,?,?,?)',(17,'yandex_direct','account-A','Direct'))
        self.con.execute('INSERT INTO hub_yandex_metrica_counters VALUES(?,?,?,?,?)',
                         (17,'123','Site','https://kitchen.felice.ru',1))
        self.con.execute('INSERT INTO hub_yandex_metrica_daily VALUES(?,?,?,?,?,?,?,?)',
                         (17,'2026-10-01','123',20,18,33,500,0))
        result=management.run_management(self.con,request('yandex_direct'),'',actor(),{})
        self.assertIn('число подтверждённых обращений',result['strategy_review']['headline'])
        self.assertNotIn('500 обращений',result['strategy_review']['headline'])
        self.assertIn('direct_count_leads',[p['code'] for p in result['strategy_review']['priorities']])
        self.assertFalse(result['strategy_review']['external_writes_performed'])

    def test_saved_hardware_query_can_be_reviewed_not_auto_excluded(self):
        self.con.execute('INSERT INTO hub_accounts VALUES(?,?,?,?)',(17,'yandex_direct','account-A','Direct'))
        self.con.execute('INSERT INTO hub_yandex_metrica_counters VALUES(?,?,?,?,?)',
                         (17,'123','Site','https://kitchen.felice.ru',1))
        self.con.execute('INSERT INTO hub_yandex_search_query_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                         (17,'2026-10-01','h1','715388078','Кухни на заказ',
                          'петли для мебели уфа','','PHRASE',10,3,200,0,'2026-10-05'))
        result=management.run_management(self.con,request('yandex_direct'),'',actor(),{})
        proposals=[p for p in result['strategy_review']['priorities']
                   if p['code']=='direct_hardware_query_candidate']
        self.assertEqual(len(proposals),1)
        self.assertIn('петли для мебели уфа',proposals[0]['action'])
        self.assertIn('715388078',proposals[0]['action'])
        self.assertFalse(proposals[0]['external_writes_enabled'])

    def test_sales_scope_no_payment_requirements(self):
        self.assertEqual(management.PLANS['sales'],['sales.metrics','sales.lines_saved'])
        req=request('sales')
        result=management.run_management(self.con,req,'',actor(),{})
        self.assertFalse(any('payment' in step['capability'] for step in result['execution']['steps']))
        self.assertIn('Аналитик продаж HUB',result['strategy_review']['headline'])
        self.assertFalse(any('ДДС' in p['action'] for p in result['strategy_review']['priorities']))
        self.assertEqual(management.validate_execution(result,management.scope_for_request(req),actor()['user_id']),[])

    def test_inventory_stock_is_signal_not_verified_procurement_forecast(self):
        self.con.execute('INSERT INTO hub_sales_products VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                         ('sku-1','A','Петли','Maker',0,4,0,4,0,0,'2026-10-05','2026-10-05'))
        req=request('inventory');req.update(warehouses=['yug'],stock_kind='free')
        result=management.run_management(self.con,req,'',actor(),{})
        review=result['strategy_review']
        self.assertIn('нулевых: 1',review['headline'])
        self.assertIn('sku-1',review['priorities'][0]['action'])
        self.assertIn('провер',review['priorities'][0]['action'].lower())
        self.assertNotIn('купить 10',str(review))
        self.assertEqual(management.validate_execution(result,management.scope_for_request(req),actor()['user_id']),[])

    def test_finance_word_does_not_activate_sales_reader(self):
        text='Сквозной анализ Авито «Фабрика мебели» и Директ. FINANCE и ДДС не включай.'
        self.assertEqual(cross.requested_domains(text),['avito','direct'])
        text='Сквозной анализ Авито, Директа и Аналитика продаж по складам с сентября 2026 года.'
        self.assertEqual(cross.requested_domains(text),['avito','direct','sales'])

    def test_cross_presentation_has_distinct_marketing_and_inventory_goals(self):
        def sample(domain,headline):
            return {'execution':{'request_scope':{'domain':domain,'source':domain,'account_id':17,
                   'account_external_id':'account-A','dataset':'crm_hardware_materials',
                   'periods':[{'from':'2026-11-09','to':'2026-11-22'}]},
                   'steps':[],'sha256':'a'*64},
                    'evidence':{'metrics':[],'events':[],'records':[]},
                    'status':'partial','strategy_review':{'headline':headline,'priorities':[]}}
        report={'avito':sample('avito','Авито: количество обращений выросло (13 → 58).'),
                'direct':sample('direct','Директ: обращения не подтверждены.'),
                'sales':sample('sales','Аналитик продаж HUB: сигналы для закупок.')}
        message,cards,projects=cross._presentation(report)
        self.assertIn('Основной KPI маркетинга',message)
        self.assertNotIn('Авито: Авито:',message)
        self.assertNotIn('ДДС',message)
        self.assertNotIn('оплаченной конверс',message)
        self.assertIn('Порядок перечисления',message)
        self.assertEqual(len(projects),3)
        self.assertTrue(all(p['mode']=='draft_only' and p['ranking_status']=='domain_order_only' for p in projects))

    def test_cross_user_request_remains_read_only_and_pinned(self):
        fixture=ManagementHostTests('test_real_dispatcher_host_engine_reads_and_saves_provable_analysis')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(fixture.doCleanups)
        fixture.con.execute('ALTER TABLE hub_accounts ADD COLUMN enabled INTEGER DEFAULT 1')
        fixture.con.execute('UPDATE hub_accounts SET name=? WHERE source_code=?',('Avito Factory','avito'))
        fixture.con.execute('INSERT INTO hub_accounts(id,source_code,external_id,name) VALUES(?,?,?,?)',
                            (33,'yandex_direct','direct-33','Direct Factory'))
        fixture.actor['allowed_accounts'].setdefault('yandex_direct',[]).append(
            {'account_id':33,'account_external_id':'direct-33'})
        fixture.actor['allowed_sources']=['avito','yandex_direct','yandex_metrica','sales']
        question=('Сквозной управленческий анализ Авито «Avito Factory», Директ «Direct Factory» '
                  'и Аналитик продаж. Сравни 9–22 ноября 2026 года и 23 ноября – 6 декабря 2026 года. '
                  'Главный KPI рекламы — обращения. Проверь товарные сигналы с сентября 2026 года. '
                  'FINANCE не подключай. Только сохранённые данные, ничего не изменяй.')
        u=agent.interpret_question(fixture.con,question,fixture.actor['user_id'],
                         request_payload={'actor_context':deepcopy(fixture.actor)})
        self.assertEqual(u['skill'],'business_cross')
        self.assertFalse(u['needs_clarification'],u.get('clarification'))
        self.assertEqual(u['cross_domains'],['avito','direct','sales'])
        self.assertIn('yandex_metrica',u['cross_pin']['sources'])
        with patch.object(adapters,'execute',side_effect=fixture.broker):
            answer,meta=agent.answer_request_with_meta(fixture.con,question,u)
        self.assertEqual(meta['handler'],'management_cross_source')
        self.assertEqual(meta['source'],'multi_source')
        self.assertIn('Основной KPI маркетинга',answer)
        self.assertFalse(meta['external_write_performed'])
        self.assertFalse(meta['new_api_requests'])
        self.assertTrue(agent.validate_answer(u,answer,meta)['publishable'])

    def test_direct_implicit_metrica_rights_checked_before_any_account_read(self):
        fixture=ManagementHostTests('test_real_dispatcher_host_engine_reads_and_saves_provable_analysis')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(fixture.doCleanups)
        restricted=deepcopy(fixture.actor)
        restricted['allowed_sources']=['avito','yandex_direct','sales']
        question=('Сквозной управленческий анализ Авито «Фабрика мебели» и Директ. '
                  'Сравни 9–22 ноября 2026 года и 23 ноября – 6 декабря 2026 года. '
                  'Только сохранённые данные.')
        with patch.object(cross, '_catalog', side_effect=AssertionError('Unauthorized account catalog read')):
            scope=cross.prepare(fixture.con,question,restricted,agent._explicit_date_ranges)
        self.assertTrue(scope['needs_clarification'])
        self.assertIn('yandex_metrica',scope['clarification'])
        self.assertNotIn('cross_pin',scope)

if __name__=='__main__':
    unittest.main()
