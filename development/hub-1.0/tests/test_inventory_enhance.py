from pathlib import Path
import sys
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
from hub1_inventory_enhance import enhance_inventory

def context(kind='inventory',complete=True):
    period={'from':'2026-11-09','to':'2026-12-20'}
    return {'execution':{'request_scope':{
      'domain':kind,'source':'inventory','dataset':'catalog','account_id':None,
      'warehouses':['yug'],'objects':['27'],'periods':[period]}},
      'evidence':{'records':[{
      'kind':'verified_inventory_signal','source':'inventory','account_id':None,
      'evidence_id':'evidence-1','object_id':'27','dataset':'catalog','period':period,
      'provenance':{'kind':'hub_verified_movement_ledger','table':'hub_inventory_verified_movements'},
      'data':{'coverage_status':'verified_source','product_id':'27',
        'sku':'ABC-27','warehouse_id':'yug','unit':'шт','issue_quantity':'42',
        'period':period,'stock_quantity':None,'purchase_quantity':None,
        'forecast':{'status':'verified_consumption_baseline','expected_14d':'14.00',
                    'expected_30d':'30.00','backtest':None}}}]}}
class ManagementTests(unittest.TestCase):
    def setUp(self):self.baseline={'headline':'Old','priorities':[]}
    def test_real_verified_signal_enters_management(self):
        r=enhance_inventory(self.baseline,context())
        self.assertIn('14.00',r['headline']);self.assertIn('не подтверждены',r['headline'])
        self.assertEqual(r['hub1_inventory_signals'][0]['sku'],'ABC-27')
        self.assertIsNone(r['priorities'][0]['hub1_proposal']['purchase_quantity'])
        self.assertFalse(r['priorities'][0]['hub1_proposal']['can_execute'])
    def test_other_warehouse_no_signal(self):
        d=context();d['evidence']['records'][0]['data']['warehouse_id']='other'
        self.assertIs(enhance_inventory(self.baseline,d),self.baseline)
    def test_unknown_evidence_not_accepted(self):
        d=context();d['evidence']['records'][0].pop('evidence_id')
        self.assertIs(enhance_inventory(self.baseline,d),self.baseline)
    def test_wrong_dataset_not_accepted(self):
        d=context();d['evidence']['records'][0]['dataset']='other'
        self.assertIs(enhance_inventory(self.baseline,d),self.baseline)
    def test_wrong_warehouse_kind(self):
        d=context(kind='direct')
        self.assertIs(enhance_inventory(self.baseline,d),self.baseline)
    def test_insufficient_forecast_shows_only_fact(self):
        d=context();d['evidence']['records'][0]['data']['forecast']={
            'status':'unavailable','expected_14d':None,'expected_30d':None}
        r=enhance_inventory(self.baseline,d)
        self.assertIn('недостаточно',r['headline'])
        self.assertIsNone(r['priorities'][0]['hub1_proposal']['expected_14d'])
    def test_fake_stock_quantity_is_rejected(self):
        d=context();d['evidence']['records'][0]['data']['stock_quantity']='0'
        self.assertIs(enhance_inventory(self.baseline,d),self.baseline)

if __name__=='__main__':unittest.main()