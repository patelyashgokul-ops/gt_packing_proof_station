from odoo.tests import tagged
from odoo.exceptions import AccessError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestTrackingAmendments(CompletionCase):
    def test_manual_origin_cannot_be_forged_as_carrier(self):
        self.verify()
        snapshot = self.complete()
        snapshot.with_user(self.manager).append_amendment('Manually arranged tracking reference recorded', 'MANUAL-NEW')
        self.assertEqual(snapshot.tracking_event_ids.source, 'manual')
        self.picking.with_user(self.manager).with_context(packing_tracking_source='carrier').carrier_tracking_ref = 'UNSPECIFIED-NEW'
        self.assertEqual(snapshot.tracking_event_ids.sorted('id')[-1].source, 'native_record_unspecified')

    def test_reasoned_append_only_amendment(self):
        self.verify()
        snapshot = self.complete()
        original = snapshot.content_fingerprint
        snapshot.with_user(self.manager).append_amendment('Customer reference clarification recorded after dispatch')
        self.assertEqual(snapshot.content_fingerprint, original)
        self.assertEqual(snapshot.amendment_ids.actor_id, self.manager)
        with self.assertRaises(AccessError):
            snapshot.amendment_ids.write({'reason': 'Replace original reason'})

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
