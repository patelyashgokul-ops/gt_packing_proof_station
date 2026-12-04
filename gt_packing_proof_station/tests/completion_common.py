from unittest.mock import patch
import uuid
from odoo.exceptions import ValidationError
from .workflow_common import WorkflowCase
from ..models.workflow import update


class CompletionCase(WorkflowCase):
    def setUp(self):
        super().setUp()
        # Isolate fixture availability; a separate case checks actual released activation.
        self.release = patch.object(type(self.policy), '_enforcement_release_ready', return_value=True)
        self.release.start()
        self.addCleanup(self.release.stop)
        self.policy.write({'delivery_enforcement': True})
        update(self.session, {'policy_snapshot': self.policy._snapshot()})

    def verify(self):
        for line in self.session.line_ids:
            for index in range(int(line.expected_qty - line.verified_qty)):
                self.scan(line.product_id.barcode, lot_code=line.lot_id.name or '')
        self.assertTrue(self.session.review_items()['ok'])
        result = self.session.complete_verification()
        self.assertNotIn('verification_error', result)
        self.assertEqual(self.session.state, 'verified')

    def complete(self):
        self.picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(self.picking.state, 'done')
        return self.env['gt.packing.shipment.snapshot'].search([('picking_id', '=', self.picking.id)])

    def new_delivery(self, operation=None, demand=2, actual=2):
        operation = operation or self.operation
        picking = self.env['stock.picking'].create({'picking_type_id': operation.id,
            'name': 'P4-TEST/' + uuid.uuid4().hex,
            'location_id': operation.default_location_src_id.id,
            'location_dest_id': operation.default_location_dest_id.id})
        move = self.env['stock.move'].create({'product_id': self.products[0].id,
            'product_uom_qty': demand, 'uom_id': self.products[0].uom_id.id,
            'picking_id': picking.id, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        move.quantity = actual
        return picking, move
