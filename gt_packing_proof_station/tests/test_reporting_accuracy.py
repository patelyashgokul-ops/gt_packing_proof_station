from odoo.tests import tagged
from .dashboard_common import DashboardCase
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase5')
class TestReportingAccuracy(DashboardCase):
    def test_reporting_identifiers_are_not_additive_measures(self):
        model = self.env['gt.packing.shipment.snapshot']
        for name in ('session_revision', 'snapshot_version', 'analytics_version', 'elapsed_minutes', 'parcel_count'):
            self.assertIsNone(model._fields[name].aggregator, name)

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
        self.assertIsNone(self.dashboard_data()['evidence_percent'])

    def test_T38_T39_group_measures(self):
        self.verify()
        snapshot = self.complete()
        domain = [('id', '=', snapshot.id)]
        rows = snapshot._read_group(domain, ['station_id'], ['__count', 'parcel_count:sum', 'clean_shipment:sum'])
        self.assertEqual(rows[0][1:], (1, snapshot.parcel_count, 1))
        row = self.dashboard_data()['performance'][0]
        self.assertEqual(row['shipments'], 1)
        self.assertTrue(row['insufficient'])

    def test_trend_zero_filled_and_shipment_distinct(self):
        self.verify()
        self.complete()
        rows = self.dashboard_data(period='last7')['trend']['rows']
        self.assertEqual(len(rows), 7)
        self.assertEqual(sum(r['shipments'] for r in rows), 1)
        self.assertEqual(sum(r['parcels'] for r in rows), 1)

    def test_rejected_scan_trend_is_event_count(self):
        self.scan('UNKNOWN1')
        self.scan('UNKNOWN2')
        self.assertEqual(sum(r['rejected'] for r in self.dashboard_data()['trend']['rows']), 2)

    def test_historical_warehouse_is_captured(self):
        filters = {'company_id': self.company.id, 'warehouse_id': self.warehouse.id, 'period': 'today'}
        baseline = self.dashboard.get_dashboard(filters)
        count = next(k['value'] for k in baseline['kpis'] if k['key'] == 'completed')
        parcels = sum(row['parcels'] for row in baseline['trend']['rows'])
        self.verify()
        snapshot = self.complete()
        other = self.env['stock.warehouse'].create({'name': 'New station location', 'code': 'P5HIS', 'company_id': self.company.id})
        self.station.write({'warehouse_id': other.id, 'operation_type_ids': [(6, 0, other.out_type_id.ids)]})
        self.assertEqual(snapshot.warehouse_id, self.warehouse)
        result = self.dashboard.get_dashboard(filters)
        self.assertEqual(next(k['value'] for k in result['kpis'] if k['key'] == 'completed'), count + 1)
        self.assertEqual(sum(row['parcels'] for row in result['trend']['rows']), parcels + 1)


@tagged('post_install', '-at_install', 'phase5')
class TestDashboardProof(ProofCase):
    def dashboard_data(self):
        return self.env['gt.packing.dashboard'].with_user(self.manager).get_dashboard({'station_id': self.station.id, 'period': 'today'})

    def metric(self, key):
        return next(k['value'] for k in self.dashboard_data()['kpis'] if k['key'] == key)

    def count(self, section, key):
        return next(r['count'] for r in self.dashboard_data()[section] if r['key'] == key)

    def test_T08_eligible_review_only(self):
        self.configure(allow_weight_exception_approval=True)
        self.measure(1)
        exception = self.exception('weight_mismatch')
        self.assertEqual(self.metric('approvals'), 0)
        exception.request_review('Please review independently counted parcel contents')
        self.assertEqual(self.metric('approvals'), 1)

    def test_T09_superseded_mismatch(self):
        self.measure(1)
        self.assertEqual(self.metric('weight'), 1)
        self.measure(2.2, reason='Corrected actual measurement after reweighing')
        self.assertEqual(self.metric('weight'), 0)
        self.assertEqual(self.count('weight', 'passed'), 1)

    def test_T10_required_missing_photo(self):
        self.configure(require_open_box_photo=True)
        self.assertEqual(self.metric('evidence'), 1)
        self.photo()
        self.assertEqual(self.metric('evidence'), 0)

    def test_T30_approved_weight_not_passed(self):
        self.configure(allow_weight_exception_approval=True)
        self.measure(1)
        exception = self.exception('weight_mismatch')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve', 'Contents rechecked independently; approve measured variance', exception.input_fingerprint)
        self.assertEqual(self.count('weight', 'passed'), 0)
        self.assertEqual(self.count('weight', 'exception'), 1)
        self.assertEqual(self.metric('weight'), 0)

    def test_T29_missing_product_weight(self):
        self.products[0].weight = 0
        self.session.with_user(self.manager).refresh_product_weights('Test authorized refresh of unknown product weight')
        self.measure(1)
        self.assertEqual(self.box.current_weight_id.outcome, 'missing')
        self.assertEqual(self.count('weight', 'missing_product_weight'), 1)
        self.assertEqual(self.count('weight', 'passed'), 0)

    def test_T31_approved_omission_not_upload(self):
        self.configure(require_open_box_photo=True, allow_missing_photo_exception_approval=True)
        exception = self.exception('missing_photo')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve', 'Independent review authorizes this specific missing photograph', exception.input_fingerprint)
        self.assertEqual(self.count('photo', 'approved'), 1)
        self.assertEqual(self.metric('evidence'), 1)
        self.assertEqual(self.dashboard_data()['evidence_percent'], 0)

    def test_T32_T33_replaced_and_optional_photos(self):
        self.configure(require_open_box_photo=True)
        self.photo()
        old = self.box.evidence_ids.filtered('active')
        self.photo(color='blue', replace_id=old.id, reason='Replace blurred sample photo')
        self.photo(category='damage')
        data = self.dashboard_data()
        self.assertEqual(data['required_categories'], 1)
        self.assertEqual(data['collected_categories'], 1)
        self.assertEqual(data['evidence_percent'], 100)

    def test_T34_each_parcel_independent(self):
        self.configure(require_open_box_photo=True)
        self.photo()
        self.session.resume_packing()
        self.session.parcel_action('create', reference='Second evidence parcel')
        other = self.session.parcel_ids - self.box
        event = self.box.allocation_ids[0].source_scan_id
        self.session.correct_scan(event.id, 'Move one item to second parcel', other.id)
        self.assertEqual(self.metric('evidence'), 1)
        data = self.dashboard_data()
        self.assertEqual(data['required_categories'], 2)
        self.assertEqual(data['evidence_percent'], 50)

