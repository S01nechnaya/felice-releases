"""Management proposals from existing CRM records, not an invented ledger."""
from pathlib import Path
import sys,unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
CORE=Path(__file__).resolve().parents[1]/'core'
for p in (APP,CORE):sys.path.insert(0,str(p))
import hub1_inventory_reader as h
from hub1_inventory_enhance import enhance_inventory
from test_entity30_reader import SQLiteSession,scope

def context(db,sc):
    class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[]}}
    h.attach(R)
    report=R.READERS['inventory.movements_saved'](db,sc)
    return {'execution':{'request_scope':sc},'evidence':{'records':report['records']}}

class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)
        self.old={'headline':'Old','priorities':[]}
    def test_consumption_42_days_baseline_and_real_unit(self):
        from datetime import date,timedelta
        for i in range(42):
            day=(date(2026,9,1)+timedelta(days=i)).isoformat()
            self.db.movement(i+1,qty='2',day=day)
        sc=scope('2026-09-01','2026-10-12')
        x=enhance_inventory(self.old,context(self.db,sc))
        item=x['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(item['unit'],'шт')
        self.assertEqual(item['sale_issue_units_observed'],'84')
        self.assertEqual(item['forecast']['expected_14d'],'28.00')
        self.assertEqual(item['forecast']['expected_30d'],'60.00')
        self.assertEqual(item['forecast']['backtest']['absolute_error'],'0.00')
        self.assertEqual(item['stock_quantity'],'18')
        self.assertIsNone(x['priorities'][0]['hub1_proposal']['purchase_quantity'])
    def test_short_period_preserves_recorded_quantity(self):
        self.db.movement(1)
        x=enhance_inventory(self.old,context(self.db,scope()))
        self.assertEqual(x['hub1_native_product_warehouse_signals'][0]['sale_issue_units_observed'],'2')
    def test_transfer_not_demand(self):
        self.db.movement(1,phys='6',meaning='',qty='15',frm='101',dest='102')
        x=enhance_inventory(self.old,context(self.db,scope()))
        for item in x['hub1_native_product_warehouse_signals']:
            self.assertEqual(item['sale_issue_units_observed'],'0')
    def test_wrong_domain_does_not_override(self):
        self.db.movement(1)
        ctx=context(self.db,scope());ctx['execution']['request_scope']['domain']='direct'
        self.assertIs(enhance_inventory(self.old,ctx),self.old)
    def test_empty_data_preserves_baseline(self):
        self.assertIs(enhance_inventory(self.old,context(self.db,scope())),self.old)

if __name__=='__main__':unittest.main()