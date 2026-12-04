from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3')
class TestExceptionWorkflow(ProofCase):
    def test_hard_review_never_authorizes_override(self):
        self.session.resume_packing()
        self.session.correct_scan(self.box.allocation_ids[0].source_scan_id.id, 'Correct item requiring supervisor review')
        issue = self.session.exception_ids.filtered(lambda e: e.exception_type == 'missing_quantity' and e.state == 'open')
        self.session.exception_action(issue.id, 'request', 'Please review the missing item requirement')
        self.assertEqual(issue.state, 'under_review')
        self.assertIn(issue.id, self.session.evaluate_readiness()['open_exceptions'])
        self.station.authorized_user_ids = [(4, self.supervisor.id)]
        self.session.with_user(self.supervisor).exception_action(issue.id, 'return', 'Restore the required physical item')
        self.assertEqual(issue.state, 'open')
        with self.assertRaises(ValidationError):
            self.session.with_user(self.manager).exception_action(issue.id, 'approve',
                'Managers cannot waive shipment quantity', issue.input_fingerprint)
        self.assertEqual(issue.severity, 'blocking')
        self.assertFalse(self.session.evaluate_readiness()['ready'])
    def test_hard_fact_revisions_and_resolution(self):
        self.session.resume_packing()
        events = self.box.allocation_ids.source_scan_id
        self.session.correct_scan(events[0].id, 'Correct first accepted item')
        first = self.session.exception_ids.filtered(lambda e: e.exception_type == 'missing_quantity' and e.state == 'open')
        self.assertTrue(first.input_fingerprint)
        self.assertEqual(first.facts['requirements'][0]['actual'], 1)
        self.session.correct_scan(events[1].id, 'Correct second accepted item')
        second = self.session.exception_ids.filtered(lambda e: e.exception_type == 'missing_quantity' and e.state == 'open')
        self.assertEqual(first.state, 'superseded')
        self.assertNotEqual(first.input_fingerprint, second.input_fingerprint)
        self.assertEqual(second.facts['requirements'][0]['actual'], 0)
        self.session.evaluate_readiness()
        self.assertEqual(len(self.session.exception_ids.filtered(lambda e: e.exception_type == 'missing_quantity' and e.state == 'open')), 1)
        self.scan()
        self.scan()
        self.session.evaluate_readiness()
        self.assertEqual(second.state, 'resolved')
        self.assertEqual(first.facts['requirements'][0]['actual'], 1)
        self.assertTrue(self.session.review_items()['ok'])

    def test_stale_readiness_records_hard_facts(self):
        self.move.product_uom_qty = 3
        result = self.session.evaluate_readiness()
        self.assertTrue(result['stale_snapshot'])
        issue = self.session.exception_ids.filtered(lambda e: e.exception_type == 'delivery_changed' and e.state == 'open')
        self.assertTrue(issue.input_fingerprint)
        self.assertNotEqual(issue.facts['snapshot'], issue.facts['current_delivery'])
        self.assertEqual(issue.facts['expected_delivery'], self.session.delivery_snapshot)
        self.assertNotEqual(issue.facts['expected_delivery'], issue.facts['actual_delivery'])
        original = issue.id
        self.session.evaluate_readiness()
        self.assertEqual(self.session.exception_ids.filtered(lambda e: e.exception_type == 'delivery_changed' and e.state == 'open').id, original)

    def test_rejected_attempt_has_fingerprint(self):
        self.session.resume_packing()
        self.scan('P3-UNKNOWN-BARCODE')
        issue = self.session.exception_ids.filtered(lambda e: e.exception_type == 'unknown_barcode')
        self.assertEqual(issue.state, 'resolved')
        self.assertTrue(issue.input_fingerprint)
        self.assertTrue(issue.facts['attempt'])
        self.assertTrue(self.session.review_items()['ok'])
    def test_cancel_completes_review_activity(self):
        self.configure(allow_weight_exception_approval=True)
        self.measure(1)
        exception = self.exception('weight_mismatch')
        self.session.exception_action(exception.id, 'request', 'Request independent review')
        activity = exception.activity_id
        self.session.with_user(self.manager).cancel_session('Cancel this sample shipment packing')
        self.assertEqual(exception.state, 'superseded')
        self.assertTrue(activity.date_done)

    def test_review_activity_deduplication(self):
        self.configure(allow_weight_exception_approval=True)
        self.measure(1)
        exception = self.exception('weight_mismatch')
        self.session.exception_action(exception.id, 'request', 'Manager review requested')
        activity = exception.activity_id
        self.assertTrue(activity)
        self.assertEqual(activity.user_id, self.manager)
        self.session.exception_action(exception.id, 'request', 'Additional information supplied')
        self.assertEqual(exception.activity_id, activity)
        self.measure(2.2, reason='Correct manually entered measurement')
        self.assertEqual(exception.state, 'resolved')
        self.assertTrue(activity.date_done)
    def test_T48_T51_deduplication(self):
        self.measure(1)
        original = self.exception('weight_mismatch')
        for i in range(3):
            self.session.evaluate_readiness()
        self.assertEqual(self.exception('weight_mismatch'), original)

    def test_T49_missing_product(self):
        self.products[0].weight = 0
        self.session.with_user(self.manager).refresh_product_weights('Correct product weight data')
        exception = self.exception('missing_product_weight')
        self.assertEqual(exception.facts['missing_products'], self.products[0].ids)

    def test_T50_T52_missing_photo_resolved(self):
        self.configure(require_shipping_label_photo=True)
        exception = self.exception('missing_photo')
        self.assertEqual(exception.category, 'shipping_label')
        self.photo('shipping_label')
        self.assertEqual(exception.state, 'resolved')

    def test_request_return_reject_history(self):
        self.configure(allow_weight_exception_approval=True)
        self.measure(1)
        exception = self.exception('weight_mismatch')
        self.session.exception_action(exception.id, 'request', 'Please review damaged box')
        self.assertEqual(exception.state, 'under_review')
        self.session.with_user(self.manager).exception_action(exception.id, 'return', 'Please verify scale entry')
        self.assertEqual(exception.state, 'open')
        self.session.with_user(self.manager).exception_action(exception.id, 'reject', 'Correct measurement before shipment', exception.input_fingerprint)
        self.assertEqual(exception.state, 'rejected')
        self.assertEqual(len(exception.review_history), 3)
        with self.assertRaises(AccessError):
            exception.write({'state': 'approved', 'severity': 'warning'})
