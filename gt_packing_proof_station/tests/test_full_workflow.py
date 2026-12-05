from odoo.tests import tagged
from odoo.exceptions import AccessError
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestFullWorkflow(DashboardCase):
    def test_approved_exception_historical_rate(self):
        self.policy.with_user(self.manager).revise_requirements({'require_weight_check': True,
            'allow_weight_exception_approval': True}, 'Require reviewed weight proof for historical analytic test')
        self.station.authorized_user_ids = [(4, self.supervisor.id)]
        state = self.session.with_user(self.supervisor).create_packing_revision('Apply revised policy with a fresh independent packing revision')
        self.session = self.service.browse(state['id'])
        self.session.parcel_action('create', reference='Approved variance parcel')
        self.box = self.session.parcel_ids
        self.scan()
        self.scan()
        self.session.review_items()
        self.session.record_weight(self.box.id, 1)
        exception = self.session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'open')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve',
            'Independently counted contents; authorize this measured variance', exception.input_fingerprint)
        self.session.complete_verification()
        snapshot = self.complete()
        self.assertEqual(self.metric('exception_rate')['value'], 100)
        self.assertEqual(snapshot.weight_passed, 0)
        self.assertEqual(snapshot.weight_exception, 1)
        self.assertEqual(self.dashboard_data()['performance'][0]['first_pass'], 0)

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
