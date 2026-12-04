"""Required two-parcel case. Images are generated fixtures, never genuine evidence."""
from pathlib import Path
import json
import time
from unittest.mock import patch
from odoo.tests import HttpCase, tagged
from odoo.exceptions import AccessError, ValidationError
from .test_business_demo import TestBusinessDemo
from .test_phase3_demo import TestPhase3BusinessDemo
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase4')
class TestPhase4BusinessDemo(TestBusinessDemo, HttpCase):
    test_T54_100_lines = None
    @staticmethod
    def image(color='red', fmt='PNG', size=(320, 240)):
        return ProofCase.image(color, fmt, size)
    photo = ProofCase.photo

    def _configure_demo_policy(self, bank):
        TestPhase3BusinessDemo._configure_demo_policy(self, bank)
        self.demo_bank = bank
        self.demo_policy = self.env['gt.packing.policy'].search([('company_id', '=', self.company2.id)])
        with patch.object(type(self.demo_policy), '_enforcement_release_ready', return_value=True):
            self.demo_policy.write({'delivery_enforcement': True})
        self.picking = self.picking.with_context(allowed_company_ids=[self.company.id, self.company2.id])
        with self.assertRaisesRegex(ValidationError, 'requires a verified packing session'):
            self.picking.with_context(skip_backorder=True).button_validate()

    def proof(self):
        first, second = self.session.parcel_ids
        self.session.with_user(self.manager).set_tare(second.id, .1, 'Smaller Power Bank carton')
        self.session.record_weight(first.id, 1.190)
        self.session.record_weight(second.id, .320)
        self.assertEqual(first.current_weight_id.expected_weight_kg, 1.2)
        self.assertEqual(second.current_weight_id.expected_weight_kg, .4)
        for parcel in (first, second):
            self.box = parcel
            for category, color in (('open_box', 'red'), ('sealed_parcel', 'blue'), ('shipping_label', 'green')):
                self.photo(category, color=color, notes='Generated sample fixture; not genuine shipment evidence')
        mismatch = self.session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'open')
        self.session.exception_action(mismatch.id, 'request', 'Review the specific Parcel 2 weight mismatch')
        self.session.with_user(self.manager).exception_action(mismatch.id, 'approve',
            'Independent item check confirms contents; specific weight variance accepted', mismatch.input_fingerprint)
        self.session.complete_verification()
        self.assertEqual(self.session.state, 'verified')

    def test_required_demonstration(self):
        TestBusinessDemo.test_required_demonstration(self)
        self.proof()
        old = self.session
        self.move.quantity = 0
        with self.assertRaisesRegex(ValidationError, 'stale'):
            self.picking.with_context(skip_backorder=True).button_validate()
        manager = self.session.with_user(self.manager)
        manager.reopen_verification('Reject stale verification after Inventory quantity change')
        manager.cancel_session('Preserve stale packing evidence; create corrected revision')
        self.move.quantity = 1
        self.session = self.service.browse(self.service.start_packing(self.picking.id, self.station.id)['id'])
        self.assertEqual(self.session.revision, old.revision + 1)
        self.assertFalse(self.session.parcel_ids)
        for reference in ('Parcel 1', 'Parcel 2'):
            self.session.parcel_action('create', reference=reference)
        first, second = self.session.parcel_ids
        self.box = first
        self.scan(self.products[0].barcode)
        self.scan(self.products[1].barcode)
        self.scan(self.products[1].barcode)
        self.scan(self.demo_bank.barcode, parcel_id=second.id)
        self.session.review_items()
        self.proof()
        started, queries = time.perf_counter(), self.cr.sql_log_count
        self.picking.with_user(self.operator).with_context(skip_backorder=True).button_validate()
        completion_seconds = time.perf_counter() - started
        completion_queries = self.cr.sql_log_count - queries
        self.assertEqual(self.picking.state, 'done')
        self.assertEqual(self.session.state, 'completed')
        snapshot = self.session.shipment_snapshot_ids
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot.approved_exception_count, 1)
        self.assertEqual(snapshot.parcel_count, 2)
        self.assertEqual(len(snapshot.content['evidence']), 6)
        with self.assertRaises(AccessError):
            snapshot.with_user(self.operator).write({'content_fingerprint': 'forged'})
        with self.assertRaises(AccessError):
            self.session.parcel_ids.evidence_ids.attachment_id.unlink()
        root = Path(__file__).resolve().parents[1] / '.test'
        (root / 'p4-business-results.json').write_text(json.dumps({'delivery': self.picking.name,
            'customer': snapshot.customer_snapshot, 'state': self.session.state, 'snapshots': len(snapshot),
            'revision': snapshot.session_revision, 'parcels': snapshot.content['parcels'],
            'exception_count': snapshot.approved_exception_count, 'sample_photos': len(snapshot.content['evidence']),
            'completion_seconds': completion_seconds, 'completion_queries': completion_queries}, indent=2))
        self.env['ir.config_parameter'].sudo().set_str('report.url', self.base_url())
        started = time.perf_counter()
        pdf, kind = self.session.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
            'gt_packing_proof_station.report_final', snapshot.ids)
        self.assertEqual(kind, 'pdf')
        self.assertTrue(pdf.startswith(b'%PDF-'))
        import fitz
        text = '\n'.join(page.get_text() for page in fitz.open(stream=pdf, filetype='pdf'))
        self.assertIn('Parcel weight verification:', text)
        self.assertIn('Exception approved.', text)
        self.assertIn('Photograph completeness:', text)
        self.assertIn('Complete.', text)
        (root / 'p4-business-evidence.pdf').write_bytes(pdf)
        (root / 'p4-multi-parcel-pdf-timing.txt').write_text('Actual two-parcel / six-photo PDF render: %.4f seconds\n' % (time.perf_counter() - started))
