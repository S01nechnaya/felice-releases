"""Regression for failed real job #166 at route_validation and publication."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]/'felice_private'/'hub'/'app'
sys.path.insert(0,str(APP))
import agent_management_host as host
import agent_tool_adapters as adapters
import unified_agent as agent
from test_management_host import ManagementHostTests

# Original job #166 wording; account translated to the ASCII fixture label.
QUESTION='''**Сквозной управленческий анализ FELICE**
Проведи единый анализ Авито «Avito Factory», Яндекс Директа/Метрики и продаж CRM.
Сравни периоды:
- 9–22 ноября 2026 года;
- 23 ноября – 6 декабря 2026 года.
Цель: увеличить количество целевых обращений по кухням и их превращение в оплаченные заказы.
Самостоятельно выполни все доступные проверки каждого источника.
Для Авито оцени обращения, просмотры, расходы и качество данных по кухонным объявлениям.
Для Директа и Метрики оцени рекламный трафик, поисковые запросы, расходы и подтверждённые цели.
Для продаж проверь доступную воронку, заказы, сведения об оплатах и себестоимости.
Покажи отдельно подтверждённые факты, ограничения и отсутствующие сведения. Не смешивай продажи фурнитуры с мебельными заказами и не присваивай продажам рекламный источник без доказательства.
Подготовь единый управленческий вывод и до трёх приоритетных проектов решений.
Используй только сохранённые данные. API дополнительно не вызывай. Рекламу, CRM, переписку и ДДС не изменяй.'''

class CrossJob166RouteTests(unittest.TestCase):
    def setUp(self):
        self.fx=ManagementHostTests('test_real_dispatcher_host_engine_reads_and_saves_provable_analysis')
        self.fx.setUp()
        self.addCleanup(self.close)
        self.fx.con.execute('ALTER TABLE hub_accounts ADD COLUMN enabled INTEGER DEFAULT 1')
        self.fx.con.execute('UPDATE hub_accounts SET name=? WHERE source_code=?',('Avito Factory','avito'))
        self.fx.con.execute('INSERT INTO hub_accounts(id,source_code,external_id,name) VALUES(?,?,?,?)',
                            (33,'yandex_direct','direct-33','Direct Factory'))
        self.fx.actor['allowed_accounts'].setdefault('yandex_direct',[]).append({
            'account_id':33,'account_external_id':'direct-33'})
        self.fx.actor['allowed_sources']=['avito','yandex_direct','yandex_metrica','sales']
        self.fx.sql.clear()
    def close(self):
        self.fx.tearDown()
        self.fx.doCleanups()
    def parse(self):
        return agent.interpret_question(self.fx.con,QUESTION,self.fx.actor['user_id'],
                         request_payload={'actor_context':deepcopy(self.fx.actor)})
    def answer(self):
        u=self.parse()
        route=agent.validate_route_before_calculation(u)
        self.assertIn('cross_signed_scope_verified',route['checks'])
        with patch.object(adapters,'execute',side_effect=self.fx.broker):
            result,meta=agent.answer_request_with_meta(self.fx.con,QUESTION,u)
        return u,result,meta

    def test_exact_job166_reaches_full_cross_handler_and_publication_check(self):
        u,answer,meta=self.answer()
        self.assertEqual(u['skill'],'business_cross')
        self.assertEqual(u['route_task'],'business_cross_review')
        self.assertFalse(u['needs_clarification'])
        self.assertEqual(u['cross_domains'],['avito','direct','sales'])
        self.assertIn('yandex_metrica',u['sources'])
        self.assertEqual(u['cross_periods'],[
            {'from':'2026-11-09','to':'2026-11-22'},
            {'from':'2026-11-23','to':'2026-12-06'}])
        self.assertEqual(meta['handler'],'management_cross_source')
        self.assertEqual(meta['source'],'multi_source')
        self.assertEqual(len(meta['cross_source_review']['results']),3)
        self.assertEqual(len(meta['cross_source_review']['proposals']),3)
        self.assertFalse(meta['new_api_requests'])
        self.assertFalse(meta['external_write_performed'])
        self.assertIn('Фурнитура',answer) if 'Фурнитура' in answer else self.assertIn('фурнитура',answer)
        check=agent.validate_answer(u,answer,meta)
        self.assertTrue(check['publishable'])
        self.assertIn('cross_source_pinned_provenance',check['checks'])

    def test_expired_source_acl_blocks_even_after_successful_interpretation(self):
        u=self.parse()
        u['actor_context']['allowed_sources']=['avito','sales']
        with self.assertRaises(Exception):
            agent.validate_route_before_calculation(u)

    def test_wrong_accounts_and_compromised_scope_rejected(self):
        for mutation in ('source','account','date','saved','writer','pin','handler'):
            u=self.parse()
            if mutation=='source':u['sources']=['avito','sales']
            if mutation=='account':u['cross_pin']['accounts']['avito']['account_external_id']='account-B'
            if mutation=='date':u['comparison_period_to']='2026-12-04'
            if mutation=='saved':u['saved_only']=False
            if mutation=='writer':u['external_writes']=True
            if mutation=='pin':u['cross_pin_sha256']='0'*64
            if mutation=='handler':u['route_task']='something_else'
            with self.subTest(mutation=mutation),self.assertRaises(Exception):
                agent.validate_route_before_calculation(u)

    def test_publication_tamper_and_external_actions_never_marked_verified(self):
        u,answer,meta=self.answer()
        checks=[
            lambda m: m.update(handler='management_cycle'),
            lambda m: m.update(external_write_performed=True),
            lambda m: m['cross_source_review'].update(sha256='0'*64),
            lambda m: m['cross_source_review']['results'][0]['scope'].update(account_external_id='another'),
            lambda m: m['cross_source_review']['proposals'][0].update(mode='execute_now'),
            lambda m: m['management_execution']['read_policy'].update(allow_api=True)]
        for idx,mutate in enumerate(checks):
            changed=deepcopy(meta);mutate(changed)
            with self.subTest(idx=idx),self.assertRaises((ValueError,RuntimeError)):
                agent.validate_answer(u,answer,changed)

    def test_ambiguous_direct_account_does_not_read_an_arbitrary_account(self):
        self.fx.con.execute('INSERT INTO hub_accounts(id,source_code,external_id,name) VALUES(?,?,?,?)',
                            (34,'yandex_direct','direct-34','Direct Other'))
        self.fx.actor['allowed_accounts']['yandex_direct'].append({
            'account_id':34,'account_external_id':'direct-34'})
        u=self.parse()
        self.assertTrue(u['needs_clarification'])
        self.assertFalse(u.get('cross_pin'))
        self.assertIn('Уточните один аккаунт',u['clarification'])
        self.assertEqual(agent.validate_route_before_calculation(u)['checks'],
                         ['clarification_before_calculation'])

    def test_single_source_management_route_remains_separate(self):
        u=self.parse()
        u['skill']='sales'
        checks=agent.validate_route_before_calculation(u)['checks']
        self.assertIn('management_scope_pinned',checks)
        self.assertNotIn('cross_signed_scope_verified',checks)

if __name__=='__main__':
    unittest.main()
