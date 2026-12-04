from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestIdentityDeliveryGuard(CompletionCase):
    def substitute(self, product, lot):
        move = self.tracked(product, lot)
        self.picking = move.picking_id
        self.verify()
        substitute = self.env['stock.lot'].create({'name': 'UNVERIFIED-SUBSTITUTE',
            'product_id': product.id, 'company_id': self.company.id})
        move.move_line_ids.lot_id = substitute
        with self.assertRaises(ValidationError):
            self.picking.with_context(skip_backorder=True).button_validate()
        self.assertNotEqual(self.picking.state, 'done')
        self.assertFalse(self.session.shipment_snapshot_ids)

    def test_T26_lot_substitution(self):
        self.substitute(self.products[2], self.lot)

    def test_T27_serial_substitution(self):
        self.substitute(self.products[3], self.serial)

    def test_T25_product_substitution(self):
        self.verify()
        from odoo.exceptions import UserError
        # Installed Odoo rejects changing an assigned detail's product before our guard.
        with self.assertRaises(UserError):
            self.move.move_line_ids.product_id = self.products[1]
        self.assertNotEqual(self.picking.state, 'done')
