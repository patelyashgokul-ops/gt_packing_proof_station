from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3')
class TestWeightCalculation(ProofCase):
    def test_T01_T02_T03_product_tare_total(self):
        self.measure()
        weight = self.box.current_weight_id
        self.assertEqual(weight.product_weight_kg, 2)
        self.assertEqual(weight.tare_weight_kg, .2)
        self.assertEqual(weight.expected_weight_kg, 2.2)
        self.assertTrue(self.session.line_ids.weight_known)
        self.assertEqual(self.session.line_ids.unit_weight_snapshot, 1)

    def test_T04_quantity_conversion(self):
        unit = self.products[0].uom_id
        dozen = self.env['uom.uom'].create({'name': 'P3 dozen', 'relative_uom_id': unit.id, 'relative_factor': 12})
        snapshot = self.session._product_weight(self.products[0], dozen)
        self.assertEqual(snapshot['quantity_factor'], 12)

    def test_actual_uom_and_fractional_allocations(self):
        import uuid
        self.policy.allow_quantity_entry = True
        unit = self.env.ref('uom.product_uom_unit')
        kg = self.env.ref('uom.product_uom_kgm')
        dozen = self.env['uom.uom'].create({'name': 'P3 shipment dozen', 'relative_uom_id': unit.id, 'relative_factor': 12})
        for product_unit, shipment_unit, shipment_qty, scanned_qty, expected_product in (
                (unit, dozen, 1, 12, 6), (kg, kg, 1.5, 1.5, .75)):
            product = self.env['product.product'].create({'name': 'P3 measured product', 'barcode': uuid.uuid4().hex,
                'uom_id': product_unit.id, 'weight': .5})
            picking = self.picking.copy({'move_ids': []})
            move = self.env['stock.move'].create({'product_id': product.id, 'product_uom_qty': shipment_qty,
                'uom_id': shipment_unit.id, 'picking_id': picking.id, 'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id})
            picking.action_confirm()
            move.quantity = shipment_qty
            data = self.service.start_packing(picking.id, self.station.id)
            session = self.service.browse(data['id'])
            session.parcel_action('create', reference='Normalized quantity parcel')
            parcel = session.parcel_ids
            result = session.process_barcode(parcel.id, product.barcode, str(uuid.uuid4()), quantity=scanned_qty)
            self.assertTrue(result['accepted'])
            self.assertTrue(session.review_items()['ok'])
            session.record_weight(parcel.id, expected_product + .2)
            self.assertEqual(parcel.current_weight_id.product_weight_kg, expected_product)
            self.assertEqual(parcel.current_weight_id.outcome, 'passed')

    def test_T05_grams(self):
        self.measure(2200, 'g')
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, 2.2)

    def test_T06_pounds(self):
        self.measure(1, 'lb')
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, .45359237)

    def test_source_pounds_match_manual_at_zero_tolerance(self):
        self.env['ir.config_parameter'].sudo().set_str('product.weight_in_lbs', '1')
        self.configure(weight_tolerance_percent=0)
        manager = self.session.with_user(self.manager)
        manager.refresh_product_weights('Normalize configured pound source weights exactly')
        manager.set_tare(self.box.id, 0, 'Use tare-free pound conversion fixture')
        self.measure(2, 'lb')
        self.assertEqual(self.session.line_ids.weight_snapshot['unit_kg'], .45359237)
        self.assertEqual(self.box.current_weight_id.expected_weight_kg, .90718474)
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, .90718474)
        self.assertEqual(self.box.current_weight_id.outcome, 'passed')

    def test_T07_T08_missing_weight(self):
        self.products[0].weight = 0
        self.session.with_user(self.manager).refresh_product_weights('Correct missing source weight')
        self.measure()
        self.assertEqual(self.box.current_weight_id.outcome, 'missing')
        self.assertTrue(self.exception('missing_product_weight'))
        self.assertFalse(self.session.evaluate_readiness()['ready'])

    def test_T09_negative_source(self):
        self.products[0].weight = -1
        with self.assertRaises(ValidationError):
            self.session.with_user(self.manager).refresh_product_weights('Reject invalid product weight')

    def test_T21_independent_parcels(self):
        self.session.resume_packing()
        self.session.parcel_action('create', reference='Second box')
        second = self.session.parcel_ids[-1]
        event = self.box.allocation_ids[0].source_scan_id
        self.session.correct_scan(event.id, 'Transfer one item', second.id)
        self.session.record_weight(self.box.id, 1.2)
        self.session.record_weight(second.id, 1.2)
        self.assertEqual(self.box.current_weight_id.product_weight_kg, 1)
        self.assertEqual(second.current_weight_id.product_weight_kg, 1)

    def test_T22_T23_reversal_invalidates(self):
        self.measure()
        self.session.resume_packing()
        self.session.correct_scan(self.box.allocation_ids[0].source_scan_id.id, 'Reverse item allocation')
        self.assertFalse(self.session._weight_current(self.box))
        self.assertEqual(self.session._totals(self.box)[0], 1)
        self.assertFalse(self.session.evaluate_readiness()['ready'])

    def test_T24_tare_invalidates(self):
        self.measure()
        with self.assertRaises(ValidationError):
            self.session.with_user(self.manager).set_tare(self.box.id, True, 'Reject boolean tare input')
        self.session.with_user(self.manager).set_tare(self.box.id, .3, 'Use corrected box tare')
        self.assertFalse(self.session._weight_current(self.box))
        self.assertEqual(self.box.tare_history[-1]['old'], .2)

    def test_T25_measurement_history(self):
        self.measure()
        original = self.box.current_weight_id
        with self.assertRaises(ValidationError):
            self.measure(2.19)
        with self.assertRaises(ValidationError):
            self.measure(2.19, reason=False)
        self.measure(2.19, reason='Correct transcription error')
        self.assertEqual(self.box.current_weight_id.superseded_id, original)
        self.assertEqual(original.actual_weight_kg, 2.2)

    def test_precision_survives_recalculation(self):
        self.configure(weight_tolerance_mode='absolute', weight_tolerance_kg=.05)
        self.measure(2.1499999999)
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, 2.1499999999)
        self.assertEqual(self.box.current_weight_id.outcome, 'mismatch')
        self.session.recalculate_weight(self.box.id)
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, 2.1499999999)
        self.assertEqual(self.box.current_weight_id.outcome, 'mismatch')

    def test_T26_snapshot_preserved(self):
        self.measure()
        self.products[0].weight = 9
        self.session.recalculate_weight(self.box.id)
        self.assertEqual(self.box.current_weight_id.product_weight_kg, 2)
        self.session.with_user(self.manager).refresh_product_weights('Refresh corrected product master')
        self.assertFalse(self.session._weight_current(self.box))
        self.assertEqual(self.session.line_ids.weight_snapshot_history[0]['snapshot']['unit_kg'], 1)

    def test_weight_result_forgery(self):
        from odoo.exceptions import AccessError
        with self.assertRaises(AccessError):
            self.env['gt.packing.weight'].with_user(self.operator).create({'outcome': 'passed'})
        self.measure()
        for values in ({'outcome': 'passed'}, {'applied_tolerance': 100}, {'measured_by': self.manager.id}):
            with self.assertRaises(AccessError):
                self.box.current_weight_id.with_user(self.operator).write(values)
        with self.assertRaises(AccessError):
            self.box.current_weight_id.with_user(self.manager).unlink()

    def test_cross_company_weight_read(self):
        from odoo.exceptions import AccessError
        self.measure()
        self.operator.company_ids = [(4, self.company2.id)]
        with self.assertRaises(AccessError):
            self.box.current_weight_id.with_user(self.operator).with_context(
                allowed_company_ids=self.company2.ids).read(['actual_weight_kg', 'input_snapshot'])
