"""CRM schema integration fixtures: warehouse names/units from 29/27, no manual mapping."""
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import sys,sqlite3,unittest,re
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
import hub1_entity30_reader as n


def scope(a='2026-09-01',b='2026-09-30',**kw):
    s={'domain':'inventory','source':'inventory','dataset':'catalog',
       'warehouses':['ЮГ','Радуга'],
       'periods':[{'from':a,'to':b}],'objects':[]}
    s.update(kw)
    return s


class SQLiteSession:
    def __init__(self,*,native=True,documents=True,catalog=True,epoch=True,cap=1000):
        self.con=sqlite3.connect(':memory:');self.con.row_factory=sqlite3.Row
        self.con.create_function('regexp',2,lambda pattern,value: int(value is not None and re.fullmatch(pattern,str(value)) is not None))
        self.log=[];self.cap=cap
        self.con.executescript('''
            CREATE TABLE app_entity_29 (id INTEGER PRIMARY KEY,field_256 TEXT);
            INSERT INTO app_entity_29 VALUES(101,'ЮГ'),(102,'Радуга'),(103,'Тестовый склад');
            CREATE TABLE app_configuration(configuration_name TEXT,configuration_value TEXT);
            INSERT INTO app_configuration VALUES('CFG_APP_TIMEZONE','Asia/Yekaterinburg');
            CREATE TABLE app_global_lists_choices(id INTEGER,lists_id INTEGER,name TEXT);
            INSERT INTO app_global_lists_choices VALUES(108,12,'шт'),(119,12,'компл');
        ''')
        if native:self.con.executescript('''CREATE TABLE app_entity_30 (
            id INTEGER PRIMARY KEY,field_264 TEXT,field_265 TEXT,field_266 TEXT,
            field_267 TEXT,field_270 TEXT,field_271 TEXT,field_277 BIGINT,
            field_906 TEXT,field_711 TEXT);''')
        if catalog:self.con.executescript('''
          CREATE TABLE app_entity_27 (id INTEGER PRIMARY KEY,field_235 TEXT,
          field_236 TEXT,field_246 INTEGER,field_399 TEXT,field_248 TEXT,
          field_718 TEXT,field_965 TEXT,field_233 TEXT,field_237 TEXT);
          INSERT INTO app_entity_27 VALUES(27,'Петля мебельная','SKU-27',108,'шт','5','18','7','25','26');
          INSERT INTO app_entity_27 VALUES(28,'Комплект','SKU-28',119,'компл','3','2','0','25','26');
        ''')
        if documents:self.con.executescript('''
            CREATE TABLE app_related_items_30_31(entity_30_items_id INTEGER,entity_31_items_id INTEGER);
            CREATE TABLE app_related_items_30_36(entity_30_items_id INTEGER,entity_36_items_id INTEGER);
            CREATE TABLE app_related_items_30_37(entity_30_items_id INTEGER,entity_37_items_id INTEGER);
        ''')
    def columns(self,table):
        try:return frozenset(x[0] for x in self.con.execute(f'SELECT * FROM `{table}` WHERE 1=0').description)
        except sqlite3.Error as e:raise RuntimeError('missing schema') from e
    def query(self,sql,args=(),limit=None,label='saved_read'):
        assert sql.strip().upper().startswith('SELECT ') and ';' not in sql
        self.log.append((sql,tuple(args),label))
        cap=min(self.cap,limit or self.cap)
        vals=[dict(r) for r in self.con.execute(sql.replace('%s','?')+' LIMIT '+str(cap),tuple(args)).fetchall()]
        return vals,len(vals)>=cap
    def movement(self,id,phys='5',meaning='150',qty='2',frm='101',dest=None,day='2026-09-05',article=None,prod='27'):
        stamp=int(datetime.fromisoformat(day+'T11:00:00').replace(tzinfo=ZoneInfo('Asia/Yekaterinburg')).timestamp())
        self.con.execute('INSERT INTO app_entity_30 VALUES(?,?,?,?,?,?,?,?,?,?)',
            (id,prod,qty,'120',phys,frm,dest,stamp,meaning,article))
    def link(self,movement_id,invoice_id):
        self.con.execute('INSERT INTO app_related_items_30_31 VALUES (?,?)',(movement_id,invoice_id))


class Entity30Tests(unittest.TestCase):
    def setUp(self):self.db=SQLiteSession();self.addCleanup(self.db.con.close)

    def test_native_four_physical_types_preserved_and_related_invoice(self):
        self.db.movement(1,'4','153','8',frm=None,dest='101')
        self.db.movement(2,'5','150','3')
        self.db.movement(3,'6','', '7',frm='101',dest='102')
        self.db.movement(4,'7','', '1',frm=None,dest='101')
        self.db.link(2,887)
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['status'],'ok')
        self.assertEqual(p['movement_count'],4)
        self.assertEqual([x['movement_kind'] for x in p['movements']],
          ['supplier_receipt','issue_to_customer','transfer','revision'])
        self.assertEqual(p['movements'][1]['document_ids'],['887'])
        self.assertEqual(p['movements'][1]['article'],'SKU-27')
        self.assertEqual(p['movements'][1]['unit'],'шт')
        self.assertEqual(p['movements'][1]['product_name'],'Петля мебельная')
        self.assertEqual(p['movements'][2]['warehouse_from'],'ЮГ')
        self.assertEqual(p['movements'][2]['warehouse_to'],'Радуга')
        self.assertEqual(p['customer_issue_quantity'],'3')
        self.assertFalse(any('verified' in k for k in p['movements'][1]))
    def test_no_mapping_required_from_entity29(self):
        self.db.movement(1,frm='101')
        self.assertEqual(n.read_entity30_movements(self.db,scope())[0]['movement_count'],1)
        self.assertEqual(n.read_entity30_movements(self.db,scope(warehouses=['101']))[0]['movement_count'],1)
        self.assertEqual(n.read_entity30_movements(self.db,scope(warehouses=['yug']))[0]['movement_count'],1)
    def test_all_requested_warehouses_must_resolve_before_complete_read(self):
        self.db.movement(1)
        self.db.con.execute("DELETE FROM app_entity_29 WHERE id=102")
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertFalse(p['complete_read'])
        self.assertEqual(p['movement_count'],0)
        self.assertEqual(p['status'],'error')
        single=n.read_entity30_movements(self.db,scope(warehouses=['ЮГ']))[0]
        self.assertTrue(single['complete_read'])
        self.assertEqual(single['movement_count'],1)

    def test_ambiguous_warehouse_name_does_not_certify_scope(self):
        self.db.con.execute("INSERT INTO app_entity_29 VALUES(104,'ЮГ')")
        self.db.movement(1)
        p=n.read_entity30_movements(self.db,scope(warehouses=['ЮГ']))[0]
        self.assertFalse(p['complete_read'])
        self.assertTrue(n.read_entity30_movements(self.db,scope(warehouses=['101']))[0]['complete_read'])

    def test_supplier_and_transfer_not_sale(self):
        for i,k in enumerate([('5','156'),('4','156'),('4','397'),('5','987'),('5','150')],1):
            self.db.movement(i,*k,qty='4',frm='101',dest='101')
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['customer_issue_quantity'],'4')
        self.assertEqual(sum(m['demand_counted'] for m in p['movements']),1)
    def test_current_product_stock_labels_and_unit(self):
        self.db.movement(1)
        m=n.read_entity30_movements(self.db,scope())[0]['movements'][0]
        self.assertEqual(m['current_stock_by_warehouse'],{'ЮГ':'18','Радуга':'7'})
        self.assertEqual(m['critical_stock'],'5')
        self.assertEqual(m['unit'],'шт')
    def test_move_outside_selected_warehouse_not_fetched(self):
        self.db.movement(1,frm='103',dest='103')
        self.db.movement(2,frm='101')
        p=n.read_entity30_movements(self.db,scope(warehouses=['ЮГ']))[0]
        self.assertEqual([x['movement_id'] for x in p['movements']],[2])
    def test_keyset_pagination_returns_every_id(self):
        for i in range(1,8):self.db.movement(i)
        after=0;seen=[]
        for _ in range(5):
            p=n.read_entity30_movements(self.db,scope(entity30_after_id=after),page_limit=2,max_pages=1)[0]
            seen.extend(m['movement_id'] for m in p['movements'])
            if not p['has_more']:break
            after=p['next_after_id']
        self.assertEqual(seen,list(range(1,8)))
    def test_multiple_pages_preserve_units_for_more_than_200_products(self):
        for i in range(1,205):
            self.db.con.execute('INSERT INTO app_entity_27 VALUES(?,?,?,?,?,?,?,?,?,?)',
                (1000+i,'Товар '+str(i),'SKU-'+str(i),108,'шт','5','18','7','25','26'))
            self.db.movement(i,prod=str(1000+i))
        p=n.read_entity30_movements(self.db,scope(),page_limit=100)[0]
        self.assertTrue(p['complete_read'])
        self.assertEqual(p['movement_count'],204)
        self.assertTrue(all(m['unit_resolved'] for m in p['movements']))
        self.assertEqual(p['customer_issue_quantity'],'408')

    def test_exact_page_and_small_query_cap_preserve_completion(self):
        # Limit only movement queries: the warehouse lookup requires a
        # separate complete result, not a three-row truncated catalogue.
        for i in range(1,7):self.db.movement(i)
        query=self.db.query
        def bounded(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_movement_page':limit=min(3,limit)
            return query(sql,args,limit,label)
        self.db.query=bounded
        p=n.read_entity30_movements(self.db,scope(),page_limit=3)[0]
        self.assertEqual([m['movement_id'] for m in p['movements']],list(range(1,7)))
        self.assertTrue(p['complete_read'])
        self.assertFalse(p['has_more'])

    def test_failed_following_query_preserves_prefix_and_cursor(self):
        for i in range(1,8):self.db.movement(i)
        query=self.db.query
        def fail(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_movement_page' and args[-1]>0:
                raise RuntimeError('isolated read failure')
            return query(sql,args,limit,label)
        self.db.query=fail
        p=n.read_entity30_movements(self.db,scope(),page_limit=2)[0]
        self.assertEqual([m['movement_id'] for m in p['movements']],[1,2])
        self.assertFalse(p['complete_read'])
        self.assertTrue(p['has_more'])
        self.assertEqual(p['next_after_id'],2)
        self.assertEqual(p['reason'],'crm_movement_read_error')

    def test_analytical_prefix_is_rechecked_and_merged_not_just_displayed(self):
        for i in range(1,8):self.db.movement(i,qty='2')
        first=n.read_entity30_movements(self.db,scope(),page_limit=3,max_pages=1)[0]
        self.assertEqual(first['next_after_id'],3)
        prior={('2026-09-01','2026-09-30'):{'marker':first,'movements':first['movements'],'job_id':10}}
        self.db.con.execute("UPDATE app_entity_27 SET field_718='4' WHERE id=27")
        full=n.read_entity30_movements(self.db,scope(),page_limit=3,resume=prior)[0]
        self.assertTrue(full['complete_read'])
        self.assertEqual(full['resumed_verified_rows'],3)
        self.assertEqual(full['resume_job_id'],10)
        self.assertEqual([x['movement_id'] for x in full['movements']],list(range(1,8)))
        self.assertEqual(full['customer_issue_quantity'],'14')
        self.assertTrue(all(x['current_stock_by_warehouse']['ЮГ']=='4' for x in full['movements']))
        self.assertTrue(any(label=='crm_native_prefix_recheck' for _,_,label in self.db.log))

    def test_prefix_recheck_budget_failure_never_publishes_saved_rows(self):
        for i in range(1,7):self.db.movement(i)
        partial=n.read_entity30_movements(self.db,scope(),page_limit=3,max_pages=1)[0]
        prior={('2026-09-01','2026-09-30'):{'marker':partial,'movements':partial['movements'],'job_id':10}}
        original=self.db.query
        class BudgetFailure(RuntimeError):
            code='query_budget_exhausted'
        def exhausted(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_prefix_recheck':
                raise BudgetFailure()
            if label=='crm_native_movement_page':
                self.fail('must not restart within an exhausted session')
            return original(sql,args,limit,label)
        self.db.query=exhausted
        failed=n.read_entity30_movements(self.db,scope(),resume=prior)[0]
        self.assertEqual(failed['status'],'error')
        self.assertEqual(failed['reason'],'query_budget_exhausted')
        self.assertIn('saved_prefix_recheck_unavailable',failed['warnings'])
        self.assertFalse(failed['complete_read'])
        self.assertEqual(failed['movements'],[])
        self.assertIsNone(failed['customer_issue_quantity'])
        self.db.query=original
        full=n.read_entity30_movements(self.db,scope(),resume=prior)[0]
        self.assertTrue(full['complete_read'])
        self.assertEqual(full['resumed_verified_rows'],3)
        self.assertEqual(full['movement_count'],6)

    def test_changed_or_inserted_prefix_is_restarted(self):
        for i in (2,4,6,8):self.db.movement(i,qty='2')
        first=n.read_entity30_movements(self.db,scope(),page_limit=2,max_pages=1)[0]
        prior={('2026-09-01','2026-09-30'):{'marker':first,'movements':first['movements'],'job_id':10}}
        self.db.con.execute("UPDATE app_entity_30 SET field_265='8' WHERE id=2")
        changed=n.read_entity30_movements(self.db,scope(),resume=prior)[0]
        self.assertTrue(changed['complete_read'])
        self.assertEqual(changed['resumed_verified_rows'],0)
        self.assertEqual(changed['customer_issue_quantity'],'14')
        self.assertIn('saved_prefix_changed_restarted',changed['warnings'])
        self.db.con.execute("UPDATE app_entity_30 SET field_265='2' WHERE id=2")
        self.db.movement(3,qty='5')
        inserted=n.read_entity30_movements(self.db,scope(),resume=prior)[0]
        self.assertTrue(inserted['complete_read'])
        self.assertEqual(inserted['resumed_verified_rows'],0)
        self.assertEqual(inserted['customer_issue_quantity'],'13')

    def test_all_order_links(self):
        self.db.movement(1);self.db.link(1,7)
        self.db.con.execute('INSERT INTO app_related_items_30_36 VALUES (1,42)')
        self.db.con.execute('INSERT INTO app_related_items_30_37 VALUES (1,111)')
        m=n.read_entity30_movements(self.db,scope())[0]['movements'][0]
        self.assertEqual(m['invoice_ids'],['7']);self.assertEqual(m['order_ids'],['42'])
        self.assertEqual(m['order_line_ids'],['111'])
    def test_no_document_link_still_visible(self):
        other=SQLiteSession(documents=False);self.addCleanup(other.con.close)
        other.movement(1)
        self.assertEqual(n.read_entity30_movements(other,scope())[0]['movement_count'],1)
    def test_missing_native_source_is_technical_error(self):
        other=SQLiteSession(native=False);self.addCleanup(other.con.close)
        self.assertEqual(n.read_entity30_movements(other,scope())[0]['status'],'error')
    def test_unrecognized_native_code_kept(self):
        self.db.movement(1,phys='999',meaning='988')
        m=n.read_entity30_movements(self.db,scope())[0]['movements'][0]
        self.assertEqual(m['physical_type_code'],'999')
        self.assertEqual(m['movement_kind'],'other_native_operation')
    def test_date_uses_crm_timezone_without_verification_flag(self):
        self.db.movement(1,day='2026-09-02')
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['movements'][0]['movement_date'],'2026-09-02')
        self.assertEqual(p['movements'][0]['date_display'],'02.09.2026')
    def test_bad_scope_rejected(self):
        for s in [scope(warehouses=[]),scope(domain='direct'),scope('2026-08-01','2026-08-31')]:
            self.assertEqual(n.read_entity30_movements(self.db,s)[0]['status'],'denied')

if __name__=='__main__':unittest.main()