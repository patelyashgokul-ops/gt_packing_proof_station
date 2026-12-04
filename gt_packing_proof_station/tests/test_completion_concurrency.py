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
    def activation_race(self, new_picking=False):
        fixture = committed_fixture(self.registry, label='Activation scope race')
        with self.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            picking = env['stock.picking'].browse(fixture['picking'])
            operation = picking.picking_type_id.copy({'name': 'Activation ' + uuid.uuid4().hex})
            picking.write({'picking_type_id': operation.id, 'name': 'P4-ACTIVATION/' + uuid.uuid4().hex})
            fixture['operation'] = operation.id
            fixture['product'] = picking.move_ids.product_id.id
            env.flush_all()
            cr.commit()
        with self.registry.cursor() as old_cr:
            old = api.Environment(old_cr, fixture['users'][0], {})
            # Deliberately establish a snapshot before activation without locking scope.
            old['stock.picking'].browse(fixture['picking']).read(['name'])
            failures = []
            def activate():
                try:
                    with self.registry.cursor() as cr:
                        env = api.Environment(cr, fixture['users'][1], {})
                        service = env['gt.packing.policy']
                        with patch.object(type(service), '_enforcement_release_ready', return_value=True):
                            service.create({'name': 'Concurrent activation', 'active': True,
                                'operation_type_id': fixture['operation'], 'delivery_enforcement': True})
                        env.flush_all()
                        cr.commit()
                except Exception as error:
                    failures.append(repr(error))
            thread = threading.Thread(target=activate, daemon=True)
            thread.start()
            thread.join(50)
            assert not thread.is_alive() and not failures, failures
            try:
                if new_picking:
                    old['stock.picking'].create({'picking_type_id': fixture['operation'], 'name': 'P4-ACTIVATION/OLD/' + uuid.uuid4().hex,
                        'location_id': old['stock.picking.type'].browse(fixture['operation']).default_location_src_id.id,
                        'location_dest_id': old['stock.picking.type'].browse(fixture['operation']).default_location_dest_id.id})
                else:
                    old['stock.picking'].browse(fixture['picking']).with_context(skip_backorder=True).button_validate()
            except SerializationFailure:
                old_cr.rollback()
            else:
                raise AssertionError('An old snapshot bypassed policy activation.')
        with self.registry.cursor() as cr:
            env = api.Environment(cr, fixture['users'][0], {})
            picking = env['stock.picking'].browse(fixture['picking'])
            if new_picking:
                operation = env['stock.picking.type'].browse(fixture['operation'])
                picking = env['stock.picking'].create({'picking_type_id': operation.id, 'name': 'P4-ACTIVATION/NEW/' + uuid.uuid4().hex,
                    'location_id': operation.default_location_src_id.id, 'location_dest_id': operation.default_location_dest_id.id})
                product = env['product.product'].browse(fixture['product'])
                move = env['stock.move'].create({'picking_id': picking.id, 'product_id': product.id,
                    'uom_id': product.uom_id.id, 'product_uom_qty': 1, 'location_id': picking.location_id.id,
                    'location_dest_id': picking.location_dest_id.id})
                picking.action_confirm()
                move.quantity = 1
            try:
                picking.with_context(skip_backorder=True).button_validate()
            except ValidationError:
                pass
            else:
                raise AssertionError('Retry did not enforce packing after activation.')
            assert picking.state != 'done' and not picking.packing_completed_snapshot_ids

    def race(self, kind):
        fixture = committed_fixture(self.registry, label='Completion race ' + kind, serial=kind == 'serial', product_weight=1)
        with self.registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            session = env['gt.packing.session'].browse(fixture['session'])
            operation = session.picking_id.picking_type_id.copy({'name': 'Isolated ' + uuid.uuid4().hex})
            session.station_id.operation_type_ids = operation
            session.picking_id.write({'picking_type_id': operation.id, 'name': 'P4-RACE/' + uuid.uuid4().hex})
            policy_service = env['gt.packing.policy']
            with patch.object(type(policy_service), '_enforcement_release_ready', return_value=True):
                policy = policy_service.create({'name': 'Acceptance only', 'operation_type_id': operation.id,
                    'active': True, 'delivery_enforcement': True, 'require_weight_check': kind in ('approval', 'master_weight'),
                    'allow_weight_exception_approval': kind == 'approval'})
            update(session, {'policy_id': policy.id, 'policy_snapshot': policy._snapshot()})
            facts = session._delivery_facts()
            update(session, {'delivery_snapshot': facts, 'snapshot_fingerprint': fingerprint(facts)})
            session = session.with_user(fixture['users'][0])
            session.process_barcode(fixture['parcel'], fixture['barcode'], str(uuid.uuid4()), lot_code=fixture['lot'])
            if kind in ('duplicate', 'photo'):
                sample = io.BytesIO()
                Image.new('RGB', (32, 24), 'blue').save(sample, format='PNG')
                session.upload_photo(fixture['parcel'], 'other', base64.b64encode(sample.getvalue()).decode(),
                    'GENERATED-race-fixture.png', 'image/png', notes='Generated sample; not genuine shipment evidence')
            session.review_items()
            if kind == 'master_weight':
                session.record_weight(fixture['parcel'], 1)
            if kind == 'approval':
                session.record_weight(fixture['parcel'], .8)
                exception = session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'open')
                session.with_user(fixture['users'][1]).exception_action(exception.id, 'approve',
                    'Independent contents review accepts this specific variance', exception.input_fingerprint)
                fixture['exception'] = exception.id
                fixture['approval_fingerprint'] = exception.input_fingerprint
            session.complete_verification()
            assert session.state == 'verified'
            fixture['detail'] = session.picking_id.move_line_ids.id
            fixture['scan'] = session.parcel_ids.allocation_ids.source_scan_id.id
            if kind == 'photo':
                fixture['photo'] = session.parcel_ids.evidence_ids.id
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
                                elif kind == 'master_weight':
                                    session.line_ids.product_id.sudo().write({'weight': 2})
                                elif kind == 'policy':
                                    session.policy_id.revise_requirements({'require_shipping_label_photo': True},
                                        'Concurrent policy revision adds label verification')
                                elif kind == 'photo':
                                    session.reopen_verification('Replace blurred photograph after review')
                                    sample = io.BytesIO()
                                    Image.new('RGB', (32, 24), 'green').save(sample, format='PNG')
                                    session.upload_photo(fixture['parcel'], 'other', base64.b64encode(sample.getvalue()).decode(),
                                        'GENERATED-replacement.png', 'image/png', replace_id=fixture['photo'],
                                        reason='Replace blurred sample photograph before shipment')
                                elif kind == 'approval':
                                    session.exception_action(fixture['exception'], 'approve',
                                        'Attempt duplicate approval during completion', fixture['approval_fingerprint'])
                                elif kind == 'correction':
                                    session.reopen_verification('Recheck accepted item scan allocation')
                                    session.resume_packing()
                                    session.correct_scan(fixture['scan'], 'Remove incorrectly accepted allocation')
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
                if kind == 'photo':
                    assert session.parcel_ids.evidence_ids.filtered('active').id == fixture['photo']
                if kind == 'approval':
                    assert len(snapshots.content['exceptions']) == 1
                if kind == 'master_weight':
                    assert snapshots.content['parcels'][0]['expected_kg'] == 1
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

    def test_policy_revision_completion(self):
        self.race('policy')

    def test_evidence_replacement_completion(self):
        self.race('photo')

    def test_exception_approval_completion(self):
        self.race('approval')

    def test_parcel_correction_completion(self):
        self.race('correction')

    def test_activation_catches_old_transaction(self):
        self.activation_race()

    def test_activation_catches_new_picking(self):
        self.activation_race(new_picking=True)

    def test_product_weight_change_completion(self):
        self.race('master_weight')
