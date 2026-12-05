from odoo.tests import tagged
from odoo.exceptions import AccessError, UserError
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestReportingExports(DashboardCase):
    def test_T40_unauthorized_export(self):
        self.stranger.group_ids = [(4, self.env.ref('base.group_allow_export').id)]
        self.verify()
        snapshot = self.complete()
        with self.assertRaises((AccessError, UserError)):
            snapshot.with_user(self.stranger).export_data(['delivery_reference', 'parcel_count'])

    def test_authorized_export_matches_snapshot(self):
        self.manager.group_ids = [(4, self.env.ref('base.group_allow_export').id)]
        self.verify()
        snapshot = self.complete()
        rows = snapshot.with_user(self.manager).export_data(['delivery_reference', 'parcel_count', 'required_categories', 'collected_categories'])['datas']
        self.assertEqual(rows, [[self.picking.name, 1, 0, 0]])

    def test_T41_operator_report_acl_applies_to_export(self):
        self.operator.group_ids = [(4, self.env.ref('base.group_allow_export').id)]
        rows = self.env['gt.packing.operator.activity'].search([('session_id', '=', self.session.id)])
        with self.assertRaises(AccessError):
            rows.with_user(self.operator).export_data(['actor_id', 'event_kind', 'event_count'])

    def test_T41_field_group_access_applies_to_export(self):
        from odoo.tests.common import new_test_user
        reader = new_test_user(self.env, login='p5_export_native_only', groups='stock.group_stock_user,base.group_allow_export')
        with self.assertRaises(AccessError):
            self.picking.with_user(reader).export_data(['name', 'packing_lock_version'])

