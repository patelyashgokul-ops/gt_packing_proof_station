"""Committed independent-cursor races; run separately from the native test loader."""
import base64
import io
import threading
import unittest
import uuid
from PIL import Image
from psycopg2.errors import SerializationFailure, DeadlockDetected
from odoo import api, SUPERUSER_ID
from odoo.exceptions import ValidationError
from .test_scan_concurrency import committed_fixture
from ..models.workflow import update


class TestVerificationConcurrency(unittest.TestCase):
    def race(self, kind):
        fixture = committed_fixture(self.registry, label='Phase 3 ' + kind)
        buffer = io.BytesIO()
        Image.new('RGB', (8, 8), 'blue').save(buffer, format='PNG')
        encoded = base64.b64encode(buffer.getvalue()).decode()
        with self.registry.cursor() as cr:
            env = api.Environment(cr, fixture['users'][0], {})
            session = env['gt.packing.session'].browse(fixture['session'])
            session.picking_id.move_ids.product_id.weight = 1
            update(session, {'policy_snapshot': {'require_item_verification': True,
                'require_weight_check': True, 'weight_tolerance_mode': 'percentage', 'weight_tolerance_percent': 5,
                'allow_weight_exception_approval': True, 'allow_missing_photo_exception_approval': True,
                'require_open_box_photo': kind in ('upload_verify', 'cancel_upload'),
                'require_shipping_label_photo': kind == 'replace_approve', 'prohibit_self_approval': True}})
            session.refresh_product_weights('Set representative fixture product weight')
            session.process_barcode(fixture['parcel'], fixture['barcode'], str(uuid.uuid4()))
            assert session.review_items()['ok']
            session.record_weight(fixture['parcel'], .8 if kind in ('measure_approve', 'duplicate_approval') else 1)
            fixture['event'] = session.parcel_ids.allocation_ids.source_scan_id.id
            if kind == 'replace_approve':
                first_image = io.BytesIO()
                Image.new('RGB', (8, 8), 'red').save(first_image, format='PNG')
                session.upload_photo(fixture['parcel'], 'open_box', base64.b64encode(first_image.getvalue()).decode(),
                                     'sample-original.png', 'image/png')
                fixture['evidence'] = session.parcel_ids.evidence_ids.id
            exception = session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'open')
            if kind == 'replace_approve':
                exception = session.exception_ids.filtered(lambda e: e.exception_type == 'missing_photo' and e.state == 'open')
            fixture['exception'] = exception.id
            fixture['fingerprint'] = exception.input_fingerprint
            if kind == 'reopen_verify':
                session.complete_verification()
            env.flush_all()
            cr.commit()  # Disposable fixture only.
        gate = threading.Barrier(2)
        errors, results = [], []

        def worker(index):
            try:
                gate.wait(timeout=20)
                for attempt in range(6):
                    try:
                        with self.registry.cursor() as cr:
                            env = api.Environment(cr, fixture['users'][1 if kind == 'duplicate_approval' else index], {})
                            session = env['gt.packing.session'].browse(fixture['session'])
                            try:
                                if kind == 'duplicate_approval' or (kind in ('measure_approve', 'replace_approve') and index == 1):
                                    result = session.exception_action(fixture['exception'], 'approve',
                                        'Independent manager confirms item contents', fixture['fingerprint'])
                                elif kind == 'replace_approve':
                                    result = session.upload_photo(fixture['parcel'], 'open_box', encoded, 'sample-replacement.png',
                                        'image/png', replace_id=fixture['evidence'], reason='Replace blurred sample photograph')
                                elif kind == 'correction_verify' and index == 0:
                                    session.resume_packing()
                                    result = session.correct_scan(fixture['event'], 'Concurrent allocation correction')
                                elif kind in ('upload_verify', 'cancel_upload') and index == 0:
                                    result = session.upload_photo(fixture['parcel'], 'open_box', encoded, 'fixture.png', 'image/png')
                                elif kind == 'cancel_upload':
                                    result = session.cancel_session('Cancel during evidence upload')
                                elif kind == 'reopen_verify' and index == 0:
                                    result = session.reopen_verification('Reopen concurrent final review')
                                elif kind in ('upload_verify', 'reopen_verify', 'correction_verify'):
                                    result = session.complete_verification()
                                else:
                                    result = session.record_weight(fixture['parcel'], .81 + index * .01,
                                                                   'kg', 'Concurrent measurement correction')
                            except ValidationError as error:
                                cr.rollback()
                                results.append({'rejected': str(error)})
                                return
                            env.flush_all()
                            cr.commit()
                            results.append(result)
                        return
                    except (SerializationFailure, DeadlockDetected):
                        if attempt == 5:
                            raise
            except Exception as error:
                errors.append(repr(error))

        workers = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=50)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertFalse(errors, errors)
        self.assertEqual(len(results), 2)
        with self.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            session = env['gt.packing.session'].browse(fixture['session'])
            parcel = session.parcel_ids
            if kind == 'duplicate_approval':
                exception = env['gt.packing.exception'].browse(fixture['exception'])
                self.assertEqual(exception.state, 'approved')
                self.assertEqual(len(exception.review_history), 1)
            elif kind == 'measure_approve':
                self.assertFalse(session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'approved'))
                self.assertEqual(parcel.current_weight_id.revision, 2)
            elif kind == 'measure_measure':
                self.assertEqual(parcel.current_weight_id.revision, 3)
                self.assertEqual(len(parcel.weight_ids), 3)
            elif kind == 'upload_verify':
                self.assertEqual(len(parcel.evidence_ids), 1)
                if session.state == 'verified':
                    self.assertTrue(session.with_user(fixture['users'][0]).evaluate_readiness()['ready'])
            elif kind == 'cancel_upload':
                self.assertEqual(session.state, 'cancelled')
                self.assertLessEqual(len(parcel.evidence_ids), 1)
            elif kind == 'reopen_verify':
                actions = [event['action'] for event in session.workflow_history]
                if session.state == 'verified':
                    # Reopening may serialize first; a subsequent fresh verification is valid.
                    self.assertEqual(actions[-2:], ['reopen_verification', 'verified'])
                    self.assertTrue(session.final_fingerprint)
                    self.assertTrue(session.with_user(fixture['users'][0]).evaluate_readiness()['ready'])
                else:
                    self.assertEqual(session.state, 'review')
                    self.assertEqual(actions[-1], 'reopen_verification')
                    self.assertFalse(session.final_fingerprint)
            elif kind == 'replace_approve':
                self.assertFalse(session.exception_ids.filtered(lambda e: e.exception_type == 'missing_photo' and e.state == 'approved'))
                self.assertEqual(len(parcel.evidence_ids), 1)
                self.assertEqual(len(env['gt.packing.evidence'].with_context(active_test=False).search([('parcel_id', '=', parcel.id)])), 2)
            elif kind == 'correction_verify':
                if session.state == 'verified':
                    self.assertTrue(session.with_user(fixture['users'][0]).evaluate_readiness()['ready'])
                else:
                    self.assertEqual(session.state, 'packing')
                    self.assertEqual(session.line_ids.verified_qty, 0)
            self.assertNotEqual(session.picking_id.state, 'done')

    def test_T74_measurement_approval(self):
        self.race('measure_approve')

    def test_T75_upload_final_verification(self):
        self.race('upload_verify')

    def test_T76_duplicate_approval(self):
        self.race('duplicate_approval')

    def test_measurement_revisions(self):
        self.race('measure_measure')

    def test_cancellation_upload(self):
        self.race('cancel_upload')

    def test_reopening_verification(self):
        self.race('reopen_verify')

    def test_evidence_replacement_approval(self):
        self.race('replace_approve')

    def test_parcel_correction_verification(self):
        self.race('correction_verify')
