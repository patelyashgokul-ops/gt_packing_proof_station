"""Stock completion boundary and append-only shipment records.

The release gate deliberately remains closed until Phase 4 acceptance is complete.
No JSON context key confers a stock completion capability.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
from markupsafe import Markup

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

from .foundation import Audit, fingerprint
from .workflow import insert, update


_completion = ContextVar('packing_stock_completion', default=None)
_locking = ContextVar('packing_stock_locking', default=False)


def trusted(picking):
    capability = _completion.get()
    return bool(capability and capability[0] is picking.env.cr and picking.id in capability[1])


@contextmanager
def completion_scope(pickings):
    token = _completion.set((pickings.env.cr, frozenset(pickings.ids)))
    try:
        yield
    finally:
        _completion.reset(token)


def lock_stock_mutation(pickings, protect_done=True):
    if _locking.get():
        return
    required = pickings._packing_required().filtered(lambda p: not trusted(p))
    if required:
        token = _locking.set(True)
        try:
            required._packing_lock()
            if protect_done and required.filtered(lambda p: p.state == 'done'):
                raise ValidationError(_('Completed packing shipment quantities and identities cannot be edited. Use a separate return or replacement transfer.'))
        finally:
            _locking.reset(token)


class Policy(models.Model):
    _inherit = 'gt.packing.policy'
    delivery_enforcement = fields.Boolean(default=False, copy=False,
        help='Release-gated. Active configuration alone does not enable stock completion enforcement.')
    configuration_revision = fields.Integer(default=1, readonly=True, copy=False)

    @api.model
    def _enforcement_release_ready(self):
        # Switch only after mandatory Phase 4 checks, including PDF/browser/races, pass.
        return False

    def _snapshot(self):
        return dict(super()._snapshot(), delivery_enforcement=self.delivery_enforcement,
            configuration_revision=self.configuration_revision)

    @api.constrains('delivery_enforcement', 'active', 'operation_type_id', 'require_item_verification')
    def _enforcement_configuration(self):
        for policy in self:
            if not policy.delivery_enforcement:
                continue
            if not self._enforcement_release_ready():
                raise ValidationError(_('Delivery enforcement is unavailable until Phase 4 acceptance is complete.'))
            operation = policy.operation_type_id
            if (not policy.active or not policy.require_item_verification or not operation.warehouse_id
                    or operation.default_location_src_id.usage != 'internal'
                    or operation.default_location_dest_id.usage != 'customer'):
                raise ValidationError(_('Enforcement requires an active warehouse outgoing policy with item verification. Dropshipping is unsupported.'))

    def write(self, vals):
        self.check_access('write')
        if self.filtered('delivery_enforcement') and any(name != 'name' for name in vals):
            raise ValidationError(_('An enforced policy cannot be weakened or deactivated. A controlled policy migration is required.'))
        before = {p.id: dict(p._snapshot(), active=p.active, company_id=p.company_id.id,
            operation_type_id=p.operation_type_id.id) for p in self}
        result = super().write(vals)
        for policy in self:
            self.env['gt.packing.policy.event']._record(policy, before[policy.id], policy._snapshot())
        return result

    def revise_requirements(self, changes, reason):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('gt_packing_proof_station.group_manager'):
            raise AccessError(_('Packing manager required.'))
        if not isinstance(reason, str) or len(reason.strip()) < 10:
            raise ValidationError(_('A meaningful policy revision reason is required.'))
        allowed = set(self._snapshot()) - {'delivery_enforcement', 'configuration_revision'}
        if not isinstance(changes, dict) or not changes or set(changes) - allowed:
            raise ValidationError(_('Only packing requirement values can be revised.'))
        # Same company/operation scope; never mutate historical session snapshots.
        pickings = self.env['stock.picking'].search([('company_id', '=', self.company_id.id),
            ('picking_type_id', '=', self.operation_type_id.id), ('state', 'not in', ['done', 'cancel'])], order='id')
        pickings._packing_lock()
        self.env.cr.execute('SELECT id FROM gt_packing_policy WHERE id=%s FOR UPDATE', [self.id])
        before = dict(self._snapshot(), active=self.active)
        with self.env.cr.savepoint():
            super(Policy, self).write(dict(changes, configuration_revision=self.configuration_revision + 1))
            self.env['gt.packing.policy.event']._record(self, before, self._snapshot(), reason)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for policy in records:
            self.env['gt.packing.policy.event']._record(policy, {}, policy._snapshot())
        return records


class PolicyEvent(models.Model):
    _name = 'gt.packing.policy.event'
    _description = 'Packing policy configuration history'
    _order = 'id desc'
    policy_id = fields.Many2one('gt.packing.policy', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    operation_type_id = fields.Many2one('stock.picking.type', required=True, ondelete='restrict')
    actor_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    event_timestamp = fields.Datetime(required=True)
    previous_values = fields.Json()
    new_values = fields.Json()
    reason = fields.Text()

    @api.model
    def _record(self, policy, before, after, reason=''):
        return super(PolicyEvent, self.sudo()).create({'policy_id': policy.id,
            'company_id': policy.company_id.id, 'operation_type_id': policy.operation_type_id.id,
            'actor_id': self.env.uid, 'event_timestamp': fields.Datetime.now(),
            'previous_values': before, 'new_values': dict(after, active=policy.active), 'reason': reason})

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Policy events are generated by the policy service.'))

    def write(self, vals):
        raise AccessError(_('Policy events are append-only.'))

    def unlink(self):
        raise AccessError(_('Policy events cannot be deleted.'))


class AuditEvent(models.Model):
    _name = 'gt.packing.audit.event'
    _inherit = 'gt.packing.child'
    _description = 'Packing audit timeline event'
    _order = 'event_sequence desc, id desc'
    event_type = fields.Char(required=True, index=True)
    category = fields.Selection([(c, c.title()) for c in
        ('scan', 'weight', 'photo', 'exception', 'approval', 'session', 'shipment', 'tracking')], required=True, index=True)
    actor_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    event_timestamp = fields.Datetime(required=True, index=True)
    event_sequence = fields.Integer(required=True)
    parcel_id = fields.Many2one('gt.packing.parcel', ondelete='restrict')
    result = fields.Selection([('success', 'Success'), ('rejected', 'Rejected')], required=True)
    previous_values = fields.Json()
    new_values = fields.Json()
    reason = fields.Text()
    related_record_reference = fields.Char()
    _sequence_unique = models.Constraint('UNIQUE(session_id, event_sequence)', 'Audit sequence already exists.')


class Session(models.Model):
    _inherit = 'gt.packing.session'
    shipment_snapshot_ids = fields.One2many('gt.packing.shipment.snapshot', 'session_id')
    audit_event_ids = fields.One2many('gt.packing.audit.event', 'session_id')

    def create_packing_revision(self, reason):
        self.ensure_one()
        self._lock()
        if not self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            raise AccessError(_('Packing supervisor required.'))
        if self.state not in ('draft', 'packing', 'review', 'verified') or not isinstance(reason, str) or len(reason.strip()) < 10:
            raise ValidationError(_('An active uncompleted session and meaningful revision reason are required.'))
        with self.env.cr.savepoint():
            if self.state == 'verified':
                self.reopen_verification(reason)
            self.cancel_session(reason)
            result = self.start_packing(self.picking_id.id, self.station_id.id)
        return result

    def _delivery_facts(self):
        facts = super()._delivery_facts()
        # Native _pre_action_done_hook sets all picked flags when none are set.
        # Preserve the effective shipment selection rather than that harmless flag change.
        facts.pop('picked_moves', None)
        facts.pop('picked_details', None)
        moves = self.picking_id.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        if any(m.picked for m in moves):
            moves = moves.filtered('picked')
        facts['effective_details'] = sorted(d.id for m in moves for d in m.move_line_ids
            if d.quantity > 0 and (not m.picked or d.picked))
        return facts

    def _audit(self, action, reason='', details=None):
        super()._audit(action, reason, details)
        category = ('weight' if any(k in action for k in ('weight', 'tare')) else
            'photo' if 'photo' in action else 'approval' if 'approv' in action else
            'exception' if any(k in action for k in ('exception', 'decision')) else
            'tracking' if 'tracking' in action else 'shipment' if any(k in action for k in ('snapshot', 'delivery_completed'))
            else 'scan' if 'scan' in action else 'session')
        # All operational writers already own the picking/session lock. Creation owns picking.
        last = self.env['gt.packing.audit.event'].sudo().search([('session_id', '=', self.id)],
            order='event_sequence desc', limit=1)
        insert(self.env, 'gt.packing.audit.event', {'session_id': self.id, 'event_type': action,
            'category': category, 'actor_id': self.env.uid, 'event_timestamp': fields.Datetime.now(),
            'event_sequence': (last.event_sequence or 0) + 1, 'reason': reason,
            'result': 'rejected' if (details or {}).get('result') == 'rejected' else 'success',
            'new_values': details or {}})

    def _shipment_payload(self):
        self.ensure_one()
        picking = self.picking_id
        products, parcels, evidence, approvals = [], [], [], []
        for parcel in self.parcel_ids.sorted('id'):
            weight = parcel.current_weight_id
            parcel_data = {'id': parcel.id, 'reference': parcel.parcel_reference,
                'native_package': parcel.native_package_id.name or '', 'native_package_id': parcel.native_package_id.id,
                'kind': 'native_package' if parcel.native_package_id else 'logical_parcel',
                'product_kg': weight.product_weight_kg, 'tare_kg': parcel.packaging_weight_kg,
                'expected_kg': weight.expected_weight_kg, 'actual_kg': weight.actual_weight_kg,
                'difference_kg': weight.difference_kg, 'variance_percent': weight.variance_percent,
                'tolerance_mode': weight.tolerance_mode or '', 'tolerance': weight.applied_tolerance,
                'weight_result': weight.outcome or 'not_required',
                'weight_input_fingerprint': weight.input_fingerprint or ''}
            parcels.append(parcel_data)
            for allocation in parcel.allocation_ids.filtered(lambda a: a.quantity > 0).sorted('id'):
                line = allocation.packing_line_id
                products.append({'parcel_id': parcel.id, 'parcel': parcel.parcel_reference,
                    'product_id': line.product_id.id, 'name': line.product_id.display_name,
                    'reference': line.product_id.default_code or '', 'barcode': line.product_barcode_snapshot or '',
                    'uom_id': line.product_uom_id.id, 'uom': line.product_uom_id.name,
                    'verified_qty': allocation.quantity, 'shipped_qty': allocation.quantity,
                    'lot_id': line.lot_id.id, 'lot': line.lot_id.name or '', 'tracking': line.tracking_snapshot,
                    'stock_detail_id': line.stock_detail_snapshot_id,
                    'weight_snapshot': line.weight_snapshot or {}})
            for photo in parcel.evidence_ids.filtered('active').sorted('id'):
                evidence.append({'id': photo.id, 'parcel_id': parcel.id, 'category': photo.evidence_type,
                    'attachment_id': photo.attachment_id.id, 'checksum': photo.content_checksum,
                    'filename': photo.filename, 'by': photo.uploaded_by.display_name,
                    'at': fields.Datetime.to_string(photo.uploaded_at)})
        for exception in self.exception_ids.filtered(lambda e: self._valid_approval(e)).sorted('id'):
            approvals.append({'id': exception.id, 'type': exception.exception_type,
                'parcel': exception.parcel_id.parcel_reference or '', 'reason': exception.resolution_reason,
                'actor': exception.approved_by.display_name, 'at': fields.Datetime.to_string(exception.approved_at),
                'facts': exception.facts, 'fingerprint': exception.approval_fingerprint})
        return {'schema_version': 1, 'delivery': picking.name, 'sale_order': picking.sale_id.name or picking.origin or '',
            'customer': picking.partner_id.name or '', 'warehouse': picking.picking_type_id.warehouse_id.name or '',
            'operation': picking.picking_type_id.name, 'company': picking.company_id.name,
            'session': self.name, 'revision': self.revision, 'products': products, 'parcels': parcels,
            'evidence': evidence, 'exceptions': approvals, 'policy': self.policy_snapshot,
            'carrier': picking.carrier_id.name or '', 'tracking': picking.carrier_tracking_ref or '',
            'tracking_source': 'native_record_unspecified', 'operator': self.operator_id.display_name,
            'verifier': self.verified_by.display_name, 'verified_at': fields.Datetime.to_string(self.verified_at),
            'started_at': fields.Datetime.to_string(self.started_at), 'verification_fingerprint': self.final_fingerprint}

    def _guard_shipment(self):
        self.ensure_one()
        picking = self.picking_id
        if self.state != 'verified' or self.company_id != picking.company_id:
            raise ValidationError(_('Delivery %s requires a verified packing session.', picking.name))
        policy = self.env['gt.packing.policy'].search([('company_id', '=', picking.company_id.id),
            ('operation_type_id', '=', picking.picking_type_id.id), ('delivery_enforcement', '=', True)], limit=1)
        if policy and (self.policy_id != policy or
                {k: v for k, v in (self.policy_snapshot or {}).items() if k != 'delivery_enforcement'} !=
                {k: v for k, v in policy._snapshot().items() if k != 'delivery_enforcement'}):
            raise ValidationError(_('Delivery %s: packing policy requirements changed. Create a new packing revision.', picking.name))
        readiness = self._readiness()
        if not readiness['ready']:
            raise ValidationError(_('Delivery %(delivery)s: %(requirements)s',
                delivery=picking.name, requirements='\n'.join(readiness['blocking_requirements'])))
        if not self.final_fingerprint or fingerprint(self._verification_facts()) != self.final_fingerprint:
            raise ValidationError(_('Delivery %s: final packing verification is outdated. Create a new packing revision.', picking.name))
        # Actual native detail quantities, not demand or sale order quantities.
        required = self._requirements()
        expected = {(v['stock_move_id'], v['stock_detail_snapshot_id']): v for v in required}
        if len(expected) != len(self.line_ids):
            raise ValidationError(_('Delivery %s: intended shipment changed. Create a new packing revision.', picking.name))
        packages = set()
        for line in self.line_ids:
            actual = expected.get((line.stock_move_id.id, line.stock_detail_snapshot_id))
            if (not actual or actual['product_id'] != line.product_id.id or actual['lot_id'] != line.lot_id.id
                    or actual['product_uom_id'] != line.product_uom_id.id
                    or line.product_uom_id.compare(actual['expected_qty'], line.verified_qty)):
                raise ValidationError(_('Delivery %(delivery)s: shipment quantity or tracked identity changed for %(product)s. Create a new packing revision.',
                    delivery=picking.name, product=line.product_id.display_name))
            for allocation in line.allocation_ids.filtered(lambda a: a.quantity > 0):
                package = allocation.parcel_id.native_package_id
                if package and package != line.stock_move_line_id.result_package_id:
                    raise ValidationError(_('Delivery %s: parcel native package mapping changed.', picking.name))
        for parcel in self.parcel_ids.filtered('native_package_id'):
            if parcel.native_package_id.id in packages:
                raise ValidationError(_('Delivery %s: native package is mapped to multiple packing parcels.', picking.name))
            packages.add(parcel.native_package_id.id)
        for photo in self.parcel_ids.evidence_ids.filtered('active'):
            raw = bytes(photo.attachment_id.raw or b'')
            if not raw or len(raw) != photo.byte_size or hashlib.sha256(raw).hexdigest() != photo.content_checksum:
                raise ValidationError(_('Delivery %s: photograph integrity check failed.', picking.name))
        return self._shipment_payload()

    def _finalize_shipment(self, payload):
        self.ensure_one()
        if not trusted(self.picking_id) or self.picking_id.state != 'done':
            raise AccessError(_('Only successful standard stock completion can finalize shipment evidence.'))
        existing = self.env['gt.packing.shipment.snapshot'].sudo().search([('session_id', '=', self.id)])
        if existing:
            return existing
        if self.state != 'verified':
            raise ValidationError(_('Packing session is no longer verified.'))
        actual_details = self.picking_id.move_line_ids.filtered(lambda d: d.quantity > 0 and d.move_id.state == 'done')
        packed = {}
        for product in payload['products']:
            detail_id = product['stock_detail_id']
            packed[detail_id] = packed.get(detail_id, 0) + product['shipped_qty']
        if set(actual_details.ids) != set(packed):
            raise ValidationError(_('Completed shipment details differ from verified packing. Stock completion was rolled back.'))
        for detail in actual_details:
            line = self.line_ids.filtered(lambda l: l.stock_detail_snapshot_id == detail.id)
            if (len(line) != 1 or line.product_id != detail.product_id or line.lot_id != detail.lot_id
                    or not detail.uom_id._has_common_reference(line.product_uom_id)
                    or line.product_uom_id.compare(detail.uom_id._compute_quantity(detail.quantity, line.product_uom_id, round=False), packed[detail.id])):
                raise ValidationError(_('Completed shipment quantity or tracked identity differs from verified packing. Stock completion was rolled back.'))
        completed_at = self.picking_id.date_done or max(self.picking_id.move_ids.filtered(lambda m: m.state == 'done').mapped('date'))
        payload = dict(payload, completed_at=fields.Datetime.to_string(completed_at),
            completion_actor=self.env.user.display_name, completion_actor_id=self.env.uid)
        snapshot = insert(self.env, 'gt.packing.shipment.snapshot', {'name': self.picking_id.name + '/PPS/' + str(self.revision),
            'session_id': self.id, 'picking_id': self.picking_id.id, 'session_revision': self.revision,
            'delivery_reference': payload['delivery'], 'customer_snapshot': payload['customer'],
            'carrier_snapshot': payload['carrier'], 'tracking_snapshot': payload['tracking'],
            'parcel_count': len(payload['parcels']), 'approved_exception_count': len(payload['exceptions']),
            'packing_operator_snapshot': payload['operator'], 'completed_at': completed_at,
            'snapshot_version': 1, 'content': payload, 'content_fingerprint': fingerprint(payload)})
        update(self, {'state': 'completed', 'completed_at': completed_at})
        self._audit('delivery_completed', details={'picking': self.picking_id.id})
        self._audit('shipment_snapshot_created', details={'snapshot': snapshot.id, 'fingerprint': snapshot.content_fingerprint})
        return snapshot

    def action_review_report(self):
        self.ensure_one()
        self._report_access(draft=True)
        return self.env.ref('gt_packing_proof_station.report_review').report_action(self)

    def _report_access(self, draft=False):
        self.check_access('read')
        for session in self:
            session.picking_id.check_access('read')
            if session.company_id not in self.env.companies:
                raise AccessError(_('Company access denied.'))
            session.parcel_ids.evidence_ids.filtered('active').check_access('read')
            session.parcel_ids.evidence_ids.filtered('active').attachment_id.check_access('read')
            if draft and session.state not in ('packing', 'review', 'verified'):
                raise ValidationError(_('Packing review reports require an active, uncompleted session.'))


class Snapshot(models.Model):
    _name = 'gt.packing.shipment.snapshot'
    _inherit = 'gt.packing.child'
    _description = 'Historical completed shipment evidence'
    _order = 'completed_at desc, id desc'
    name = fields.Char(required=True, index=True)
    picking_id = fields.Many2one('stock.picking', required=True, ondelete='restrict', index=True)
    session_revision = fields.Integer(required=True)
    delivery_reference = fields.Char(required=True, index=True)
    customer_snapshot = fields.Char()
    carrier_snapshot = fields.Char()
    tracking_snapshot = fields.Char()
    packing_operator_snapshot = fields.Char()
    parcel_count = fields.Integer()
    approved_exception_count = fields.Integer()
    completed_at = fields.Datetime(required=True, index=True)
    snapshot_version = fields.Integer(required=True)
    content = fields.Json(required=True)
    content_fingerprint = fields.Char(required=True)
    tracking_event_ids = fields.One2many('gt.packing.tracking.event', 'snapshot_id')
    audit_event_ids = fields.One2many(related='session_id.audit_event_ids')
    product_summary_html = fields.Html(compute='_historical_summaries', sanitize=True)
    weight_summary_html = fields.Html(compute='_historical_summaries', sanitize=True)
    exception_summary_html = fields.Html(compute='_historical_summaries', sanitize=True)
    photo_ids = fields.Many2many('gt.packing.evidence', compute='_historical_summaries')
    amendment_ids = fields.One2many('gt.packing.shipment.amendment', 'snapshot_id')
    _session_unique = models.Constraint('UNIQUE(session_id)', 'A session has exactly one authoritative shipment snapshot.')
    _picking_unique = models.Constraint('UNIQUE(picking_id)', 'A delivery has exactly one authoritative shipment snapshot.')

    def _historical_summaries(self):
        for snapshot in self:
            facts = snapshot.content or {}
            rows = [Markup('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>').format(
                p['name'], p['reference'], p['shipped_qty'], p['uom'], p['lot'] or '—', p['parcel'])
                for p in facts.get('products', [])]
            snapshot.product_summary_html = Markup('<table class="table table-sm"><thead><tr><th>Product</th><th>Reference</th><th>Shipped quantity</th><th>UoM</th><th>Lot / Serial</th><th>Parcel</th></tr></thead><tbody>{}</tbody></table>').format(Markup('').join(rows))
            rows = [Markup('<tr><td>{}</td><td>{}</td><td>{:.3f}</td><td>{:.3f}</td><td>{:+.3f}</td><td>{:.2f}</td><td>{}</td></tr>').format(
                p['reference'], p['native_package'] or 'Logical parcel', p['expected_kg'], p['actual_kg'],
                p['difference_kg'], p['variance_percent'], p['weight_result']) for p in facts.get('parcels', [])]
            snapshot.weight_summary_html = Markup('<table class="table table-sm"><thead><tr><th>Parcel</th><th>Native package</th><th>Expected kg</th><th>Actual kg</th><th>Difference kg</th><th>Variance %</th><th>Recorded result</th></tr></thead><tbody>{}</tbody></table>').format(Markup('').join(rows))
            rows = [Markup('<p><strong>{}</strong> · {}<br/>{}<br/>Approved by {} at {} UTC</p>').format(
                e['type'], e['parcel'], e['reason'], e['actor'], e['at']) for e in facts.get('exceptions', [])]
            snapshot.exception_summary_html = Markup('').join(rows) if rows else '<p>No approved exceptions.</p>'
            snapshot.photo_ids = self.env['gt.packing.evidence'].browse([e['id'] for e in facts.get('evidence', [])])

    def _report_access(self):
        self.check_access('read')
        for snapshot in self:
            snapshot.session_id._report_access()
            snapshot.picking_id.check_access('read')
            if snapshot.session_id.state != 'completed' or snapshot.picking_id.state != 'done':
                raise ValidationError(_('Final evidence requires successful stock completion.'))
            if fingerprint(snapshot.content) != snapshot.content_fingerprint:
                raise ValidationError(_('Shipment snapshot integrity check failed.'))

    def action_final_report(self):
        self._report_access()
        return self.env.ref('gt_packing_proof_station.report_final').report_action(self)

    def action_delivery(self):
        self.ensure_one()
        self._report_access()
        return {'type': 'ir.actions.act_window', 'res_model': 'stock.picking', 'res_id': self.picking_id.id,
            'view_mode': 'form', 'name': _('Standard Delivery')}

    def action_amendment(self):
        self.ensure_one()
        self._report_access()
        if not self.env.user.has_group('gt_packing_proof_station.group_manager'):
            raise AccessError(_('Packing manager required.'))
        return {'type': 'ir.actions.act_window', 'name': _('Append Shipment Amendment'),
            'res_model': 'gt.packing.amendment.wizard', 'view_mode': 'form', 'target': 'new',
            'context': {'default_snapshot_id': self.id, 'default_tracking_reference': self.picking_id.carrier_tracking_ref,
                'default_carrier_id': self.picking_id.carrier_id.id}}

    def append_amendment(self, reason, tracking_reference=None, carrier_id=False):
        self.ensure_one()
        self._report_access()
        if not self.env.user.has_group('gt_packing_proof_station.group_manager'):
            raise AccessError(_('Packing manager required.'))
        if not isinstance(reason, str) or len(reason.strip()) < 10:
            raise ValidationError(_('A meaningful amendment reason of at least 10 characters is required.'))
        self.picking_id._packing_lock()
        if tracking_reference is not None:
            carrier = self.env['delivery.carrier'].browse(carrier_id).exists()
            carrier.check_access('read')
            self.picking_id.with_context(packing_amendment_reason=reason).write({
                'carrier_id': carrier.id, 'carrier_tracking_ref': str(tracking_reference).strip()[:512]})
        record = insert(self.env, 'gt.packing.shipment.amendment', {'session_id': self.session_id.id,
            'snapshot_id': self.id, 'actor_id': self.env.uid, 'event_timestamp': fields.Datetime.now(), 'reason': reason.strip()})
        self.session_id._audit('authorized_post_completion_amendment', reason, {'amendment': record.id})
        return True


class ShipmentAmendment(models.Model):
    _name = 'gt.packing.shipment.amendment'
    _inherit = 'gt.packing.child'
    _description = 'Append-only shipment amendment note'
    _order = 'id desc'
    snapshot_id = fields.Many2one('gt.packing.shipment.snapshot', required=True, ondelete='restrict', index=True)
    actor_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    event_timestamp = fields.Datetime(required=True)
    reason = fields.Text(required=True)


class AmendmentWizard(models.TransientModel):
    _name = 'gt.packing.amendment.wizard'
    _description = 'Authorized shipment amendment'
    snapshot_id = fields.Many2one('gt.packing.shipment.snapshot', required=True)
    update_tracking = fields.Boolean()
    tracking_reference = fields.Char()
    carrier_id = fields.Many2one('delivery.carrier')
    reason = fields.Text(required=True)

    def action_apply(self):
        self.ensure_one()
        self.snapshot_id.append_amendment(self.reason,
            self.tracking_reference or '' if self.update_tracking else None, self.carrier_id.id)
        return {'type': 'ir.actions.act_window_close'}


class TrackingEvent(models.Model):
    _name = 'gt.packing.tracking.event'
    _inherit = 'gt.packing.child'
    _description = 'Append-only shipment tracking amendment'
    _order = 'id desc'
    snapshot_id = fields.Many2one('gt.packing.shipment.snapshot', required=True, ondelete='restrict', index=True)
    previous_tracking_reference = fields.Char()
    new_tracking_reference = fields.Char()
    carrier_snapshot = fields.Char()
    source = fields.Selection([('native_record_unspecified', 'Standard delivery update (origin unspecified)')], required=True)
    actor_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    event_timestamp = fields.Datetime(required=True)
    reason = fields.Text(required=True)


class Evidence(models.Model):
    _inherit = 'gt.packing.evidence'
    picking_id = fields.Many2one(related='session_id.picking_id', store=True, index=True)
    customer_id = fields.Many2one(related='session_id.picking_id.partner_id', store=True, index=True)
    warehouse_id = fields.Many2one(related='session_id.station_id.warehouse_id', store=True, index=True)
    shipment_state = fields.Selection(related='session_id.state', store=True, index=True)


class Picking(models.Model):
    _inherit = 'stock.picking'
    packing_enforced = fields.Boolean(compute='_packing_completion_info', groups='gt_packing_proof_station.group_operator')
    packing_completed_snapshot_ids = fields.One2many('gt.packing.shipment.snapshot', 'picking_id', copy=False,
        groups='gt_packing_proof_station.group_operator')
    packing_verified_at = fields.Datetime(compute='_packing_completion_info', groups='gt_packing_proof_station.group_operator')
    packing_completed_at = fields.Datetime(compute='_packing_completion_info', groups='gt_packing_proof_station.group_operator')
    packing_verified_parcel_count = fields.Integer(compute='_packing_completion_info', groups='gt_packing_proof_station.group_operator')
    packing_outstanding_blockers = fields.Text(compute='_packing_completion_info', groups='gt_packing_proof_station.group_operator')

    def _packing_completion_info(self):
        required = self._packing_required()
        for picking in self:
            picking.packing_enforced = picking in required
            session = picking.current_packing_session_id
            picking.packing_verified_at = session.verified_at
            picking.packing_completed_at = session.completed_at
            picking.packing_verified_parcel_count = len(session.parcel_ids) if session.state in ('verified', 'completed') else 0
            picking.packing_outstanding_blockers = ('\n'.join(session._readiness()['blocking_requirements'])
                if session and session.state in ('packing', 'review', 'verified') else
                _('A verified packing session is required.') if picking in required and not session else '')

    def _packing_records_action(self, model, title):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('gt_packing_proof_station.group_operator'):
            raise AccessError(_('Packing role required.'))
        return {'type': 'ir.actions.act_window', 'name': title, 'res_model': model,
            'view_mode': 'list,form', 'domain': [('session_id.picking_id', '=', self.id)]}

    def action_packing_evidence(self):
        return self._packing_records_action('gt.packing.evidence', _('Packing Evidence'))

    def action_packing_exceptions(self):
        return self._packing_records_action('gt.packing.exception', _('Packing Exceptions'))

    def action_shipment_evidence(self):
        return self._packing_records_action('gt.packing.shipment.snapshot', _('Shipment Evidence'))

    def action_open_packing_station(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('gt_packing_proof_station.group_operator'):
            raise AccessError(_('Packing role required.'))
        if self.current_packing_session_id:
            return self.current_packing_session_id.action_station()
        return self.env.ref('gt_packing_proof_station.action_packing_station').read()[0]

    def _packing_required(self):
        eligible = self.filtered(lambda p: p.picking_type_id.code == 'outgoing' and p.state != 'cancel')
        if not eligible:
            return self.browse()
        policies = self.env['gt.packing.policy'].sudo().search([
            ('company_id', 'in', eligible.company_id.ids),
            ('operation_type_id', 'in', eligible.picking_type_id.ids), ('delivery_enforcement', '=', True)])
        scopes = {(p.company_id.id, p.operation_type_id.id) for p in policies}
        sessions = self.env['gt.packing.session'].sudo().search([
            ('picking_id', 'in', eligible.ids), ('state', 'not in', ['cancelled', 'superseded'])])
        sticky = set(s.picking_id.id for s in sessions if (s.policy_snapshot or {}).get('delivery_enforcement'))
        return eligible.filtered(lambda p: (p.company_id.id, p.picking_type_id.id) in scopes or p.id in sticky)

    def _packing_lock(self):
        self.check_access('write')
        if any(p.company_id not in self.env.companies for p in self):
            raise AccessError(_('Company access denied.'))
        self.env.flush_all()
        for picking in self.sorted('id'):
            self.env.cr.execute('UPDATE stock_picking SET packing_lock_version=COALESCE(packing_lock_version,0)+1 WHERE id=%s', [picking.id])
            self.env.cr.execute('SELECT id FROM stock_move WHERE picking_id=%s ORDER BY id FOR UPDATE', [picking.id])
            self.env.cr.execute('SELECT id FROM stock_move_line WHERE picking_id=%s ORDER BY id FOR UPDATE', [picking.id])
            self.env.cr.execute('SELECT id FROM gt_packing_session WHERE picking_id=%s ORDER BY id FOR UPDATE', [picking.id])
        self.env.invalidate_all()

    def _packing_precheck(self):
        required = self.filtered(lambda p: p.state not in ('done', 'cancel'))._packing_required()
        required._packing_lock()
        if required:
            self.env.cr.execute('SELECT id FROM gt_packing_policy WHERE company_id IN %s AND operation_type_id IN %s ORDER BY id FOR SHARE',
                [tuple(required.company_id.ids), tuple(required.picking_type_id.ids)])
            self.env['gt.packing.policy'].invalidate_model()
        result = []
        for picking in required:
            if (not picking.picking_type_id.warehouse_id or picking.location_id.usage != 'internal'
                    or picking.location_dest_id.usage != 'customer'
                    or any(m.location_id.usage != 'internal' or m.location_dest_id.usage != 'customer' for m in picking.move_ids)):
                raise ValidationError(_('Delivery %s uses an unsupported packing stock workflow.', picking.name))
            # Narrow internal read: native stock authorization/company checked above.
            # Error never contains photos, labels, customer details, or hidden approval reasons.
            session = self.env['gt.packing.session'].sudo().search([
                ('picking_id', '=', picking.id), ('state', 'not in', ['cancelled', 'superseded'])])
            if len(session) != 1:
                raise ValidationError(_('Delivery %s requires a verified packing session.', picking.name))
            result.append((session.with_user(self.env.user).sudo(), session._guard_shipment()))
        return result

    def _action_done(self):
        # Move completion owns the pre-split guard and finalization. No recursive validate.
        return super()._action_done()

    def write(self, vals):
        required = self._packing_required() if self else self
        if vals.get('state') == 'done' and any(not trusted(p) for p in required):
            raise AccessError(_('Use standard stock completion to complete a packing delivery.'))
        tracked = required.filtered(lambda p: p.state == 'done') if {'carrier_id', 'carrier_tracking_ref'} & vals.keys() else self.browse()
        if tracked:
            self.check_access('write')
            if not self.env.su and not self.env.user.has_group('gt_packing_proof_station.group_manager'):
                raise AccessError(_('Packing manager required to amend completed shipment tracking.'))
            tracked._packing_lock()
        before = {p.id: (p.carrier_tracking_ref or '', p.carrier_id.name or '') for p in tracked}
        result = super().write(vals)
        for picking in tracked:
            if before[picking.id] == (picking.carrier_tracking_ref or '', picking.carrier_id.name or ''):
                continue
            snapshot = self.env['gt.packing.shipment.snapshot'].sudo().search([('picking_id', '=', picking.id)], limit=1)
            if snapshot:
                insert(self.env, 'gt.packing.tracking.event', {'session_id': snapshot.session_id.id,
                    'snapshot_id': snapshot.id, 'previous_tracking_reference': before[picking.id][0],
                    'new_tracking_reference': picking.carrier_tracking_ref or '', 'carrier_snapshot': picking.carrier_id.name or '',
                    'source': 'native_record_unspecified', 'actor_id': self.env.uid,
                    'event_timestamp': fields.Datetime.now(), 'reason': self.env.context.get('packing_amendment_reason') or _('Standard delivery tracking fields updated; origin unspecified.')})
                snapshot.session_id._audit('tracking_amended', details={'previous': before[picking.id][0], 'new': picking.carrier_tracking_ref or ''})
        return result

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if any(p.state == 'done' and not trusted(p) for p in records._packing_required()):
            raise AccessError(_('Importing a completed state cannot bypass packing verification.'))
        return records

    def action_cancel(self):
        self.check_access('write')
        sessions = self.env['gt.packing.session'].sudo().search([
            ('picking_id', 'in', self.ids), ('state', 'not in', ['completed', 'cancelled', 'superseded'])])
        self._packing_lock()
        result = super().action_cancel()
        for session in sessions:
            if session.picking_id.state == 'cancel':
                update(session, {'state': 'cancelled'})
                session._audit('delivery_cancelled', reason=_('Standard delivery cancelled.'))
        return result


class Move(models.Model):
    _inherit = 'stock.move'

    def _action_done(self, cancel_backorder=False):
        pickings = self.picking_id.filtered(lambda p: not trusted(p))
        guarded = pickings._packing_required().filtered(lambda p: p.state not in ('done', 'cancel'))
        with self.env.cr.savepoint():
            checks = guarded._packing_precheck()
            for picking in guarded:
                effective = picking.move_ids.filtered(lambda m: m.state not in ('done', 'cancel') and m.picked and m.quantity > 0)
                if not effective or effective - self:
                    raise ValidationError(_('Delivery %s: complete the full verified shipment through standard delivery validation.', picking.name))
            with completion_scope(guarded | self.picking_id.filtered(trusted)):
                result = super()._action_done(cancel_backorder=cancel_backorder)
                for session, payload in checks:
                    session._finalize_shipment(payload)
            return result

    def write(self, vals):
        pickings = self.picking_id
        if vals.get('picking_id'):
            pickings |= self.env['stock.picking'].browse(vals['picking_id'])
        lock_stock_mutation(pickings, protect_done=bool({'state', 'picking_id', 'product_id', 'uom_id',
            'quantity', 'product_uom_qty', 'move_line_ids', 'location_id', 'location_dest_id', 'picked'} & vals.keys()))
        if vals.get('state') == 'done':
            required = self.picking_id._packing_required()
            if any(not trusted(p) for p in required):
                raise AccessError(_('Direct stock state writes cannot complete a packing delivery.'))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        pickings = self.env['stock.picking'].browse(list({v.get('picking_id') or self.env.context.get('default_picking_id')
            for v in vals_list} - {False, None}))
        lock_stock_mutation(pickings)
        if any(v.get('state') == 'done' for v in vals_list) and any(not trusted(p) for p in pickings._packing_required()):
            raise AccessError(_('Importing completed stock moves cannot bypass packing verification.'))
        return super().create(vals_list)

    def unlink(self):
        lock_stock_mutation(self.picking_id)
        return super().unlink()


class MoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _action_done(self):
        if any(not trusted(p) for p in self.picking_id._packing_required()):
            raise AccessError(_('Complete packing deliveries through the standard stock move completion boundary.'))
        return super()._action_done()

    @api.model_create_multi
    def create(self, vals_list):
        pickings = self.env['stock.picking'].browse(list({v.get('picking_id') for v in vals_list} - {False, None}))
        moves = self.env['stock.move'].browse(list({v.get('move_id') for v in vals_list} - {False, None}))
        lock_stock_mutation(pickings | moves.picking_id)
        return super().create(vals_list)

    def write(self, vals):
        pickings = self.picking_id
        if vals.get('picking_id'):
            pickings |= self.env['stock.picking'].browse(vals['picking_id'])
        if vals.get('move_id'):
            pickings |= self.env['stock.move'].browse(vals['move_id']).picking_id
        lock_stock_mutation(pickings, protect_done=bool({'move_id', 'picking_id', 'product_id', 'uom_id', 'quantity',
            'lot_id', 'lot_name', 'package_id', 'result_package_id', 'location_id', 'location_dest_id', 'picked'} & vals.keys()))
        return super().write(vals)

    def unlink(self):
        lock_stock_mutation(self.picking_id)
        return super().unlink()
