"""True cross-source management, saved-only, exact source ACL and account isolation."""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

APP=Path(__file__).resolve().parents[1]/'felice_private'/'hub'/'app'
sys.path.insert(0,str(APP))
import agent_business_cross as cross
import agent_contracts
import agent_management
import agent_tool_adapters as adapters
import unified_agent as agent
from test_management_host import ManagementHostTests

TEXT='''Сквозной управленческий анализ Авито «Avito Factory», Директ «Direct Factory» и продаж CRM.
Сравни 9–22 ноября 2026 года и 23 ноября – 6 декабря 2026 года.
Только сохранённые данные. Не меняй объявления, бюджет, сообщения и CRM.
Найди главные ограничения и подготовь до трёх проектов решений.
'''

class CrossBusiness083Tests(unittest.TestCase):
    def setUp(self):
        self.fx=ManagementHostTests('test_real_dispatcher_host_engine_reads_and_saves_provable_analysis')
        self.fx.setUp()
        self.addCleanup(self.close)
        # The same bounded catalog SQL is used in production; test names are
        # ASCII because SQLite's builtin LOWER is not Cyrillic-aware.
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
    def parse(self,text=TEXT):
        return cross.prepare(self.fx.con,text,deepcopy(self.fx.actor),agent._explicit_date_ranges)

    def test_explicit_multisource_only(self):
        self.assertEqual(cross.requested_domains(TEXT), ['avito','direct','sales'])
        self.assertEqual(cross.requested_domains('Управленческий анализ продаж CRM. Не присваивай продажам источник Авито или Директ.'),[])
        self.assertEqual(cross.requested_domains('Директ, проверь кампании и минус-фразы'),[])

    def test_resolves_exact_pinned_accounts_and_periods(self):
        u=self.parse()
        self.assertFalse(u['needs_clarification'],u.get('clarification'))
        self.assertEqual(u['cross_accounts']['avito']['account_external_id'],'account-A')
        self.assertEqual(u['cross_accounts']['direct']['account_external_id'],'direct-33')
        self.assertEqual(len(u['cross_periods']),2)
        self.assertEqual(u['cross_periods'][0],{'from':'2026-11-09','to':'2026-11-22'})
        self.assertEqual(u['cross_periods'][1],{'from':'2026-11-23','to':'2026-12-06'})

    def test_unknown_direct_account_fails_closed(self):
        u=self.parse(TEXT.replace('Direct Factory','Someone Else'))
        self.assertTrue(u['needs_clarification'])
        self.assertFalse(u.get('cross_pin'))

    def test_cross_permission_is_required_before_any_source_result(self):
        self.fx.actor['allowed_sources']=['avito','sales']
        u=self.parse()
        self.assertTrue(u['needs_clarification'])
        self.assertIn('yandex_direct',u['clarification'])

    def test_multi_account_ambiguous_never_selects_first(self):
        self.fx.con.execute('INSERT INTO hub_accounts(id,source_code,external_id,name) VALUES(?,?,?,?)',
                           (34,'avito','account-B','Avito Other'))
        self.fx.actor['allowed_accounts']['avito'].append({'account_id':34,'account_external_id':'account-B'})
        u=self.parse(TEXT.replace('Авито «Avito Factory»','Авито'))
        self.assertTrue(u['needs_clarification'])
        self.assertIn('Уточните один аккаунт',u['clarification'])

    def test_unrelated_negative_source_not_scoped(self):
        u=self.parse()
        self.assertFalse(u['cross_pin']['accounts']['sales'].get('account_id'))
        self.assertEqual(u['cross_pin']['accounts']['sales']['dataset'],'crm_hardware_materials')

    def test_pinned_cross_scope_cannot_be_mutated(self):
        u=self.parse()
        u['cross_pin']['accounts']['avito']['account_external_id']='account-B'
        with self.assertRaisesRegex(ValueError,'scope changed'):
            cross.handle(vars(agent),self.fx.con,TEXT,u,self.fx.actor)

    def test_full_user_question_flow_routes_to_business_cross(self):
        import agent_execution_policy as execution_policy
        import agent_management_host as host
        u=agent.interpret_question(self.fx.con,TEXT,self.fx.actor['user_id'],
              request_payload={'actor_context':deepcopy(self.fx.actor)})
        self.assertEqual(u['skill'],'business_cross')
        self.assertEqual(u['cross_domains'],['avito','direct','sales'])
        self.assertFalse(u['needs_clarification'])
        self.assertEqual(u['execution_policy']['mode'],'saved_only')
        self.assertTrue(host.wants_management(u,TEXT))
        with patch.object(adapters,'execute',side_effect=self.fx.broker):
            answer,meta=agent.answer_request_with_meta(self.fx.con,TEXT,u)
        self.assertEqual(meta['handler'],'management_cross_source')
        self.assertEqual(meta['source'],'multi_source')
        self.assertFalse(meta['new_api_requests'])
        self.assertFalse(meta['external_write_performed'])
        self.assertIn('Сквозной управленческий анализ FELICE',answer)
        self.assertIn('Продажи / CRM:',answer)
        self.assertNotEqual(meta.get('task_outcome',{}).get('status'),'blocked')
        self.assertIsNone(execution_policy.current_policy())

    def test_exact_source_scopes_in_readonly_results(self):
        u=self.parse()
        u.update(user_id=self.fx.actor['user_id'],actor_context=deepcopy(self.fx.actor))
        # Mock only the two preexisting broker callbacks as in the actual
        # management host regression suite; all SQL readers are real SQLite.
        with patch.object(adapters,'execute',side_effect=self.fx.broker):
            result,meta=cross.handle(vars(agent),self.fx.con,TEXT,u,self.fx.actor)
        self.assertEqual(meta['handler'],'management_cross_source')
        self.assertEqual(meta['source'],'multi_source')
        self.assertEqual(len(meta['cross_source_review']['results']),3)
        self.assertIn('фурнитура и материалы',result)
        self.assertIn('Связь между рекламным обращением',result)
        self.assertFalse(meta['external_write_performed'])
        self.assertEqual(meta['cross_source_review']['policy'],'saved_only')
        self.assertEqual(len(meta['cross_source_review']['proposals']),3)
        self.assertTrue(all(x['execution_state']=='not_executed' for x in meta['cross_source_review']['proposals']))

if __name__=='__main__':
    unittest.main()
