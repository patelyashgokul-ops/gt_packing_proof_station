from odoo.tests import tagged
from unittest.mock import patch
from odoo.exceptions import AccessError, ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestDeliveryGuard(CompletionCase):
    def test_unconfigured_cancellations_keep_native_behavior(self):
        outgoing = self.operation.copy({'name': 'Unconfigured cancellation'})
        for operation in (self.warehouse.in_type_id, self.warehouse.int_type_id, outgoing):
            picking, move = self.new_delivery(operation)
            picking.with_user(self.operator).action_cancel()
            self.assertEqual(picking.state, 'cancel')
            self.assertFalse(picking.packing_session_ids)

    def test_reasoned_policy_revision_requires_new_packing(self):
        self.verify()
        original = dict(self.session.policy_snapshot)
        self.policy.with_user(self.manager).revise_requirements({'require_shipping_label_photo': True}, 'Mandatory label evidence now required')
        self.assertEqual(self.session.policy_snapshot, original)
        self.assertEqual(self.session.state, 'review')
        self.assertFalse(self.session.final_fingerprint)
        self.assertFalse(self.session.evaluate_readiness()['ready'])
        with self.assertRaisesRegex(ValidationError, 'policy requirements changed'):
            self.picking.with_context(skip_backorder=True).button_validate()
        result = self.session.with_user(self.manager).create_packing_revision('Apply revised photo requirements to this delivery')
        revised = self.service.browse(result['id'])
        self.assertNotEqual(revised, self.session)
        self.assertTrue(revised.policy_snapshot['require_shipping_label_photo'])
        self.assertFalse(revised.parcel_ids)
        self.assertFalse(revised.exception_ids)

    def test_reclassification_cannot_disable_guard(self):
        self.picking.picking_type_id = self.warehouse.int_type_id
        with self.assertRaisesRegex(ValidationError, 'scope changed|unsupported'):
            self.picking.with_context(skip_backorder=True).button_validate()

    def test_enforcement_scope_cannot_be_forged(self):
        with self.assertRaises(AccessError):
            self.picking.with_user(self.operator).write({'packing_enforcement_policy_id': False})

    def test_cancel_state_write_cannot_bypass(self):
        with self.assertRaises(AccessError):
            self.picking.write({'state': 'cancel'})

    def test_T06_T32_missing_reversed_quantity(self):
        from odoo import fields
        from ..models.workflow import update
        from ..models.foundation import fingerprint
        event = self.scan()['event_ids'][0]
        self.session.correct_scan(event, 'Remove scan recorded on wrong parcel')
        update(self.session, {'state': 'verified', 'item_reviewed_at': fields.Datetime.now(),
            'final_fingerprint': fingerprint(self.session._verification_facts())})
        with self.assertRaisesRegex(ValidationError, 'required 2'):
            self.picking.with_context(skip_backorder=True).button_validate()

    def test_T01_unconfigured_delivery(self):
        operation = self.operation.copy({'name': 'Unconfigured delivery'})
        picking, move = self.new_delivery(operation)
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_T02_incoming(self):
        picking, move = self.new_delivery(self.warehouse.in_type_id)
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_T03_internal(self):
        picking, move = self.new_delivery(self.warehouse.int_type_id)
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')

    def test_T04_no_session(self):
        picking, move = self.new_delivery()
        with self.assertRaisesRegex(ValidationError, 'requires a verified packing session'):
            picking.button_validate()

    def test_T05_unverified_session(self):
        with self.assertRaisesRegex(ValidationError, 'requires a verified packing session'):
            self.picking.button_validate()
        self.assertEqual(self.session.state, 'packing')

    def test_T11_stale_session(self):
        self.verify()
        self.move.quantity = 1
        with self.assertRaisesRegex(ValidationError, 'stale'):
            self.picking.with_context(skip_backorder=True).button_validate()

    def test_T12_verified_completion(self):
        self.verify()
        snapshot = self.complete()
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(self.session.state, 'completed')
        self.assertEqual(snapshot.completed_at, self.picking.date_done)

    def test_T69_policy_cannot_weaken(self):
        with self.assertRaises(ValidationError):
            self.policy.write({'active': False})
        with self.assertRaises(ValidationError):
            self.policy.write({'require_weight_check': False})

    def test_T71_operator_policy_edit(self):
        with self.assertRaises(AccessError):
            self.policy.with_user(self.operator).write({'delivery_enforcement': False})

    def test_release_gate_closed(self):
        self.release.stop()
        policy = self.policy.copy({'operation_type_id': self.operation.copy({'name': 'Gate test'}).id,
            'delivery_enforcement': False})
        with patch.object(type(policy), '_enforcement_release_ready', return_value=False), self.assertRaisesRegex(ValidationError, 'acceptance'):
            policy.write({'delivery_enforcement': True})
        self.assertFalse(policy.delivery_enforcement)

    def test_invalid_activation_is_atomic(self):
        policy = self.policy.copy({'operation_type_id': self.operation.copy({'name': 'Unsupported activation'}).id,
            'delivery_enforcement': False, 'require_item_verification': False})
        with self.assertRaises(ValidationError):
            policy.write({'delivery_enforcement': True})
        self.assertFalse(policy.delivery_enforcement)

    def test_released_activation_without_fixture_override(self):
        self.release.stop()
        self.assertTrue(self.policy._enforcement_release_ready())
        policy = self.policy.copy({'operation_type_id': self.operation.copy({'name': 'Released activation'}).id,
            'delivery_enforcement': False})
        policy.write({'delivery_enforcement': True})
        self.assertTrue(policy.delivery_enforcement)
