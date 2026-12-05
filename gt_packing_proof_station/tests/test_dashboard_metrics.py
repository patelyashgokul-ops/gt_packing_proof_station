from odoo.tests import tagged
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestDashboardMetrics(DashboardCase):
    def test_performance_drilldown_uses_both_historical_group_keys(self):
        self.verify()
        self.complete()
        row = self.dashboard_data()['performance'][0]
        self.assertEqual(row['key'], '%s:%s' % (self.warehouse.id, self.station.id))
        action = row['action']
        if action['type'] == 'ir.actions.client':
            action = self.dashboard.get_drilldown(action['params']['filters'], action['params']['path'])
        self.assertIn(('warehouse_id', '=', self.warehouse.id), [tuple(x) for x in action['domain']])
        self.assertIn(('station_id', '=', self.station.id), [tuple(x) for x in action['domain']])

    def test_T01_pending_delivery(self):
        before = self.metric('pending')['value']
        self.new_delivery()
        self.assertEqual(self.metric('pending')['value'], before + 1)
        self.assert_drilldown('pending')

    def test_T02_active(self):
        self.assertEqual(self.metric('packing')['value'], 1)
        self.assert_drilldown('packing')

    def test_T03_review(self):
        self.scan()
        self.scan()
        self.session.review_items()
        self.assertEqual(self.metric('review')['value'], 1)
        self.assertEqual(self.metric('packing')['value'], 0)

    def test_T04_verified_excludes_completed(self):
        self.verify()
        self.assertEqual(self.metric('verified')['value'], 1)
        self.complete()
        self.assertEqual(self.metric('verified')['value'], 0)
        self.assertEqual(self.metric('completed')['value'], 1)

    def test_T05_T06_T27_shipment_count(self):
        self.session.parcel_action('create', reference='Second parcel')
        self.verify()
        snapshot = self.complete()
        self.assertEqual(self.metric('completed')['value'], 1)
        self.assert_drilldown('completed')
        self.assertEqual(snapshot.parcel_count, 2)
        self.assertEqual(self.dashboard_data()['recent'][0]['parcels'], 1)

    def test_T07_open_exceptions(self):
        self.session.review_items()
        self.assert_drilldown('exceptions')
        self.assertGreater(self.metric('exceptions')['value'], 0)

    def test_T11_empty_denominators(self):
        for key in ('accuracy', 'exception_rate', 'duration'):
            self.assertIsNone(self.metric(key)['value'])

    def test_T12_correction_reduces_accuracy(self):
        self.scan('UNRECOGNIZED')
        self.verify()
        self.complete()
        self.assertEqual(self.metric('accuracy')['value'], 0)

    def test_T13_clean_exception_rate(self):
        self.verify()
        self.complete()
        self.assertEqual(self.metric('accuracy')['value'], 100)
        self.assertEqual(self.metric('exception_rate')['value'], 0)

    def test_T14_elapsed_duration(self):
        self.verify()
        self.complete()
        expected = (self.session.verified_at-self.session.started_at).total_seconds()/60
        self.assertAlmostEqual(self.metric('duration')['value'], expected)

    def test_T15_invalid_duration(self):
        from ..models.dashboard import elapsed_minutes
        for payload in ({}, {'started_at': 'bad', 'verified_at': 'bad'},
                        {'started_at': '2026-01-02 00:00:00', 'verified_at': '2026-01-01 00:00:00'}):
            self.assertIsNone(elapsed_minutes(payload))

    def test_T26_all_count_drilldowns(self):
        for key in ('pending', 'packing', 'review', 'verified', 'completed', 'exceptions', 'approvals', 'weight', 'evidence'):
            self.assert_drilldown(key)

    def test_T43_T44_action_counts_are_current(self):
        self.verify()
        data = self.dashboard_data()
        labels = [r['label'] for r in data['actions']]
        self.assertEqual(len(labels), len(set(labels)))
        self.assertTrue(any(r['label'] == 'Verified Shipments' and r['count'] == 1 for r in data['actions']))

    def test_stale_snapshot_action(self):
        self.move.quantity = 1
        actions = self.dashboard_data()['actions']
        self.assertTrue(any(r['label'] == 'Stale delivery snapshots' and r['count'] == 1 for r in actions))

    def test_superseded_revision_does_not_hide_correction(self):
        self.scan('WRONG-REVISION-BARCODE')
        prior = self.session
        state = prior.with_user(self.manager).create_packing_revision('Test preserve rejected attempt in earlier packing revision')
        self.session = self.service.browse(state['id'])
        self.session.parcel_action('create', reference='Current revision parcel')
        self.box = self.session.parcel_ids
        self.verify()
        self.complete()
        self.assertEqual(self.metric('completed')['value'], 1)
        self.assertEqual(self.metric('accuracy')['value'], 0)

    def test_T48_no_image_payload(self):
        import json
        payload = json.dumps(self.dashboard_data())
        for field in ('thumbnail', 'access_token', 'image_1920', 'attachment_id', 'datas'):
            self.assertNotIn('"'+field+'"', payload)

