from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .workflow_common import WorkflowCase


@tagged('post_install', '-at_install')
class TestScanCorrections(WorkflowCase):
    def test_T25_reverse(self):
        result = self.scan()
        self.session.correct_scan(result['event_ids'][0], 'Mistaken scan')
        self.assertEqual(self.session.line_ids.verified_qty, 0)

    def test_T26_duplicate_reversal(self):
        result = self.scan()
        self.session.correct_scan(result['event_ids'][0], 'Mistaken scan')
        with self.assertRaises(ValidationError):
            self.session.correct_scan(result['event_ids'][0], 'Twice')

    def test_T27_transfer(self):
        result = self.scan()
        self.session.parcel_action('create', reference='Destination')
        destination = self.session.parcel_ids[-1]
        self.session.correct_scan(result['event_ids'][0], 'Wrong box', destination.id)
        self.assertEqual(self.session.line_ids.verified_qty, 1)
        self.assertEqual(sum(self.box.allocation_ids.mapped('quantity')), 0)
        self.assertEqual(sum(destination.allocation_ids.mapped('quantity')), 1)

    def test_T28_original_preserved(self):
        result = self.scan()
        event = self.env['gt.packing.scan'].browse(result['event_ids'][0])
        before = event.read(['quantity', 'barcode', 'operator_id', 'scanned_at', 'result'])[0]
        self.session.correct_scan(event.id, 'Mistaken scan')
        self.assertEqual(before, event.read(['quantity', 'barcode', 'operator_id', 'scanned_at', 'result'])[0])
        self.assertEqual(self.env['gt.packing.scan'].search_count([('reversed_event_id', '=', event.id)]), 1)

    def test_reason_and_rejected(self):
        result = self.scan('UNKNOWN')
        with self.assertRaises(ValidationError):
            self.session.correct_scan(result['event_ids'][0], 'Rejected scan')
        result = self.scan()
        with self.assertRaises(ValidationError):
            self.session.correct_scan(result['event_ids'][0], '')

    def test_serial_transfer_and_rescan(self):
        self.tracked(self.products[3], self.serial)
        result = self.scan(self.products[3].barcode, lot_code=self.serial.name)
        self.session.parcel_action('create', reference='New serial box')
        self.session.correct_scan(result['event_ids'][0], 'Wrong parcel', self.session.parcel_ids[-1].id)
        self.assertEqual(self.scan(self.products[3].barcode, lot_code=self.serial.name)['code'], 'duplicate_serial')
