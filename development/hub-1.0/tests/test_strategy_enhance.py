import sys
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'overlay/felice_private/hub/app'))
import hub1_strategy_enhance as h


def source_data(value=2,status='verified',account=7,ext='direct-1',period=('2026-11-09','2026-11-09'),complete=True):
    return {'definition_id':'direct.confirmed_contacts.v1', 'source':'yandex_direct',
            'account_id':account,'account_external_id':ext,'value':value,'state':status,
            'coverage':{'complete':complete,'truncated':False},
            'period':{'from':period[0],'to':period[1]}}


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.base={'headline':'Подтверждённых обращений нет','read_only':True,'priorities':[]}
        self.scope={'execution':{'request_scope':{
            'domain':'direct','source':'yandex_direct','account_id':7,'account_external_id':'direct-1',
            'periods':[{'from':'2026-11-09','to':'2026-11-09'}]}},
            'evidence':{'metrics':[]}}
    def test_verified_zero_is_real_count(self):
        self.scope['evidence']['metrics']=[source_data(value=0)]
        x=h.enhance(self.base,self.scope)
        self.assertIn(': 0.',x['headline']);self.assertFalse(x['external_writes_performed'])
    def test_unknown_not_reported_as_zero(self):
        self.scope['evidence']['metrics']=[source_data(value=None,status='missing',complete=False)]
        self.assertEqual(h.enhance(self.base,self.scope),self.base)
    def test_other_account_not_used(self):
        self.scope['evidence']['metrics']=[source_data(ext='wrong')]
        self.assertEqual(h.enhance(self.base,self.scope),self.base)
    def test_conflicting_metrics_cannot_override(self):
        self.scope['evidence']['metrics']=[source_data(value=4),source_data(value=5)]
        self.assertEqual(h.enhance(self.base,self.scope),self.base)
    def test_goal_reaches_not_used(self):
        m=source_data(value=99);m['definition_id']='metrica.saved.goal_reaches'
        self.scope['evidence']['metrics']=[m]
        self.assertEqual(h.enhance(self.base,self.scope),self.base)
    def test_multiple_periods_must_both_be_verified(self):
        self.scope['execution']['request_scope']['periods'].append({'from':'2026-11-23','to':'2026-11-23'})
        self.scope['evidence']['metrics']=[source_data(value=5)]
        self.assertEqual(h.enhance(self.base,self.scope),self.base)
        self.scope['evidence']['metrics'].append(source_data(value=8,period=('2026-11-23','2026-11-23')))
        self.assertIn('5 → 8',h.enhance(self.base,self.scope)['headline'])

if __name__=='__main__':unittest.main()