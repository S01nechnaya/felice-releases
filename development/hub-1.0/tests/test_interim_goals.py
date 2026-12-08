import sys
from pathlib import Path
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
from hub1_interim_goals import append_interim_goals


def scope(period='2026-11-20'):
    return {'execution':{'request_scope':{
       'domain':'direct','source':'yandex_direct','account_id':7,'account_external_id':'direct-1',
       'periods':[{'from':period,'to':period}]}}, 'evidence':{'metrics':[]}}


def signal(kind='direct',n=16):
    if kind=='direct':
        return {'definition_id':'direct.saved.account.conversions','source':'yandex_direct',
            'account_id':7,'account_external_id':'direct-1','state':'unverified','object_id':None,
            'period':{'from':'2026-11-20','to':'2026-11-20'},'value':n,
            'coverage':{'expected_days':1,'observed_days':1,'complete':False}}
    return {'definition_id':'metrica.saved.counter.goal_reaches','source':'yandex_metrica',
        'account_id':7,'account_external_id':'direct-1','state':'unverified',
        'period':{'from':'2026-11-20','to':'2026-11-20'},'value':n,
        'counter_id':'counter-2', 'object_id':'counter-2',
        'coverage':{'expected_days':1,'observed_days':1,'complete':False}}

class InterimTest(unittest.TestCase):
    def setUp(self):
        self.base={'headline':'Директ: подтверждённые обращения неизвестны.', 'priorities':[]}
        self.data=scope()
    def test_keep_goals_separate_from_contacts(self):
        self.data['evidence']['metrics']=[signal('direct',16),signal('metrica',77)]
        r=append_interim_goals(self.base,self.data)
        self.assertIn('16',r['headline']);self.assertIn('77',r['headline'])
        self.assertIn('не число подтверждённых обращений',r['headline'])
        self.assertEqual(len(r['interim_marketing_signals']),2)
        self.assertTrue(all(x['is_confirmed_contacts'] is False for x in r['interim_marketing_signals']))
        self.assertFalse(r['external_writes_performed'])
    def test_real_zero_does_not_make_lead_zero(self):
        self.data['evidence']['metrics']=[signal(n=0)]
        result=append_interim_goals(self.base,self.data)
        self.assertEqual(result['interim_marketing_signals'][0]['observed_count'],0)
        self.assertNotIn('verified_direct_contacts',result)
    def test_no_values_or_no_coverage(self):
        item=signal();item['value']=None
        self.data['evidence']['metrics']=[item]
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
        item['value']=10;item['coverage']['observed_days']=0
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
    def test_no_cross_account_or_period(self):
        item=signal();item['account_external_id']='other'
        self.data['evidence']['metrics']=[item]
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
        item['account_external_id']='direct-1';item['period']['from']='2026-12-01'
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
    def test_no_cross_counter_summing(self):
        a=signal('metrica',12);b=signal('metrica',22);b['counter_id']='counter-3';b['object_id']='counter-3'
        self.data['evidence']['metrics']=[a,b]
        r=append_interim_goals(self.base,self.data)
        self.assertEqual([x['observed_count'] for x in r['interim_marketing_signals']],[12,22])
    def test_conflicting_double_aggregate_is_not_reported(self):
        self.data['evidence']['metrics']=[signal(n=9),signal(n=10)]
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
    def test_partial_days_not_full_total(self):
        item=signal(n=50);item['coverage'].update(expected_days=30,observed_days=15)
        self.data['evidence']['metrics']=[item]
        r=append_interim_goals(self.base,self.data)
        self.assertIn('15/30',r['headline'])
        self.assertEqual(r['interim_marketing_signals'][0]['status'],'partial_observation')
    def test_unknown_metric_cannot_mask_as_goal(self):
        item=signal(n=1);item['definition_id']='direct.confirmed_contacts.v1'
        self.data['evidence']['metrics']=[item]
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
    def test_campaign_level_not_aggregated_as_account(self):
        item=signal(n=11);item['object_id']='campaign-4'
        self.data['evidence']['metrics']=[item]
        self.assertIs(append_interim_goals(self.base,self.data),self.base)
    def test_not_enabled_outside_direct(self):
        self.data['evidence']['metrics']=[signal()]
        self.data['execution']['request_scope']['domain']='avito'
        self.assertIs(append_interim_goals(self.base,self.data),self.base)

if __name__=='__main__':unittest.main()