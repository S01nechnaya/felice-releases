"""Tests for schema-only HUB 0.9.85 source discovery. No live database."""
import unittest
from unittest.mock import patch, Mock
from source_probe import parse_rows, identify, run_cli, SQL

EXAMPLE = '\n'.join([
    'hub_metrics_daily\tmetric_date\tdate\t123',
    'hub_metrics_daily\tscope_type\tvarchar\t123',
    'hub_metrics_daily\taccount_external_id\tvarchar\t123',
    'hub_yandex_search_query_daily\tquery_text\ttext\t99',
    'hub_sales_lines\tproduct_id\tvarchar\t1000',
    'hub_sales_lines\tquantity\tdecimal\t1000',
    'hub_sales_products\tstock_yug\tdecimal\t50',
    'hub_sales_products\tfree_raduga\tdecimal\t50',
    'inventory_history\tmovement_type\tvarchar\t75',
    'inventory_history\twarehouse_id\tint\t75',
    'hub_site_form_events\tevent_id\tvarchar\t45',
    'hub_site_form_events\tphone\tvarchar\t45',
    'hub_api_tokens\taccess_token\tvarchar\t20',
    'hub_users\tpassword_hash\tvarchar\t10',
])


class SourceProbeTests(unittest.TestCase):
    def test_only_metadata(self):
        self.assertIn('information_schema.COLUMNS', SQL)
        self.assertIn('information_schema.TABLES', SQL)
        self.assertNotIn('FROM hub_sales_lines', SQL)
        self.assertNotIn('UPDATE ', SQL)
        self.assertNotIn('DELETE ', SQL)

    def test_sanitized_schema(self):
        tables = parse_rows(EXAMPLE)
        self.assertNotIn('hub_api_tokens', tables)
        self.assertNotIn('hub_users', tables)
        self.assertNotIn('phone', tables['hub_site_form_events']['fields'])
        report = identify(tables)
        self.assertIn('hub_site_form_events', report['possible_contact_source_tables'])
        self.assertIn('inventory_history', report['possible_inventory_movement_tables'])
        self.assertIn('quantity', report['known_tables']['hub_sales_lines']['fields'])
        self.assertEqual(report['known_tables']['hub_metrics_daily']['estimated_rows'], 123)
        self.assertIn('scope_type', report['known_tables']['hub_metrics_daily']['fields'])

    def test_missing_is_unknown_not_zero(self):
        report = identify(parse_rows('unrelated_table\tid\tint\t10'))
        item = report['known_tables']['hub_metrics_daily']
        self.assertFalse(item['present'])
        self.assertIsNone(item['estimated_rows'])

    def test_no_rows_refused(self):
        with self.assertRaises(ValueError):
            parse_rows('')

    def test_invalid_metadata_refused(self):
        with self.assertRaises(ValueError):
            parse_rows('hub_sales_lines\tname\ttext\textra\tbad')
        with self.assertRaises(ValueError):
            parse_rows('hub_sales_lines;DROP\tname\ttext\t1')

    @patch('source_probe.subprocess.run')
    def test_sql_read_only_and_no_password_argument(self, run):
        run.return_value = Mock(
            returncode=0, stdout='hub_metrics_daily\tmetric_date\tdate\t1\n')
        run_cli('hub_test')
        argv = run.call_args.args[0]
        self.assertIn('--database=hub_test', argv)
        self.assertIn('--execute=' + SQL, argv)
        self.assertEqual(argv[0], 'mariadb')
        self.assertFalse(any('password=' in v for v in argv))

    @patch('source_probe.subprocess.run')
    def test_client_error_is_not_leaked(self, run):
        run.return_value = Mock(returncode=1, stdout='', stderr='secret connection')
        with self.assertRaisesRegex(RuntimeError, 'read-only metadata query failed'):
            run_cli('hub_test')

    def test_cli_rejects_invalid_database_and_command(self):
        with self.assertRaises(ValueError):
            run_cli('hub; DROP TABLE hub_sources')
        with self.assertRaises(ValueError):
            run_cli('hub', binary='sh')


if __name__ == '__main__':
    unittest.main()
