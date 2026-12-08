import importlib.util
import pathlib
import unittest

p=pathlib.Path(__file__).resolve().parents[1]/'hub085_source_probe.py'
spec=importlib.util.spec_from_file_location('hub085_source_probe',p)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def tb(*groups):
    return {'fields':{k:[k+'_field'] for k in groups},'columns':[], 'primary_key':[]}


class SourceDiagnosticsTests(unittest.TestCase):
    def test_account_scope_exists(self):
        result=m.classify_sources({'hub_metrics_daily':tb('date')}, {'direct_metrics':[
            {'source_code':'yandex_direct','scope_type':'account','rows':9}]})
        self.assertEqual('source_available',result['direct_daily']['status'])
        self.assertIsNone(result['direct_confirmed_contacts']['confirmed_contacts'])

    def test_campaign_scope_is_not_account_scope(self):
        result=m.classify_sources({'hub_metrics_daily':tb('date')}, {'direct_metrics':[
            {'source_code':'yandex_direct','scope_type':'campaign','rows':9}]})
        self.assertEqual('partial',result['direct_daily']['status'])

    def test_no_direct_rows_is_missing_not_zero_contacts(self):
        result=m.classify_sources({'hub_metrics_daily':tb('date')}, {'direct_metrics':[]})
        self.assertEqual('missing',result['direct_daily']['status'])
        self.assertIsNone(result['direct_confirmed_contacts']['confirmed_contacts'])

    def test_search_queries_are_not_confirmed_contacts(self):
        result=m.classify_sources({'hub_yandex_search_query_daily':tb('date')},
                                  {'direct_queries':[{'rows':148}]})
        self.assertEqual(148,result['direct_daily']['search_query_rows'])
        self.assertEqual('missing',result['direct_confirmed_contacts']['status'])

    def test_goals_not_confirmed_contacts(self):
        result=m.classify_sources({'hub_yandex_metrica_daily':tb('date')},
                                  {'metrica_goals':[{'rows':12}]})
        self.assertEqual('missing',result['direct_confirmed_contacts']['status'])

    def test_sales_lines_do_not_verify_stock_movements(self):
        result=m.classify_sources({'hub_sales_lines':tb('date','product','quantity')}, {})
        self.assertEqual('missing',result['sales_stock_movements']['status'])

    def test_stock_snapshot_is_not_movement_history(self):
        result=m.classify_sources({'hub_sales_products':tb('product','quantity')}, {})
        self.assertEqual('partial',result['sales_snapshots_only']['status'])
        self.assertEqual('missing',result['sales_stock_movements']['status'])

    def test_movement_candidates_still_ambiguous_without_semantic_proof(self):
        result=m.classify_sources({'hub_warehouse_movements':tb('date','product','warehouse',
                  'movement_kind','quantity','record')}, {})
        self.assertEqual('ambiguous',result['sales_stock_movements']['status'])
        self.assertIsNone(result['sales_stock_movements']['forecast_14d'])

    def test_event_candidate_not_proof_of_attribution(self):
        result=m.classify_sources({'hub_form_events':tb('date','record','attribution')}, {})
        self.assertEqual('ambiguous',result['direct_confirmed_contacts']['status'])

    def test_event_without_date_not_candidate(self):
        result=m.classify_sources({'hub_form_events':tb('record','attribution')}, {})
        self.assertEqual('missing',result['direct_confirmed_contacts']['status'])

    def test_identifier_restrictions(self):
        self.assertTrue(m._identifier('hub_sales_lines'))
        self.assertFalse(m._identifier('hub_sales_lines;DROP_TABLE'))
        self.assertFalse(m._identifier('a.b'))
        self.assertFalse(m._identifier(''))
        self.assertFalse(m.public_source_table('felice_finance'))
        self.assertFalse(m.public_source_table('app_entity_30'))
        self.assertTrue(m.public_source_table('hub_sales_lines'))

    def test_avito_lead_cards_not_direct_evidence(self):
        result=m.classify_sources({'hub_customer_lead_cards':tb('date','attribution')}, {})
        self.assertEqual('missing',result['direct_confirmed_contacts']['status'])

    def test_unrelated_finance_tables_not_discovered(self):
        self.assertFalse(m.public_source_table('hub_finance_payments'))
        self.assertFalse(m.public_source_table('hub_payroll'))

    def test_account_ids_anonymized_stably_per_run(self):
        secret=b'unit-test-only-secret'
        a=m.anonymize('1234',secret);b=m.anonymize('1234',secret)
        self.assertEqual(a,b);self.assertNotIn('1234',a)
        self.assertNotEqual(a,m.anonymize('1235',secret))

    def test_queries_cannot_change_data(self):
        class Dummy: pass
        for q in ('UPDATE hub_sales_lines SET quantity=0',
                  'SELECT 1; DELETE FROM hub_sales_lines',
                  'SELECT 1 /* NOOP */',
                  'SHOW VARIABLES'):
            with self.assertRaises(ValueError):
                m.select(Dummy(),q)

    def test_columns_are_metadata_only(self):
        f=m.field_groups(['quantity','warehouse_id','client_name','phone','product_id'])
        self.assertEqual(['quantity'],f['quantity'])
        self.assertEqual(['warehouse_id'],f['warehouse'])
        self.assertEqual(['product_id'],f['product'])
        self.assertNotIn('client_name',str(f))
        self.assertNotIn('phone',str(f))


if __name__=='__main__':unittest.main()