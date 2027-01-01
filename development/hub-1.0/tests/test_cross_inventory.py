"""C4/B6 tests on the exact staged business_cross route and native CRM reads."""
import os
from pathlib import Path
import sys
import unittest
from datetime import date, timedelta
from copy import deepcopy
from unittest.mock import patch

CANDIDATE = os.environ.get('HUB1_CANDIDATE_DIR')
if CANDIDATE:
    sys.path.insert(0, str(Path(CANDIDATE)/'felice_private/hub/app'))


@unittest.skipUnless(CANDIDATE, 'Exact published integration is staged by CI')
class CrossInventoryTests(unittest.TestCase):
    def test_real_cross_route_reads_native_selected_warehouse_and_preserves_project(self):
        import agent_business_cross as cross
        import agent_cross_guard as guard
        import agent_management_host as host
        from test_entity30_reader import SQLiteSession
        db = SQLiteSession()
        self.addCleanup(db.con.close)
        db.con.executescript("""
            CREATE TABLE hub_accounts(id INTEGER PRIMARY KEY,external_id TEXT,name TEXT,source_code TEXT,enabled INTEGER);
            INSERT INTO hub_accounts VALUES(1,'avito-1','фабрика мебели','avito',1);
            UPDATE app_entity_27 SET field_718='2' WHERE id=27;
        """)
        for i in range(42):
            db.movement(i+1, qty='2', day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        db.movement(100, qty='999', frm='102')
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        question='Сквозной анализ Авито «Фабрика мебели» и склада ЮГ'
        u=cross.prepare(db.con,question,actor,lambda _: [(date(2026,9,1),date(2026,10,12))])
        self.assertFalse(u['needs_clarification'],u)
        self.assertEqual(u['cross_pin']['accounts']['sales']['warehouses'],['yug'])
        self.assertTrue(guard.validate_route(u,actor)['ok'])
        # The real management dispatcher/validator/SQL runs; only external broker
        # transport is replaced, and Avito's unavailable data cannot stop inventory.
        changes=db.con.total_changes
        with patch.object(host,'_services',return_value={}):
            answer,meta=cross.handle(None,db.con,question,u,actor)
        self.assertEqual(db.con.total_changes,changes)
        guard.validate_publication(u,answer,meta)
        payload=meta['cross_source_review']
        card=next(x for x in payload['results'] if x['domain']=='sales')
        self.assertEqual(card['source'],'inventory')
        self.assertEqual(card['scope']['warehouses'],['yug'])
        self.assertTrue(any(x['capability']=='inventory.movements_saved' and x['domain']=='sales'
                            for x in meta['management_execution']['steps']))
        self.assertFalse(any(x['capability']=='sales.metrics' for x in meta['management_execution']['steps']))
        project=next(x for x in payload['proposals'] if x['domain']=='sales' and x.get('hub1_proposal'))
        self.assertEqual(project['hub1_proposal']['warehouse'],'ЮГ')
        self.assertEqual(project['hub1_proposal']['forecast']['expected_14d'],'28.00')
        self.assertEqual(project['ranking_basis']['fact'],'observed_stock_below_critical')
        self.assertIn('склады: ЮГ',answer)
        # Pass the actual guard-validated native result (not a hand-built
        # stock descriptor) through the PHP projection of saved history.
        import json
        import subprocess
        checks=guard.validate_publication(u,answer,meta)
        job={'id':77,'created_by':1,'job_type':'user_request','status':'done',
             'understanding':u,'answer_meta':meta,'answer_validation':{
                 'publishable':True,'checks':list(checks),'answer_meta':meta}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        result=subprocess.run(['php','-r',
            'require $argv[1]; $j=json_decode(stream_get_contents(STDIN),true,64,JSON_THROW_ON_ERROR); '
            'echo json_encode(felice_hub1_cross_case($j,["user_id"=>1,"is_admin"=>true]),JSON_THROW_ON_ERROR);',
            str(php)],input=json.dumps(job,ensure_ascii=False),text=True,capture_output=True,check=True)
        projected=json.loads(result.stdout)
        native_card=next(x for x in projected['projects'].values() if x['source']=='inventory')
        self.assertEqual(native_card['cross_candidate'],project)
        self.assertEqual(native_card['warehouse'],'ЮГ')
        self.assertFalse(native_card['can_execute'])
        idle_card=next(x for x in projected['projects'].values()
                       if x['cross_candidate'].get('code')=='hub1_crm27_idle_stock_review')
        self.assertEqual(idle_card['object_id'],'28')
        self.assertEqual(idle_card['warehouse'],'ЮГ')
        self.assertTrue(idle_card['evidence_refs'][0].startswith('27:28:101:field_718:'))
        self.assertFalse(idle_card['can_execute'])
        self.assertNotEqual(idle_card['proposal_id'],native_card['proposal_id'])
        wrong=deepcopy(u)
        wrong['cross_accounts']['sales']['warehouses']=['raduga']
        wrong['cross_pin']['accounts']['sales']['warehouses']=['raduga']
        wrong['cross_pin_sha256']=cross._hash(wrong['cross_pin'])
        with self.assertRaises(ValueError):
            guard.validate_route(wrong,actor)
        changed=deepcopy(meta)
        altered=next(p for p in changed['cross_source_review']['proposals'] if p.get('hub1_proposal'))
        altered['hub1_proposal']['warehouse']='Радуга'
        changed['management_proposal']['priorities']=deepcopy(changed['cross_source_review']['proposals'])
        changed['cross_source_review']['sha256']=cross._hash({k:v for k,v in changed['cross_source_review'].items() if k!='sha256'})
        with self.assertRaises(ValueError):
            guard.validate_publication(u,answer,changed)

    def test_rank_all_grounded_candidates_no_forced_one_per_domain(self):
        import agent_business_cross as cross
        def child(domain,priorities,records):
            return {'status':'partial','execution':{'request_scope':{
                'domain':domain,'source':{'direct':'yandex_direct','avito':'avito','inventory':'inventory'}[domain],
                'account_id':1,'account_external_id':'a','periods':[]},
                'steps':[],'sha256':'a'*64},'evidence':{'records':records},
                'strategy_review':{'priorities':priorities}}
        def proposal(code,ref,descriptor=None):
            p={'code':code,'action':code,'reason':'saved evidence','expected_result':'review',
               'completion_criteria':'inspect','mode':'draft_only','execution_state':'not_executed',
               'external_writes_enabled':False,'evidence_refs':[ref],'basis_step_ids':[]}
            if descriptor is not None:p['hub1_proposal']=descriptor
            return p
        records=[{'evidence_id':'q1','kind':'search_query','data':{'spend':'50','campaign_external_id':'c1'}},
                 {'evidence_id':'q2','kind':'search_query','data':{'spend':'10','campaign_external_id':'c2'}}]
        # Reverse source order: actual same-account observed spend is used, not position.
        descriptor=lambda cid: {'source':'yandex_direct','object_id':cid,
            'before':{'negative_keywords':[]},'after':{'negative_keywords':['петли']}}
        direct=child('direct',[proposal('second','q2',descriptor('c2')),
                               proposal('first','q1',descriptor('c1'))],records)
        avito=child('avito',[proposal('unsupported','absent')],[])
        inventory=child('inventory',[],[])
        _,_,projects=cross._presentation({'avito':avito,'direct':direct,'sales':inventory})
        self.assertEqual([x['domain'] for x in projects],['direct','direct'])
        self.assertEqual([x['hub1_proposal']['object_id'] for x in projects],['c1','c2'])
        self.assertEqual([x['priority'] for x in projects],[1,2])
        self.assertTrue(all(x['ranking_basis']['economic_effect'] is None for x in projects))
        self.assertEqual([x['ranking_basis']['observed_query_spend_max'] for x in projects],['50','10'])
        self.assertTrue(all(x['ranking_basis']['proposed_cost'] is None for x in projects))
        self.assertTrue(all(x['ranking_basis']['risk_class']=='targeted_exclusion' for x in projects))
        self.assertEqual(cross.requested_warehouses('Сквозной анализ продаж и Авито'),['raduga','yug'])


    def test_priority_risk_is_based_on_diff_and_cost_is_not_fabricated(self):
        import agent_business_cross as cross
        def score(descriptor, record, code='review'):
            return cross._rank_candidate({'evidence':{'records':[record]}},
                {'code':code,'hub1_proposal':descriptor,'evidence_refs':['e']})
        movement={'evidence_id':'e','kind':'crm_entity30_movement'}
        base={'source':'inventory','object_id':'27','gap_to_critical_stock':'8'}
        new_order=score(base,movement)
        existing=score(dict(base,purchase_document_ids=['52']),movement)
        self.assertGreater(existing[0],new_order[0])
        self.assertEqual(existing[1]['risk_class'],'verify_existing_purchase')
        self.assertIsNone(new_order[1]['proposed_cost'])
        self.assertEqual(new_order[1]['cost_context'],'unknown')
        listing={'evidence_id':'e','kind':'listing'}
        title={'source':'avito','object_id':'a','before':{'title':'Кухня'},'after':{'title':'Кухни'}}
        title_score=score(title,listing)
        unsafe_diff=dict(title,after={'title':'Кухни','budget':'1000'})
        self.assertGreater(title_score[0],score(unsafe_diff,listing)[0])
        self.assertEqual(title_score[1]['risk_class'],'limited_title_change')
        self.assertIsNone(title_score[1]['proposed_cost'])
        query={'evidence_id':'e','kind':'search_query','data':{'spend':'999','campaign_external_id':'foreign'}}
        direct={'source':'yandex_direct','object_id':'selected','before':{'negative_keywords':[]},
                'after':{'negative_keywords':['петли']}}
        mismatched=score(direct,query)
        self.assertIsNone(mismatched[1]['observed_query_spend_max'])
        self.assertNotEqual(mismatched[1]['fact'],'observed_search_query_spend')
        query['data']['campaign_external_id']='selected'
        valid=score(direct,query)
        self.assertEqual(valid[1]['observed_query_spend_max'],'999')
        self.assertEqual(valid[1]['fact'],'observed_search_query_spend')
        self.assertIsNone(valid[1]['economic_effect'])
        self.assertGreater(valid[0][0], title_score[0][0])

    def test_new_listing_draft_risk_is_not_publication(self):
        import agent_business_cross as cross
        p={'source':'avito','object_id':'80','can_execute':False,
           'before':{'reference_item_id':'80'},
           'after':{'reference_item_id':'80','new_item_id':None,'category_id':None,
                    'draft_title':'Кухня на заказ','draft_text':'Уточните условия',
                    'price_rub':None,'placement_cost_rub':None,'max_cost_rub':None,
                    'manual_review_only':True,'new_listing_not_existing_item':True}}
        risk=cross._project_risk_and_cost(p)
        self.assertEqual(risk[2],'manual_new_listing_concept')
        self.assertIn('стоимость неизвестна',risk[4])
        self.assertEqual(cross._project_risk_and_cost(dict(p,can_execute=True))[2],'unassessed_change')
        self.assertEqual(cross._project_risk_and_cost(dict(p,object_id='81'))[2],'unassessed_change')
        for change in ({'new_item_id':'81'},{'category_id':'12'},{'max_cost_rub':0},
                       {'publish':True},{'draft_text':''}):
            self.assertEqual(cross._project_risk_and_cost(dict(p,after=dict(p['after'],**change)))[2],
                             'unassessed_change')

    def test_avito_budget_risk_is_manual_comparison_only(self):
        import agent_business_cross as cross
        p={'source':'avito','object_id':'account:27','can_execute':False,
           'before':{'observed_spend_rub':'1160','configured_budget_rub':None},
           'after':{'reference_period':{'from':'2026-11-09','to':'2026-11-10'},
                    'comparison_spend_rub':'260','reference_contacts':13,'comparison_days':2,
                    'configured_budget_rub':None,'manual_review_only':True}}
        risk=cross._project_risk_and_cost(p)
        self.assertEqual(risk[2],'manual_comparison_only')
        self.assertIn('не разрешено',risk[3])
        self.assertIn('будущие затраты неизвестны',risk[4])
        self.assertEqual(cross._project_risk_and_cost(dict(p,can_execute=True))[2],'unassessed_change')
        self.assertEqual(cross._project_risk_and_cost(dict(p,after=dict(p['after'],configured_budget_rub='260')))[2],'unassessed_change')
        self.assertEqual(cross._project_risk_and_cost(dict(p,object_id='701'))[2],'unassessed_change')

    def test_manual_direct_projects_rank_as_inspection_not_configuration_write(self):
        import agent_business_cross as cross
        from copy import deepcopy
        before={'observed_strategy_type':'AVERAGE_CPA'}
        cases=[
            {'strategy_type_to_review':'AVERAGE_CPC','manual_review_only':True},
            {'comparison_spend_rub':'20.50','reference_period':{'from':'2026-11-20','to':'2026-11-21'},
             'comparison_days':2,'configured_budget_rub':None,'manual_review_only':True},
            {'presence_region_id_to_review':'172','presence_region_name_to_review':'Уфа',
             'configured_targeting_region_ids':None,'manual_review_only':True},
            {'counter_id':'701','goal_id':'16','test_goal_trigger':True,
             'manual_review_only':True,'configured_trigger':None},
            {'adgroup_id':'601','draft_title':'Кухни на заказ','draft_text':'Узнайте условия',
             'manual_review_only':True,'new_variant_not_existing_ad':True},
        ]
        for after in cases:
            with self.subTest(after=after):
                project={'source':'yandex_direct','object_id':'501','before':before,
                         'after':after,'can_execute':False}
                risk=cross._project_risk_and_cost(project)
                self.assertEqual(risk[2],'manual_comparison_only')
                self.assertIn('не разрешено',risk[3])
                self.assertIn('будущие затраты неизвестны',risk[4])
                extra=deepcopy(project)
                extra['after']['daily_budget']='1000'
                self.assertEqual(cross._project_risk_and_cost(extra)[2],'unassessed_change')
                self.assertEqual(cross._project_risk_and_cost(dict(project,can_execute=True))[2],'unassessed_change')
