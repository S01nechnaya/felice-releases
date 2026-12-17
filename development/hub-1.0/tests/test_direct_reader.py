"""Integration-style contract tests against a local SQLite DB, no production data."""
from __future__ import annotations

from datetime import date, timedelta
import importlib.util
from pathlib import Path
import sqlite3
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
# In GitHub CI, the 0.9.84 source tree is extracted and added to PYTHONPATH.
# Locally, use only the two new modules to run the same source-neutral tests.
if str(ROOT / 'core') not in sys.path:
    sys.path.insert(0,str(ROOT / 'core'))
if str(ROOT / 'overlay/felice_private/hub/app') not in sys.path:
    sys.path.insert(0,str(ROOT / 'overlay/felice_private/hub/app'))

import hub1_direct_reader as d


class Session:
    def __init__(self, with_tables=True, cap=1000):
        self.con = sqlite3.connect(':memory:')
        self.con.row_factory = sqlite3.Row
        self.cap=cap
        self.seen=[]
        if with_tables:
            self.con.executescript('''
                CREATE TABLE hub_direct_contact_events(
                    account_id INTEGER, account_external_id TEXT, event_id TEXT,
                    event_date TEXT, occurred_at TEXT, kind TEXT, provider TEXT,
                    source_code TEXT, attribution_verified INTEGER, attribution_evidence_id TEXT);
                CREATE TABLE hub_direct_contact_coverage(
                    account_id INTEGER, account_external_id TEXT, metric_date TEXT,
                    kind TEXT, source_code TEXT, collection_complete INTEGER);
            ''')

    def columns(self,table):
        # Mirrors the published ReadSession's SELECT * WHERE 1=0 metadata contract.
        try:
            cur=self.con.execute('SELECT * FROM `'+table+'` WHERE 1=0')
            return frozenset(col[0] for col in cur.description)
        except sqlite3.Error as exc:
            raise RuntimeError('source not available') from exc

    def query(self,sql,args=(),limit=None,label='saved_read'):
        self.seen.append((sql,tuple(args),label))
        assert sql.lstrip().startswith('SELECT ') and ';' not in sql
        n=min(self.cap,limit or self.cap)
        cur=self.con.execute(sql.replace('%s','?') + ' LIMIT '+str(n),tuple(args))
        values=[dict(row) for row in cur.fetchall()]
        return values,len(values)>=n

    def coverage(self,days,ext='direct-1',account_id=7,exclude_kind=None,complete=True):
        rows=[(account_id,ext,dt,kind,'yandex_direct',1 if complete else 0)
              for dt in days for kind in d.KINDS if kind!=exclude_kind]
        self.con.executemany('INSERT INTO hub_direct_contact_coverage VALUES(?,?,?,?,?,?)',rows)
        self.con.commit()

    def event(self,eid,kind='form',occurred_at='2026-11-09T12:15:00+03:00',ext='direct-1',aid=7,
              verified=1,provider='website',day='2026-11-09',source='yandex_direct',proof='yclid-checked'):
        self.con.execute('INSERT INTO hub_direct_contact_events VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (aid,ext,eid,day,occurred_at,kind,provider,source,verified,proof))
        self.con.commit()


def scope(start='2026-11-09',end='2026-11-09'):
    return {'domain':'direct','source':'yandex_direct','account_id':7,
            'account_external_id':'direct-1','periods':[{'from':start,'to':end}],'objects':[]}


class DirectSavedReaderTests(unittest.TestCase):
    def test_missing_source_not_zero(self):
        r=d.read_verified_direct_contacts(Session(with_tables=False),scope())[0]
        self.assertNotEqual(r['status'],'verified')
        self.assertIsNone(r['confirmed_contacts'])

    def test_two_periods_missing_or_incompatible_ledger_preserve_identity(self):
        periods = [{'from':'2026-10-01','to':'2026-10-07'},
                   {'from':'2026-11-09','to':'2026-11-15'}]
        sc = dict(scope(), periods=periods)
        absent = Session(with_tables=False)
        incompatible = Session()
        incompatible.con.execute('DROP TABLE hub_direct_contact_coverage')
        incompatible.con.execute('CREATE TABLE hub_direct_contact_coverage(metric_date TEXT)')
        for session, status in ((absent,'missing'), (incompatible,'ambiguous')):
            with self.subTest(status=status):
                readers = types.SimpleNamespace(READERS={'direct.metrics_saved':
                    lambda s, scope: {'metrics':[{'name':'conversions','value':99}], 'limitations':[]}})
                d.attach(readers)
                reply = readers.READERS['direct.metrics_saved'](session,sc)
                rows = reply['hub1_direct_contacts']
                self.assertEqual([x['period'] for x in rows], periods)
                self.assertEqual([x['status'] for x in rows], [status,status])
                self.assertTrue(all(x['confirmed_contacts'] is None for x in rows))
                metrics = reply['metrics'][1:]
                self.assertEqual(reply['metrics'][0]['value'],99)
                self.assertEqual([x['period'] for x in metrics],periods)
                self.assertEqual([x['state'] for x in metrics],['missing','missing'])
                self.assertTrue(all(x['value'] is None for x in metrics))
                self.assertEqual(session.seen,[])

    def test_invalid_period_does_not_create_periodless_metric(self):
        readers = types.SimpleNamespace(READERS={'direct.metrics_saved':
            lambda s, scope: {'metrics':[], 'limitations':[]}})
        d.attach(readers)
        s = Session(with_tables=False)
        reply = readers.READERS['direct.metrics_saved'](s,scope('2026-11-10','2026-11-09'))
        self.assertEqual(reply['metrics'],[])
        self.assertEqual(reply['hub1_direct_contacts'][0]['status'],'ambiguous')
        self.assertTrue(reply['limitations'])
        self.assertEqual(s.seen,[])

    def test_full_coverage_known_zero(self):
        s=Session();s.coverage(['2026-11-09'])
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertEqual((r['status'],r['confirmed_contacts']),('verified',0))
        self.assertTrue(r['coverage']['complete'])

    def test_repeated_delivery_same_id_is_one(self):
        s=Session();s.coverage(['2026-11-09']);s.event('100');s.event('100')
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertEqual((r['status'],r['confirmed_contacts']),('verified',1))

    def test_separate_contacts_same_person_not_deduplicated(self):
        s=Session();s.coverage(['2026-11-09']);s.event('a',proof='same-p');s.event('b',proof='same-p')
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertEqual((r['status'],r['confirmed_contacts']),('verified',2))

    def test_unverified_event_marks_ambiguous(self):
        s=Session();s.coverage(['2026-11-09']);s.event('a',verified=0)
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertNotEqual(r['status'],'verified');self.assertIsNone(r['confirmed_contacts'])

    def test_all_three_kinds_required(self):
        s=Session();s.coverage(['2026-11-09'],exclude_kind='quiz')
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertEqual(r['status'],'partial');self.assertIsNone(r['confirmed_contacts'])

    def test_incomplete_coverage_not_known_zero(self):
        s=Session();s.coverage(['2026-11-09'],complete=False)
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertNotEqual(r['status'],'verified');self.assertIsNone(r['confirmed_contacts'])

    def test_index_day_conflicts_with_timestamp(self):
        s=Session();s.coverage(['2026-11-09']);s.event('a',occurred_at='2026-11-10T01:00:00+03:00')
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertNotEqual(r['status'],'verified')
        self.assertIsNone(r['confirmed_contacts'])

    def test_other_account_isolation(self):
        s=Session();s.coverage(['2026-11-09']);s.event('a',ext='other-account',aid=8)
        self.assertEqual(d.read_verified_direct_contacts(s,scope())[0]['confirmed_contacts'],0)
        for query,args,label in s.seen:
            self.assertEqual(args[:3],(7,'direct-1','yandex_direct'))

    def test_no_timezone_no_count(self):
        s=Session();s.coverage(['2026-11-09']);s.event('a',occurred_at='2026-11-09T12:00:00')
        self.assertIsNone(d.read_verified_direct_contacts(s,scope())[0]['confirmed_contacts'])

    def test_bounded_sql_marks_partial(self):
        s=Session(cap=3);s.coverage(['2026-11-09'])
        r=d.read_verified_direct_contacts(s,scope())[0]
        self.assertEqual(r['status'],'partial')
        self.assertEqual(r['reason'],'bounded_read_truncated')

    def test_scope_and_period_must_be_explicit(self):
        s=Session();s.coverage(['2026-11-09'])
        self.assertEqual(d.read_verified_direct_contacts(s,{})[0]['status'],'denied')
        bad=scope();bad['periods']=[{'from':'2026-11-10','to':'2026-11-09'}]
        self.assertEqual(d.read_verified_direct_contacts(s,bad)[0]['status'],'ambiguous')

    def test_wrong_schema_blocks_count(self):
        s=Session();s.con.execute('DROP TABLE hub_direct_contact_coverage')
        s.con.execute('CREATE TABLE hub_direct_contact_coverage(metric_date TEXT)')
        self.assertEqual(d.read_verified_direct_contacts(s,scope())[0]['status'],'ambiguous')

    def test_wrapper_appends_only_verified_metrics_and_preserves_old(self):
        s=Session();s.coverage(['2026-11-09']);s.event('form-1')
        calls=[]
        def orig(ss,sc):
            calls.append(1)
            return {'status':'partial','metrics':[{'name':'conversions','value':99,'definition_id':'direct.saved.conversions'}],
                    'rows':[],'limitations':['Конверсии не равны обращениям'],'read_only':True}
        readers=types.SimpleNamespace(READERS={'direct.metrics_saved':orig})
        d.attach(readers);d.attach(readers)
        reply=readers.READERS['direct.metrics_saved'](s,scope())
        self.assertEqual(calls,[1]);self.assertEqual(reply['metrics'][0]['value'],99)
        self.assertEqual(reply['metrics'][1]['value'],1)
        self.assertEqual(reply['metrics'][1]['definition_id'],'direct.confirmed_contacts.v1')
        self.assertTrue(reply['read_only'])
        self.assertFalse(any('payment' in v for v in reply))

    def test_wrapper_missing_never_adds_fake_zero(self):
        readers=types.SimpleNamespace(READERS={'direct.metrics_saved':lambda s,scope:{'metrics':[], 'limitations':[]}})
        d.attach(readers)
        r=readers.READERS['direct.metrics_saved'](Session(with_tables=False),scope())
        self.assertIsNone(r['metrics'][-1]['value'])
        self.assertNotEqual(r['metrics'][-1]['state'],'verified')


if __name__ == '__main__':
    unittest.main()