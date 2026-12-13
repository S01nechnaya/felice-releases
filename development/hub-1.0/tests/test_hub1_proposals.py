"""Concrete drafts from already-authorized 0.9.84 evidence; NO external writes."""
from __future__ import annotations
import sys
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'overlay/felice_private/hub/app'))
import hub1_proposals as h


def scope(domain='avito', account=11, ext='factory', objects=None):
    return {'domain':domain,'source':'avito' if domain=='avito' else 'yandex_direct',
            'account_id':account,'account_external_id':ext, 'objects':objects or [],
            'periods':[{'from':'2026-11-09','to':'2026-11-22'}]}


def record(kind,src,table,aid=11,ext='factory',id='e1',oid='123',**data):
    return {'kind':kind,'source':src,'account_id':aid,'account_external_id':ext,
            'evidence_id':id,'object_id':oid,'provenance':{'kind':'saved_table','table':table},'data':data}


def avito(title='Кухня на заказ в Уфе', status='active', id='e1', oid='123'):
    return record('listing','avito','hub_avito_items',id=id,oid=oid,item_id=oid,title=title,
                  status=status,segment='kitchen')


def direct(query='петли для мебели купить', cid='c-3', id='e-req', spend='500'):
    return record('search_query','yandex_direct','hub_yandex_search_query_daily',id=id,oid=cid,ext='direct-1',
                  campaign_external_id=cid,campaign_name='Кухни на заказ — поиск',
                  query_text=query,matched_keyword='кухни на заказ',metric_date='2026-11-12',
                  spend=spend,clicks=2,conversions=0)


def binding(domain='kitchen.felice.ru', id='e-site'):
    return record('site_binding','yandex_metrica','hub_yandex_metrica_counters',id=id,ext='direct-1',
                  counter_id=999,site=domain,selected=1)


def settings(cid='c-3', raw='["шкафы бесплатно"]', id='e-settings'):
    return record('campaign_settings_snapshot','yandex_direct','hub_yandex_campaign_settings',id=id,oid=cid,ext='direct-1',
                  campaign_external_id=cid,campaign_name='Кухни на заказ — поиск',negative_keywords_json=raw)


def result(domain='avito', records=None, **kw):
    return {'execution':{'request_scope':scope(domain,ext='factory' if domain=='avito' else 'direct-1',**kw)},
            'evidence':{'records':records or []}}


class ProposalsTests(unittest.TestCase):
    def _strategy_result(self):
        r=result('direct',[binding(),settings(cid='501')],objects=['501'])
        r['evidence']['records'][1]['data'].update(state='ON',status='ACCEPTED',campaign_type='TEXT_CAMPAIGN')
        periods=[{'from':'2026-11-09','to':'2026-11-10'},{'from':'2026-11-23','to':'2026-11-24'}]
        r['execution']['request_scope']['periods']=periods
        ev=[]
        for i,(p,mode) in enumerate(zip(periods,['HIGHEST_POSITION','AVERAGE_CPA'])):
            first=p['from']+'T12:00:00'
            last=p['to']+'T12:00:00'
            e=record('campaign_observation','yandex_direct','hub_yandex_campaign_observations',
                     ext='direct-1',id=f'obs-{i}',oid='501',campaign_external_id='501',
                     source_code='yandex_direct_campaigns_api',strategy_type=mode,state='ON',status='ACCEPTED',
                     campaign_type='TEXT_CAMPAIGN',first_seen_at=first,last_seen_at=last)
            e.update(temporal_kind='observation_interval',observed_from=first,observed_to=last,
                     causal_claim_verified=False,history_selection_truncated=False)
            ev.append(e)
        r['evidence']['events']=ev
        r['evidence']['metrics']=[
            dict(definition_id='direct.saved.campaign.'+field,object_id='501',
                 period=p,source='yandex_direct',account_id=11,account_external_id='direct-1',
                 state='unverified',unit=unit,value=value,is_partial_sum=False,
                 coverage={'saved_calendar_complete':True,'expected_days':2,'observed_days':2},
                 provenance={'kind':'saved_table','table':'hub_metrics_daily'},evidence_id=f'{field}-{i}')
            for field,unit,values in [('conversions','count',(4,1.25)),('spend','RUB',(20.5,30.5))]
            for i,(p,value) in enumerate(zip(periods,values))]
        return r

    def test_direct_strategy_review_is_manual_exact_observed_alternative(self):
        r=self._strategy_result()
        p=h.enhance_proposals({'priorities':[]},r)['priorities'][0]
        self.assertEqual(p['code'],'hub1_direct_strategy_review')
        d=p['hub1_proposal']
        self.assertEqual(d['object_id'],'501')
        self.assertEqual(d['before'],{'observed_strategy_type':'AVERAGE_CPA'})
        self.assertEqual(d['after'],{'strategy_type_to_review':'HIGHEST_POSITION','manual_review_only':True})
        self.assertEqual(len(d['evidence_refs']),8)
        self.assertFalse(d['can_execute'])
        self.assertIn('не доказательство',p['rationale'])
        self.assertIn('лимит бюджета не установлены',p['rationale'])

    def test_direct_strategy_review_rejects_unproven_or_conflicting_context(self):
        for mode in ('foreign','truncated','duplicate','interval_conflict','same_strategy',
                     'partial_cost','duplicate_metric','lower_cost','no_loss','no_site','wrong_object','no_selection'):
            with self.subTest(mode=mode):
                r=self._strategy_result()
                e=r['evidence']['events']
                m=r['evidence']['metrics']
                if mode=='foreign': e[1]['account_id']=88
                if mode=='truncated': e[1]['history_selection_truncated']=True
                if mode=='duplicate': e.append(dict(e[0],evidence_id='duplicate'))
                if mode=='interval_conflict': e[1]['observed_from']='2026-11-01T00:00:00'
                if mode=='same_strategy': e[1]['data']['strategy_type']=e[0]['data']['strategy_type']
                if mode=='partial_cost': m[3]['coverage']['saved_calendar_complete']=False
                if mode=='duplicate_metric': m.append(dict(m[0],evidence_id='dup'))
                if mode=='lower_cost': m[3]['value']=1
                if mode=='no_loss': m[1]['value']=4
                if mode=='no_site': r['evidence']['records'][0]['data']['site']='foreign.example'
                if mode=='wrong_object': e[1]['data']['campaign_external_id']='502'
                if mode=='no_selection': r['execution']['request_scope']['objects']=[]
                got=h.enhance_proposals({'priorities':[]},r)
                self.assertFalse(any(p['code']=='hub1_direct_strategy_review' for p in got['priorities']))
                if mode in ('partial_cost','duplicate_metric','lower_cost','no_loss','no_site','no_selection'):
                    self.assertEqual(got,{'priorities':[]})

    def _goal_result(self):
        r=result('direct',[binding(),settings(cid='501')],objects=['501'])
        periods=[{'from':'2026-11-09','to':'2026-11-09'},{'from':'2026-11-23','to':'2026-11-23'}]
        r['execution']['request_scope'].update(periods=periods,counter_ids=['999'],goal_ids=['16'])
        r['evidence']['metrics']=[dict(definition_id='metrica.saved.goal.reaches',
            source='yandex_metrica',account_id=11,account_external_id='direct-1',object_id='999',
            counter_id='999',goal_id='16',period=p,value=v,unit='count',state='unverified',
            is_partial_sum=False,coverage={'saved_calendar_complete':True,'expected_days':1,
                'observed_days':1,'observed_dates':[p['from']],'missing_dates':[]},
            provenance={'kind':'saved_table','table':'hub_yandex_metrica_goal_daily'},evidence_id='goal-'+str(i))
            for i,(p,v) in enumerate(zip(periods,[3,0]))]
        return r

    def test_goal_review_is_manual_and_counter_scoped(self):
        p=h.enhance_proposals({'priorities':[]},self._goal_result())['priorities'][0]
        self.assertEqual(p['code'],'hub1_metrica_goal_review')
        d=p['hub1_proposal']
        self.assertEqual((d['before']['earlier_reaches'],d['before']['later_reaches']),(3,0))
        self.assertEqual(d['before']['goal_id'],'16')
        self.assertFalse(d['before']['campaign_attribution_verified'])
        self.assertIsNone(d['before']['configured_trigger'])
        self.assertTrue(d['after']['manual_review_only'])
        self.assertFalse(d['can_execute'])
        self.assertEqual(len(d['evidence_refs']),4)

    def test_goal_review_rejects_mismatched_or_incomplete_metrics(self):
        for mode in ('foreign','counter','goal','duplicate','partial','missing_day','fraction',
                     'no_drop','wrong_table','no_site','no_selection','two_goals'):
            with self.subTest(mode=mode):
                r=self._goal_result()
                m=r['evidence']['metrics']
                s=r['execution']['request_scope']
                if mode=='foreign': m[1]['account_id']=88
                if mode=='counter': m[1]['counter_id']='888'
                if mode=='goal': m[1]['goal_id']='17'
                if mode=='duplicate': m.append(dict(m[0],evidence_id='dup'))
                if mode=='partial': m[1]['is_partial_sum']=True
                if mode=='missing_day': m[1]['coverage']['observed_dates']=[]
                if mode=='fraction': m[1]['value']=0.5
                if mode=='no_drop': m[1]['value']=3
                if mode=='wrong_table': m[1]['provenance']['table']='hub_yandex_metrica_daily'
                if mode=='no_site': r['evidence']['records'][0]['data']['site']='foreign.example'
                if mode=='no_selection': s['goal_ids']=[]
                if mode=='two_goals': s['goal_ids'].append('17')
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def _geography_result(self):
        import json
        r=result('direct',[binding(),settings(cid='501')],objects=['501'])
        r['evidence']['records'][1]['data'].update(state='ON',status='ACCEPTED')
        p={'from':'2026-11-09','to':'2026-11-10'}
        r['execution']['request_scope']['periods']=[p]
        snap={'schema':'felice.hub.direct_presence_regions.v1','dimension':'LocationOfPresenceId',
              'currency':'RUB','from':p['from'],'to':p['to'],'saved_days':list(p.values()),
              'regions':[{'region_id':'172','region_name':'Уфа','impressions':10,'clicks':2,
                          'spend':'20.50','conversions':'0'},
                         {'region_id':'54','region_name':'Екатеринбург','impressions':15,'clicks':3,
                          'spend':'30.50','conversions':'1.25'}]}
        r['evidence']['records'].append(record('campaign_snapshot','yandex_direct','hub_campaigns',
            ext='direct-1',id='geo',oid='501',external_id='501',status='ON',enabled=1,
            geography_observation_json=json.dumps(snap)))
        r['evidence']['metrics']=[dict(definition_id='direct.saved.campaign.'+field,
            source='yandex_direct',account_id=11,account_external_id='direct-1',object_id='501',
            period=p,value=value,unit='RUB' if field=='spend' else 'count',state='unverified',
            is_partial_sum=False,coverage={'saved_calendar_complete':True,'expected_days':2,'observed_days':2},
            provenance={'kind':'saved_table','table':'hub_metrics_daily'},evidence_id='metric-'+field)
            for field,value in [('impressions',25),('clicks',5),('spend',51),('conversions',1.25)]]
        return r

    def test_direct_geography_review_is_presence_not_targeting(self):
        priority=h.enhance_proposals({'priorities':[]},self._geography_result())['priorities'][0]
        self.assertEqual(priority['code'],'hub1_direct_geography_review')
        p=priority['hub1_proposal']
        self.assertEqual(p['before']['observed_presence_region']['region_id'],'172')
        self.assertEqual(p['before']['comparison_presence_region']['region_id'],'54')
        self.assertEqual(p['after']['presence_region_id_to_review'],'172')
        self.assertIsNone(p['before']['configured_targeting_region_ids'])
        self.assertIsNone(p['after']['configured_targeting_region_ids'])
        self.assertEqual(len(p['evidence_refs']),7)
        self.assertFalse(p['can_execute'])
        self.assertIn('не подтверждённые обращения',priority['rationale'])
        self.assertIn('Не исключать регион',priority['rationale'])

    def test_direct_geography_review_rejects_mismatched_or_partial_evidence(self):
        import json
        for mode in ('foreign','duplicate','wrong_window','missing_day','cost_mismatch',
                     'no_site','no_selection','unknown_region','bad_metric','no_conversions'):
            with self.subTest(mode=mode):
                r=self._geography_result()
                records=r['evidence']['records']
                geo=records[-1]['data']
                snap=json.loads(geo['geography_observation_json'])
                if mode=='foreign': records[-1]['account_id']=88
                if mode=='duplicate': records.append(dict(records[-1],evidence_id='dup'))
                if mode=='wrong_window': snap['to']='2026-11-11'
                if mode=='missing_day': snap['saved_days'].pop()
                if mode=='cost_mismatch': snap['regions'][0]['spend']='21'
                if mode=='no_site': records[0]['data']['site']='foreign.example'
                if mode=='no_selection': r['execution']['request_scope']['objects']=[]
                if mode=='unknown_region': snap['regions'][0].update(region_id='unknown',region_name=None)
                if mode=='bad_metric': r['evidence']['metrics'][0]['coverage']['saved_calendar_complete']=False
                if mode=='no_conversions':
                    snap['regions'][1]['conversions']='0'
                    r['evidence']['metrics'][-1]['value']=0
                geo['geography_observation_json']=json.dumps(snap)
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def test_direct_budget_review_uses_observed_spend_not_configured_limit(self):
        r=self._strategy_result()
        r['evidence']['events']=[]
        priority=h.enhance_proposals({'priorities':[]},r)['priorities'][0]
        d=priority['hub1_proposal']
        self.assertEqual(priority['code'],'hub1_direct_budget_review')
        self.assertEqual(d['object_id'],'501')
        self.assertEqual(d['before']['observed_spend_rub'],'30.5')
        self.assertEqual(d['after']['comparison_spend_rub'],'20.5')
        self.assertEqual(d['after']['comparison_days'],2)
        self.assertIsNone(d['before']['configured_budget_rub'])
        self.assertIsNone(d['after']['configured_budget_rub'])
        self.assertTrue(d['after']['manual_review_only'])
        self.assertFalse(d['can_execute'])
        self.assertEqual(len(d['evidence_refs']),6)
        self.assertIn('не доказанная переплата',priority['rationale'])
        self.assertIn('Настроенный бюджет неизвестен',priority['rationale'])

    def test_direct_budget_review_rejects_bad_or_incomparable_evidence(self):
        for mode in ('foreign','partial','duplicate','zero_prior_spend','lower_cost','no_loss',
                     'no_site','wrong_object','no_selection','inactive','unequal','overlap','bad_unit'):
            with self.subTest(mode=mode):
                r=self._strategy_result()
                r['evidence']['events']=[]
                m=r['evidence']['metrics']
                sc=r['execution']['request_scope']
                if mode=='foreign': m[3]['account_id']=88
                if mode=='partial': m[3]['coverage']['saved_calendar_complete']=False
                if mode=='duplicate': m.append(dict(m[3],evidence_id='dup'))
                if mode=='zero_prior_spend': m[2]['value']=0
                if mode=='lower_cost': m[3]['value']=1
                if mode=='no_loss': m[1]['value']=4
                if mode=='no_site': r['evidence']['records'][0]['data']['site']='foreign.example'
                if mode=='wrong_object': m[3]['object_id']='502'
                if mode=='no_selection': sc['objects']=[]
                if mode=='inactive': r['evidence']['records'][1]['data']['state']='OFF'
                if mode=='unequal': sc['periods'][1]['to']='2026-11-25'
                if mode=='overlap': sc['periods'][1]['from']='2026-11-10'
                if mode=='bad_unit': m[3]['unit']='count'
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def _ad_text_result(self):
        r=result('direct',[binding(),settings(cid='501'),direct(query='кухни на заказ',cid='501')],objects=['501'])
        r['evidence']['records'][1]['data'].update(state='ON')
        r['evidence']['records'][2]['data'].update(adgroup_external_id='601',adgroup_name='Кухни')
        return r

    def test_direct_ad_text_is_new_manual_variant_for_observed_group(self):
        p=h.enhance_proposals({'priorities':[]},self._ad_text_result())['priorities'][0]
        self.assertEqual(p['code'],'hub1_direct_ad_text_variant')
        d=p['hub1_proposal']
        self.assertEqual(d['object_id'],'501')
        self.assertEqual(d['before']['adgroup_id'],'601')
        self.assertEqual(d['before']['observed_query'],'кухни на заказ')
        self.assertIsNone(d['before']['current_ad_id'])
        self.assertIsNone(d['before']['current_title'])
        self.assertEqual(d['after']['draft_title'],'Кухни на заказ — обсудим проект')
        self.assertTrue(d['after']['new_variant_not_existing_ad'])
        self.assertTrue(d['after']['manual_review_only'])
        self.assertFalse(d['can_execute'])
        self.assertEqual(len(d['evidence_refs']),3)
        self.assertIn('не доказательство плохого текста',p['rationale'])

    def test_direct_ad_text_rejects_bad_group_or_uncertain_semantics(self):
        for mode in ('foreign','missing_group','invalid_group','outside','inactive','other_site',
                     'no_clicks','missing_conversions','nonzero_conversions','ambiguous','other_keyword','duplicate'):
            with self.subTest(mode=mode):
                r=self._ad_text_result()
                records=r['evidence']['records'];data=records[2]['data']
                if mode=='foreign': records[2]['account_id']=88
                if mode=='missing_group': data.pop('adgroup_external_id')
                if mode=='invalid_group': data['adgroup_external_id']=''
                if mode=='outside': data['metric_date']='2026-10-01'
                if mode=='inactive': records[1]['data']['state']='OFF'
                if mode=='other_site': records[0]['data']['site']='foreign.example'
                if mode=='no_clicks': data['clicks']=0
                if mode=='missing_conversions': data['conversions']=None
                if mode=='nonzero_conversions': data['conversions']=1
                if mode=='ambiguous': data['query_text']='кухни на заказ и петли'
                if mode=='other_keyword': data['matched_keyword']='шкафы'
                if mode=='duplicate': records.append(dict(records[2]))
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def _avito_budget_result(self):
        r=result(records=[avito(title='Кухни на заказ в Уфе')])
        periods=[{'from':'2026-11-09','to':'2026-11-10'},{'from':'2026-11-23','to':'2026-11-24'}]
        r['execution']['request_scope']['periods']=periods
        r['evidence']['metrics']=[
            dict(name=field,definition_id='avito.account.'+field,object_id=None,
                 period=period,source='avito',account_id=11,account_external_id='factory',
                 state='confirmed',unit=unit,value=value,is_partial_sum=False,
                 coverage={'complete':True,'expected_days':2,'observed_days':2},
                 provenance={'kind':'saved_table','table':'hub_avito_metric_coverage'},
                 evidence_id=f'{field}-{i}')
            for field,unit,values in [('contacts','count',(13,1)),('spend','RUB',(260,1160))]
            for i,(period,value) in enumerate(zip(periods,values))]
        return r

    def test_avito_budget_is_account_level_manual_comparison(self):
        p=h.enhance_proposals({'priorities':[]},self._avito_budget_result())['priorities'][0]
        self.assertEqual(p['code'],'hub1_avito_budget_review')
        d=p['hub1_proposal']
        self.assertEqual(d['object_id'],'account:11')
        self.assertEqual(d['before']['observed_spend_rub'],'1160')
        self.assertEqual(d['after']['comparison_spend_rub'],'260')
        self.assertEqual(d['before']['observed_contacts'],1)
        self.assertEqual(d['after']['reference_contacts'],13)
        self.assertIsNone(d['before']['configured_budget_rub'])
        self.assertIsNone(d['after']['configured_budget_rub'])
        self.assertFalse(d['can_execute'])
        self.assertEqual(len(d['evidence_refs']),4)
        self.assertIn('не новый лимит',p['rationale'])

    def _avito_broker_budget_result(self):
        r=self._avito_budget_result()
        for m in r['evidence']['metrics']:
            del m['is_partial_sum']
            m.update(provenance='hub_metrics_daily',reliability='confirmed',raw_state='value',
                     definition_id={'contacts':'avito.profile.contacts',
                                    'spend':'avito.account.spendings'}[m['name']],
                     pagination={'status':'complete','pages_read':1})
            m['coverage'].update(metric_complete=True,day_coverage_complete=True,missing_dates=[],
                                 observed_dates=[m['period']['from'],m['period']['to']])
        return r

    def test_avito_budget_accepts_authorized_broker_proof_and_observed_zero(self):
        for contacts in (1,0):
            r=self._avito_broker_budget_result()
            r['evidence']['metrics'][1]['value']=contacts
            p=h.enhance_proposals({'priorities':[]},r)['priorities'][0]
            self.assertEqual(p['code'],'hub1_avito_budget_review')
            d=p['hub1_proposal']
            self.assertEqual(d['before']['observed_contacts'],contacts)
            self.assertEqual(d['after']['comparison_spend_rub'],'260')
            self.assertEqual(len(d['evidence_refs']),4)
            self.assertFalse(d['can_execute'])

    def test_avito_budget_rejects_incomplete_or_wrong_broker_proof(self):
        for mode in ('partial','unknown_reliability','wrong_provenance','wrong_definition',
                     'metric_incomplete','day_incomplete','missing','duplicate_day','outside_day',
                     'missing_dates_proof','bad_day','partial_pages','missing_pages','wrong_account',
                     'derived','wrong_unit','unknown_state'):
            with self.subTest(mode=mode):
                r=self._avito_broker_budget_result()
                m=r['evidence']['metrics'][3]
                c=m['coverage']
                if mode=='partial': m['is_partial_sum']=True
                if mode=='unknown_reliability': m['reliability']='unknown'
                if mode=='wrong_provenance': m['provenance']='hub_avito_spend_detail_daily'
                if mode=='wrong_definition': m['definition_id']='avito.profile.contacts'
                if mode=='metric_incomplete': c['metric_complete']=False
                if mode=='day_incomplete': c['day_coverage_complete']=False
                if mode=='missing': c['missing_dates']=[m['period']['to']]
                if mode=='duplicate_day': c['observed_dates']=[m['period']['from']]*2
                if mode=='outside_day': c['observed_dates']=['2026-11-22',m['period']['to']]
                if mode=='missing_dates_proof': del c['observed_dates']
                if mode=='bad_day': c['observed_dates']=[None,m['period']['to']]
                if mode=='partial_pages': m['pagination']['status']='partial'
                if mode=='missing_pages': del m['pagination']
                if mode=='wrong_account': m['account_external_id']='foreign'
                if mode=='derived': m['provenance']='derived_from_verified_same_coverage'
                if mode=='wrong_unit': m['unit']='count'
                if mode=='unknown_state': m['state']='unknown'
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def test_avito_budget_rejects_unconfirmed_or_incomparable_totals(self):
        for mode in ('foreign','partial','missing_day','duplicate','wrong_table','item',
                     'no_loss','no_growth','zero_prior','unit','unequal','overlap','selected_item','fraction'):
            with self.subTest(mode=mode):
                r=self._avito_budget_result()
                m=r['evidence']['metrics']
                s=r['execution']['request_scope']
                if mode=='foreign': m[3]['account_id']=88
                if mode=='partial': m[3]['is_partial_sum']=True
                if mode=='missing_day': m[3]['coverage']['observed_days']=1
                if mode=='duplicate': m.append(dict(m[3],evidence_id='dup'))
                if mode=='wrong_table': m[3]['provenance']['table']='hub_avito_spend_detail_daily'
                if mode=='item': m[3]['object_id']='123'
                if mode=='no_loss': m[1]['value']=13
                if mode=='no_growth': m[3]['value']=260
                if mode=='zero_prior': m[2]['value']=0
                if mode=='unit': m[3]['unit']='count'
                if mode=='unequal': s['periods'][1]['to']='2026-11-25'
                if mode=='overlap': s['periods'][1]['from']='2026-11-10'
                if mode=='selected_item': s['objects']=['123']
                if mode=='fraction': m[1]['value']=1.5
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def test_avito_exact_snapshot_produces_concrete_before_after(self):
        r=result(records=[avito()])
        got=h.enhance_proposals({'headline':'База','priorities':[]},r)
        p=got['priorities'][0]['hub1_proposal']
        self.assertEqual(p['before'],{'title':'Кухня на заказ в Уфе'})
        self.assertEqual(p['after'],{'title':'Кухни на заказ в Уфе'})
        self.assertEqual(p['object_id'],'123')
        self.assertEqual(p['evidence_refs'],['e1'])
        self.assertFalse(p['can_execute'])
        self.assertEqual(p['approval_status'],'not_requested')
    def test_synthetic_cross_account_listing_forbidden(self):
        r=result(records=[avito()])
        r['execution']['request_scope']['account_external_id']='felicepro'
        self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})
    def test_missing_reference_forbidden(self):
        r=result(records=[avito(id='')])
        self.assertNotIn('hub1_grounded_project_count',h.enhance_proposals({'priorities':[]},r))
    def test_truncated_or_stale_status_not_claimed_as_status_change(self):
        r=result(records=[avito(status='closed')])
        self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})
    def test_vacancy_and_unknown_product_not_rewritten(self):
        r=result(records=[avito(title='Кромщик на мебельную фабрику')])
        self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})
    def test_already_clear_title_no_inert_proposal(self):
        r=result(records=[avito(title='Кухни на заказ в Уфе')])
        self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})
    def test_selected_id_restricts_listing(self):
        r=result(records=[avito(oid='123')],objects=['456'])
        self.assertNotIn('hub1_grounded_project_count',h.enhance_proposals({'priorities':[]},r))
    def test_priority_one_and_legacy_priorities_limited(self):
        old={'priorities':[{'code':'old-a','priority':1},{'code':'old-b'},{'code':'old-c'}]}
        got=h.enhance_proposals(old,result(records=[avito()]))
        self.assertEqual([x['priority'] for x in got['priorities']],[1,2,3])
        self.assertEqual([x['code'] for x in got['priorities'][1:]],['old-a','old-b'])
    def test_project_id_stable_but_diff_changes_identity(self):
        x=result(records=[avito()]);y=result(records=[avito(title='Кухня на заказ в Уфе за 14 дней')])
        p=lambda r:h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal']['proposal_id']
        self.assertEqual(p(x),p(x));self.assertNotEqual(p(x),p(y))
    def test_legacy_draft_builder_is_used(self):
        seen=[]
        def draft(*args):
            seen.append(args);return {'code':args[0],'label':args[1]}
        result1=h.enhance_proposals({'priorities':[]},result(records=[avito()]),draft)
        self.assertEqual(len(seen),1)
        self.assertEqual(seen[0][0],'hub1_avito_title_variant')
        self.assertIn('label',result1['priorities'][0])
    def _compared_avito(self):
        r = result(records=[avito(oid='101', id='listing-101'), avito(oid='902', id='listing-902')])
        periods = [{'from':'2026-11-09','to':'2026-11-10'}, {'from':'2026-11-23','to':'2026-11-24'}]
        r['execution']['request_scope']['periods'] = periods
        metrics = []
        for oid, totals in [('101', (5,4)), ('902',(8,1))]:
            for i, (period, value) in enumerate(zip(periods, totals)):
                metrics.append(dict(name='contacts', object_id=oid, source='avito', account_id=11,
                    account_external_id='factory', period=period, value=value, state='confirmed',
                    definition_id='avito.item.contacts', unit='count', is_partial_sum=False,
                    coverage={'complete':True,'expected_days':2,'observed_days':2},
                    provenance={'kind':'saved_item_metric_proof','table':'hub_avito_item_metric_coverage'},
                    source_proof={'kind':'avito_item_cells'}, evidence_id=f'metric-{oid}-{i}'))
        r['evidence']['metrics'] = metrics
        return r

    def _new_listing_result(self):
        r=self._compared_avito()
        r['execution']['request_scope']['objects']=['902']
        r['evidence']['records'][1]=avito(title='Кухни на заказ в Уфе',
                                         id='listing-902',oid='902')
        r['evidence']['metrics'][2]['value']=2
        r['evidence']['metrics'][3]['value']=8
        return r

    def test_new_listing_manual_concept_is_not_an_existing_item_edit(self):
        r=self._new_listing_result()
        got=h.enhance_proposals({'priorities':[]},r)['priorities'][0]
        p=got['hub1_proposal']
        self.assertEqual(got['code'],'hub1_avito_new_listing_draft')
        self.assertEqual(p['object_id'],'902')
        self.assertEqual(p['before']['reference_item_id'],'902')
        self.assertEqual(p['before']['earlier_contacts'],2)
        self.assertEqual(p['before']['later_contacts'],8)
        self.assertEqual(p['after']['draft_title'],'Кухня на заказ — обсудим проект')
        self.assertTrue(p['after']['draft_text'])
        self.assertTrue(p['after']['new_listing_not_existing_item'])
        self.assertTrue(p['after']['manual_review_only'])
        for key in ('new_item_id','category_id','price_rub','placement_cost_rub','max_cost_rub'):
            self.assertIsNone(p['after'][key])
        self.assertEqual(p['evidence_refs'],['listing-902','metric-902-0','metric-902-1'])
        self.assertFalse(p['can_execute'])
        self.assertFalse(p['external_writes_performed'])
        self.assertEqual(p['approval_status'],'not_requested')
        self.assertEqual(p['execution_status'],'not_started')
        self.assertIn('не доказательство эффекта текста',got['rationale'])
        self.assertEqual(h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal'],p)

    def test_new_listing_uses_reference_offer_without_crossing_business_directions(self):
        for reference, title, required, forbidden in (
                ('Шкафы-купе на заказ в Уфе', 'Шкаф на заказ — обсудим проект', 'шкафа', 'кухни'),
                ('Мебель на заказ', 'Мебель на заказ — обсудим проект', 'мебель', 'кухни'),
                ('Мебельные петли', 'Мебельные петли — уточните условия', 'наличие', 'изготовления'),
                ('Ручки для мебели', 'Ручки для мебели — уточните условия', 'количество', 'проекту'),
                ('Мебельная фурнитура', 'Мебельная фурнитура — уточните условия', 'наличие', 'изготовления')):
            with self.subTest(reference=reference):
                r=self._new_listing_result()
                r['evidence']['records'][1]['data']['title']=reference
                got=h.enhance_proposals({'priorities':[]},r)['priorities'][0]
                self.assertEqual(got['code'],'hub1_avito_new_listing_draft')
                p=got['hub1_proposal']
                self.assertEqual(p['before']['reference_title'],reference)
                self.assertEqual(p['after']['draft_title'],title)
                self.assertIn(required,p['after']['draft_text'])
                self.assertNotIn(forbidden,p['after']['draft_text'])
                self.assertNotIn('кухн',got['rationale'].lower())
                self.assertFalse(p['can_execute'])
                for key in ('new_item_id','category_id','price_rub','placement_cost_rub','max_cost_rub'):
                    self.assertIsNone(p['after'][key])
        for reference in ('Мебельные петли бесплатно','Шкафы на заказ с монтажом',
                          'Вакансия сборщика мебели','Кухни и петли','Кухни на заказ за 1 день'):
            with self.subTest(reference=reference):
                r=self._new_listing_result()
                r['evidence']['records'][1]['data']['title']=reference
                got=h.enhance_proposals({'priorities':[]},r)
                self.assertFalse(any(p['code']=='hub1_avito_new_listing_draft'
                                     for p in got['priorities']),got)

    def test_new_listing_rejects_bad_reference_or_unproven_growth(self):
        for mode in ('foreign','duplicate','wrong_id','blocked','vacancy','unknown_title',
                     'no_selection','two_selected','partial','truncated','no_growth',
                     'duplicate_ref','wrong_period','wrong_metric','no_metrics'):
            with self.subTest(mode=mode):
                r=self._new_listing_result()
                records=r['evidence']['records']
                metrics=r['evidence']['metrics']
                scope=r['execution']['request_scope']
                if mode=='foreign': records[1]['account_external_id']='foreign'
                elif mode=='duplicate': records.append(dict(records[1]))
                elif mode=='wrong_id': records[1]['data']['item_id']='903'
                elif mode=='blocked': records[1]['data']['status']='blocked'
                elif mode=='vacancy': records[1]['data']['segment']='vacancy'
                elif mode=='unknown_title': records[1]['data']['title']='Ремонт кухонь'
                elif mode=='no_selection': scope['objects']=[]
                elif mode=='two_selected': scope['objects']=['101','902']
                elif mode=='partial': metrics[3]['is_partial_sum']=True
                elif mode=='truncated': metrics[3]['coverage']['truncated']=True
                elif mode=='no_growth': metrics[3]['value']=2
                elif mode=='duplicate_ref': metrics[3]['evidence_id']=records[1]['evidence_id']
                elif mode=='wrong_period': metrics[3]['period']={'from':'2026-11-25','to':'2026-11-26'}
                elif mode=='wrong_metric': metrics[3]['definition_id']='avito.profile.contacts'
                elif mode=='no_metrics': metrics.clear()
                got=h.enhance_proposals({'priorities':[]},r)
                self.assertFalse(any(p['code']=='hub1_avito_new_listing_draft'
                                     for p in got['priorities']),got)

    def test_avito_ranks_observed_contact_loss_not_first_id(self):
        r = self._compared_avito()
        got = h.enhance_proposals({'priorities':[]}, r)['priorities'][0]
        self.assertEqual(got['hub1_proposal']['object_id'],'902')
        self.assertEqual(got['hub1_proposal']['evidence_refs'],
                         ['listing-902','metric-902-0','metric-902-1'])
        self.assertIn('8 → 1',got['rationale'])
        self.assertIn('полный рейтинг аккаунта не доказан',got['rationale'])
        self.assertIn('не доказывает',got['rationale'])
        self.assertFalse(got['can_execute'])
        r['evidence']['records'].reverse()
        self.assertEqual(h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal'],
                         got['hub1_proposal'])

    def test_avito_does_not_rank_missing_or_foreign_or_duplicate_comparison(self):
        for mode in ('partial','foreign','duplicate','overlap','unequal','no_metrics'):
            with self.subTest(mode=mode):
                r = self._compared_avito()
                metrics = r['evidence']['metrics']
                if mode == 'partial':
                    metrics[2]['is_partial_sum'] = True
                    metrics[0]['state'] = 'unverified'
                elif mode == 'foreign':
                    metrics[2]['account_external_id'] = 'foreign'
                    metrics[0]['account_id'] = 999
                elif mode == 'duplicate':
                    metrics.extend([dict(metrics[0]), dict(metrics[2])])
                elif mode == 'overlap':
                    r['execution']['request_scope']['periods'][1]['from'] = '2026-11-10'
                elif mode == 'unequal':
                    r['execution']['request_scope']['periods'][1]['to'] = '2026-11-25'
                elif mode == 'no_metrics':
                    metrics.clear()
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def test_avito_duplicate_listing_snapshot_not_used(self):
        r = self._compared_avito()
        r['evidence']['records'].append(avito(oid='902',id='duplicate'))
        p = h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal']
        self.assertEqual(p['object_id'],'101')

    def test_avito_restore_beats_editorial_when_confirmed_loss_is_greater(self):
        r = self._compared_avito()
        r['evidence']['records'][1] = avito(title='Кухни на заказ в Уфе', status='old',
                                            oid='902', id='listing-902')
        r['evidence']['metrics'][3]['value'] = 0
        priority = h.enhance_proposals({'priorities':[]},r)['priorities'][0]
        self.assertEqual(priority['code'],'hub1_avito_listing_restore_review')
        p = priority['hub1_proposal']
        self.assertEqual(p['object_id'],'902')
        self.assertEqual(p['before'],{'status':'old'})
        self.assertEqual(p['after'],{'status':'active'})
        self.assertEqual(p['evidence_refs'],['listing-902','metric-902-0','metric-902-1'])
        self.assertIn('8 → 0',priority['rationale'])
        self.assertIn('цена неизвестна',priority['rationale'])
        self.assertIn('не устанавливает дату',priority['rationale'])
        self.assertFalse(p['can_execute'])
        self.assertFalse(p['external_writes_performed'])
        self.assertEqual(p['execution_status'],'not_started')

    def test_avito_restore_needs_zero_with_complete_evidence_and_unambiguous_status(self):
        for mode in ('missing','partial','foreign','duplicate','nonzero','blocked','removed','rejected',
                     'no_loss','mismatched_id','selected_other'):
            with self.subTest(mode=mode):
                r = self._compared_avito()
                r['evidence']['records'][1] = avito(title='Кухни на заказ в Уфе',
                    status='archived', oid='902', id='listing-902')
                m = r['evidence']['metrics']
                m[3]['value'] = 0
                if mode == 'missing':
                    m.pop()
                elif mode == 'partial':
                    m[3]['coverage']['complete'] = False
                elif mode == 'foreign':
                    m[3]['account_id'] = 99
                elif mode == 'duplicate':
                    r['evidence']['records'].append(avito(oid='902',id='dup'))
                elif mode == 'nonzero':
                    m[3]['value'] = 1
                elif mode in ('blocked','removed','rejected'):
                    r['evidence']['records'][1]['data']['status'] = mode
                elif mode == 'no_loss':
                    m[2]['value'] = 0
                elif mode == 'mismatched_id':
                    r['evidence']['records'][1]['object_id'] = '999'
                elif mode == 'selected_other':
                    r['execution']['request_scope']['objects'] = ['101']
                got = h.enhance_proposals({'priorities':[]},r)['priorities'][0]
                self.assertEqual(got['code'],'hub1_avito_title_variant')
                self.assertEqual(got['hub1_proposal']['object_id'],'101')

    def test_avito_restore_not_automatic_even_with_only_one_inactive_listing(self):
        r = result(records=[avito(status='archived')])
        self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})

    def test_avito_smaller_restore_loss_does_not_displace_larger_editorial_loss(self):
        r = self._compared_avito()
        r['evidence']['records'][0] = avito(status='old',oid='101',id='listing-101')
        r['evidence']['metrics'][1]['value'] = 0
        got = h.enhance_proposals({'priorities':[]},r)['priorities'][0]
        self.assertEqual(got['code'],'hub1_avito_title_variant')
        self.assertEqual(got['hub1_proposal']['object_id'],'902')

    def _promotion_case(self):
        r = self._compared_avito()
        r['evidence']['records'][1] = avito(title='Кухни на заказ в Уфе', oid='902', id='listing-902')
        charge = record('service_charge','avito','hub_avito_spend_detail_daily',oid=None,id='charge-1',
            metric_date='2026-11-24',category_code='promotion',service_slug='synthetic-service',
            amount='125.50',breakdown='service',account_day_proof_matched=True,
            item_attribution_verified=False,temporal_kind='charge_date')
        charge['period'] = {'from':'2026-11-24','to':'2026-11-24'}
        r['evidence']['records'].append(charge)
        return r

    def test_promotion_quote_is_bound_to_loss_and_separate_historical_account_charge(self):
        r = self._promotion_case()
        priority = h.enhance_proposals({'priorities':[]},r)['priorities'][0]
        p = priority['hub1_proposal']
        self.assertEqual(priority['code'],'hub1_avito_promotion_quote_review')
        self.assertEqual(p['object_id'],'902')
        self.assertEqual(p['before']['observed_account_charge']['amount_rub'],'125.50')
        self.assertIsNone(p['before']['promotion_status'])
        self.assertIsNone(p['after']['new_cost_rub'])
        self.assertIsNone(p['after']['max_cost_rub'])
        self.assertEqual(p['after']['service_slug'],'synthetic-service')
        self.assertEqual(p['evidence_refs'],['charge-1','listing-902','metric-902-0','metric-902-1'])
        self.assertIn('8 → 1',priority['rationale'])
        self.assertIn('не стоимость продвижения этого объявления',priority['rationale'])
        self.assertFalse(p['can_execute'])
        self.assertFalse(p['external_writes_performed'])

    def test_promotion_quote_rejects_bad_charge_and_never_uses_absence_as_zero(self):
        for mode in ('foreign','partial','duplicate','zero','negative','unknown','other_category',
                     'attributed','event','outside','bad_slug','selected','no_loss','inactive'):
            with self.subTest(mode=mode):
                r = self._promotion_case()
                charge = r['evidence']['records'][-1]
                data = charge['data']
                if mode == 'foreign': charge['account_external_id'] = 'foreign'
                elif mode == 'partial': data['account_day_proof_matched'] = False
                elif mode == 'duplicate': r['evidence']['records'].append(dict(charge,evidence_id='duplicate'))
                elif mode == 'zero': data['amount'] = 0
                elif mode == 'negative': data['amount'] = -5
                elif mode == 'unknown': data['amount'] = None
                elif mode == 'other_category': data['category_code'] = 'presence'
                elif mode == 'attributed': data['item_attribution_verified'] = True
                elif mode == 'event': data['temporal_kind'] = 'dated_source_event'
                elif mode == 'outside': data['metric_date'] = '2026-11-10'
                elif mode == 'bad_slug': data['service_slug'] = '<bad>'
                elif mode == 'selected': r['execution']['request_scope']['objects'] = ['101']
                elif mode == 'no_loss': r['evidence']['metrics'][3]['value'] = 8
                elif mode == 'inactive': r['evidence']['records'][1]['data']['status'] = 'blocked'
                got = h.enhance_proposals({'priorities':[]},r)['priorities'][0]
                self.assertEqual(got['code'],'hub1_avito_title_variant')
                self.assertEqual(got['hub1_proposal']['object_id'],'101')

    def test_promotion_category_and_service_views_are_not_added(self):
        r = self._promotion_case()
        from copy import deepcopy
        category = deepcopy(r['evidence']['records'][-1])
        category['evidence_id'] = 'category'
        category['data'].update(service_slug='',breakdown='category',amount='500')
        r['evidence']['records'].append(category)
        p = h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal']
        self.assertEqual(p['before']['observed_account_charge']['amount_rub'],'125.50')
        self.assertNotIn('category',p['evidence_refs'])
        # With category only, no fictitious service or tariff is invented.
        r['evidence']['records'].pop(-2)
        p = h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal']
        self.assertEqual(p['before']['observed_account_charge']['amount_rub'],'500')
        self.assertIsNone(p['after']['service_slug'])
        self.assertIsNone(p['after']['new_cost_rub'])

    def test_direct_is_exact_campaign_with_config_diff(self):
        r=result('direct',[direct(),binding(),settings()])
        got=h.enhance_proposals({'headline':'База','priorities':[]},r)
        p=got['priorities'][0]['hub1_proposal']
        self.assertEqual(p['before'],{'negative_keywords':['шкафы бесплатно']})
        self.assertEqual(p['after'],{'negative_keywords':['шкафы бесплатно','петли для мебели купить']})
        self.assertEqual(p['object_id'],'c-3')
        self.assertEqual(p['source'],'yandex_direct')
        self.assertFalse(p['can_execute'])
        self.assertEqual(p['evidence_refs'],['e-req','e-settings','e-site'])
    def test_direct_query_without_proven_config_not_actionable(self):
        self.assertNotIn('hub1_grounded_project_count',h.enhance_proposals({'priorities':[]},result('direct',[direct(),binding()])))
    def test_direct_query_without_binding_not_actionable(self):
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings()])),{'priorities':[]})
    def test_direct_wrong_site_domain_exact_host_required(self):
        for site in ('kitchen.felice.ru.malware.invalid','felice.ru','other.example',''):
            self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings(),binding(site)])),{'priorities':[]})
    def test_direct_other_account_query_and_settings_rejected(self):
        bad=direct();bad['account_external_id']='other'
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[bad,settings(),binding()])),{'priorities':[]})
        bad=settings();bad['account_external_id']='other'
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),bad,binding()])),{'priorities':[]})
    def test_direct_duplicated_config_not_deterministic(self):
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings(),settings(id='alt'),binding()])),{'priorities':[]})
    def test_direct_duplicated_site_binding_not_deterministic(self):
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings(),binding(),binding(id='alt')])),{'priorities':[]})
    def test_direct_already_excluded_skipped(self):
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings(raw='["петли для мебели купить"]'),binding()])),{'priorities':[]})
    def test_direct_no_exclusion_because_zero_conversions_only(self):
        q=direct(query='кухни на заказ'); self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[q,settings(),binding()])),{'priorities':[]})
    def test_direct_mixed_kitchen_intent_does_not_create_exclusion(self):
        for phrase in ('кухня на заказ с петлями', 'заказать кухню с доводчиками',
                       'петли для кухни'):
            with self.subTest(phrase=phrase):
                q=direct(query=phrase,spend='99999')
                r=result('direct',[q,settings(),binding()])
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})
        # A high-spend ambiguous phrase must not displace a specific fittings
        # query from the same authorized kitchen campaign.
        r=result('direct',[direct(query='кухня на заказ с петлями',id='mixed',spend='99999'),
                           direct(id='clear',spend='5.50'),settings(),binding()])
        p=h.enhance_proposals({'priorities':[]},r)['priorities'][0]['hub1_proposal']
        self.assertEqual(p['after']['negative_keywords'][-1],'петли для мебели купить')
        self.assertIn('clear',p['evidence_refs'])
        self.assertNotIn('mixed',p['evidence_refs'])

    def test_direct_selected_campaign_restriction(self):
        self.assertNotIn('hub1_grounded_project_count',h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings(),binding()],objects=['c-other'])))
    def test_direct_campaign_name_must_indicate_kitchen(self):
        q=direct();q['data']['campaign_name']='Фурнитура оптом'
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[q,settings(),binding()])),{'priorities':[]})
    def test_direct_malformed_configuration_fails_closed(self):
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[direct(),settings(raw='broken-json'),binding()])),{'priorities':[]})
    def test_direct_scope_window_limits_query(self):
        q=direct();q['data']['metric_date']='2026-01-02'
        self.assertEqual(h.enhance_proposals({'priorities':[]},result('direct',[q,settings(),binding()])),{'priorities':[]})
    def test_direct_uses_higher_observed_spend_without_claiming_waste(self):
        low=direct(query='петли для мебели',id='e1',spend='30'); high=direct(query='доводчики для мебели купить',id='e2',spend='250')
        p=h.enhance_proposals({'priorities':[]},result('direct',[low,high,settings(),binding()]))['priorities'][0]['hub1_proposal']
        self.assertEqual(p['after']['negative_keywords'][-1],'доводчики для мебели купить')
        self.assertEqual(p['outcome_prediction'],'hypothesis_to_measure_not_guaranteed')
    def test_direct_binding_and_query_exact_selected_context(self):
        for mode in ('foreign_counter','malformed_url','userinfo','truncated_query','foreign_object','renamed_campaign'):
            with self.subTest(mode=mode):
                r=result('direct',[direct(),settings(),binding()])
                sc=r['execution']['request_scope']
                query,setting,site=r['evidence']['records']
                sc['counter_ids']=['999']
                if mode=='foreign_counter': sc['counter_ids']=['998']
                elif mode=='malformed_url': site['data']['site']='http://[kitchen.felice.ru'
                elif mode=='userinfo': site['data']['site']='https://user@kitchen.felice.ru'
                elif mode=='truncated_query': query['data']['query_text']='петли '+('длинный запрос '*20)
                elif mode=='foreign_object': query['object_id']='c-other'
                elif mode=='renamed_campaign': setting['data']['campaign_name']='Фурнитура'
                self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})
        r=result('direct',[direct(),settings(),binding()])
        r['execution']['request_scope']['counter_ids']=['999']
        self.assertIn('hub1_grounded_project_count',h.enhance_proposals({'priorities':[]},r))

    def test_metrica_and_conversion_totals_do_not_create_project(self):
        r=result('direct',[binding(),settings()]);r['evidence']['metrics']=[{'name':'conversions','value':99}]
        self.assertEqual(h.enhance_proposals({'priorities':[]},r),{'priorities':[]})


if __name__ == '__main__':unittest.main()