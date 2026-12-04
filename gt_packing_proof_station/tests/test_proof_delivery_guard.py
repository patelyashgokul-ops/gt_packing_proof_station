from unittest.mock import patch
from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .proof_common import ProofCase
from ..models.workflow import update
from ..models.foundation import fingerprint


@tagged('post_install', '-at_install', 'phase4')
class TestProofDeliveryGuard(ProofCase):
    def test_T23_populated_approval_and_photo_do_not_satisfy_backorder(self):
        from odoo.exceptions import AccessError
        self.move.product_uom_qty = 3
        self.session.with_user(self.manager).cancel_session('Preserve old revision before partial shipment setup')
        self.session = self.service.browse(self.service.start_packing(self.picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='Partial shipment parcel')
        self.box = self.session.parcel_ids
        self.scan()
        self.scan()
        self.session.review_items()
        self.measure(1.8)
        self.photo('other')
        exception = self.exception('weight_mismatch')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve',
            'Specific partial-shipment variance independently accepted', exception.input_fingerprint)
        self.session.complete_verification()
        action = self.picking.button_validate()
        self.env['stock.backorder.confirmation'].with_context(action['context']).create({}).process()
        original = self.session.shipment_snapshot_ids
        photo = self.box.evidence_ids
        self.assertEqual(original.approved_exception_count, 1)
        backorder = self.picking.backorder_ids
        backorder.move_ids.quantity = 1
        self.session = self.service.browse(self.service.start_packing(backorder.id, self.station.id)['id'])
        self.assertFalse(self.session.parcel_ids)
        self.assertFalse(self.session.exception_ids)
        with self.assertRaises(AccessError):
            self.session.exception_action(exception.id, 'approve', 'Cannot reuse original shipment approval', exception.input_fingerprint)
        with self.assertRaises(AccessError):
            photo.write({'session_id': self.session.id})
        self.session.parcel_action('create', reference='Backorder parcel')
        self.box = self.session.parcel_ids
        self.scan()
        self.session.review_items()
        self.assertIn('verification_error', self.session.complete_verification())
        self.measure(1.2)
        self.session.complete_verification()
        backorder.with_context(skip_backorder=True).button_validate()
        self.assertEqual(self.session.state, 'completed')
        self.assertFalse(self.session.shipment_snapshot_ids.content['exceptions'])
        self.assertFalse(self.session.shipment_snapshot_ids.content['evidence'])
        self.assertEqual(exception.state, 'approved')

    def setUp(self):
        super().setUp()
        self.release = patch.object(type(self.policy), '_enforcement_release_ready', return_value=True)
        self.release.start()
        self.addCleanup(self.release.stop)
        self.policy.write({'allow_weight_exception_approval': True})
        self.policy.write({'delivery_enforcement': True})
        update(self.session, {'policy_snapshot': self.policy._snapshot()})

    def force_verified_fixture(self):
        # Trusted corrupt fixture proves the stock boundary independently rejects missing proof.
        update(self.session, {'state': 'verified', 'final_fingerprint': fingerprint(self.session._verification_facts())})

    def test_T07_missing_weight_blocks(self):
        self.force_verified_fixture()
        with self.assertRaisesRegex(ValidationError, 'weight'):
            self.picking.with_context(skip_backorder=True).button_validate()

    def test_T09_specific_weight_approval(self):
        self.measure(1.8)
        exception = self.exception('weight_mismatch')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve', 'Independently checked contents; variance accepted', exception.input_fingerprint)
        self.session.complete_verification()
        self.assertEqual(self.session.state, 'verified')
        self.picking.with_context(skip_backorder=True).button_validate()
        snapshot = self.session.shipment_snapshot_ids
        self.assertEqual(snapshot.content['parcels'][0]['weight_result'], 'mismatch')
        self.assertEqual(snapshot.approved_exception_count, 1)
        from odoo.exceptions import AccessError
        with self.assertRaises(AccessError):
            exception.write({'resolution_reason': 'Rewrite completed approval'})


    def test_T10_invalidated_weight_approval(self):
        self.measure(1.8)
        exception = self.exception('weight_mismatch')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve', 'Specific variance independently accepted', exception.input_fingerprint)
        self.measure(1.7, reason='New measurement supersedes approved value')
        self.assertIn('approval_invalidated', self.session.audit_event_ids.mapped('event_type'))
        self.assertIn('weight_corrected', self.session.audit_event_ids.mapped('event_type'))
        correction = self.session.audit_event_ids.filtered(lambda e: e.event_type == 'weight_corrected')
        self.assertEqual(correction.previous_values['actual_weight_kg'], 1.8)
        self.assertEqual(correction.new_values['actual_weight_kg'], 1.7)
        self.force_verified_fixture()
        with self.assertRaises(ValidationError):
            self.picking.with_context(skip_backorder=True).button_validate()

    def test_T42_completed_weight_immutable(self):
        from odoo.exceptions import AccessError
        self.measure()
        self.session.complete_verification()
        self.picking.with_context(skip_backorder=True).button_validate()
        with self.assertRaises(AccessError):
            self.box.current_weight_id.write({'actual_weight_kg': 1})
        with self.assertRaises(ValidationError):
            self.session.record_weight(self.box.id, 1, reason='Try editing completed measurement')
