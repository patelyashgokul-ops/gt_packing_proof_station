from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestBackorderIntegration(CompletionCase):
    def test_cancel_backorder_choice(self):
        self.move.product_uom_qty = 3
        self.session.with_user(self.manager).supersede_session('Demand revised before packing')
        self.session = self.service.browse(self.service.start_packing(self.picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='Partial parcel')
        self.box = self.session.parcel_ids[0]
        self.verify()
        action = self.picking.button_validate()
        wizard = self.env['stock.backorder.confirmation'].with_context(action['context']).create({})
        wizard.process_cancel_backorder()
        self.assertEqual(self.session.state, 'completed')
        self.assertFalse(self.picking.backorder_ids)
        self.assertEqual(sum(p['shipped_qty'] for p in self.session.shipment_snapshot_ids.content['products']), 2)

    def test_T17_wizard_not_completion(self):
        self.move.product_uom_qty = 3
        # Changed demand precedes the revision; use a new session as standard workflow requires.
        self.session.with_user(self.manager).supersede_session('Demand revised before packing')
        data = self.service.start_packing(self.picking.id, self.station.id)
        self.session = self.service.browse(data['id'])
        self.session.parcel_action('create', reference='Partial parcel')
        self.box = self.session.parcel_ids[0]
        self.verify()
        action = self.picking.button_validate()
        self.assertEqual(action['res_model'], 'stock.backorder.confirmation')
        self.assertEqual(self.session.state, 'verified')
        self.assertFalse(self.session.shipment_snapshot_ids)
        # Closing the wizard executes no completion and creates no snapshot.
        self.assertNotEqual(self.picking.state, 'done')
        wizard = self.env['stock.backorder.confirmation'].with_context(action['context']).create({})
        wizard.process()
        self.assertEqual(self.session.state, 'completed')
        backorder = self.picking.backorder_ids
        self.assertEqual(len(backorder), 1)
        self.assertFalse(backorder.packing_session_ids)
        backorder.move_ids.quantity = 1
        with self.assertRaises(ValidationError):
            backorder.with_context(skip_backorder=True).button_validate()
