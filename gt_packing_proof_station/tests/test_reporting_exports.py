from odoo.tests import tagged
from odoo.exceptions import AccessError
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestReportingExports(DashboardCase):
    def test_T40_unauthorized_export(self):
        self.verify()
        snapshot = self.complete()
        with self.assertRaises(AccessError):
            snapshot.with_user(self.stranger).export_data(['delivery_reference', 'parcel_count'])

    def test_authorized_export_matches_snapshot(self):
        self.verify()
        snapshot = self.complete()
        rows = snapshot.with_user(self.manager).export_data(['delivery_reference', 'parcel_count', 'required_categories', 'collected_categories'])['datas']
        self.assertEqual(rows, [[self.picking.name, 1, 0, 0]])

