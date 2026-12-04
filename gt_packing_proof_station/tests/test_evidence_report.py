from pathlib import Path
import time
from odoo.tests import HttpCase, tagged
from odoo.exceptions import ValidationError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestEvidenceReport(CompletionCase, HttpCase):
    def test_T58_real_pdf_long_products_and_serial_list(self):
        import uuid
        import fitz
        product = self.env['product.product'].create({'name': 'LONG PRODUCT <recorded> ' + 'Wireless professional accessory ' * 9,
            'barcode': 'P4-LONG-' + uuid.uuid4().hex, 'is_storable': True, 'tracking': 'serial', 'weight': .1})
        picking = self.picking.copy({'move_ids': [], 'name': 'P4-LONG/' + uuid.uuid4().hex})
        move = self.env['stock.move'].create({'picking_id': picking.id, 'product_id': product.id,
            'uom_id': product.uom_id.id, 'product_uom_qty': 24, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        lots = self.env['stock.lot'].create([{'name': 'P4SN%02d-' % i + ('ABCDEFGH' * 15),
            'product_id': product.id, 'company_id': self.company.id} for i in range(24)])
        for lot in lots:
            self.env['stock.quant']._update_available_quantity(product, picking.location_id, 1, lot_id=lot)
        picking.action_assign()
        self.session = self.service.browse(self.service.start_packing(picking.id, self.station.id)['id'])
        self.session.parcel_action('create', reference='Long tracked contents')
        self.box = self.session.parcel_ids
        for lot in lots:
            self.scan(product.barcode, lot_code=lot.name)
        self.session.review_items()
        self.session.complete_verification()
        picking.with_context(skip_backorder=True).button_validate()
        snapshot = self.session.shipment_snapshot_ids
        product.name = 'CURRENT MASTER MUST NOT REPLACE HISTORICAL NAME'
        product.weight = 999
        self.env['ir.config_parameter'].sudo().set_str('report.url', self.base_url())
        pdf, kind = self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
            'gt_packing_proof_station.report_final', snapshot.ids)
        self.assertEqual(kind, 'pdf')
        artifact = Path(__file__).resolve().parents[1] / '.test/p4-long-data.pdf'
        artifact.write_bytes(pdf)
        document = fitz.open(stream=pdf, filetype='pdf')
        self.assertGreater(len(document), 2)
        text = '\n'.join(page.get_text() for page in document)
        self.assertIn('LONG PRODUCT <recorded>', text)
        self.assertNotIn('CURRENT MASTER MUST NOT', text)
        for i in range(24):
            self.assertIn('P4SN%02d' % i, text)
        for index, page in enumerate(document):
            self.assertGreater(len(page.get_text().strip()), 50)
            for block in page.get_text('blocks'):
                self.assertGreaterEqual(block[0], 0)
                self.assertLessEqual(block[2], page.rect.width + 1)
                self.assertLessEqual(block[3], page.rect.height + 1)
            page.get_pixmap(matrix=fitz.Matrix(1, 1)).save(artifact.with_name('p4-long-page-%s.png' % (index + 1)))

    def test_T53_draft_label(self):
        html, kind = self.env['ir.actions.report']._render_qweb_html(
            'gt_packing_proof_station.report_review', self.session.ids)
        self.assertIn(b'DRAFT - PACKING REVIEW', html)
        self.assertIn(b'This is not evidence of completed shipment', html)
        self.assertNotIn(b'FINAL SHIPMENT EVIDENCE', html)
        self.assertIn(b'Parcel weight verification:', html)
        self.assertIn(b'Photograph completeness:', html)

    def test_T54_final_unavailable_before_completion(self):
        with self.assertRaises(ValidationError):
            self.env['report.gt_packing_proof_station.shipment_evidence']._get_report_values([99999999])

    def test_T55_actual_pdf(self):
        self.verify()
        snapshot = self.complete()
        self.env['ir.config_parameter'].sudo().set_str('report.url', self.base_url())
        started = time.perf_counter()
        pdf, kind = self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
            'gt_packing_proof_station.report_final', snapshot.ids)
        self.assertEqual(kind, 'pdf')
        self.assertTrue(pdf.startswith(b'%PDF-'))
        import fitz
        document = fitz.open(stream=pdf, filetype='pdf')
        text = '\n'.join(page.get_text() for page in document)
        self.assertIn('Parcel weight verification:', text)
        self.assertIn('Photograph completeness:', text)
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
