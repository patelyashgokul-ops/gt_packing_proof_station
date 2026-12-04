from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3')
class TestExceptionWorkflow(ProofCase):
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
