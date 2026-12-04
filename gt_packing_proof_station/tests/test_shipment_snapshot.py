from odoo.tests import tagged
from odoo.exceptions import AccessError
from .completion_common import CompletionCase
from ..models.foundation import fingerprint


@tagged('post_install', '-at_install', 'phase4')
class TestShipmentSnapshot(CompletionCase):
    def test_T38_preserves_master_values(self):
        self.verify()
        snapshot = self.complete()
        original = snapshot.content
        self.products[0].write({'name': 'Renamed after shipment', 'weight': 123})
        self.assertEqual(snapshot.content, original)
        self.assertEqual(fingerprint(snapshot.content), snapshot.content_fingerprint)
        self.assertNotEqual(snapshot.content['products'][0]['name'], self.products[0].display_name)

    def test_T46_immutable_snapshot(self):
        self.verify()
        snapshot = self.complete()
        with self.assertRaises(AccessError):
            snapshot.write({'content_fingerprint': 'forged'})
        with self.assertRaises(AccessError):
            snapshot.unlink()
        with self.assertRaises(AccessError):
            self.env['gt.packing.shipment.snapshot'].create({'name': 'Forged'})
