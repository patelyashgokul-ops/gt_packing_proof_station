"""Phase 2 services. Public entry points authorize first; private writers accept server values only."""
import math
import uuid

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from .foundation import Audit, fingerprint


def insert(env, model, values):
    # Narrow elevation for immutable audit children, after service parent checks.
    records = super(Audit, env[model].sudo()).create(values)
    event_types = {'gt.packing.scan': 'scan_recorded', 'gt.packing.weight': 'weight_recorded',
        'gt.packing.evidence': 'photo_uploaded', 'gt.packing.exception': 'exception_detected'}
    if model in event_types and 'gt.packing.audit.event' in env:
        for record in records:
            action = event_types[model]
            reason = ''
            previous, current = {}, {'record_id': record.id}
            if model == 'gt.packing.scan':
                action = 'scan_corrected' if record.event_type == 'reversal' or record.origin_event_id else 'scan_' + record.result
                reason = record.result_reason or ''
                current.update(quantity=record.quantity, result=record.result)
            elif model == 'gt.packing.weight':
                action = 'weight_corrected' if record.superseded_id else 'weight_recorded'
                reason = record.correction_reason or ''
                current.update(actual_weight_kg=record.actual_weight_kg,
                    expected_weight_kg=record.expected_weight_kg, outcome=record.outcome)
                if record.superseded_id:
                    previous = {'record_id': record.superseded_id.id,
                        'actual_weight_kg': record.superseded_id.actual_weight_kg,
                        'outcome': record.superseded_id.outcome}
            elif model == 'gt.packing.evidence':
                action = 'photo_replaced' if record.superseded_id else 'photo_uploaded'
                reason = record.replacement_reason or ''
                current.update(category=record.evidence_type, checksum=record.content_checksum)
                if record.superseded_id:
                    previous = {'record_id': record.superseded_id.id,
                        'checksum': record.superseded_id.content_checksum}
            record.session_id._audit(action, reason, details={
                '_source_event': True,
                'record_model': model, 'record_id': record.id,
                'parcel_id': record.parcel_id.id,
                'product_id': record.product_id.id if model == 'gt.packing.scan' else False,
                'previous': previous, 'new': current,
                'result': record.result if model == 'gt.packing.scan' else 'success'})
    if model == 'gt.packing.allocation' and 'gt.packing.audit.event' in env:
        for record in records:
            record.session_id._audit('parcel_allocation_changed', details={'_source_event': True,
                'parcel_id': record.parcel_id.id, 'product_id': record.packing_line_id.product_id.id,
                'previous': {'quantity': 0}, 'new': {'quantity': record.quantity},
                'record_model': model, 'record_id': record.id})
    return records


def update(record, values):
    previous = {r.id: r.quantity for r in record} if record._name == 'gt.packing.allocation' and 'quantity' in values else {}
    result = super(Audit, record.sudo()).write(values)
    for allocation in record if previous else []:
        if previous[allocation.id] != allocation.quantity:
            allocation.session_id._audit('parcel_allocation_changed', details={'_source_event': True,
                'parcel_id': allocation.parcel_id.id, 'product_id': allocation.packing_line_id.product_id.id,
                'previous': {'quantity': previous[allocation.id]}, 'new': {'quantity': allocation.quantity},
                'record_model': allocation._name, 'record_id': allocation.id})
    return result


class Policy(models.Model):
    _inherit = 'gt.packing.policy'
    allow_manual_verification = fields.Boolean(default=False)
    allow_quantity_entry = fields.Boolean(default=False)

    def _snapshot(self):
        return dict(super()._snapshot(), allow_manual_verification=self.allow_manual_verification,
                    allow_quantity_entry=self.allow_quantity_entry)


class Session(models.Model):
    _inherit = 'gt.packing.session'
    item_reviewed_at = fields.Datetime()
    item_reviewed_by = fields.Many2one('res.users')
    workflow_history = fields.Json(default=list)
    lock_version = fields.Integer(default=0)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            record._audit('create')
        return records

    def _authorize(self):
        self.ensure_one()
        if not self.exists() or not self.env.user.has_group('gt_packing_proof_station.group_operator'):
            raise AccessError(_('Packing role and existing session required.'))
        self.check_access('read')
        self.picking_id.check_access('read')
        self.station_id.check_access('read')
        if self.company_id not in self.env.companies or self.env.user not in self.station_id.authorized_user_ids:
            raise AccessError(_('Station authorization required.'))

    def _lock(self):
        self._authorize()
        self.env.flush_all()
        # Shared lock order for scans, corrections, review, cancellation and revision.
        self.env.cr.execute('UPDATE stock_picking SET packing_lock_version=COALESCE(packing_lock_version,0)+1 WHERE id=%s', [self.picking_id.id])
        self.env.cr.execute('SELECT id FROM stock_move WHERE picking_id=%s ORDER BY id FOR UPDATE', [self.picking_id.id])
        self.env.cr.execute('SELECT id FROM stock_move_line WHERE picking_id=%s ORDER BY id FOR UPDATE', [self.picking_id.id])
        # A write also forces conflicting REPEATABLE READ transactions to retry.
        self.env.cr.execute('UPDATE gt_packing_session SET lock_version=COALESCE(lock_version,0)+1 WHERE id=%s', [self.id])
        self.env.invalidate_all()
        self._authorize()

    def _audit(self, action, reason='', details=None):
        update(self, {'workflow_history': [*(self.workflow_history or []), {
            'action': action, 'reason': reason, 'actor': self.env.uid,
            'at': fields.Datetime.to_string(fields.Datetime.now()), 'details': details or {}}]})

    def _delivery_facts(self):
        facts = super()._delivery_facts()
        p = self.picking_id
        facts.update(company=p.company_id.id, warehouse=p.picking_type_id.warehouse_id.id,
                     picked_moves=[(m.id, m.picked) for m in p.move_ids.sorted('id')],
                     picked_details=[(d.id, d.picked) for d in p.move_line_ids.sorted('id')],
                     unit_precision=self.env['decimal.precision'].precision_get('Product Unit'),
                     detail_units=[(d.id, d.uom_id.factor, d.uom_id.parent_path) for d in p.move_line_ids.sorted('id')],
                     tracking=[(m.id, m.product_id.tracking, m.product_id.type,
                                m.uom_id.factor, m.product_id.uom_id.id,
                                m.product_id.uom_id.factor) for m in p.move_ids.sorted('id')])
        return facts

    def _current(self):
        if fingerprint(self._delivery_facts()) != self.snapshot_fingerprint:
            return False
        return self.picking_id.state not in ('done', 'cancel')

    def _packing(self):
        if self.state != 'packing':
            raise ValidationError(_('This action requires Packing state. Resume packing first.'))
        if not self.station_id.active:
            raise ValidationError(_('Station is archived.'))
        if (self.picking_id.picking_type_id not in self.station_id.operation_type_ids
                or self.picking_id.picking_type_id.warehouse_id != self.station_id.warehouse_id
                or self.station_id.company_id != self.company_id):
            raise ValidationError(_('Station configuration no longer matches this shipment.'))

    @api.model
    def station_options(self):
        if not self.env.user.has_group('gt_packing_proof_station.group_operator'):
            raise AccessError(_('Packing role required.'))
        return self.env['gt.packing.station'].search_read([
            ('authorized_user_ids', 'in', [self.env.uid]), ('active', '=', True)], ['name'], limit=100)

    @api.model
    def delivery_search(self, station_id, query=''):
        station = self.env['gt.packing.station'].browse(station_id).exists()
        station.check_access('read')
        if not station or not station.active or self.env.user not in station.authorized_user_ids:
            raise AccessError(_('Authorized active station required.'))
        query = str(query).strip()[:120]
        domain = [('company_id', '=', station.company_id.id),
                  ('picking_type_id', 'in', station.operation_type_ids.ids), ('state', 'not in', ['done', 'cancel'])]
        if query:
            domain += ['|', '|', '|', ('name', 'ilike', query), ('origin', 'ilike', query),
                       ('partner_id.name', 'ilike', query), ('carrier_tracking_ref', 'ilike', query)]
        pickings = self.env['stock.picking'].search(domain, limit=30, order='id desc')
        sessions = self.search([('picking_id', 'in', pickings.ids), ('state', 'not in', ['cancelled', 'superseded'])])
        by_picking = {s.picking_id.id: s for s in sessions}
        return [{'id': p.id, 'name': p.name, 'customer': p.partner_id.display_name or '',
                 'origin': p.origin or '', 'session': by_picking[p.id].name if p.id in by_picking else '',
                 'state': by_picking[p.id].state if p.id in by_picking else ''} for p in pickings]

    @api.model
    def start_packing(self, picking_id, station_id):
        # Validate native access before searching audit records or locking IDs.
        picking = self.env['stock.picking'].browse(picking_id).exists()
        station = self.env['gt.packing.station'].browse(station_id).exists()
        picking.check_access('read')
        station.check_access('read')
        if not picking or not station or not station.active or self.env.user not in station.authorized_user_ids:
            raise AccessError(_('Authorized delivery and active station required.'))
        if (picking.company_id not in self.env.companies or station.company_id != picking.company_id
                or picking.picking_type_id not in station.operation_type_ids
                or picking.picking_type_id.warehouse_id != station.warehouse_id
                or picking.picking_type_id.code != 'outgoing' or picking.state in ('done', 'cancel')):
            raise ValidationError(_('Ineligible outgoing delivery for this station.'))
        self.env.flush_all()
        self.env.cr.execute('UPDATE stock_picking SET packing_lock_version=COALESCE(packing_lock_version,0)+1 WHERE id=%s', [picking.id])
        self.env.invalidate_all()
        # Elevate only to detect a hidden duplicate; never return its data.
        current = self.sudo().search([('picking_id', '=', picking.id), ('state', 'not in', ['cancelled', 'superseded'])], limit=1)
        if current:
            session = self.browse(current.id)
            session._authorize()
            if session.station_id != station:
                raise ValidationError(_('Resume using the session workstation.'))
        else:
            previous = self.search([('picking_id', '=', picking.id)], order='revision desc', limit=1)
            session = self.create({'picking_id': picking.id, 'station_id': station.id,
                                   'previous_session_id': previous.id})
        session._lock()
        if session.state == 'draft':
            if session.line_ids:
                raise ValidationError(_('Draft already contains requirements; supervisor review required.'))
            values = session._requirements()
            if not values:
                raise ValidationError(_('Assign the intended shipment in Inventory before packing.'))
            insert(self.env, 'gt.packing.line', values)
            facts = session._delivery_facts()
            update(session, {'state': 'packing', 'delivery_snapshot': facts, 'snapshot_fingerprint': fingerprint(facts)})
            session._audit('start')
        if session.state not in ('packing', 'review'):
            raise ValidationError(_('Session cannot be resumed.'))
        return session.station_state()

    def _requirements(self):
        self.ensure_one()
        values = []
        serials = set()
        has_picked = any(m.picked for m in self.picking_id.move_ids if m.state not in ('cancel', 'done'))
        for move in self.picking_id.move_ids.sorted('id'):
            if move.state == 'cancel':
                continue
            if has_picked and not move.picked:
                continue
            if move.state in ('draft', 'done') or move.product_id.type != 'consu':
                raise ValidationError(_('Confirm stock moves for shippable goods before packing.'))
            if any(d.quantity < 0 for d in move.move_line_ids):
                raise ValidationError(_('Negative stock detail quantity is unsupported.'))
            details = move.move_line_ids.filtered(lambda d: d.quantity > 0 and (not move.picked or d.picked))
            total = sum(d.uom_id._compute_quantity(d.quantity, move.uom_id, round=False) for d in details)
            if move.uom_id.compare(total, move._get_picked_quantity()) or move.uom_id.compare(total, move.product_uom_qty) > 0:
                raise ValidationError(_('Ambiguous shipment quantities. Resolve stock assignment first.'))
            for detail in details:
                if detail.product_id != move.product_id or detail.company_id != self.company_id:
                    raise ValidationError(_('Stock detail product or company mismatch. Resolve stock assignment first.'))
                if not detail.uom_id._has_common_reference(move.uom_id):
                    raise ValidationError(_('Incompatible shipment UoM.'))
                qty = detail.uom_id._compute_quantity(detail.quantity, move.uom_id, round=False)
                product = move.product_id
                if product.tracking and (not detail.lot_id or detail.lot_id.product_id != product):
                    raise ValidationError(_('Assign intended lots or serials in Inventory first.'))
                if product.tracking == 'serial':
                    base = detail.uom_id._compute_quantity(detail.quantity, product.uom_id, round=False)
                    if product.uom_id.compare(base, 1) or detail.lot_id.id in serials or move.uom_id != product.uom_id:
                        raise ValidationError(_('Serial shipment needs unique one-unit assignments in product UoM.'))
                    serials.add(detail.lot_id.id)
                values.append({'session_id': self.id, 'stock_move_id': move.id,
                               'stock_move_line_id': detail.id, 'stock_detail_snapshot_id': detail.id, 'product_id': product.id,
                               'product_uom_id': move.uom_id.id, 'expected_qty': qty,
                               'lot_id': detail.lot_id.id, 'tracking_snapshot': product.tracking or 'none',
                               'product_barcode_snapshot': product.barcode})
        return values

    def parcel_action(self, action, parcel_id=False, reference=''):
        self._lock()
        self._packing()
        if not self._current():
            raise ValidationError(_('Delivery Changed. Supersede this session and rescan.'))
        reference = str(reference).strip()
        if action in ('create', 'rename') and (not reference or len(reference) > 80):
            raise ValidationError(_('A parcel reference of 1–80 characters is required.'))
        if action == 'create':
            if self.parcel_ids.filtered(lambda p: p.parcel_reference == reference):
                raise ValidationError(_('Parcel reference already exists.'))
            parcel = insert(self.env, 'gt.packing.parcel', {'session_id': self.id, 'name': reference, 'parcel_reference': reference})
        else:
            parcel = self._parcel(parcel_id)
            if action == 'rename':
                if parcel.evidence_ids:
                    raise ValidationError(_('A parcel with evidence cannot be renamed.'))
                if self.parcel_ids.filtered(lambda p: p != parcel and p.parcel_reference == reference):
                    raise ValidationError(_('Parcel reference already exists.'))
                update(parcel, {'name': reference, 'parcel_reference': reference})
            elif action == 'remove':
                if (parcel.allocation_ids or parcel.evidence_ids or
                        self.env['gt.packing.scan'].search_count([('parcel_id', '=', parcel.id)])
                        or self.exception_ids.filtered(lambda e: e.parcel_id == parcel)):
                    raise ValidationError(_('Parcel has historical records and must be preserved.'))
                super(Audit, parcel.sudo()).unlink()
            else:
                raise ValidationError(_('Unsupported parcel action.'))
        self._audit('parcel_' + action, reference)
        return self.station_state()

    def _parcel(self, parcel_id):
        parcel = self.env['gt.packing.parcel'].browse(parcel_id).exists()
        parcel.check_access('read')
        if not parcel or parcel.session_id != self:
            raise AccessError(_('Select a parcel belonging to this session.'))
        return parcel

    def _exception(self, code, message, parcel=False, persistent=False):
        existing = self.exception_ids.filtered(lambda e: e.exception_type == code and e.state == 'open'
                                               and (persistent or e.parcel_id == parcel))
        if not existing:
            insert(self.env, 'gt.packing.exception', {'session_id': self.id, 'parcel_id': parcel.id if parcel else False,
                'exception_type': code, 'severity': 'blocking' if persistent else 'warning',
                'description': message, 'detected_at': fields.Datetime.now(), 'detected_by': self.env.uid,
                'state': 'open' if persistent else 'resolved',
                'resolution_reason': False if persistent else _('Rejected attempt; no allocation changed.'),
                'reviewed_by': False if persistent else self.env.uid,
                'reviewed_at': False if persistent else fields.Datetime.now()})

    def process_barcode(self, parcel_id, barcode, request_uuid, quantity=1, lot_code='',
                        uom_id=False, product_id=False, method='scan', reason=''):
        self._lock()
        parcel = self._parcel(parcel_id)
        try:
            request_uuid = str(uuid.UUID(str(request_uuid)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValidationError(_('Valid request UUID required.')) from exc
        if method not in ('scan', 'manual'):
            raise ValidationError(_('Unsupported verification method.'))
        if not isinstance(barcode, str) or len(barcode) > 256 or not isinstance(lot_code, str) or len(lot_code) > 256:
            raise ValidationError(_('Barcode input is too long or invalid.'))
        # Canonical payload retains numeric type/value; invalid quantities still get a rejected event.
        payload = fingerprint({'parcel': parcel.id, 'barcode': barcode, 'quantity': str(quantity), 'lot': lot_code,
                               'uom': uom_id, 'product': product_id, 'method': method, 'reason': reason})
        existing = self.env['gt.packing.scan'].search([('session_id', '=', self.id), ('request_uuid', '=', request_uuid)], limit=1)
        if existing:
            if existing.operator_id != self.env.user:
                raise AccessError(_('Request UUID belongs to another operator.'))
            if existing.payload_fingerprint != payload:
                raise ValidationError(_('Request UUID reused with changed payload.'))
            return existing.response_snapshot
        self._packing()
        line = self.env['gt.packing.line']
        product = self.env['product.product']
        qty = 0.0
        code, message = '', ''
        if not self._current():
            code, message = 'delivery_changed', _('Delivery Changed. Supersede the session and rescan.')
        try:
            if isinstance(quantity, bool):
                raise ValueError()
            qty = float(quantity)
            if not math.isfinite(qty) or qty <= 0:
                raise ValueError()
        except (ValueError, TypeError, OverflowError):
            qty = 0.0
            code, message = code or 'invalid_uom', message or _('Quantity must be positive and finite.')
        if not code:
            if method == 'manual':
                if (not (self.policy_snapshot or {}).get('allow_manual_verification')
                        or not self.env.user.has_group('gt_packing_proof_station.group_supervisor') or not str(reason).strip()):
                    raise AccessError(_('Manual verification requires policy permission, supervisor role and reason.'))
                product = self.line_ids.product_id.filtered(lambda p: p.id == product_id)
            else:
                product = self.env['product.product'].search([('barcode', '=', barcode)], limit=3)
            if len(product) > 1:
                # Explicit supervisor resolution remains barcode-bound, never trusts a product match.
                if self.env.user.has_group('gt_packing_proof_station.group_supervisor') and product_id in product.ids:
                    product = product.filtered(lambda p: p.id == product_id)
                else:
                    code, message = 'ambiguous_barcode', _('Ambiguous Barcode. Supervisor must explicitly select a matching product.')
            elif not product:
                code, message = 'unknown_barcode', _('Unknown Barcode')
        if not code:
            candidates = self.line_ids.filtered(lambda l: l.product_id == product)
            if not candidates:
                code, message = 'wrong_product', _('Wrong Product')
            elif product.tracking:
                lots = self.env['stock.lot'].search([('product_id', '=', product.id), ('name', '=', lot_code),
                    ('company_id', 'in', [False, self.company_id.id])], limit=3)
                if len(lots) > 1:
                    code, message = 'ambiguous_barcode', _('Ambiguous tracking identity. Resolve stock lot names first.')
                elif not lot_code or not lots or lots not in candidates.lot_id:
                    code = 'serial_mismatch' if product.tracking == 'serial' else 'lot_mismatch'
                    message = _('Scan the assigned lot or serial identity. Generic product scans are insufficient.')
                else:
                    candidates = candidates.filtered(lambda l: l.lot_id == lots)
            if not code:
                unit = self.env['uom.uom'].browse(uom_id).exists() if uom_id else product.uom_id
                unit.check_access('read')
                if not unit or unit.factor <= 0 or product.uom_id.factor <= 0 or not unit._has_common_reference(product.uom_id):
                    code, message = 'invalid_uom', _('Incompatible UoM')
                elif (qty != 1 or unit != product.uom_id) and not (self.policy_snapshot or {}).get('allow_quantity_entry'):
                    raise AccessError(_('Quantity entry is disabled by the session policy.'))
                else:
                    base_qty = unit._compute_quantity(qty, product.uom_id, round=False)
                    if product.uom_id.is_zero(base_qty) or abs(base_qty - product.uom_id.round(base_qty)) > 1e-9:
                        code, message = 'invalid_uom', _('Quantity exceeds supported UoM precision.')
                    elif product.uom_id == self.env.ref('uom.product_uom_unit') and abs(base_qty - round(base_qty)) > 1e-9:
                        code, message = 'invalid_uom', _('This product requires whole units.')
                    elif product.tracking == 'serial' and product.uom_id.compare(base_qty, 1):
                        code, message = 'serial_mismatch', _('Serial verification requires exactly one unit.')
                    else:
                        # One request may span multiple stock details. Allocate only after full validation.
                        parts, remaining = [], base_qty
                        for candidate in candidates.sorted('id'):
                            available = candidate.product_uom_id._compute_quantity(candidate.expected_qty - candidate.verified_qty,
                                                                                  product.uom_id, round=False)
                            take = min(max(0, available), remaining)
                            if take > 0:
                                parts.append((candidate, product.uom_id._compute_quantity(take, candidate.product_uom_id, round=False)))
                                remaining -= take
                        if product.uom_id.compare(remaining, 0) > 0:
                            code = 'duplicate_serial' if product.tracking == 'serial' else 'excess_quantity'
                            message = _('Duplicate Serial') if product.tracking == 'serial' else _('Excess Quantity')
        events = []
        if not code:
            # A request produces one root event plus explicit child events for split details.
            for index, (line, amount) in enumerate(parts):
                event = insert(self.env, 'gt.packing.scan', {'session_id': self.id, 'parcel_id': parcel.id,
                    'packing_line_id': line.id, 'product_id': product.id, 'lot_id': line.lot_id.id,
                    'barcode': barcode or _('Manual verification'), 'quantity': amount, 'event_type': 'scan',
                    'result': 'accepted', 'result_reason': reason, 'operator_id': self.env.uid,
                    'scanned_at': fields.Datetime.now(), 'request_uuid': request_uuid if index == 0 else str(uuid.uuid4()),
                    'payload_fingerprint': payload, 'verification_method': method})
                insert(self.env, 'gt.packing.allocation', {'session_id': self.id, 'parcel_id': parcel.id,
                    'packing_line_id': line.id, 'quantity': amount, 'source_scan_id': event.id})
                events.append(event)
            message = _('Accepted')
        else:
            event = insert(self.env, 'gt.packing.scan', {'session_id': self.id, 'parcel_id': parcel.id,
                'barcode': barcode or _('Empty barcode'), 'quantity': qty, 'event_type': 'scan', 'result': 'rejected',
                'result_reason': message, 'operator_id': self.env.uid, 'scanned_at': fields.Datetime.now(),
                'request_uuid': request_uuid, 'payload_fingerprint': payload, 'verification_method': method})
            events.append(event)
            self._exception(code, message, parcel, persistent=code == 'delivery_changed')
        response = {'accepted': not bool(code), 'code': code or 'accepted', 'message': message,
                    'event_ids': [e.id for e in events], 'request_uuid': request_uuid}
        update(events[0], {'response_snapshot': response})
        return response

    def correct_scan(self, event_id, reason, destination_parcel_id=False):
        self._lock()
        self._packing()
        if not self._current():
            raise ValidationError(_('Delivery Changed. Supersede this session.'))
        if not str(reason).strip():
            raise ValidationError(_('Correction reason required.'))
        event = self.env['gt.packing.scan'].browse(event_id).exists()
        event.check_access('read')
        if not event or event.session_id != self:
            raise AccessError(_('Scan does not belong to this session.'))
        if event.operator_id != self.env.user and not self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            raise AccessError(_('Supervisor required to correct another operator’s scan.'))
        if event.result != 'accepted' or event.event_type != 'scan':
            raise ValidationError(_('Only accepted scan allocations can be corrected.'))
        allocation = self.env['gt.packing.allocation'].search([('source_scan_id', '=', event.id)])
        if len(allocation) != 1 or allocation.quantity <= 0:
            raise ValidationError(_('Scan already reversed or missing allocation.'))
        destination = self._parcel(destination_parcel_id) if destination_parcel_id else False
        if destination == event.parcel_id:
            raise ValidationError(_('Select a different destination parcel.'))
        vals = {'session_id': self.id, 'parcel_id': event.parcel_id.id, 'packing_line_id': event.packing_line_id.id,
                'product_id': event.product_id.id, 'lot_id': event.lot_id.id, 'barcode': event.barcode,
                'quantity': event.quantity, 'event_type': 'reversal', 'result': 'accepted', 'result_reason': reason,
                'operator_id': self.env.uid, 'scanned_at': fields.Datetime.now(), 'request_uuid': str(uuid.uuid4()),
                'reversed_event_id': event.id, 'verification_method': 'correction'}
        insert(self.env, 'gt.packing.scan', vals)
        update(allocation, {'quantity': 0})
        if destination:
            vals.update(parcel_id=destination.id, event_type='scan', reversed_event_id=False,
                        request_uuid=str(uuid.uuid4()), origin_event_id=event.id)
            moved = insert(self.env, 'gt.packing.scan', vals)
            insert(self.env, 'gt.packing.allocation', {'session_id': self.id, 'parcel_id': destination.id,
                'packing_line_id': event.packing_line_id.id, 'quantity': event.quantity, 'source_scan_id': moved.id})
        update(self, {'item_reviewed_at': False, 'item_reviewed_by': False})
        self._audit('transfer' if destination else 'reverse', reason)
        return self.station_state()

    def review_items(self):
        self._lock()
        self._packing()
        if not self._current():
            self._exception('delivery_changed', _('Delivery Changed'), persistent=True)
            return {'ok': False, 'message': _('Delivery Changed. Supersede this session and rescan.')}
        problems = []
        for line in self.line_ids:
            if line.product_uom_id.compare(line.expected_qty, line.verified_qty):
                problems.append(_('%s: %s %s remaining', line.product_id.display_name,
                                  line.expected_qty - line.verified_qty, line.product_uom_id.name))
            for allocation in line.allocation_ids.filtered(lambda a: a.quantity > 0):
                event = allocation.source_scan_id
                if (allocation.parcel_id.session_id != self or not event or event.result != 'accepted'
                        or event.packing_line_id != line or event.parcel_id != allocation.parcel_id
                        or line.product_uom_id.compare(event.quantity, allocation.quantity)
                        or event.product_id != line.product_id or event.lot_id != line.lot_id):
                    problems.append(_('Allocation integrity failure; supervisor investigation required.'))
        if not self.line_ids or not self.parcel_ids:
            problems.append(_('Shipment requirements and a parcel are required.'))
        if problems:
            self._exception('missing_quantity', '\n'.join(problems), persistent=True)
            return {'ok': False, 'message': '\n'.join(problems)}
        for exception in self.exception_ids.filtered(lambda e: e.state == 'open'):
            if exception.exception_type in ('weight_mismatch', 'missing_product_weight', 'missing_photo'):
                continue
            if exception.exception_type not in ('missing_quantity',):
                return {'ok': False, 'message': exception.description}
            update(exception, {'state': 'resolved', 'resolution_reason': _('All item quantities and identities now match.'),
                               'reviewed_by': self.env.uid, 'reviewed_at': fields.Datetime.now()})
        update(self, {'state': 'review', 'item_reviewed_at': fields.Datetime.now(), 'item_reviewed_by': self.env.uid})
        self._audit('item_review')
        return {'ok': True, 'message': _('Items reviewed. Review parcel weight and photographic evidence.')}

    def resume_packing(self):
        self._lock()
        if self.state != 'review':
            raise ValidationError(_('Only an item review session can return to packing.'))
        update(self, {'state': 'packing', 'item_reviewed_at': False, 'item_reviewed_by': False})
        self._audit('resume')
        return self.station_state()

    def cancel_session(self, reason):
        self._lock()
        if not self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            raise AccessError(_('Supervisor required to cancel.'))
        if self.state not in ('draft', 'packing', 'review') or not str(reason).strip():
            raise ValidationError(_('Incomplete session and cancellation reason required.'))
        update(self, {'state': 'cancelled', 'item_reviewed_at': False, 'item_reviewed_by': False})
        self._audit('cancel', reason)
        return self.station_state()

    def supersede_session(self, reason):
        self._lock()
        if not self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            raise AccessError(_('Supervisor required to supersede.'))
        if self.state not in ('draft', 'packing', 'review') or self._current() or not str(reason).strip():
            raise ValidationError(_('A stale incomplete session and revision reason are required.'))
        update(self, {'state': 'superseded', 'item_reviewed_at': False, 'item_reviewed_by': False})
        self._audit('supersede', reason)
        for exception in self.exception_ids.filtered(lambda e: e.state == 'open'):
            update(exception, {'state': 'superseded', 'resolution_reason': reason,
                               'reviewed_by': self.env.uid, 'reviewed_at': fields.Datetime.now()})
        return self.start_packing(self.picking_id.id, self.station_id.id)

    def station_state(self):
        self._authorize()
        lines = self.line_ids
        history = self.env['gt.packing.scan'].search([('session_id', '=', self.id)], order='id desc', limit=40)
        return {'id': self.id, 'name': self.name, 'delivery': self.picking_id.name,
                'customer': self.picking_id.partner_id.display_name or '', 'station_id': self.station_id.id,
                'station': self.station_id.name, 'operator': self.env.user.display_name, 'state': self.state,
                'changed': not self._current(), 'reviewed': bool(self.item_reviewed_at),
                'can_supervise': self.env.user.has_group('gt_packing_proof_station.group_supervisor'),
                'allow_quantity': bool((self.policy_snapshot or {}).get('allow_quantity_entry')),
                'allow_manual': bool((self.policy_snapshot or {}).get('allow_manual_verification')),
                'rejected_count': self.env['gt.packing.scan'].search_count([('session_id', '=', self.id), ('result', '=', 'rejected')]),
                'lines': [{'id': l.id, 'product_id': l.product_id.id, 'product': l.product_id.display_name,
                           'barcode': l.product_id.barcode or '', 'required': l.expected_qty, 'verified': l.verified_qty,
                           'remaining': l.product_uom_id.round(l.expected_qty - l.verified_qty), 'uom': l.product_uom_id.name,
                           'lot': l.lot_id.name or '', 'tracking': l.tracking_snapshot,
                           'status': 'verified' if not l.product_uom_id.compare(l.expected_qty, l.verified_qty)
                           else ('partial' if l.verified_qty else 'pending'),
                           'status_label': _('Verified') if not l.product_uom_id.compare(l.expected_qty, l.verified_qty)
                           else (_('Partially Verified') if l.verified_qty else _('Pending'))} for l in lines],
                'parcels': [{'id': p.id, 'name': p.parcel_reference, 'contents': [
                    {'product': a.packing_line_id.product_id.display_name, 'quantity': a.quantity,
                     'lot': a.packing_line_id.lot_id.name or '', 'uom': a.packing_line_id.product_uom_id.name}
                    for a in p.allocation_ids if a.quantity > 0]} for p in self.parcel_ids],
                'history': [{'id': e.id, 'time': fields.Datetime.to_string(e.scanned_at), 'barcode': e.barcode,
                             'product': e.product_id.display_name or '', 'quantity': e.quantity,
                             'parcel': e.parcel_id.parcel_reference, 'result': e.result, 'reason': e.result_reason or '',
                             'operator': e.operator_id.display_name, 'method': e.verification_method,
                             'type': e.event_type} for e in history]}

    def action_station(self):
        self._authorize()
        return {'type': 'ir.actions.client', 'tag': 'gt_packing_station', 'params': {'session_id': self.id}}


class Allocation(models.Model):
    _inherit = 'gt.packing.allocation'
    source_scan_id = fields.Many2one('gt.packing.scan', ondelete='restrict', index=True)
    _source_unique = models.Constraint('UNIQUE(source_scan_id)', 'Scan already allocated.')


class Scan(models.Model):
    _inherit = 'gt.packing.scan'
    payload_fingerprint = fields.Char()
    response_snapshot = fields.Json()
    verification_method = fields.Selection([('scan', 'Barcode scanned'), ('manual', 'Manually verified'),
                                            ('correction', 'Correction')], default='scan')
    origin_event_id = fields.Many2one('gt.packing.scan', ondelete='restrict')


class ExceptionRecord(models.Model):
    _inherit = 'gt.packing.exception'
    exception_type = fields.Selection(selection_add=[('ambiguous_barcode', 'Ambiguous Barcode'),
        ('invalid_uom', 'Invalid UoM'), ('lot_mismatch', 'Lot Mismatch'), ('serial_mismatch', 'Serial Mismatch'),
        ('duplicate_serial', 'Duplicate Serial')], ondelete={x: 'set unknown_barcode' for x in
        ['ambiguous_barcode', 'invalid_uom', 'lot_mismatch', 'serial_mismatch', 'duplicate_serial']})


class Picking(models.Model):
    _inherit = 'stock.picking'
    packing_lock_version = fields.Integer(default=0, copy=False, groups='gt_packing_proof_station.group_operator')

    def _packing_info(self):
        super()._packing_info()
        for picking in self:
            session = picking.current_packing_session_id
            picking.packing_status_summary = (_('%s — %s', session.state, session.verified_qty_summary)
                                             if session else _('No active packing session'))
