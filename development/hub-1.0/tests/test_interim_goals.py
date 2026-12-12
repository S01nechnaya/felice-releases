import sys
from pathlib import Path
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
from hub1_interim_goals import append_interim_goals, mark_saved_daily_counter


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
        item['period']={'from':'2026-11-01','to':'2026-11-30'}
        self.data['execution']['request_scope']['periods']=[dict(item['period'])]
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

    def paired(self, kind='direct', first=0, second=16):
        a,b=signal(kind,first),signal(kind,second)
        b['period']={'from':'2026-11-22','to':'2026-11-22'}
        self.data['execution']['request_scope']['periods']=[b['period'],a['period']]
        for x in (a,b):
            x['coverage']['complete']=True
        self.data['evidence']['metrics']=[a,b]
        return a,b

    def test_compare_full_periods_chronologically_zero_is_observed(self):
        a,b=self.paired()
        m,n=signal('metrica',22),signal('metrica',11)
        n['period']=dict(b['period'])
        for x in (m,n):
            x['coverage']['complete']=True
        self.data['evidence']['metrics'] += [m,n]
        r=append_interim_goals(self.base,self.data)
        comparisons=r['interim_marketing_comparisons']
        self.assertEqual([(x['before_count'],x['after_count'],x['delta']) for x in comparisons],
                         [(0,16,16),(22,11,-11)])
        self.assertTrue(all(not x['is_confirmed_contacts'] and not x['causality_established'] for x in comparisons))
        self.assertIn('0 → 16 (+16)',r['headline'])
        self.assertIn('22 → 11 (-11)',r['headline'])
        self.assertIn('не доказывает причину',r['headline'])
        self.assertIn('2026-11-22',r['headline'])
        self.assertNotIn('verified_direct_contacts',r)

    def test_no_comparison_on_partial_truncated_or_duplicate(self):
        for flag in ('incomplete','truncated','partial_sum','duplicate','unknown'):
            with self.subTest(flag=flag):
                a,b=self.paired()
                if flag=='incomplete':
                    b['coverage']['complete']=False
                elif flag=='truncated':
                    b['coverage']['truncated']=True
                elif flag=='partial_sum':
                    b['is_partial_sum']=True
                elif flag=='duplicate':
                    self.data['evidence']['metrics'].append(dict(b))
                else:
                    b['value']=None
                r=append_interim_goals(self.base,self.data)
                self.assertNotIn('interim_marketing_comparisons',r)
                self.assertIn('interim_marketing_signals',r)

    def test_coverage_must_match_exact_calendar_window(self):
        a,b=self.paired()
        b['coverage'].update(expected_days=30,observed_days=30)
        r=append_interim_goals(self.base,self.data)
        self.assertEqual(len(r['interim_marketing_signals']),1)
        self.assertNotIn('interim_marketing_comparisons',r)

    def test_no_comparison_between_overlapping_or_unequal_windows(self):
        for second in ({'from':'2026-11-21','to':'2026-11-22'},
                       {'from':'2026-11-24','to':'2026-11-26'}):
            with self.subTest(second=second):
                a,b=self.paired()
                a['period'].update(to='2026-11-21')
                a['coverage'].update(expected_days=2,observed_days=2)
                b['period'].update(second)
                days=2 if second['from']=='2026-11-21' else 3
                b['coverage'].update(expected_days=days,observed_days=days)
                r=append_interim_goals(self.base,self.data)
                self.assertEqual(len(r['interim_marketing_signals']),2)
                self.assertNotIn('interim_marketing_comparisons',r)

    def test_no_comparison_across_counters_and_conflicting_identity(self):
        a,b=self.paired('metrica')
        b['counter_id']=b['object_id']='counter-3'
        r=append_interim_goals(self.base,self.data)
        self.assertEqual(len(r['interim_marketing_signals']),2)
        self.assertNotIn('interim_marketing_comparisons',r)
        b['counter_id']='counter-2'
        r=append_interim_goals(self.base,self.data)
        self.assertEqual(len(r['interim_marketing_signals']),1)
        self.assertNotIn('interim_marketing_comparisons',r)

    def test_native_saved_calendar_compares_observations_without_import_claim(self):
        a,b=self.paired()
        for item,n in ((a,0),(b,16)):
            item['coverage']['complete']=False
            mark_saved_daily_counter(item,[{'metric_date':item['period']['from'],'conversions':n}],
                                     item['period'],'conversions','direct.saved.account',False)
        r=append_interim_goals(self.base,self.data)
        self.assertEqual(r['interim_marketing_comparisons'][0]['coverage_kind'],'saved_calendar_only')
        self.assertEqual(r['interim_marketing_comparisons'][0]['delta'],16)
        self.assertTrue(all(x['coverage']['partial'] for x in r['interim_marketing_signals']))
        self.assertIn('полнота импорта не подтверждена',r['headline'])
        self.assertNotIn('verified_direct_contacts',r)
        b['coverage']['observed_dates']=['2026-11-21']
        self.assertNotIn('interim_marketing_comparisons',append_interim_goals(self.base,self.data))

    def test_native_unknown_duplicate_negative_and_truncated(self):
        period={'from':'2026-11-20','to':'2026-11-20'}
        for rows,cut,expected in (([{'metric_date':'2026-11-20','conversions':None}],False,None),
                                 ([{'metric_date':'2026-11-20','conversions':-1}],False,None),
                                 ([{'metric_date':'2026-11-20','conversions':1}]*2,False,None),
                                 ([{'metric_date':'2026-11-20','conversions':0}],True,0)):
            with self.subTest(rows=rows,cut=cut):
                m=signal(n=99)
                mark_saved_daily_counter(m,rows,period,'conversions','direct.saved.account',cut)
                self.assertEqual(m['value'],expected)
                self.assertFalse(m['coverage']['saved_calendar_complete'])
                self.assertTrue(m['is_partial_sum'])

    def test_native_fractional_direct_conversions_are_not_missing(self):
        a,b=self.paired('direct',0,0)
        for item,raw in ((a,'1.25'),(b,'1.75')):
            item['coverage']['complete']=False
            mark_saved_daily_counter(item,[{'metric_date':item['period']['from'],'conversions':raw}],
                                     item['period'],'conversions','direct.saved.account',False)
            self.assertTrue(item['coverage']['saved_calendar_complete'])
        r=append_interim_goals(self.base,self.data)
        c=r['interim_marketing_comparisons'][0]
        self.assertEqual((c['before_count'],c['after_count'],c['delta']),(1.25,1.75,0.5))
        self.assertIn('1.25 → 1.75 (+0.5)',r['headline'])
        self.assertFalse(c['is_confirmed_contacts'])
        # Direct campaigns use the same decimal-valued metric, not integer contacts.
        campaign=signal(n=0)
        mark_saved_daily_counter(campaign,[{'metric_date':'2026-11-20','conversions':'0.5'}],
                                 campaign['period'],'conversions','direct.saved.campaign',False)
        self.assertEqual(campaign['value'],0.5)
        self.assertTrue(campaign['coverage']['saved_calendar_complete'])

    def test_metrica_goal_reaches_remain_integer_counts(self):
        m=signal('metrica',99)
        mark_saved_daily_counter(m,[{'metric_date':'2026-11-20','goal_reaches':1.5}],
                                 m['period'],'goal_reaches','metrica.saved.counter',False)
        self.assertIsNone(m['value'])
        self.assertFalse(m['coverage']['saved_calendar_complete'])
        self.data['evidence']['metrics']=[signal('metrica',1.5)]
        self.assertIs(append_interim_goals(self.base,self.data),self.base)

    def test_explicit_counters_all_preserved(self):
        a,b=self.paired('metrica',1,2)
        allowed=['counter-2','counter-3','counter-4']
        self.data['execution']['request_scope']['counter_ids']=allowed
        for counter in allowed[1:]+['foreign']:
            self.data['evidence']['metrics'] += [dict(x,counter_id=counter,object_id=counter) for x in (a,b)]
        r=append_interim_goals(self.base,self.data)
        self.assertEqual(len(r['interim_marketing_signals']),6)
        self.assertEqual({x['counter_id'] for x in r['interim_marketing_comparisons']},set(allowed))
        self.assertNotIn('foreign',r['headline'])

    def test_selected_goal_comparisons_keep_counter_and_goal_identity(self):
        a,b=self.paired('metrica',0,2)
        self.data['execution']['request_scope'].update(counter_ids=['counter-2'],goal_ids=['1','2'])
        goals=[]
        for goal, first, second in [('1',0,2),('2',3,1),('foreign',90,99)]:
            for base,raw in ((a,first),(b,second)):
                m=dict(base,definition_id='metrica.saved.goal.reaches',goal_id=goal)
                m['coverage']=dict(base['coverage'],complete=False)
                mark_saved_daily_counter(m,[{'metric_date':m['period']['from'],'reaches':raw}],
                                         m['period'],'reaches','metrica.saved.goal',False)
                goals.append(m)
        self.data['evidence']['metrics'] += goals
        r=append_interim_goals(self.base,self.data)
        self.assertEqual([(x['goal_id'],x['before_count'],x['after_count']) for x in r['interim_marketing_comparisons']],
                         [('1',0,2),('2',3,1)])
        self.assertEqual(len(r['interim_marketing_signals']),4)
        self.assertIn('цель 1',r['headline'])
        self.assertIn('цель 2',r['headline'])
        self.assertNotIn('foreign',r['headline'])
        self.assertNotIn('verified_direct_contacts',r)
        goals[1]['coverage']['saved_calendar_complete']=False
        self.assertEqual([x['goal_id'] for x in append_interim_goals(self.base,self.data)['interim_marketing_comparisons']],['2'])

    def test_selected_campaigns_not_mixed_with_account_or_each_other(self):
        a,b=self.paired('direct',2,3)
        self.data['execution']['request_scope']['objects']=['501','502']
        for cid in ('501','502','foreign'):
            self.data['evidence']['metrics'] += [dict(x,object_id=cid,
                definition_id='direct.saved.campaign.conversions') for x in (a,b)]
        r=append_interim_goals(self.base,self.data)
        self.assertEqual([x['campaign_id'] for x in r['interim_marketing_comparisons']],['501','502'])
        self.assertEqual(len(r['interim_marketing_signals']),4)
        self.assertIn('кампания 501',r['headline'])
        self.assertNotIn('foreign',r['headline'])

if __name__=='__main__':unittest.main()