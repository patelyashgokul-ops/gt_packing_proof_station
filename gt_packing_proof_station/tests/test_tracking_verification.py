from odoo.tests import tagged
from .workflow_common import WorkflowCase


@tagged('post_install', '-at_install')
class TestTrackingVerification(WorkflowCase):
    def test_T16_lot(self):
        self.tracked(self.products[2], self.lot)
        self.assertTrue(self.scan(self.products[2].barcode, lot_code=self.lot.name)['accepted'])

    def test_T17_wrong_lot(self):
        self.tracked(self.products[2], self.lot)
        self.assertEqual(self.scan(self.products[2].barcode, lot_code='OTHER')['code'], 'lot_mismatch')

    def test_T18_serial(self):
        self.tracked(self.products[3], self.serial)
        self.assertTrue(self.scan(self.products[3].barcode, lot_code=self.serial.name)['accepted'])

    def test_T19_duplicate_serial(self):
        self.tracked(self.products[3], self.serial)
        self.scan(self.products[3].barcode, lot_code=self.serial.name)
        self.assertEqual(self.scan(self.products[3].barcode, lot_code=self.serial.name)['code'], 'duplicate_serial')

    def test_T20_cross_parcel_serial(self):
        self.tracked(self.products[3], self.serial)
        self.scan(self.products[3].barcode, lot_code=self.serial.name)
        self.session.parcel_action('create', reference='Second serial box')
        self.assertEqual(self.scan(self.products[3].barcode, lot_code=self.serial.name,
            parcel_id=self.session.parcel_ids[-1].id)['code'], 'duplicate_serial')

    def test_T21_generic_serial_scan(self):
        self.tracked(self.products[3], self.serial)
        self.assertEqual(self.scan(self.products[3].barcode)['code'], 'serial_mismatch')

    def test_T33_assignment_change(self):
        move = self.tracked(self.products[2], self.lot)
        other = self.lot.copy({'name': 'OTHER-LOT'})
        move.move_line_ids.lot_id = other
        self.assertEqual(self.scan(self.products[2].barcode, lot_code=self.lot.name)['code'], 'delivery_changed')
