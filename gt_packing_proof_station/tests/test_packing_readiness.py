from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3')
class TestPackingReadiness(ProofCase):
    def test_T66_photos_block(self):
        self.configure(require_open_box_photo=True)
        self.measure()
        result = self.session.complete_verification()
        self.assertEqual(result['state'], 'review')
        self.assertTrue(result['verification_error'])

    def test_T67_unmeasured_blocks(self):
        self.assertFalse(self.session.evaluate_readiness()['ready'])

    def test_T69_T83_verified_without_stock_completion(self):
        self.measure()
        self.assertTrue(self.session.evaluate_readiness()['ready'])
        self.session.complete_verification()
        self.assertEqual(self.session.state, 'verified')
        self.assertTrue(self.session.verified_at)
        self.assertTrue(self.session.final_fingerprint)
        self.assertNotEqual(self.picking.state, 'done')
        self.assertFalse(self.session.completed_at)

    def test_T70_forged_state(self):
        with self.assertRaises(AccessError):
            self.session.write({'state': 'verified'})

    def test_T71_reopen_invalidates_final(self):
        self.measure()
        self.session.complete_verification()
        original_fingerprint = self.session.final_fingerprint
        self.session.with_user(self.manager).reopen_verification('Correct parcel after final review')
        self.assertEqual(self.session.state, 'review')
        self.assertFalse(self.session.final_fingerprint)
        self.assertFalse(self.session.verified_at)
        self.assertEqual(self.session.workflow_history[-1]['action'], 'reopen_verification')
        self.measure(2.19, reason='Correct manual scale transcription')
        self.session.complete_verification()
        self.assertNotEqual(self.session.final_fingerprint, original_fingerprint)
        verified_events = [event for event in self.session.workflow_history if event['action'] == 'verified']
        self.assertEqual(verified_events[0]['details']['fingerprint'], original_fingerprint)

    def test_T72_verified_immutable(self):
        self.measure()
        self.session.complete_verification()
        with self.assertRaises(ValidationError):
            self.measure(2.1, reason='Attempt silent correction')
        with self.assertRaises(ValidationError):
            self.photo()
        with self.assertRaises(AccessError):
            self.box.write({'packaging_weight_kg': .3})

    def test_T73_policy_snapshot(self):
        old = self.session.policy_snapshot
        self.policy.write({'weight_tolerance_percent': 99, 'require_open_box_photo': True})
        self.assertEqual(self.session.policy_snapshot, old)
        self.assertEqual(self.session.policy_snapshot['weight_tolerance_percent'], 5)
