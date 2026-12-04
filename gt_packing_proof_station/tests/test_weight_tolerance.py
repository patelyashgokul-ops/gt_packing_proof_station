from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .proof_common import ProofCase
from ..models.verification import evaluate


@tagged('post_install', '-at_install', 'phase3')
class TestWeightTolerance(ProofCase):
    def test_T10_T11_invalid_measurements(self):
        for value in (-1, 0, float('inf'), float('nan'), 'bad', True, '1e-400', '1e309', 1e308):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.measure(value)
        self.assertFalse(self.box.current_weight_id)

    def test_T12_unrecorded(self):
        self.assertFalse(self.box.actual_weight_recorded)
        self.assertIsNone(self.session.station_state()['parcels'][0]['actual'])

    def test_T13_T14_T15_percentage(self):
        self.assertEqual(evaluate(1.5, 1.49, 'percentage', 5)['outcome'], 'passed')
        self.assertEqual(evaluate(1.5, 1.35, 'percentage', 5)['outcome'], 'mismatch')
        self.assertEqual(evaluate(1.5, 1.425, 'percentage', 5)['outcome'], 'passed')
        self.assertEqual(evaluate(1.5, 1.4249999999, 'percentage', 5)['outcome'], 'mismatch')

    def test_T16_T17_T18_absolute(self):
        self.assertEqual(evaluate(1.5, 1.49, 'absolute', .05)['outcome'], 'passed')
        self.assertEqual(evaluate(1.5, 1.35, 'absolute', .05)['outcome'], 'mismatch')
        self.assertEqual(evaluate(1.5, 1.45, 'absolute', .05)['outcome'], 'passed')
        self.assertEqual(evaluate(1.5, 1.4499999999, 'absolute', .05)['outcome'], 'mismatch')

    def test_T19_zero_expected(self):
        result = evaluate(0, 1, 'percentage', 5)
        self.assertEqual(result['outcome'], 'mismatch')
        self.assertEqual(result['variance_percent'], 0)

    def test_T20_signed_difference(self):
        self.assertEqual(evaluate(1.5, 1.35, 'percentage', 5)['difference_kg'], -.15)
        self.assertEqual(evaluate(1.5, 1.65, 'percentage', 5)['difference_kg'], .15)
