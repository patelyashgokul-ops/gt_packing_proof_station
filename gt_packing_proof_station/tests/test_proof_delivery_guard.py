from unittest.mock import patch
from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .proof_common import ProofCase
from ..models.workflow import update
from ..models.foundation import fingerprint


@tagged('post_install', '-at_install', 'phase4')
class TestProofDeliveryGuard(ProofCase):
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
