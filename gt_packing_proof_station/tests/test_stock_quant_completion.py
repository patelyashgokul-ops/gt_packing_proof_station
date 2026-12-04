"""Real tracked inventory ledger, partial shipment and its independent backorder."""
import base64
import json
from pathlib import Path
import uuid
from odoo.tests import tagged
from .completion_common import CompletionCase
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase4', 'phase4_quant')
class TestTrackedStockCompletion(CompletionCase):
    def test_partial_and_backorder_update_native_quants(self):
        product = self.env['product.product'].create({'name': 'Product A',
            'barcode': 'P4-QUANT-' + uuid.uuid4().hex, 'is_storable': True, 'weight': 1})
        self.env['stock.quant']._update_available_quantity(product, self.warehouse.lot_stock_id, 10)
        picking = self.env['stock.picking'].create({'picking_type_id': self.operation.id,
            'location_id': self.warehouse.lot_stock_id.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id})
        move = self.env['stock.move'].create({'picking_id': picking.id, 'product_id': product.id,
            'uom_id': product.uom_id.id, 'product_uom_qty': 10,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        picking.action_assign()
        move.quantity = 6
        self.session = self.service.browse(self.service.start_packing(picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='First six units')
        self.box = self.session.parcel_ids
        for index in range(6):
            self.scan(product.barcode)
        self.assertTrue(self.session.review_items()['ok'])
        self.session.upload_photo(self.box.id, 'other', base64.b64encode(ProofCase.image()).decode(),
            'GENERATED-sample.png', 'image/png', notes='Generated test fixture')
        self.session.complete_verification()
        self.assertEqual(self.session.state, 'verified')
        action = picking.with_user(self.operator).button_validate()
        self.assertEqual(action['res_model'], 'stock.backorder.confirmation')
        self.assertEqual(self.session.state, 'verified')
        self.env['stock.backorder.confirmation'].with_user(self.operator).with_context(action['context']).create({}).process()
        first = self.session.shipment_snapshot_ids
        self.assertEqual(picking.state, 'done')
        self.assertEqual(sum(p['shipped_qty'] for p in first.content['products']), 6)
        backorder = picking.backorder_ids
        self.assertEqual(len(backorder), 1)
        self.assertEqual(backorder.move_ids.product_uom_qty, 4)
        self.assertFalse(backorder.packing_session_ids)

        def quantity(location):
            return sum(self.env['stock.quant'].search([('product_id', '=', product.id), ('location_id', '=', location.id)]).mapped('quantity'))

        self.assertEqual(quantity(picking.location_id), 4)
        self.assertEqual(quantity(picking.location_dest_id), 6)
        self.session = self.service.browse(self.service.start_packing(backorder.id, self.station.id)['id'])
        self.assertFalse(self.session.parcel_ids)
        self.assertFalse(self.session.exception_ids)
        self.assertEqual(sum(self.session.line_ids.mapped('expected_qty')), 4)
        self.session.parcel_action('create', reference='Remaining four units')
        self.box = self.session.parcel_ids
        self.verify()
        backorder.with_user(self.operator).with_context(skip_backorder=True).button_validate()
        second = self.session.shipment_snapshot_ids
        self.assertEqual(backorder.state, 'done')
        self.assertEqual(sum(p['shipped_qty'] for p in second.content['products']), 4)
        self.assertEqual(len(first.content['evidence']), 1)
        self.assertFalse(second.content['evidence'])
        self.assertNotEqual(first.session_id, second.session_id)
        self.assertEqual(quantity(picking.location_id), 0)
        self.assertEqual(quantity(picking.location_dest_id), 10)
        (Path(__file__).resolve().parents[1] / '.test/p4-quant-results.json').write_text(json.dumps({
            'product': 'Product A', 'is_storable': product.is_storable,
            'demand': 10, 'first_shipment': 6, 'backorder_shipment': 4,
            'warehouse_final_quantity': quantity(picking.location_id),
            'customer_final_quantity': quantity(picking.location_dest_id),
            'snapshots': (first | second).ids, 'separate_evidence': True}, indent=2))
