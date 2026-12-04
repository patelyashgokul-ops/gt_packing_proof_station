from odoo.tests import tagged
from odoo.exceptions import AccessError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestTrackingAmendments(CompletionCase):
    def test_T49_T50_T51_T52_tracking_history(self):
        self.verify()
        snapshot = self.complete()
        self.assertFalse(snapshot.content['carrier'])
        self.assertFalse(snapshot.content['tracking'])
        original = snapshot.content_fingerprint
        self.picking.with_user(self.manager).carrier_tracking_ref = 'MANUAL-052'
        self.assertEqual(snapshot.content_fingerprint, original)
        self.assertFalse(snapshot.tracking_snapshot)
        self.assertEqual(snapshot.tracking_event_ids.new_tracking_reference, 'MANUAL-052')
        self.assertEqual(snapshot.tracking_event_ids.source, 'native_record_unspecified')

    def test_tracking_restricted(self):
        self.verify()
        self.complete()
        with self.assertRaises(AccessError):
            self.picking.with_user(self.operator).carrier_tracking_ref = 'FORGED'
