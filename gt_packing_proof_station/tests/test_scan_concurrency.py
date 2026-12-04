"""Real races with committed, independent fixtures in the disposable test database."""
import threading
import unittest
import uuid

from psycopg2.errors import SerializationFailure, DeadlockDetected
from odoo import api, SUPERUSER_ID
from odoo.exceptions import ValidationError


def committed_fixture(registry, serial=False, quantity=1, label='Race', product_weight=0):
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        token = uuid.uuid4().hex
        warehouse = env['stock.warehouse'].search([('company_id', '=', env.company.id)], limit=1)
        groups = [env.ref('gt_packing_proof_station.group_manager').id, env.ref('stock.group_stock_user').id]
        users = env['res.users'].with_context(no_reset_password=True).create([
            {'name': label + ' operator ' + str(i), 'login': 'p2_' + token + str(i),
             'password': 'packing-test-only', 'company_id': env.company.id,
             'company_ids': [(6, 0, env.company.ids)], 'group_ids': [(6, 0, groups)]} for i in range(2)])
        station = env['gt.packing.station'].create({'name': label, 'code': token,
            'warehouse_id': warehouse.id, 'authorized_user_ids': [(6, 0, users.ids)],
            'operation_type_ids': [(6, 0, warehouse.out_type_id.ids)]})
        product = env['product.product'].create({'name': label + ' item', 'barcode': token,
                                               'tracking': 'serial' if serial else False, 'weight': product_weight})
        picking = env['stock.picking'].create({'picking_type_id': warehouse.out_type_id.id,
            'location_id': warehouse.lot_stock_id.id, 'location_dest_id': env.ref('stock.stock_location_customers').id})
        move = env['stock.move'].create({'product_id': product.id, 'product_uom_qty': quantity,
            'uom_id': product.uom_id.id, 'picking_id': picking.id, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        lot_name = ''
        if serial:
            move.move_line_ids.unlink()
            lot = env['stock.lot'].create({'name': token, 'product_id': product.id, 'company_id': env.company.id})
            lot_name = lot.name
            env['stock.move.line'].create({'move_id': move.id, 'picking_id': picking.id,
                'product_id': product.id, 'uom_id': product.uom_id.id, 'quantity': 1, 'lot_id': lot.id,
                'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        else:
            move.quantity = quantity
        service = env['gt.packing.session'].with_user(users[0])
        session = service.browse(service.start_packing(picking.id, station.id)['id'])
        session.parcel_action('create', reference='Race parcel')
        result = {'users': users.ids, 'session': session.id, 'parcel': session.parcel_ids.id,
                  'barcode': token, 'lot': lot_name, 'picking': picking.id, 'station': station.id}
        env.flush_all()
        cr.commit()  # Fixture only; never called by a business method.
        return result


def run_race(registry, kind):
    fixture = committed_fixture(registry, serial=kind == 'serial')
    gate = threading.Barrier(2)
    results, errors = [], []
    key = str(uuid.uuid4())

    def worker(index):
        try:
            gate.wait(timeout=20)
            for attempt in range(5):
                try:
                    with registry.cursor() as cr:
                        uid = fixture['users'][0 if kind == 'duplicate' else index]
                        env = api.Environment(cr, uid, {})
                        session = env['gt.packing.session'].browse(fixture['session'])
                        request = key if kind == 'duplicate' else str(uuid.uuid4())
                        result = session.process_barcode(fixture['parcel'], fixture['barcode'], request,
                                                         lot_code=fixture['lot'])
                        env.flush_all()
                        cr.commit()
                        results.append(result)
                    break
                except (SerializationFailure, DeadlockDetected):
                    if attempt == 4:
                        raise
        except Exception as exc:
            errors.append(repr(exc))

    workers = [threading.Thread(target=worker, args=(index,), daemon=True) for index in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=45)
    assert not any(w.is_alive() for w in workers), 'Race timed out'
    assert not errors, errors
    assert len(results) == 2, results
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        session = env['gt.packing.session'].browse(fixture['session'])
        assert session.line_ids.verified_qty == 1, session.line_ids.verified_qty
        events = env['gt.packing.scan'].search([('session_id', '=', session.id)])
        if kind == 'duplicate':
            assert len(events) == 1 and results[0] == results[1], results
        else:
            assert sorted(r['accepted'] for r in results) == [False, True], results
    return {'kind': kind, 'results': results, 'verified': 1}


def run_mutation_race(registry, kind):
    fixture = committed_fixture(registry)
    with registry.cursor() as cr:
        env = api.Environment(cr, fixture['users'][0], {})
        session = env['gt.packing.session'].browse(fixture['session'])
        event_id = False
        if kind == 'correction':
            event_id = session.process_barcode(fixture['parcel'], fixture['barcode'], str(uuid.uuid4()))['event_ids'][0]
        if kind == 'creation':
            session.cancel_session('Test concurrent new revision')
        if kind == 'supersede':
            session.picking_id.move_ids.product_uom_qty = 2
        env.flush_all()
        cr.commit()
    gate = threading.Barrier(2)
    results, errors = [], []

    def worker(index):
        try:
            gate.wait(timeout=20)
            for attempt in range(5):
                try:
                    with registry.cursor() as cr:
                        env = api.Environment(cr, fixture['users'][index], {})
                        session = env['gt.packing.session'].browse(fixture['session'])
                        try:
                            if kind == 'parcel':
                                result = session.parcel_action('create', reference='Shared parcel')
                            elif kind == 'correction':
                                result = session.correct_scan(event_id, 'Concurrent reversal')
                            elif kind == 'creation':
                                result = session.start_packing(fixture['picking'], fixture['station'])
                            elif index == 0:
                                result = session.process_barcode(fixture['parcel'], fixture['barcode'], str(uuid.uuid4()))
                            elif kind == 'cancel':
                                result = session.cancel_session('Cancellation race')
                            else:
                                result = session.supersede_session('Stock changed')
                        except ValidationError as exc:
                            cr.rollback()
                            results.append({'error': str(exc)})
                            break
                        env.flush_all()
                        cr.commit()
                        results.append(result)
                    break
                except (SerializationFailure, DeadlockDetected):
                    if attempt == 4:
                        raise
        except Exception as exc:
            errors.append(repr(exc))

    workers = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=45)
    assert not errors and len(results) == 2, (errors, results)
    with registry.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        session = env['gt.packing.session'].browse(fixture['session'])
        if kind == 'parcel':
            assert len(session.parcel_ids.filtered(lambda p: p.parcel_reference == 'Shared parcel')) == 1
        elif kind == 'correction':
            assert session.line_ids.verified_qty == 0
            assert env['gt.packing.scan'].search_count([('reversed_event_id', '=', event_id)]) == 1
        elif kind == 'cancel':
            assert session.state == 'cancelled' and session.line_ids.verified_qty <= 1
        elif kind == 'supersede':
            assert session.state == 'superseded' and session.line_ids.verified_qty == 0
            current = env['gt.packing.session'].search([('previous_session_id', '=', session.id)])
            assert len(current) == 1 and current.line_ids.verified_qty == 0
        else:
            assert results[0]['id'] == results[1]['id']
    return results


class TestScanConcurrency(unittest.TestCase):
    """Run by .test/concurrency.py outside Odoo's registry-locked test loader."""
    def test_T36_last_unit(self):
        run_race(self.registry, 'last_unit')

    def test_T37_same_serial(self):
        run_race(self.registry, 'serial')

    def test_T38_duplicate(self):
        run_race(self.registry, 'duplicate')

    def test_concurrent_parcel_reference(self):
        run_mutation_race(self.registry, 'parcel')

    def test_concurrent_correction(self):
        run_mutation_race(self.registry, 'correction')

    def test_cancel_during_scan(self):
        run_mutation_race(self.registry, 'cancel')

    def test_supersede_during_scan(self):
        run_mutation_race(self.registry, 'supersede')

    def test_concurrent_session_resume(self):
        run_mutation_race(self.registry, 'creation')
