"""C2: bounded multipage reads of the actual .84 saved Avito readers."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest

CANDIDATE = os.environ.get('HUB1_CANDIDATE_DIR')
if CANDIDATE:
    sys.path.insert(0, str(Path(CANDIDATE) / 'felice_private/hub/app'))


@unittest.skipUnless(CANDIDATE, 'Exact .84 readers are staged in CI')
class AvitoPagesTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(':memory:')
        self.con.row_factory = sqlite3.Row
        self.addCleanup(self.con.close)
        self.con.executescript('''
CREATE TABLE hub_avito_items(account_id INTEGER,item_id INTEGER,title TEXT,status TEXT,url TEXT);
CREATE TABLE hub_avito_item_metric_coverage(
 account_id INTEGER,item_id INTEGER,metric_date TEXT,metric_code TEXT,metric_value INTEGER,
 coverage_status TEXT,verified_at TEXT,origin TEXT,run_id INTEGER,details_json TEXT);
CREATE TABLE hub_avito_metric_coverage(
 account_id INTEGER,metric_date TEXT,metric_code TEXT,metric_value INTEGER,coverage_status TEXT,
 origin TEXT,verified_at TEXT,run_id INTEGER,last_attempt_status TEXT,details_json TEXT);
''')
        self.scope = {'domain': 'avito', 'source': 'avito', 'account_id': 27,
            'account_external_id': 'synthetic-selected', 'dataset': None, 'objects': [],
            'periods': [{'from': '2026-11-09', 'to': '2026-11-09'},
                        {'from': '2026-11-23', 'to': '2026-11-23'}],
            'timezone': 'unconfirmed'}

    def session(self, **budget):
        import agent_management_readers as readers
        return readers.ReadSession(self.con, {'max_rows': 4000, 'max_queries': 80,
            'per_query_rows': 37, **budget})

    def add_cell(self, iid, day, metric, value, aid=27, external='synthetic-selected'):
        proof = {'schema': 'felice.avito_item_metric_proof.v1', 'account_id': aid,
            'account_external_id': external, 'item_id': str(iid), 'day': day, 'metric': metric,
            'source': 'avito_items_stats_v1', 'metric_definition': {
            'views': 'uniqViews', 'contacts': 'uniqContacts', 'favorites': 'uniqFavorites'}[metric],
            'explicit_value': True, 'pagination_complete': True, 'pages_read': 1,
            'avito_user_id': 332, 'run_id': 41, 'requested_item_ids': [str(iid)],
            'requested_from': '2026-11-09', 'requested_to': '2026-11-23',
            'verified_at_utc': '2026-11-24T05:00:00Z'}
        self.con.execute('INSERT INTO hub_avito_item_metric_coverage VALUES(?,?,?,?,?,?,?,?,?,?)',
            (aid, iid, day, metric, value, 'complete', '2026-11-24',
             'avito_items_stats_v1', 41, json.dumps(proof)))

    def test_native_catalog_and_item_proofs_beyond_one_page(self):
        import agent_management_readers as readers
        self.con.executemany('INSERT INTO hub_avito_items VALUES(?,?,?,?,?)',
            [(27, i, 'Кухни на заказ', 'active', '') for i in range(1, 251)] +
            [(28, 999, 'Другой аккаунт', 'active', '')])
        for iid in range(1, 151):
            for day in ('2026-11-09', '2026-11-23'):
                for metric, value in (('views', iid * 10), ('contacts', iid), ('favorites', 0)):
                    self.add_cell(iid, day, metric, value)
        self.add_cell(999, '2026-11-09', 'contacts', 999, 28, 'foreign')
        before = self.con.total_changes
        session = self.session(per_query_rows=100)
        catalog = readers.avito_items(session, self.scope)
        self.assertFalse(catalog['truncated'])
        self.assertEqual({int(r['object_id']) for r in catalog['records']}, set(range(1, 251)))
        self.assertEqual(len(catalog['records']), 250)
        detail = readers.avito_item_metrics(session, self.scope)
        self.assertFalse(detail['truncated'])
        self.assertEqual(detail['row_count'], 900)
        self.assertEqual(len(detail['metrics']), 900)
        self.assertTrue(all(m['state'] == 'confirmed' for m in detail['metrics']))
        self.assertEqual({int(m['object_id']) for m in detail['metrics']}, set(range(1, 151)))
        self.assertEqual(sum(m['value'] for m in detail['metrics']
            if m['name'] == 'contacts' and m['period']['from'] == '2026-11-23'), sum(range(1, 151)))
        self.assertEqual(self.con.total_changes, before)
        self.assertLessEqual(session.rows_read, session.max_rows)
        self.assertLessEqual(session.queries, session.max_queries)
        self.assertTrue(any(x['label'] == 'avito_item_metrics_boundary' for x in session.reads))

    def test_partial_budget_never_upgrades_item_coverage(self):
        import agent_management_readers as readers
        for i in range(1, 11):
            self.add_cell(i, '2026-11-09', 'contacts', i)
        session = self.session(max_rows=5, per_query_rows=3)
        detail = readers.avito_item_metrics(session, self.scope)
        self.assertTrue(detail['truncated'])
        self.assertGreater(detail['row_count'], 0)
        self.assertTrue(all(m['state'] != 'confirmed' for m in detail['metrics']))
        self.assertLessEqual(session.rows_read, 5)

    def test_split_duplicate_and_exact_page_boundary(self):
        import agent_management_readers as readers
        for i in (1, 2, 3, 4):
            self.add_cell(i, '2026-11-09', 'contacts', i)
        detail = readers.avito_item_metrics(self.session(per_query_rows=2), self.scope)
        self.assertFalse(detail['truncated'])
        self.assertEqual(detail['row_count'], 4)
        self.add_cell(2, '2026-11-09', 'contacts', 99)
        detail = readers.avito_item_metrics(self.session(per_query_rows=2), self.scope)
        self.assertTrue(detail['truncated'])
        self.assertTrue(all(m['state'] != 'confirmed' for m in detail['metrics']))

    def test_scope_and_missing_day_retained(self):
        import agent_management_readers as readers
        self.add_cell(7, '2026-11-09', 'contacts', 0)
        self.add_cell(8, '2026-11-23', 'contacts', 8)
        detail = readers.avito_item_metrics(self.session(per_query_rows=1),
            dict(self.scope, objects=['7']))
        self.assertFalse(detail['truncated'])
        self.assertEqual(detail['row_count'], 1)
        self.assertTrue(all(m['object_id'] == '7' for m in detail['metrics']))
        contacts = [m for m in detail['metrics'] if m['name'] == 'contacts']
        self.assertEqual([(m['state'], m['value']) for m in contacts],
                         [('confirmed', 0), ('missing', None)])


if __name__ == '__main__':
    unittest.main()
