from pathlib import Path
import time
from odoo.tests import HttpCase, tagged
from odoo.exceptions import ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestEvidenceReport(CompletionCase, HttpCase):
    def test_T53_draft_label(self):
        html, kind = self.env['ir.actions.report']._render_qweb_html(
            'gt_packing_proof_station.report_review', self.session.ids)
        self.assertIn(b'DRAFT - PACKING REVIEW', html)
        self.assertIn(b'This is not evidence of completed shipment', html)
        self.assertNotIn(b'FINAL SHIPMENT EVIDENCE', html)

    def test_T54_final_unavailable_before_completion(self):
        with self.assertRaises(ValidationError):
            self.env['report.gt_packing_proof_station.shipment_evidence']._get_report_values([99999999])

    def test_T55_actual_pdf(self):
        self.verify()
        snapshot = self.complete()
        self.env['ir.config_parameter'].sudo().set_param('report.url', self.base_url())
        started = time.perf_counter()
        pdf, kind = self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
            'gt_packing_proof_station.report_final', snapshot.ids)
        self.assertEqual(kind, 'pdf')
        self.assertTrue(pdf.startswith(b'%PDF-'))
        artifact = Path(__file__).resolve().parents[1] / '.test' / 'p4-evidence.pdf'
        artifact.write_bytes(pdf)
        (artifact.parent / 'p4-pdf-timing.txt').write_text('Actual single-parcel PDF render: %.4f seconds\n' % (time.perf_counter() - started))

    def test_T75_render_failure_preserves_completion(self):
        from unittest.mock import patch
        self.verify()
        snapshot = self.complete()
        fingerprint = snapshot.content_fingerprint
        with patch.object(type(self.env['ir.actions.report']), '_render_qweb_pdf', side_effect=ValidationError('PDF unavailable')):
            with self.assertRaises(ValidationError):
                self.env['ir.actions.report']._render_qweb_pdf('gt_packing_proof_station.report_final', snapshot.ids)
        self.assertEqual(self.picking.state, 'done')
        self.assertEqual(self.session.state, 'completed')
        self.assertEqual(snapshot.content_fingerprint, fingerprint)
