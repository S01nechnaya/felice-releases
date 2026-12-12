"""Forecast history uses native evidence and never client-selected jobs."""
from datetime import datetime, date, timedelta, timezone
from unittest.mock import patch
import json
import unittest
from test_inventory_enhance import context
from test_entity30_reader import SQLiteSession, scope
from hub1_inventory_enhance import enhance_inventory
import hub1_inventory_resume as history


class ForecastHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession()
        self.addCleanup(self.db.con.close)
        for i in range(42):
            self.db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        self.issued=datetime(2026,10,13,9,tzinfo=timezone.utc)
        self.observed=datetime(2026,11,15,9,tzinfo=timezone.utc)
        self.prior=self.report(scope('2026-09-01','2026-10-12'))
        for i in range(30):
            self.db.movement(100+i,qty='3',day=(date(2026,10,14)+timedelta(days=i)).isoformat())
        self.current=self.report(scope('2026-10-14','2026-11-12'))

    def report(self,sc):
        report=context(self.db,sc)
        report['strategy_review']=enhance_inventory({'headline':'old','priorities':[]},report)
        report.update(status='ok',validation_errors=[])
        return report

    def test_as_issued_and_full_fact(self):
        snap=history.capture_forecast(self.prior,self.issued)
        self.assertEqual(len(snap['rows']),2)
        self.assertEqual(snap['rows'][0]['forecast_period'],{'from':'2026-10-14','to':'2026-10-27'})
        result=history.compare_forecast(snap,self.current,self.observed)
        self.assertEqual([(r['horizon_days'],r['predicted_quantity'],r['actual_quantity'],
                           r['signed_error_actual_minus_forecast']) for r in result],
                         [(14,'28.00','42','14.00'),(30,'60.00','90','30.00')])
        self.assertEqual(result[0]['actual_source_movement_ids'],list(range(100,114)))
        self.assertEqual(result[1]['error_cause'],'not_established')
        self.assertIsNone(history.capture_forecast(self.prior,self.observed))

    def test_incomplete_window_and_bad_unit_do_not_measure(self):
        snap=history.capture_forecast(self.prior,self.issued)
        self.assertEqual(history.compare_forecast(snap,self.current,self.issued),[])
        short=self.report(scope('2026-10-14','2026-10-27'))
        self.assertEqual([r['horizon_days'] for r in history.compare_forecast(snap,short,self.observed)],[14])
        for r in self.current['evidence']['records']:
            if r.get('kind')=='crm_entity30_page':
                r['data']['complete_read']=False
        self.assertEqual(history.compare_forecast(snap,self.current,self.observed),[])

    def test_owner_history_and_recomputed_snapshot(self):
        snap=history.capture_forecast(self.prior,self.issued)
        saved={'management_run':self.prior,'answer_meta':{'inventory_forecast_history':{'forecast':snap}}}
        calls=[]
        def one(con,sql,args):
            self.assertIn("created_by=%s",sql)
            self.assertIn("status='done'",sql)
            self.assertIn('selection_sha256',sql)
            self.assertIn('forecast_start',sql)
            self.assertEqual(args[2],snap['selection_sha256'])
            self.assertEqual(args[3:],('2026-10-14','2026-10-30'))
            self.assertEqual(args[0],7)
            calls.append(args)
            return {'id':11,'payload_json':json.dumps(saved)} if args[1]>11 else None
        with patch.object(history,'_now_utc',return_value=self.observed):
            result=history.forecast_history({'one':one},None,{'current_job_id':12},{'user_id':7},
                                             self.current,lambda result,scope,owner: [])
            self.assertEqual(result['history_status'],'compared')
            self.assertEqual(result['comparison']['forecast_job_id'],11)
            self.assertEqual(result['comparison']['actual_job_id'],12)
            self.assertIn('прогноз 28.00, выдано клиентам 42',history.render_forecast_history(result))
            snap['rows'][0]['predicted_quantity']='10000'
            result=history.forecast_history({'one':one},None,{'current_job_id':12},{'user_id':7},
                                             self.current,lambda result,scope,owner: [])
            self.assertIsNone(result['comparison'])
        self.assertTrue(calls)

    def test_actual_scope_and_unit_mismatch_are_not_zero(self):
        snap=history.capture_forecast(self.prior,self.issued)
        changed=self.report(scope('2026-10-14','2026-11-12',warehouses=['Радуга']))
        self.assertEqual(history.compare_forecast(snap,changed,self.observed),[])
        self.db.con.execute("UPDATE app_entity_27 SET field_246=119,field_399='компл' WHERE id=27")
        changed=self.report(scope('2026-10-14','2026-11-12'))
        self.assertEqual(history.compare_forecast(snap,changed,self.observed),[])

