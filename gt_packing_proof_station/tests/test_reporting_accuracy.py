from odoo.tests import tagged
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestReportingAccuracy(DashboardCase):
    def test_T28_historical_weight_uses_snapshot(self):
        self.verify()
        snapshot = self.complete()
        original = snapshot.content_fingerprint
        self.products[0].weight = 15
        self.assertEqual(snapshot.content_fingerprint, original)
        self.assertEqual(snapshot.weight_required, 0)

    def test_T33_optional_photos_excluded(self):
        self.verify()
        snapshot = self.complete()
        self.assertEqual(snapshot.required_categories, 0)
        self.assertEqual(snapshot.collected_categories, 0)
        self.assertIsNone(self.data()['evidence_percent'])

    def test_T38_T39_group_measures(self):
        self.verify()
        snapshot = self.complete()
        domain = [('id', '=', snapshot.id)]
        rows = snapshot._read_group(domain, ['station_id'], ['__count', 'parcel_count:sum', 'clean_shipment:sum'])
        self.assertEqual(rows[0][1:], (1, snapshot.parcel_count, 1))
        row = self.data()['performance'][0]
        self.assertEqual(row['shipments'], 1)
        self.assertTrue(row['insufficient'])

    def test_trend_zero_filled_and_shipment_distinct(self):
        self.verify()
        self.complete()
        rows = self.data(period='last7')['trend']['rows']
        self.assertEqual(len(rows), 7)
        self.assertEqual(sum(r['shipments'] for r in rows), 1)
        self.assertEqual(sum(r['parcels'] for r in rows), 1)

    def test_rejected_scan_trend_is_event_count(self):
        self.scan('UNKNOWN1')
        self.scan('UNKNOWN2')
        self.assertEqual(sum(r['rejected'] for r in self.data()['trend']['rows']), 2)

