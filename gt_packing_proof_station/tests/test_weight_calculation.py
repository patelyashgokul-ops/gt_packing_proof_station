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

    def test_T04_quantity_conversion(self):
        unit = self.products[0].uom_id
        dozen = self.env['uom.uom'].create({'name': 'P3 dozen', 'relative_uom_id': unit.id, 'relative_factor': 12})
        snapshot = self.session._product_weight(self.products[0], dozen)
        self.assertEqual(snapshot['quantity_factor'], 12)

    def test_T05_grams(self):
        self.measure(2200, 'g')
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, 2.2)

    def test_T06_pounds(self):
        self.measure(1, 'lb')
        self.assertEqual(self.box.current_weight_id.actual_weight_kg, .45359237)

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
        self.session.with_user(self.manager).set_tare(self.box.id, .3, 'Use corrected box tare')
        self.assertFalse(self.session._weight_current(self.box))
        self.assertEqual(self.box.tare_history[-1]['old'], .2)

    def test_T25_measurement_history(self):
        self.measure()
        original = self.box.current_weight_id
        with self.assertRaises(ValidationError):
            self.measure(2.19)
        self.measure(2.19, reason='Correct transcription error')
        self.assertEqual(self.box.current_weight_id.superseded_id, original)
        self.assertEqual(original.actual_weight_kg, 2.2)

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
