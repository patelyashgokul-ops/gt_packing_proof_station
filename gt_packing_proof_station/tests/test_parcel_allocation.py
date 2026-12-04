from odoo.tests import tagged
from odoo.exceptions import ValidationError, AccessError
from .workflow_common import WorkflowCase


@tagged('post_install', '-at_install')
class TestParcelAllocation(WorkflowCase):
    def test_T12_multi_parcel(self):
        self.scan()
        self.session.parcel_action('create', reference='Parcel 2')
        self.assertTrue(self.scan(parcel_id=self.session.parcel_ids[-1].id)['accepted'])
        self.assertEqual(self.session.line_ids.verified_qty, 2)
        self.assertEqual(len(self.session.line_ids.allocation_ids), 2)

    def test_T13_cross_parcel_excess(self):
        self.scan(); self.scan()
        self.session.parcel_action('create', reference='Parcel 2')
        self.assertEqual(self.scan(parcel_id=self.session.parcel_ids[-1].id)['code'], 'excess_quantity')

    def test_T14_empty_removal(self):
        self.session.parcel_action('remove', self.box.id)
        self.assertFalse(self.box.exists())

    def test_T15_history_preserved(self):
        self.scan('UNKNOWN')
        with self.assertRaises(ValidationError):
            self.session.parcel_action('remove', self.box.id)

    def test_duplicate_parcel(self):
        with self.assertRaises(ValidationError):
            self.session.parcel_action('create', reference='Parcel 1')

    def test_rename_and_foreign_parcel(self):
        self.session.parcel_action('rename', self.box.id, 'New reference')
        self.assertEqual(self.box.parcel_reference, 'New reference')
        with self.assertRaises(AccessError):
            self.scan(parcel_id=99999999)
