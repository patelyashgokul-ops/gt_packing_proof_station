from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .proof_common import ProofCase
from ..models.workflow import update


@tagged('post_install', '-at_install', 'phase3')
class TestExceptionApproval(ProofCase):
    def mismatch(self):
        self.configure(allow_weight_exception_approval=True)
        self.measure(1)
        return self.exception('weight_mismatch')

    def approve(self, exception):
        self.session.with_user(self.manager).exception_action(exception.id, 'approve', 'Rechecked contents; authorize variance', exception.input_fingerprint)

    def test_T53_T54_role_boundary(self):
        exception = self.mismatch()
        self.station.authorized_user_ids = [(4, self.supervisor.id)]
        for user in (self.operator, self.supervisor):
            with self.assertRaises(AccessError):
                self.session.with_user(user).exception_action(exception.id, 'approve', 'Unauthorized decision reason')

    def test_T55_T68_current_approval(self):
        exception = self.mismatch()
        self.approve(exception)
        self.assertEqual(exception.state, 'approved')
        self.assertTrue(self.session.evaluate_readiness()['ready'])
        self.assertEqual(self.session.station_state()['parcels'][0]['weight_status'], 'exception_approved')
        self.assertEqual(self.box.current_weight_id.outcome, 'mismatch')

    def test_T56_policy_prohibition(self):
        self.measure(1)
        exception = self.exception('weight_mismatch')
        with self.assertRaises(ValidationError):
            self.approve(exception)

    def test_T57_T58_hard_cannot_approve(self):
        self.session.resume_packing()
        self.session.correct_scan(self.box.allocation_ids[0].source_scan_id.id, 'Correct wrong allocation')
        self.assertFalse(self.session.review_items()['ok'])
        hard = self.session.exception_ids.filtered(lambda e: e.exception_type == 'missing_quantity')
        with self.assertRaises(ValidationError):
            self.approve(hard)
        self.session._exception('serial_mismatch', 'Serial identity failure', persistent=True)
        serial = self.session.exception_ids.filtered(lambda e: e.exception_type == 'serial_mismatch')
        with self.assertRaises(ValidationError):
            self.approve(serial)

    def test_T59_reason(self):
        exception = self.mismatch()
        for reason in (' ', False, None, 12345, {}):
            with self.subTest(reason=reason), self.assertRaises(ValidationError):
                self.session.with_user(self.manager).exception_action(exception.id, 'approve', reason,
                                                                      exception.input_fingerprint)

    def test_T60_self_approval(self):
        exception = self.mismatch()
        self.session.with_user(self.manager).record_weight(self.box.id, 1.1, 'kg', 'Manager reweighs this box')
        current = self.exception('weight_mismatch')
        with self.assertRaises(AccessError):
            self.approve(current)

    def test_T61_measurement_invalidates(self):
        exception = self.mismatch()
        self.approve(exception)
        self.measure(1.1, reason='Operator corrects measured value')
        self.assertEqual(exception.state, 'superseded')
        self.assertTrue(exception.approval_snapshot)
        with self.assertRaises(ValidationError):
            self.approve(exception)

    def test_T62_content_invalidates(self):
        exception = self.mismatch()
        self.approve(exception)
        self.session.resume_packing()
        self.session.correct_scan(self.box.allocation_ids[0].source_scan_id.id, 'Correct parcel allocation')
        self.assertIn(exception.state, ('superseded', 'resolved'))
        self.assertFalse(self.session.evaluate_readiness()['ready'])

    def test_T63_photo_invalidates_relevant_approval(self):
        self.configure(require_open_box_photo=True, require_shipping_label_photo=True, allow_missing_photo_exception_approval=True)
        self.measure()
        self.photo()
        missing = self.exception('missing_photo')
        self.approve(missing)
        original = self.box.evidence_ids
        self.photo(color='blue', replace_id=original.id, reason='Replace unclear image')
        self.assertEqual(missing.state, 'superseded')
        self.assertFalse(self.session.evaluate_readiness()['ready'])

    def test_T64_parcel_scope(self):
        exception = self.mismatch()
        self.approve(exception)
        self.session.resume_packing()
        self.session.parcel_action('create', reference='Another parcel')
        other = self.session.parcel_ids[-1]
        self.session.correct_scan(self.box.allocation_ids[0].source_scan_id.id, 'Transfer item to parcel', other.id)
        self.session.review_items()
        self.session.record_weight(other.id, .5)
        self.assertFalse(self.session.evaluate_readiness()['ready'])
        self.assertNotEqual(self.exception('weight_mismatch')[-1].parcel_id.id, False)

    def test_T65_revision_scope(self):
        exception = self.mismatch()
        self.approve(exception)
        self.move.product_uom_qty = 3
        data = self.session.with_user(self.manager).supersede_session('Revise changed shipment requirements')
        revised = self.service.browse(data['id'])
        self.assertEqual(revised.revision, 2)
        self.assertEqual(exception.state, 'superseded')
        self.assertFalse(revised.exception_ids.filtered(lambda e: e.state == 'approved'))
        self.assertFalse(revised.evaluate_readiness()['ready'])

    def test_T76_idempotent_approval(self):
        exception = self.mismatch()
        self.approve(exception)
        self.approve(exception)
        self.assertEqual(len(exception.review_history), 1)

    def test_missing_weight_approval_keeps_measurement_required(self):
        self.configure(allow_missing_weight_exception_approval=True, prohibit_self_approval=False)
        self.products[0].weight = 0
        self.session.with_user(self.manager).refresh_product_weights('Review missing source weight explicitly')
        original = self.exception('missing_product_weight')
        self.approve(original)
        self.assertFalse(self.session.evaluate_readiness()['ready'])
        self.measure()
        self.assertEqual(original.state, 'superseded')
        current = self.exception('missing_product_weight')
        self.approve(current)
        self.assertEqual(self.box.current_weight_id.outcome, 'missing')
        self.assertTrue(self.session.evaluate_readiness()['ready'])
        self.assertEqual(current.approval_snapshot['facts']['missing_products'], self.products[0].ids)

    def test_missing_photo_approval_keeps_category_missing(self):
        self.configure(require_open_box_photo=True, require_shipping_label_photo=True,
                       allow_missing_photo_exception_approval=True)
        self.measure()
        self.photo('open_box')
        missing = self.exception('missing_photo')
        self.assertEqual(missing.category, 'shipping_label')
        self.approve(missing)
        self.assertTrue(self.session.evaluate_readiness()['ready'])
        self.assertFalse(self.box.evidence_ids.filtered(lambda e: e.evidence_type == 'shipping_label'))
        self.session.complete_verification()
        self.assertEqual(self.session.state, 'verified')
        self.assertNotEqual(self.picking.state, 'done')
