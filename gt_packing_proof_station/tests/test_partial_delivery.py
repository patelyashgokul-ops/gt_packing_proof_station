from odoo.tests import tagged
from .completion_common import CompletionCase
from ..models.workflow import update
from ..models.foundation import fingerprint


@tagged('post_install', '-at_install', 'phase4')
class TestPartialDelivery(CompletionCase):
    def test_T19_actual_partial_quantities(self):
        # 10 demand / 6 current shipment; requirement is six, never ten.
        picking, move = self.new_delivery(demand=10, actual=6)
        data = self.service.start_packing(picking.id, self.station.id)
        self.session = self.service.browse(data['id'])
        self.session.parcel_action('create', reference='First shipment')
        self.box = self.session.parcel_ids[0]
        self.assertEqual(sum(self.session.line_ids.mapped('expected_qty')), 6)
        self.verify()
        self.picking = picking
        snapshot = self.complete()
        self.assertEqual(sum(p['shipped_qty'] for p in snapshot.content['products']), 6)
        self.assertEqual(sum(picking.backorder_ids.move_ids.mapped('product_uom_qty')), 4)
        self.assertTrue(picking.backorder_ids._packing_required())
        self.assertFalse(picking.backorder_ids.packing_session_ids)

    def test_T24_changed_actual_quantity(self):
        self.verify()
        self.move.quantity = 1
        from odoo.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.picking.with_context(skip_backorder=True).button_validate()
