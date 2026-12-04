"""Exact required business case, using generated sample images, never customer evidence."""
import json
import logging
import time
from odoo.tests import tagged
from .test_business_demo import TestBusinessDemo
from .proof_common import ProofCase

_logger = logging.getLogger(__name__)


@tagged('post_install', '-at_install', 'phase3')
class TestPhase3BusinessDemo(TestBusinessDemo):
    # The existing 100-line regression remains in its original class.
    test_T54_100_lines = None
    image = staticmethod(ProofCase.image)
    photo = ProofCase.photo

    def _configure_demo_policy(self, bank):
        self.products[0].weight = .8
        self.products[1].weight = .1
        bank.weight = .3
        self.manager.company_ids = [(4, self.company2.id)]
        self.station.authorized_user_ids = [(4, self.manager.id)]
        self.env['gt.packing.policy'].create({'name': 'Phase 3 business policy', 'active': True,
            'company_id': self.company2.id, 'operation_type_id': self.warehouse2.out_type_id.id,
            'require_weight_check': True, 'weight_tolerance_mode': 'percentage', 'weight_tolerance_percent': 5,
            'default_packaging_weight_kg': .2, 'allow_manual_tare_override': True,
            'require_open_box_photo': True, 'require_sealed_parcel_photo': True, 'require_shipping_label_photo': True,
            'allow_weight_exception_approval': True, 'prohibit_self_approval': True})

    def test_required_demonstration(self):
        super().test_required_demonstration()
        started, queries = time.perf_counter(), self.cr.sql_log_count
        first, second = self.session.parcel_ids
        manager = self.session.with_user(self.manager)
        manager.set_tare(second.id, .1, 'Use smaller Power Bank carton')
        self.session.record_weight(first.id, 1.190)
        self.session.record_weight(second.id, .320)
        self.assertEqual(first.current_weight_id.expected_weight_kg, 1.2)
        self.assertEqual(second.current_weight_id.expected_weight_kg, .4)
        self.assertEqual(first.current_weight_id.outcome, 'passed')
        self.assertEqual(second.current_weight_id.variance_percent, 20)
        self.box = first
        for category, color in [('open_box', 'red'), ('sealed_parcel', 'blue'), ('shipping_label', 'green')]:
            self.photo(category, color=color, notes='Generated sample image; not shipment evidence')
        self.box = second
        self.photo('open_box', color='yellow', notes='Generated sample image')
        self.photo('sealed_parcel', color='purple', notes='Generated sample image')
        blocked = self.session.complete_verification()
        self.assertEqual(blocked['state'], 'review')
        self.assertTrue(blocked['proof']['missing_photo_categories'])
        mismatch = self.session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'open')
        label = self.session.exception_ids.filtered(lambda e: e.exception_type == 'missing_photo' and e.category == 'shipping_label' and e.state == 'open')
        self.session.exception_action(mismatch.id, 'request', 'Manager please review exact measured variance')
        manager.exception_action(mismatch.id, 'approve', 'Items independently checked; permit this variance', mismatch.input_fingerprint)
        self.assertEqual(self.session.station_state()['parcels'][1]['weight_status'], 'exception_approved')
        self.assertEqual(second.current_weight_id.outcome, 'mismatch')
        self.photo('shipping_label', color='orange', notes='Generated sample shipping label image')
        self.assertEqual(label.state, 'resolved')
        self.assertEqual(mismatch.state, 'approved')
        self.session.complete_verification()
        self.assertEqual(self.session.state, 'verified')
        original = second.current_weight_id
        manager.reopen_verification('Correct Parcel 2 manually entered weight')
        self.session.record_weight(second.id, .4, 'kg', 'Correct scale transcription after recheck')
        self.assertEqual(mismatch.state, 'resolved')
        self.assertTrue(mismatch.approval_snapshot)
        self.assertEqual(second.current_weight_id.superseded_id, original)
        self.assertTrue(self.session.evaluate_readiness()['ready'])
        self.assertEqual(len(self.session.parcel_ids.evidence_ids), 6)
        self.assertNotEqual(self.picking.state, 'done')
        _logger.info('P3 BUSINESS DEMONSTRATION: %s', json.dumps({'delivery': self.picking.name,
            'customer': self.picking.partner_id.name, 'initial_blockers': blocked['proof'],
            'final_readiness': self.session.evaluate_readiness(), 'weight_history': second.weight_ids.ids,
            'approval_history': mismatch.approval_snapshot, 'sample_photos': 6, 'stock_state': self.picking.state,
            'seconds': time.perf_counter() - started, 'queries': self.cr.sql_log_count - queries}))
