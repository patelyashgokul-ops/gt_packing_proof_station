from datetime import datetime
from odoo.tests import tagged
from odoo.exceptions import ValidationError, AccessError
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestReportingFilters(DashboardCase):
    def test_T16_custom_boundaries(self):
        result = self.dashboard.with_context(tz='UTC')._filters({'period': 'custom', 'date_from': '2026-01-01', 'date_to': '2026-01-01'})
        # Boundaries intentionally use the authenticated user's timezone, never arbitrary client tz.
        self.assertEqual(result[-2].isoformat(), '2026-01-01')
        self.assertEqual(result[-1].isoformat(), '2026-01-01')

    def test_T17_timezone_boundaries(self):
        self.manager.tz = 'Asia/Kolkata'
        result = self.dashboard._filters({'period': 'custom', 'date_from': '2026-01-01', 'date_to': '2026-01-01'})
        self.assertEqual(result[3], ('2025-12-31 18:30:00', '2026-01-01 18:30:00'))

    def test_dst_boundary(self):
        self.manager.tz = 'America/New_York'
        result = self.dashboard._filters({'period': 'custom', 'date_from': '2026-03-08', 'date_to': '2026-03-08'})
        self.assertEqual(result[3], ('2026-03-08 05:00:00', '2026-03-09 04:00:00'))

    def test_T18_warehouse(self):
        self.assertEqual(self.metric('packing', warehouse_id=self.warehouse.id)['value'], 1)

    def test_T19_station(self):
        self.assertEqual(self.metric('packing', station_id=self.station.id)['value'], 1)

    def test_T20_operator(self):
        self.assertEqual(self.metric('packing', operator_id=self.operator.id)['value'], 1)
        self.assertEqual(self.metric('pending', operator_id=self.operator.id)['value'], 0)

    def test_T21_company(self):
        options = self.dashboard.filter_options(self.filters)
        self.assertEqual([c['id'] for c in options['companies']], self.manager.company_ids.ids)
        self.assertTrue(all(self.env['gt.packing.station'].browse(s['id']).company_id == self.company for s in options['stations']))

    def test_invalid_range(self):
        for start, end in [('2026-12-04', '2026-12-03'), ('2020-01-01', '2026-12-03'), ('bad', '2026-12-03')]:
            with self.assertRaises(ValidationError):
                self.dashboard_data(period='custom', date_from=start, date_to=end)

    def test_live_queues_ignore_historical_dates(self):
        self.assertEqual(self.metric('packing', period='custom', date_from='2000-01-01', date_to='2000-01-02')['value'], 1)
        self.assertEqual(self.metric('completed', period='custom', date_from='2000-01-01', date_to='2000-01-02')['value'], 0)

    def test_archived_station_remains_selectable_for_history(self):
        self.verify()
        self.complete()
        self.station.active = False
        self.assertEqual(self.metric('completed')['value'], 1)
        options = self.dashboard.filter_options(self.filters)['stations']
        self.assertTrue(any(row['id'] == self.station.id and 'Archived' in row['name'] for row in options))

    def test_archived_warehouse_does_not_erase_historical_totals(self):
        self.verify()
        self.complete()
        self.warehouse.active = False
        self.assertEqual(self.metric('completed')['value'], 1)
        self.assert_drilldown('completed')

