from odoo.tests import tagged
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestOperatorActivity(DashboardCase):
    def test_T35_actual_actor(self):
        self.scan()
        row = next(r for r in self.dashboard_data()['operators'] if r['id'] == self.operator.id)
        self.assertEqual(row['accepted'], 1)
        self.assertEqual(row['started'], 1)

    def test_T36_manager_approvals_not_scan_events(self):
        self.assertFalse(any('approvals' in row for row in self.dashboard_data()['operators']))

    def test_T37_multiuser_scan(self):
        import uuid
        self.session.with_user(self.manager).process_barcode(self.box.id, self.products[0].barcode, str(uuid.uuid4()))
        rows = {r['id']: r for r in self.dashboard_data()['operators']}
        self.assertEqual(rows[self.manager.id]['accepted'], 1)
        self.assertNotIn('accepted', rows[self.operator.id])

    def test_session_verifier_attribution(self):
        self.verify()
        row = next(r for r in self.dashboard_data()['operators'] if r['id'] == self.operator.id)
        self.assertEqual(row['verified'], 1)

