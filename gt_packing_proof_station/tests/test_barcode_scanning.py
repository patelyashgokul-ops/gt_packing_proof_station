import uuid
from odoo.exceptions import ValidationError, AccessError
from odoo.tests import tagged
from .workflow_common import WorkflowCase


@tagged('post_install', '-at_install')
class TestBarcodeScanning(WorkflowCase):
    def test_T05_valid(self):
        self.assertTrue(self.scan()['accepted'])
        self.assertEqual(self.session.line_ids.verified_qty, 1)

    def test_T06_unknown(self):
        self.assertEqual(self.scan('UNKNOWN')['code'], 'unknown_barcode')
        self.assertEqual(self.session.line_ids.verified_qty, 0)

    def test_T07_wrong(self):
        self.assertEqual(self.scan(self.products[1].barcode)['code'], 'wrong_product')

    def test_T08_excess(self):
        self.scan(); self.scan()
        self.assertEqual(self.scan()['code'], 'excess_quantity')
        self.assertEqual(self.session.line_ids.verified_qty, 2)

    def test_T09_repeated(self):
        self.scan(); self.scan()
        self.assertEqual(self.session.line_ids.verified_qty, 2)

    def test_T10_idempotent(self):
        key = str(uuid.uuid4())
        a = self.scan(request_uuid=key)
        self.assertEqual(a, self.scan(request_uuid=key))
        self.assertEqual(self.session.line_ids.verified_qty, 1)

    def test_T11_payload_reuse(self):
        key = str(uuid.uuid4())
        self.scan(request_uuid=key)
        with self.assertRaises(ValidationError):
            self.scan(request_uuid=key, quantity=2)

    def test_T22_uom_conversion(self):
        self.policy.allow_quantity_entry = True
        # Policy snapshots are immutable; start a new session with new policy.
        self.session.with_user(self.manager).cancel_session('New quantity policy')
        self.move.product_uom_qty = 24
        self.move.quantity = 24
        self.session = self.service.browse(self.service.start_packing(self.picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='Dozen box')
        self.box = self.session.parcel_ids[0]
        self.assertTrue(self.scan(quantity=1, uom_id=self.env.ref('uom.product_uom_dozen').id)['accepted'])
        self.assertEqual(sum(self.session.line_ids.mapped('verified_qty')), 12)

    def test_T23_incompatible(self):
        self.assertEqual(self.scan(uom_id=self.env.ref('uom.product_uom_kgm').id)['code'], 'invalid_uom')

    def test_T24_invalid_quantities(self):
        for value in [-1, 0, float('nan'), float('inf'), 'bad', True]:
            self.assertFalse(self.scan(quantity=value)['accepted'])
        self.assertEqual(self.session.line_ids.verified_qty, 0)

    def test_T46_ambiguous(self):
        # Native barcode uniqueness prevents ordinary duplicates. Mock only indexed lookup results
        # to exercise defensive matching against a legacy/corrupt catalog, never fake acceptance.
        from unittest.mock import patch
        cls = type(self.env['product.product'])
        original = cls.search
        def search(records, domain, *args, **kwargs):
            if domain == [('barcode', '=', 'AMBIGUOUS')]:
                return records.browse(self.products[:2].ids)
            return original(records, domain, *args, **kwargs)
        with patch.object(cls, 'search', search):
            self.assertEqual(self.scan('AMBIGUOUS')['code'], 'ambiguous_barcode')
        self.assertEqual(self.session.line_ids.verified_qty, 0)

    def test_T47_manual(self):
        with self.assertRaises(AccessError):
            self.scan(method='manual', product_id=self.products[0].id, reason='No readable barcode')
        self.policy.allow_manual_verification = True
        self.session.with_user(self.manager).cancel_session('New policy')
        self.session = self.service.browse(self.service.start_packing(self.picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='Manual box')
        self.box = self.session.parcel_ids[0]
        result = self.session.with_user(self.manager).process_barcode(self.box.id, '', str(uuid.uuid4()),
            product_id=self.products[0].id, method='manual', reason='Barcode label damaged')
        self.assertTrue(result['accepted'])
        event = self.env['gt.packing.scan'].browse(result['event_ids'][0])
        self.assertEqual(event.verification_method, 'manual')
        self.assertEqual(event.operator_id, self.manager)

    def test_T49_atomic_rejection(self):
        self.scan()
        self.assertEqual(self.scan(self.products[1].barcode)['code'], 'wrong_product')
        self.assertEqual(self.session.line_ids.verified_qty, 1)
        self.scan()
        self.assertTrue(self.session.review_items()['ok'])
