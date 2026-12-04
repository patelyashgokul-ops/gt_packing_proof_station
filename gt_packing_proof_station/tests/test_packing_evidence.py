import base64
import hashlib
from PIL import Image
from unittest.mock import patch
from odoo.tests import tagged
from odoo.exceptions import ValidationError, AccessError
from .proof_common import ProofCase
from ..models.verification import validate_photo


@tagged('post_install', '-at_install', 'phase3')
class TestPackingEvidence(ProofCase):
    def test_T27_T28_valid_images(self):
        formats = [('JPEG', 'image/jpeg'), ('PNG', 'image/png')]
        if 'WEBP' in Image.SAVE and 'WEBP' in Image.OPEN:
            formats.append(('WEBP', 'image/webp'))
        for fmt, mime in formats:
            raw = self.image(fmt=fmt)
            self.assertEqual(validate_photo(base64.b64encode(raw).decode(), mime), raw)

    def test_T29_T30_T32_bad_images(self):
        for raw, mime in [(b'<html>bad</html>', 'image/png'), (b'MZexe', 'image/jpeg'),
                (b'<svg/>', 'image/svg+xml'), (self.image(fmt='GIF'), 'image/gif'),
                (self.image(), 'image/jpeg'), (self.image()[:30], 'image/png')]:
            with self.subTest(mime=mime), self.assertRaises(ValidationError):
                validate_photo(base64.b64encode(raw).decode(), mime)

    def test_T31_oversized(self):
        with self.assertRaises(ValidationError):
            validate_photo('A' * (14 * 1024 * 1024), 'image/png')

    def test_T33_dimensions(self):
        raw = self.image(size=(16001, 1))
        with self.assertRaises(ValidationError):
            validate_photo(base64.b64encode(raw).decode(), 'image/png')

    def test_T34_checksum_stored_bytes(self):
        self.photo()
        evidence = self.box.evidence_ids
        self.assertEqual(evidence.content_checksum, hashlib.sha256(bytes(evidence.attachment_id.raw)).hexdigest())
        self.assertEqual(bytes(evidence.attachment_id.raw), self.image())
        self.assertTrue(evidence.thumbnail)
        self.assertFalse(evidence.attachment_id.access_token)
        self.assertFalse(evidence.attachment_id.public)

    def test_original_image_not_resized(self):
        raw = self.image(size=(2000, 10))
        self.session.upload_photo(self.box.id, 'other', base64.b64encode(raw).decode(), 'sample-wide.png', 'image/png')
        self.assertEqual(bytes(self.box.evidence_ids.attachment_id.raw), raw)

    def test_safe_stored_extension(self):
        self.session.upload_photo(self.box.id, 'other', base64.b64encode(self.image()).decode(),
                                  '../../sample-label.html', 'image/png')
        evidence = self.box.evidence_ids
        self.assertEqual(evidence.filename, 'sample-label.png')
        self.assertEqual(evidence.original_filename, '../../sample-label.html')
        self.assertEqual(evidence.attachment_id.name, evidence.filename)

    def test_T35_T36_required_category(self):
        self.configure(require_open_box_photo=True)
        self.photo('other')
        self.assertTrue(self.exception('missing_photo'))
        self.photo('open_box', color='blue')
        self.assertFalse(self.exception('missing_photo'))

    def test_T37_separate_parcels(self):
        self.configure(require_open_box_photo=True)
        self.session.resume_packing()
        self.session.parcel_action('create', reference='Other parcel')
        other = self.session.parcel_ids[-1]
        self.session.correct_scan(self.box.allocation_ids[0].source_scan_id.id, 'Separate parcel allocation', other.id)
        self.photo()
        missing = self.exception('missing_photo')
        self.assertEqual(missing.parcel_id, other)

    def test_T38_T39_replacement(self):
        self.configure(require_open_box_photo=True)
        self.photo()
        old = self.box.evidence_ids
        self.photo(color='blue', replace_id=old.id, reason='Replace blurred photograph')
        history = self.env['gt.packing.evidence'].with_context(active_test=False).search([('parcel_id', '=', self.box.id)])
        self.assertEqual(len(history), 2)
        self.assertFalse(old.active)
        self.assertEqual(history.filtered('active').superseded_id, old)
        self.assertFalse(self.exception('missing_photo'))

    def test_T40_duplicate_category(self):
        self.photo()
        with self.assertRaises(ValidationError):
            self.photo('sealed_parcel')
        self.assertEqual(len(self.box.evidence_ids), 1)

    def test_T41_unauthorized_upload(self):
        with self.assertRaises(AccessError):
            self.session.with_user(self.stranger).upload_photo(self.box.id, 'open_box', '', 'test.png', 'image/png')

    def test_T77_failed_link_rolls_back(self):
        before = self.env['ir.attachment'].search_count([])
        model = type(self.env['gt.packing.evidence'])
        original = model._attachment

        def fail(record):
            from ..models.verification import UPLOAD_TOKEN
            if record.env.context.get('_packing_upload') is not UPLOAD_TOKEN:
                raise ValidationError('Simulated final ownership validation failure')
            return original(record)

        with patch.object(model, '_attachment', fail), self.assertRaises(ValidationError):
            self.photo()
        self.assertFalse(self.box.evidence_ids)
        self.assertEqual(self.env['ir.attachment'].search_count([]), before)
