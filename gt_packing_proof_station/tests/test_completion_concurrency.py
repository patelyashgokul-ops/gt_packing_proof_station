"""Independent committed cursor races; exclusively disposable acceptance databases."""
import threading
import unittest
import uuid
import base64
import io
from PIL import Image
from unittest.mock import patch
from psycopg2.errors import SerializationFailure, DeadlockDetected
from odoo import api, SUPERUSER_ID
from odoo.exceptions import ValidationError
from .test_scan_concurrency import committed_fixture
from ..models.workflow import update
from ..models.foundation import fingerprint


class TestCompletionConcurrency(unittest.TestCase):
    def race(self, kind):
        fixture = committed_fixture(self.registry, label='Completion race ' + kind, serial=kind == 'serial')
        with self.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            session = env['gt.packing.session'].browse(fixture['session'])
            operation = session.picking_id.picking_type_id.copy({'name': 'Isolated ' + uuid.uuid4().hex})
            session.station_id.operation_type_ids = operation
            session.picking_id.write({'picking_type_id': operation.id, 'name': 'P4-RACE/' + uuid.uuid4().hex})
            policy_service = env['gt.packing.policy']
            with patch.object(type(policy_service), '_enforcement_release_ready', return_value=True):
                policy = policy_service.create({'name': 'Acceptance only', 'operation_type_id': operation.id,
                    'active': True, 'delivery_enforcement': True})
            update(session, {'policy_id': policy.id, 'policy_snapshot': policy._snapshot()})
            facts = session._delivery_facts()
            update(session, {'delivery_snapshot': facts, 'snapshot_fingerprint': fingerprint(facts)})
            session = session.with_user(fixture['users'][0])
            session.process_barcode(fixture['parcel'], fixture['barcode'], str(uuid.uuid4()), lot_code=fixture['lot'])
            if kind == 'duplicate':
                sample = io.BytesIO()
                Image.new('RGB', (32, 24), 'blue').save(sample, format='PNG')
                session.upload_photo(fixture['parcel'], 'other', base64.b64encode(sample.getvalue()).decode(),
                    'GENERATED-race-fixture.png', 'image/png', notes='Generated sample; not genuine shipment evidence')
            session.review_items()
            session.complete_verification()
            assert session.state == 'verified'
            fixture['detail'] = session.picking_id.move_line_ids.id
            if kind == 'serial':
                fixture['substitute'] = env['stock.lot'].create({'name': 'Substitute ' + uuid.uuid4().hex,
                    'product_id': session.line_ids.product_id.id, 'company_id': env.company.id}).id
            env.flush_all()
            cr.commit()  # Disposable fixture, never production business methods.
        barrier = threading.Barrier(2)
        results, errors = [], []

        def worker(index):
            try:
                barrier.wait(timeout=30)
                for attempt in range(6):
                    try:
                        with self.registry.cursor() as cr:
                            env = api.Environment(cr, fixture['users'][index], {})
                            session = env['gt.packing.session'].browse(fixture['session'])
                            try:
                                if index == 0 or kind == 'duplicate':
                                    session.picking_id.with_context(skip_backorder=True).button_validate()
                                elif kind == 'reopen':
                                    session.reopen_verification('Independent concurrent review request')
                                elif kind == 'quantity':
                                    env['stock.move.line'].browse(fixture['detail']).quantity = 2
                                elif kind == 'serial':
                                    env['stock.move.line'].browse(fixture['detail']).lot_id = fixture['substitute']
                                env.flush_all()
                                cr.commit()
                                results.append('success')
                            except ValidationError:
                                cr.rollback()
                                results.append('blocked')
                            break
                    except (SerializationFailure, DeadlockDetected):
                        if attempt == 5:
                            raise
            except Exception as error:
                errors.append(repr(error))

        threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(55)
        assert not any(t.is_alive() for t in threads), 'Completion race timed out'
        assert not errors, errors
        assert len(results) == 2, results
        with self.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            session = env['gt.packing.session'].browse(fixture['session'])
            snapshots = session.shipment_snapshot_ids
            assert len(snapshots) <= 1
            if session.picking_id.state == 'done':
                assert session.state == 'completed' and len(snapshots) == 1
                if kind == 'quantity':
                    assert session.picking_id.move_line_ids.quantity == 1
                if kind == 'serial':
                    assert session.picking_id.move_line_ids.lot_id.name == fixture['lot']
            else:
                assert session.state != 'completed' and not snapshots
            if kind == 'duplicate':
                assert session.picking_id.state == 'done' and len(snapshots) == 1
                actor = session.with_user(fixture['users'][0])
                actor.picking_id.carrier_tracking_ref = 'SAMPLE-MANUAL-TRACKING'
                snapshots.with_user(fixture['users'][0]).append_amendment('Sample fixture reference clarification after dispatch')
                env.flush_all()
                cr.commit()  # Committed preservation fixture only.
        return results

    def test_T33_reopen_completion(self):
        self.race('reopen')

    def test_T34_quantity_completion(self):
        self.race('quantity')

    def test_T35_serial_completion(self):
        self.race('serial')

    def test_T36_duplicate_completion(self):
        self.race('duplicate')
