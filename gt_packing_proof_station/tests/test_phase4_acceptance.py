"""Remaining native boundaries and failure rollback cases from Phase 4 acceptance."""
from unittest.mock import patch
from psycopg2.errors import UniqueViolation
from odoo.tests import tagged
from odoo.exceptions import UserError, ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestPhase4Acceptance(CompletionCase):
    def test_evidence_storage_failure_cannot_complete_stock(self):
        import base64
        from .proof_common import ProofCase
        self.scan()
        self.scan()
        self.session.review_items()
        self.session.upload_photo(self.box.id, 'other', base64.b64encode(ProofCase.image()).decode(),
            'GENERATED-integrity.png', 'image/png')
        self.session.complete_verification()
        with patch.object(type(self.env['ir.attachment']), '_file_read', return_value=b''):
            with self.assertRaisesRegex(ValidationError, 'photograph integrity'):
                self.picking.with_context(skip_backorder=True).button_validate()
        self.env.invalidate_all()
        self.assertEqual(self.session.state, 'verified')
        self.assertNotEqual(self.picking.state, 'done')
        self.assertFalse(self.session.shipment_snapshot_ids)

    def test_T29_final_uom_mismatch(self):
        self.verify()
        with self.assertRaises(UserError):
            self.move.move_line_ids.uom_id = self.env.ref('uom.product_uom_kgm')
            self.picking.with_context(skip_backorder=True).button_validate()
        self.assertFalse(self.session.shipment_snapshot_ids)
        self.assertNotEqual(self.picking.state, 'done')

    def test_T70_policy_does_not_retroactively_require_historical_packing(self):
        operation = self.operation.copy({'name': 'Historical delivery scope'})
        picking, move = self.new_delivery(operation)
        picking.with_context(skip_backorder=True).button_validate()
        timestamp = picking.date_done
        self.env['gt.packing.policy'].create({'name': 'New scope after completion', 'active': True,
            'operation_type_id': operation.id, 'delivery_enforcement': True})
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.date_done, timestamp)
        self.assertFalse(picking.packing_session_ids)
        self.assertFalse(picking.packing_enforcement_policy_id)
        self.assertFalse(picking.packing_enforced)
        self.assertFalse(picking.packing_outstanding_blockers)

    def test_T68_replacement_after_return_requires_own_verification(self):
        self.verify()
        snapshot = self.complete()
        digest = snapshot.content_fingerprint
        returned = self.picking._create_return()
        returned.action_confirm()
        returned.move_ids.quantity = 1
        returned.with_context(skip_backorder=True).button_validate()
        replacement, move = self.new_delivery(demand=1, actual=1)
        move.origin_returned_move_id = returned.move_ids[0]
        with self.assertRaisesRegex(ValidationError, 'verified packing session'):
            replacement.with_context(skip_backorder=True).button_validate()
        self.assertFalse(replacement.packing_session_ids)
        self.assertEqual(snapshot.content_fingerprint, digest)

    def test_T30_native_package_success_and_historical_reference(self):
        product = self.products[0]
        product.is_storable = True
        self.env['stock.quant']._update_available_quantity(product, self.picking.location_id, 2)
        self.picking.action_assign()
        self.move.quantity = 2
        package = self.env['stock.package'].create({'name': 'PACK-P4-NATIVE', 'company_id': self.company.id})
        self.move.move_line_ids.result_package_id = package
        result = self.session.with_user(self.manager).create_packing_revision('Capture native package selected by Inventory')
        self.session = self.service.browse(result['id'])
        self.session.parcel_action('create', reference='Native parcel')
        self.box = self.session.parcel_ids
        self.session.with_user(self.manager).link_native_package(self.box.id, package.id, 'Link actual Inventory result package')
        self.verify()
        snapshot = self.complete()
        self.assertEqual(snapshot.content['parcels'][0]['native_package'], 'PACK-P4-NATIVE')
        self.assertEqual(snapshot.content['parcels'][0]['kind'], 'native_package')
        self.assertEqual(sum(self.env['stock.quant'].search([('package_id', '=', package.id),
            ('product_id', '=', product.id)]).mapped('quantity')), 2)
        package.name = 'REUSED-NATIVE-PACKAGE'
        self.assertEqual(snapshot.content['parcels'][0]['native_package'], 'PACK-P4-NATIVE')

    def test_native_post_completion_failure_rolls_back_all(self):
        self.verify()
        with patch.object(type(self.picking), '_send_confirmation_email', side_effect=UserError('Carrier post-processing failed')):
            with self.assertRaisesRegex(UserError, 'Carrier post-processing'):
                self.picking.with_context(skip_backorder=True).button_validate()
        self.env.invalidate_all()
        self.assertNotEqual(self.picking.state, 'done')
        self.assertEqual(self.session.state, 'verified')
        self.assertFalse(self.session.shipment_snapshot_ids)

    def test_T37_database_finalization_constraint_failure_rolls_back_stock(self):
        self.verify()
        native = type(self.session)._finalize_shipment
        def duplicate(session, payload):
            snapshot = native(session, payload)
            session.env.cr.execute('''INSERT INTO gt_packing_shipment_snapshot
                (name,company_id,session_id,picking_id,session_revision,delivery_reference,
                 completed_at,snapshot_version,content,content_fingerprint)
                SELECT name,company_id,session_id,picking_id,session_revision,delivery_reference,
                 completed_at,snapshot_version,content,content_fingerprint
                FROM gt_packing_shipment_snapshot WHERE id=%s''', [snapshot.id])
        with patch.object(type(self.session), '_finalize_shipment', duplicate):
            with self.assertRaises(UniqueViolation):
                self.picking.with_context(skip_backorder=True).button_validate()
        self.env.invalidate_all()
        self.assertNotEqual(self.picking.state, 'done')
        self.assertEqual(self.session.state, 'verified')
        self.assertFalse(self.session.shipment_snapshot_ids)
