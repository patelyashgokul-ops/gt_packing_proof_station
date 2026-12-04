from odoo.tests import tagged
from odoo.exceptions import AccessError
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestFullWorkflow(DashboardCase):
    def test_T57_T58_T60_completion_analytics_integrity(self):
        self.assertEqual(self.metric('packing')['value'], 1)
        self.verify()
        self.assertEqual(self.metric('verified')['value'], 1)
        snapshot = self.complete()
        self.assertEqual(self.picking.state, 'done')
        self.assertEqual(self.session.state, 'completed')
        fingerprint = snapshot.content_fingerprint
        self.picking.button_validate()
        self.assertEqual(self.metric('completed')['value'], 1)
        with self.assertRaises(AccessError):
            snapshot.with_user(self.manager).write({'content': {}})
        self.assertEqual(snapshot.content_fingerprint, fingerprint)
        self.assertEqual(self.dashboard_data()['recent'][0]['delivery'], self.picking.name)
