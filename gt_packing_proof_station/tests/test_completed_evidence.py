from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestCompletedEvidence(CompletionCase):
    def test_T67_return_preserves_original_snapshot(self):
        self.verify()
        snapshot = self.complete()
        original = snapshot.content_fingerprint
        returned = self.picking._create_return()
        self.assertEqual(returned.return_id, self.picking)
        self.assertEqual(returned.picking_type_id.code, 'incoming')
        returned.action_confirm()
        returned.move_ids.quantity = 1
        returned.with_context(skip_backorder=True).button_validate()
        self.assertEqual(returned.state, 'done')
        self.assertEqual(snapshot.content_fingerprint, original)
        self.assertEqual(self.session.state, 'completed')

    def test_T40_completed_cannot_reopen(self):
        self.verify()
        self.complete()
        with self.assertRaises(ValidationError):
            self.session.with_user(self.manager).reopen_verification('Try reopening completed evidence')

    def test_T41_completed_allocations_immutable(self):
        self.verify()
        self.complete()
        with self.assertRaises(AccessError):
            self.box.allocation_ids.write({'quantity': 0})
        with self.assertRaises(AccessError):
            self.session.write({'state': 'verified'})

    def test_T66_cancel_preserves_history(self):
        self.scan()
        self.picking.action_cancel()
        self.assertEqual(self.session.state, 'cancelled')
        self.assertTrue(self.session.audit_event_ids)
        self.assertTrue(self.env['gt.packing.scan'].search_count([('session_id', '=', self.session.id)]))
