from odoo.exceptions import ValidationError, AccessError
from odoo.tests import tagged
from .workflow_common import WorkflowCase


@tagged('post_install', '-at_install')
class TestSessionWorkflow(WorkflowCase):
    def test_T01_authorized_search(self):
        found = self.service.delivery_search(self.station.id, self.picking.name)
        self.assertEqual([x['id'] for x in found], self.picking.ids)

    def test_T02_ineligible(self):
        self.picking.picking_type_id = self.warehouse.in_type_id
        with self.assertRaises(ValidationError):
            self.service.start_packing(self.picking.id, self.station.id)

    def test_T03_resume(self):
        self.assertEqual(self.service.start_packing(self.picking.id, self.station.id)['id'], self.session.id)

    def test_T04_snapshot(self):
        self.assertEqual(self.session.line_ids.expected_qty, 2)
        self.assertEqual(self.session.line_ids.stock_move_line_id, self.move.move_line_ids)
        self.assertEqual(self.session.operator_id, self.operator)
        self.assertTrue(self.session.workflow_history)
        self.assertFalse(self.session.delivery_changed)

    def test_T29_missing_review(self):
        self.assertFalse(self.session.review_items()['ok'])
        self.assertEqual(self.session.state, 'packing')

    def test_T30_correct_review(self):
        self.scan(); self.scan()
        self.assertTrue(self.session.review_items()['ok'])
        self.assertEqual(self.session.state, 'review')

    def test_T31_hard_failures_manager(self):
        self.assertFalse(self.session.with_user(self.manager).review_items()['ok'])

    def test_T32_quantity_change(self):
        self.move.product_uom_qty = 3
        self.assertEqual(self.scan()['code'], 'delivery_changed')

    def test_T34_stale_scan(self):
        self.move.quantity = 1
        self.assertFalse(self.scan()['accepted'])
        self.assertFalse(self.session.line_ids.verified_qty)

    def test_T35_revision(self):
        self.scan()
        original = self.session
        self.move.product_uom_qty = 3
        data = self.session.with_user(self.manager).supersede_session('Demand changed')
        revision = self.service.browse(data['id'])
        self.assertEqual(revision.previous_session_id, original)
        self.assertEqual(original.state, 'superseded')
        self.assertEqual(original.line_ids.verified_qty, 1)
        self.assertEqual(revision.line_ids.verified_qty, 0)

    def test_T45_partial(self):
        self.move.product_uom_qty = 10
        data = self.session.with_user(self.manager).supersede_session('Partial shipment')
        self.assertEqual(self.service.browse(data['id']).line_ids.expected_qty, 2)

    def test_T48_cancelled_scan(self):
        self.session.with_user(self.manager).cancel_session('Cancelled by warehouse')
        with self.assertRaises(ValidationError):
            self.scan()

    def test_T50_resume_invalidates_review(self):
        self.scan(); self.scan()
        self.session.review_items()
        with self.assertRaises(ValidationError):
            self.scan()
        self.session.resume_packing()
        self.assertFalse(self.session.item_reviewed_at)
        self.assertEqual(self.session.state, 'packing')

    def test_unassigned_and_archived_station(self):
        self.station.active = False
        with self.assertRaises(AccessError):
            self.service.start_packing(self.picking.id, self.station.id)

    def test_picked_subset_defines_partial_shipment(self):
        picking = self.picking.copy({'move_ids': []})
        move = self.env['stock.move'].create({'product_id': self.products[0].id, 'product_uom_qty': 2,
            'uom_id': self.products[0].uom_id.id, 'picking_id': picking.id,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        move.quantity = 2
        move.move_line_ids.quantity = 1
        self.env['stock.move.line'].create({'move_id': move.id, 'picking_id': picking.id,
            'product_id': self.products[0].id, 'uom_id': move.uom_id.id, 'quantity': 1,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        move.move_line_ids[0].picked = True
        data = self.service.start_packing(picking.id, self.station.id)
        record = self.service.browse(data['id'])
        self.assertTrue(move.picked)
        self.assertEqual(record.line_ids.expected_qty, 1)
        self.assertEqual(record.line_ids.stock_move_line_id, move.move_line_ids[0])

    def test_stock_detail_replacement_preserves_snapshot(self):
        original_detail = self.move.move_line_ids.id
        self.move.quantity = 1
        self.assertEqual(self.session.line_ids.stock_detail_snapshot_id, original_detail)
        self.assertEqual(self.scan()['code'], 'delivery_changed')
