import sys
from pathlib import Path
import unittest
from decimal import Decimal

APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
import hub1_yandex_import as imp

START, END = '2026-11-20', '2026-11-21'
HEADER = 'Date\tCampaignId\tImpressions\tClicks\tCost\tConversions\n'


def day(d, *metrics):
    return {'dimensions':[{'name':d}], 'metrics':list(metrics)}


class ImportValidation(unittest.TestCase):
    def test_explicit_zero_and_decimal_are_preserved(self):
        rows = imp.direct_rows(HEADER + START + '\t501\t0\t0\t0\t0\n' +
                               END + '\t501\t20\t3\t21.50\t1.25\n', START, END)
        self.assertEqual([x['Conversions'] for x in rows], [Decimal(0),Decimal('1.25')])
        self.assertEqual(rows[1]['Cost'], Decimal('21.50'))
        self.assertEqual(rows[1]['Clicks'], 3)
        self.assertEqual(imp.direct_rows(HEADER, START, END), [])

    def test_missing_duplicate_or_malformed_direct_cells_do_not_make_zero(self):
        for cell in ('', '--', 'nan', 'inf', '-1', '0.00001', '100000000000000'):
            with self.subTest(cell=cell), self.assertRaises(imp.IncompleteReport):
                imp.direct_rows(HEADER + START + '\t501\t1\t1\t1\t0\n' +
                                END + '\t501\t1\t1\t1\t' + cell + '\n', START, END)
        for raw in ('', HEADER.replace('Conversions','Missing'),
                    HEADER + START + '\t501\t1\t1\t1\t0\n' + START + '\t501\t1\t1\t1\t0\n',
                    HEADER + '2026-11-22\t501\t1\t1\t1\t0\n',
                    HEADER + START + '\t501\t1.2\t1\t1\t0\n',
                    HEADER + START + '\t501\t1\t1\t1\t0\textra\n'):
            with self.subTest(raw=raw), self.assertRaises(imp.IncompleteReport):
                imp.direct_rows(raw, START, END)

    def test_query_report_uses_same_nonzero_rules(self):
        h = HEADER.rstrip('\n') + '\tAdGroupId\tQuery\tMatchedKeyword\tMatchType\n'
        row = START + '\t501\t2\t1\t12\t0.5\t4\tкухни\tкухни\tEXACT\n'
        self.assertEqual(imp.direct_rows(h+row,START,END,search=True)[0]['Conversions'],Decimal('.5'))
        with self.assertRaises(imp.IncompleteReport):
            imp.direct_rows(h+row.replace('\t0.5\t','\t--\t'),START,END,search=True)
        with self.assertRaises(imp.IncompleteReport):
            imp.direct_rows(h+row+row.replace('кухни','КУХНИ'),START,END,search=True)

    def test_metrica_all_goal_chunks_validate_before_return(self):
        goals=imp.metrica_goals({'goals':[{'id':i} for i in range(1,17)]})
        def report(fields):
            if fields[0]=='ym:s:visits':
                return {'data':[day(START,2,2,3,0),day(END,3,2,5,12.5)],'total_rows':2,'sampled':False}
            return {'data':[day(START,*([0]*len(fields))),day(END,*([1]*len(fields)))],
                    'total_rows':2,'sampled':False}
        by, rows=imp.metrica_daily(report,goals,START,END)
        self.assertEqual(by[START]['goal_reaches'],0)
        self.assertEqual(by[END]['goal_reaches'],16)
        self.assertEqual(len(rows),32)
        self.assertEqual(by[END]['bounce_rate'],Decimal('12.5'))

    def test_metrica_missing_is_not_zero_and_empty_goals_are_explicit(self):
        goals=imp.metrica_goals({'goals':[{'id':1}]})
        def base(fields):
            return {'data':[day(START,2,2,3,0),day(END,3,2,5,12.5)]}
        for invalid in ({}, {'data':[day(START,0)]},
                        {'data':[day(START,0),day(END)]},
                        {'data':[day(START,0),day(END,None)]},
                        {'data':[day(START,0),day(END,.5)]},
                        {'data':[day(START,0),day(START,1)]},
                        {'data':[day(START,0),day(END,1)],'sampled':True},
                        {'data':[day(START,0),day(END,1)],'total_rows':3}):
            def report(fields):
                return base(fields) if fields[0]=='ym:s:visits' else invalid
            with self.subTest(invalid=invalid), self.assertRaises(imp.IncompleteReport):
                imp.metrica_daily(report,goals,START,END)
        with self.assertRaises(imp.IncompleteReport):
            imp.metrica_goals({})
        with self.assertRaises(imp.IncompleteReport):
            imp.metrica_goals({'goals':[{'id':1},{'id':'1'}]})
        by, rows=imp.metrica_daily(base,imp.metrica_goals({'goals':[]}),START,END)
        self.assertEqual(by[START]['goal_reaches'],0)
        self.assertEqual(rows,[])
        with self.assertRaises(imp.IncompleteReport):
            imp.metrica_daily(lambda _: {'data':[day(START,2,2)]},[],START,END)


    def test_budget_active_channel_and_exact_currency(self):
        campaign={'Type':'UNIFIED_CAMPAIGN','Currency':'RUB','DailyBudget':{'Amount':999},
                  'UnifiedCampaign':{'BiddingStrategy':{
                      'Search':{'BiddingStrategyType':'AVERAGE_CPC',
                                'AverageCpc':{'WeeklySpendLimit':12000000001},
                                'AverageCpa':{'WeeklySpendLimit':1}},
                      'Network':{'BiddingStrategyType':'AVERAGE_CPA',
                                 'AverageCpa':{'BudgetType':'CUSTOM_PERIOD_BUDGET',
                                   'CustomPeriodBudget':{'SpendLimit':25000000000,'StartDate':START,
                                                         'EndDate':END,'AutoContinue':'NO'}}}}}}
        snap=imp.campaign_budget_snapshot(campaign)
        self.assertEqual(snap['currency'],'RUB')
        self.assertEqual([x['amount_micros'] for x in snap['limits']],[12000000001,25000000000])
        self.assertEqual(imp.saved_budget_snapshot(snap),snap)
        self.assertIn('12000.000001 RUB',imp.budget_observation_lines(snap)[0])
        self.assertIn('25000 RUB',imp.budget_observation_lines(snap)[1])
        row=imp.project_campaign_budget({'settings_json':{'live_api':True,'direct_budget_snapshot':snap,'private':'omit'}})
        self.assertNotIn('settings_json',row)
        self.assertNotIn('private',row['budget_observation_json'])

    def test_budget_unknown_conflict_and_inactive_branch(self):
        for raw in (None,True,0,-1,1.5,'1000000',2**63):
            with self.subTest(raw=raw):
                c={'Type':'TEXT_CAMPAIGN','Currency':'RUB','TextCampaign':{'BiddingStrategy':{
                    'Search':{'BiddingStrategyType':'AVERAGE_CPA',
                              'AverageCpa':{'WeeklySpendLimit':raw},
                              'AverageCpc':{'WeeklySpendLimit':1000000}}}}}
                self.assertIsNone(imp.campaign_budget_snapshot(c))
        c={'Type':'TEXT_CAMPAIGN','Currency':'EUR','TextCampaign':{'BiddingStrategy':{
            'Search':{'BiddingStrategyType':'AVERAGE_CPA','AverageCpa':{
                'WeeklySpendLimit':1000000,'CustomPeriodBudget':{'SpendLimit':2000000}}},
            'Network':{'BiddingStrategyType':'AVERAGE_CPC','AverageCpc':{'WeeklySpendLimit':2000000}}}}}
        snap=imp.campaign_budget_snapshot(c)
        self.assertEqual([x['channel'] for x in snap['limits']],['Network'])
        self.assertEqual(snap['currency'],'EUR')
        c['Type']=[]
        self.assertIsNone(imp.campaign_budget_snapshot(c))
        c['Type']='TEXT_CAMPAIGN'
        c.pop('Currency')
        self.assertIsNone(imp.campaign_budget_snapshot(c))
        self.assertIsNone(imp.project_campaign_budget({'settings_json':'invalid'})['budget_observation_json'])
        self.assertIsNone(imp.project_campaign_budget({'settings_json':{'live_api':False,'direct_budget_snapshot':snap}})['budget_observation_json'])
        snap['limits'].append(dict(snap['limits'][0]))
        self.assertIsNone(imp.saved_budget_snapshot(snap))


    def test_geography_exact_window_and_reconciled_region_facts(self):
        base = HEADER + START + '\t501\t10\t2\t20.50\t0\n' + END + '\t501\t15\t3\t30.50\t1.25\n'
        geo_header = HEADER.rstrip('\n') + '\tLocationOfPresenceId\tLocationOfPresenceName\n'
        geo = (geo_header + START + '\t501\t6\t1\t10.50\t0\t172\tУфа\n'
               + START + '\t501\t4\t1\t10\t0\t--\t--\n'
               + END + '\t501\t15\t3\t30.50\t1.25\t172\tУфа\n')
        daily = imp.direct_rows(base, START, END)
        snapshots = imp.geography_snapshots(geo, daily, START, END)
        snap = snapshots['501']
        self.assertEqual(snap['dimension'], 'LocationOfPresenceId')
        self.assertEqual(snap['saved_days'], [START, END])
        self.assertEqual(snap['regions'], [
            {'region_id':'172','region_name':'Уфа','impressions':21,'clicks':4,'spend':'41.00','conversions':'1.25'},
            {'region_id':'unknown','region_name':None,'impressions':4,'clicks':1,'spend':'10.00','conversions':'0'}])
        self.assertEqual(imp.saved_geography_snapshot(snap), snap)
        row = imp.project_campaign_budget({'settings_json':{'live_api':True,'direct_geography_snapshot':snap,'private':'omit'}})
        import json
        self.assertEqual(json.loads(row['geography_observation_json']),snap)
        self.assertNotIn('private',row['geography_observation_json'])
        self.assertIsNone(imp.project_campaign_budget({'settings_json':{'live_api':False,'direct_geography_snapshot':snap}})['geography_observation_json'])
        self.assertIsNone(imp.saved_geography_snapshot(dict(snap,saved_days=[END,START])))
        self.assertIsNone(imp.saved_geography_snapshot(dict(snap,regions=snap['regions']*2)))

    def test_geography_missing_duplicate_or_mismatched_segments_are_not_zero(self):
        daily = imp.direct_rows(HEADER + START + '\t501\t10\t2\t20.50\t0\n',START,END)
        h = HEADER.rstrip('\n') + '\tLocationOfPresenceId\tLocationOfPresenceName\n'
        row = START + '\t501\t10\t2\t20.50\t0\t172\tУфа\n'
        for raw in (h, h+row+row, h+row.replace('\t501\t','\t502\t'),
                    h+row.replace('\t20.50\t','\t20.49\t'),
                    h+row.replace('\t172\tУфа','\t-1\tУфа'),
                    h+row.replace('\t172\tУфа','\t172\t'),
                    h+row.replace('\t0\t172','\t--\t172')):
            with self.subTest(raw=raw), self.assertRaises(imp.IncompleteReport):
                imp.geography_snapshots(raw,daily,START,END)
        # One known day within a two-day request is not a two-day complete
        # snapshot, and the missing day must never be filled with zero.
        snap = imp.geography_snapshots(h+row,daily,START,END)['501']
        self.assertEqual(snap['saved_days'],[START])
        self.assertEqual(snap['to'],END)


if __name__ == '__main__':
    unittest.main()
