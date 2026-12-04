from unittest.mock import patch
from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestStockCompletion(CompletionCase):
    def test_T16_native_stock_failure(self):
        self.verify()
        with patch.object(type(self.move), '_check_quantity', side_effect=ValidationError('Native stock rule rejected completion')):
            with self.assertRaisesRegex(ValidationError, 'Native stock rule'):
                self.picking.with_context(skip_backorder=True).button_validate()
        self.env.invalidate_all()
        self.assertNotEqual(self.picking.state, 'done')
        self.assertEqual(self.session.state, 'verified')
        self.assertFalse(self.session.shipment_snapshot_ids)

    def test_T72_direct_move_completion_blocked(self):
        self.move.picked = True
        with self.assertRaises(ValidationError):
            self.move._action_done()

    def test_T72_direct_move_completion_valid(self):
        self.verify()
        self.move.picked = True
        self.move._action_done()
        self.assertEqual(self.session.state, 'completed')
        self.assertEqual(len(self.session.shipment_snapshot_ids), 1)

    def test_T72_direct_state_write(self):
        with self.assertRaises(AccessError):
            self.move.write({'state': 'done'})
        with self.assertRaises(AccessError):
            self.picking.write({'state': 'done'})

    def test_direct_detail_completion(self):
        with self.assertRaises(AccessError):
            self.move.move_line_ids._action_done()

    def test_T74_context_bypass(self):
        with self.assertRaises(ValidationError):
            self.picking.with_context(skip_packing=True, skip_packing_guard=True,
                packing_verified=True, skip_sanity_check=True, skip_backorder=True)._action_done()

    def test_T15_duplicate_validation(self):
        self.verify()
        self.complete()
        self.picking.button_validate()
        self.assertEqual(len(self.session.shipment_snapshot_ids), 1)

    def test_T37_snapshot_failure_rolls_back_stock(self):
        self.verify()
        before = self.picking.state
        with patch.object(type(self.session), '_finalize_shipment', side_effect=ValidationError('Injected finalization failure')):
            with self.assertRaisesRegex(ValidationError, 'Injected'):
                self.picking.with_context(skip_backorder=True).button_validate()
        self.env.invalidate_all()
        self.assertEqual(self.picking.state, before)
        self.assertEqual(self.session.state, 'verified')
        self.assertFalse(self.session.shipment_snapshot_ids)
