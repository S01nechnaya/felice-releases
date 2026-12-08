"""Exercise the new modules against real published 0.9.84 source in GitHub CI."""
import os
from pathlib import Path
import sys
import unittest

CANDIDATE = os.environ.get('HUB1_CANDIDATE_DIR')
if CANDIDATE:
    app = Path(CANDIDATE) / 'felice_private/hub/app'
    sys.path.insert(0, str(app))

from test_direct_reader import Session, scope


@unittest.skipUnless(CANDIDATE, 'Exact 0.9.84 integration is run in GitHub Actions only')
class BaselineIntegrationTests(unittest.TestCase):
    def test_existing_readsession_with_normalized_verified_ledger(self):
        import agent_management_readers as old
        import hub1_direct_reader as added
        s=Session();s.coverage(['2026-11-09']);s.event('form-a')
        session=old.ReadSession(s.con, budget={'max_rows':200,'max_queries':20,'per_query_rows':100})
        outcome=added.read_verified_direct_contacts(session,scope())
        self.assertEqual(outcome[0]['status'],'verified')
        self.assertEqual(outcome[0]['confirmed_contacts'],1)
        self.assertFalse(session.truncated)

    def test_attached_real_capability_mapping_keeps_previous_reader(self):
        import agent_management_readers as old
        import hub1_direct_reader as added
        original=old.READERS['direct.metrics_saved']
        added.attach(old)
        self.assertTrue(old.READERS['direct.metrics_saved']._hub1_direct_attached)
        self.assertIsNot(old.READERS['direct.metrics_saved'],original)
        added.attach(old)
        self.assertIsNotNone(old.READERS['direct.metrics_saved'])
        self.assertIn('direct.queries_saved',old.READERS)
        self.assertIn('inventory.movements_saved',old.READERS)

    def test_baseline_strategy_enriched_only_by_verified_metric(self):
        import agent_hub1_strategy as original
        from test_strategy_enhance import source_data
        context={'execution':{'request_scope':{
            'domain':'direct','source':'yandex_direct','account_id':7,'account_external_id':'direct-1',
            'periods':[{'from':'2026-11-09','to':'2026-11-09'}]},
            'scope_hash':'unit-only','steps':[]},'evidence':{
            'metrics':[source_data(value=7)],'records':[]}}
        def d(*args):return {'code':args[0], 'status':'draft'}
        result=original.build(context,lambda *args:None,lambda *args:[],lambda *args:[],d)
        self.assertIn(': 7.',result['headline'])
        self.assertEqual(result['verified_direct_contacts'][0]['count'],7)
        self.assertFalse(result['external_writes_performed'])

    def test_baseline_strategy_generates_real_avito_object_diff(self):
        import agent_hub1_strategy as original
        from test_hub1_proposals import result, avito
        context=result(records=[avito()])
        context['execution'].update(scope_hash='reproducible',steps=[])
        context['evidence']['metrics']=[]
        d=lambda *args: {'code':args[0],'label':args[1],'status':'draft'}
        built=original.build(context, lambda *args:None, lambda *args:[],lambda *args:[],d)
        p=built['priorities'][0]['hub1_proposal']
        self.assertEqual(p['object_id'],'123')
        self.assertEqual(p['after'],{'title':'Кухни на заказ в Уфе'})
        self.assertFalse(p['can_execute'])
        self.assertFalse(built['external_writes_performed'])

    def test_baseline_strategy_generates_direct_config_diff(self):
        import agent_hub1_strategy as original
        from test_hub1_proposals import result, direct, settings, binding
        context=result('direct',[direct(),settings(),binding()])
        context['execution'].update(scope_hash='reproducible',steps=[])
        context['evidence']['metrics']=[]
        d=lambda *args: {'code':args[0],'label':args[1],'status':'draft'}
        built=original.build(context, lambda *args:None, lambda *args:[],lambda *args:[],d)
        p=built['priorities'][0]['hub1_proposal']
        self.assertEqual(p['object_id'],'c-3')
        self.assertEqual(p['after']['negative_keywords'][-1],'петли для мебели купить')
        self.assertEqual(p['approval_status'],'not_requested')
        self.assertFalse(p['can_execute'])

    def test_patch_is_in_existing_management_file_without_other_changes(self):
        text=(Path(CANDIDATE)/'felice_private/hub/app/agent_management.py').read_text(encoding='utf-8')
        self.assertEqual(text.count('import hub1_direct_reader as _hub1_direct_reader'),1)
        self.assertEqual(text.count('_hub1_direct_reader.attach(readers)'),1)

if __name__=='__main__':unittest.main()