from odoo.tests import tagged
from odoo.exceptions import AccessError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestAuditEvents(CompletionCase):
    def test_T47_fabricated_event(self):
        with self.assertRaises(AccessError):
            self.env['gt.packing.audit.event'].with_user(self.operator).create({'session_id': self.session.id})

    def test_T48_immutable_ordered_events(self):
        self.scan('UNKNOWN-REJECTED')
        self.verify()
        self.complete()
        events = self.session.audit_event_ids.sorted('event_sequence')
        self.assertEqual(events.mapped('event_sequence'), list(range(1, len(events) + 1)))
        self.assertIn('rejected', events.mapped('result'))
        self.assertIn('delivery_completed', events.mapped('event_type'))
        self.assertIn('scan_accepted', events.mapped('event_type'))
        self.assertIn('scan_rejected', events.mapped('event_type'))
        self.assertIn('parcel_allocation_changed', events.mapped('event_type'))
        self.assertTrue(events.filtered(lambda e: e.event_type == 'scan_accepted').product_id)
        with self.assertRaises(AccessError):
            events[:1].write({'reason': 'Altered'})
        with self.assertRaises(AccessError):
            events.unlink()
