from unittest.mock import patch
from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .proof_common import ProofCase
from ..models.workflow import update
from ..models.foundation import fingerprint


@tagged('post_install', '-at_install', 'phase4')
class TestPhotoDeliveryGuard(ProofCase):
    def setUp(self):
        super().setUp()
        self.release = patch.object(type(self.policy), '_enforcement_release_ready', return_value=True)
        self.release.start()
        self.addCleanup(self.release.stop)
        self.policy.write({'require_shipping_label_photo': True, 'allow_missing_photo_exception_approval': True,
            'delivery_enforcement': True})
        update(self.session, {'policy_snapshot': self.policy._snapshot()})
        self.measure()

    def test_T08_missing_photo_blocks(self):
        update(self.session, {'state': 'verified', 'final_fingerprint': fingerprint(self.session._verification_facts())})
        with self.assertRaisesRegex(ValidationError, 'photograph missing'):
            self.picking.with_context(skip_backorder=True).button_validate()

    def test_T43_T44_completed_photo_and_attachment(self):
        self.photo('shipping_label')
        self.session.complete_verification()
        self.picking.with_context(skip_backorder=True).button_validate()
        evidence = self.box.evidence_ids
        with self.assertRaises(AccessError):
            evidence.attachment_id.unlink()
        with self.assertRaises(AccessError):
            evidence.attachment_id.write({'res_id': self.session.id})
        with self.assertRaises(ValidationError):
            self.photo('shipping_label', replace_id=evidence.id, reason='Attempt completed evidence replacement')

    def test_T60_missing_approved_evidence(self):
        exception = self.exception('missing_photo')
        self.session.with_user(self.manager).exception_action(exception.id, 'approve',
            'Independent manager accepts unavailable label photograph', exception.input_fingerprint)
        self.session.complete_verification()
        self.picking.with_context(skip_backorder=True).button_validate()
        snapshot = self.session.shipment_snapshot_ids
        self.assertFalse(snapshot.content['evidence'])
        html, kind = self.env['ir.actions.report']._render_qweb_html('gt_packing_proof_station.report_final', snapshot.ids)
        self.assertIn(b'Missing - Exception Approved', html)
        self.assertNotIn(b'alt="Recorded packing photograph"', html)
