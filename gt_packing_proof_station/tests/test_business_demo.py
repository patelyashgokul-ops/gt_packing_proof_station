import json
import logging
import time
import uuid
from odoo.tests import tagged
from .workflow_common import WorkflowCase

_logger = logging.getLogger(__name__)


@tagged('post_install', '-at_install')
class TestBusinessDemo(WorkflowCase):
    def test_required_demonstration(self):
        self.session.with_user(self.manager).cancel_session('Prepare reproducible demonstration')
        # Isolated company keeps the required reference reproducible after committed race fixtures
        # have advanced the main warehouse's ordinary delivery sequence.
        self.operator.company_ids = [(4, self.company2.id)]
        self.service = self.service.with_context(allowed_company_ids=[self.company.id, self.company2.id])
        self.station = self.env['gt.packing.station'].create({'name': 'Demonstration station', 'code': 'DEMO52',
            'company_id': self.company2.id, 'warehouse_id': self.warehouse2.id,
            'authorized_user_ids': [(6, 0, self.operator.ids)],
            'operation_type_ids': [(6, 0, self.warehouse2.out_type_id.ids)]})
        self.picking = self.env['stock.picking'].create({'name': 'WH/OUT/00052', 'company_id': self.company2.id,
            'picking_type_id': self.warehouse2.out_type_id.id, 'location_id': self.warehouse2.lot_stock_id.id,
            'location_dest_id': self.env.ref('stock.stock_location_customers').id})
        self.move = self.env['stock.move'].create({'product_id': self.products[0].id, 'product_uom_qty': 1,
            'company_id': self.company2.id,
            'uom_id': self.products[0].uom_id.id, 'picking_id': self.picking.id,
            'location_id': self.picking.location_id.id, 'location_dest_id': self.picking.location_dest_id.id})
        self.picking.action_confirm()
        self.picking.partner_id = self.env['res.partner'].create({'name': 'Global Electronics'})
        self.products[0].name = 'Wireless Headphones'
        self.products[1].name = 'Charging Cable'
        bank = self.env['product.product'].create({'name': 'Power Bank', 'barcode': 'PPS-DEMO-BANK'})
        self.move.product_uom_qty = 1
        self.move.quantity = 1
        for product, quantity in [(self.products[1], 2), (bank, 1)]:
            move = self.env['stock.move'].create({'product_id': product.id, 'product_uom_qty': quantity,
                'company_id': self.company2.id,
                'uom_id': product.uom_id.id, 'picking_id': self.picking.id,
                'location_id': self.picking.location_id.id, 'location_dest_id': self.picking.location_dest_id.id})
            move._action_confirm()
            move.quantity = quantity
        if hasattr(self, '_configure_demo_policy'):
            self._configure_demo_policy(bank)
        self.session = self.service.browse(self.service.start_packing(self.picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='Parcel 1')
        self.box = self.session.parcel_ids[0]
        trace = []
        for barcode in [self.products[0].barcode, self.products[1].barcode, self.products[1].barcode,
                        self.products[2].barcode, self.products[1].barcode]:
            trace.append(self.scan(barcode))
        self.assertEqual([r['code'] for r in trace], ['accepted', 'accepted', 'accepted', 'wrong_product', 'excess_quantity'])
        missing = self.session.review_items()
        self.assertFalse(missing['ok'])
        self.assertIn('Power Bank', missing['message'])
        self.session.parcel_action('create', reference='Parcel 2')
        key = str(uuid.uuid4())
        accepted = self.scan(bank.barcode, request_uuid=key, parcel_id=self.session.parcel_ids[-1].id)
        self.assertEqual(accepted, self.scan(bank.barcode, request_uuid=key, parcel_id=self.session.parcel_ids[-1].id))
        self.assertEqual(self.session.line_ids.filtered(lambda l: l.product_id == bank).verified_qty, 1)
        self.assertTrue(self.session.review_items()['ok'])
        state = self.session.station_state()
        self.assertEqual(len(state['parcels']), 2)
        self.assertEqual(len(state['history']), 6)
        _logger.info('P2 BUSINESS DEMONSTRATION: %s', json.dumps({'delivery': state['delivery'],
            'customer': state['customer'], 'attempts': trace, 'missing_review': missing,
            'retry_result': accepted, 'parcels': state['parcels'], 'state': state['state'], 'events': len(state['history'])}))

    def test_T54_100_lines(self):
        picking = self.picking.copy({'move_ids': []})
        products = self.env['product.product'].create([{'name': 'Performance %03d' % i,
            'barcode': 'PERF-' + uuid.uuid4().hex} for i in range(100)])
        moves = self.env['stock.move'].create([{'product_id': product.id, 'product_uom_qty': 1,
            'uom_id': product.uom_id.id, 'picking_id': picking.id,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id} for product in products])
        picking.action_confirm()
        moves.write({'quantity': 1})
        queries = self.cr.sql_log_count
        before = time.perf_counter()
        data = self.service.start_packing(picking.id, self.station.id)
        start_seconds = time.perf_counter() - before
        session = self.service.browse(data['id'])
        self.assertEqual(len(session.line_ids), 100)
        session.parcel_action('create', reference='Performance box')
        before = time.perf_counter()
        for product in products:
            result = session.process_barcode(session.parcel_ids.id, product.barcode, str(uuid.uuid4()))
            self.assertTrue(result['accepted'])
        scan_seconds = time.perf_counter() - before
        before = time.perf_counter()
        self.assertTrue(session.review_items()['ok'])
        review_seconds = time.perf_counter() - before
        _logger.info('P2 PERFORMANCE: %s', json.dumps({'lines': 100, 'start_seconds': start_seconds,
            '100_scan_seconds': scan_seconds, 'mean_scan_ms': scan_seconds * 10,
            'review_seconds': review_seconds, 'total_queries': self.cr.sql_log_count - queries}))
