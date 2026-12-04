from odoo.tests import tagged
from odoo.exceptions import ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestPackageIntegrity(CompletionCase):
    def test_T31_multiple_logical_parcels(self):
        self.session.parcel_action('create', reference='Parcel 2')
        second = self.session.parcel_ids - self.box
        self.scan()
        self.scan(parcel_id=second.id)
        self.session.review_items()
        self.session.complete_verification()
        snapshot = self.complete()
        self.assertEqual(snapshot.parcel_count, 2)
        self.assertEqual(sum(p['shipped_qty'] for p in snapshot.content['products']), 2)
        self.assertTrue(all(p['kind'] == 'logical_parcel' for p in snapshot.content['parcels']))

    def test_T30_native_package_reassignment_stale(self):
        self.verify()
        package = self.env['stock.package'].create({'name': 'Native evidence package', 'company_id': self.company.id})
        self.move.move_line_ids.result_package_id = package
        with self.assertRaises(ValidationError):
            self.picking.with_context(skip_backorder=True).button_validate()
