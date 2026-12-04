"""Packing verification services. All mutations share the Phase 2 picking/session lock.

Public methods accept observations, never computed outcomes or authenticated metadata.
Weight comparisons use decimal arithmetic on canonical values without display rounding.
"""
import base64
import hashlib
import io
import math
import re
import warnings
from decimal import Decimal

from PIL import Image
try:
    # Odoo preloads a minimal Pillow registry and disables automatic plugin loading.
    # Register only the explicitly supported WebP plugin, when its codec is installed.
    from PIL import WebPImagePlugin  # noqa: F401
except ImportError:
    pass
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.binary import BinaryBytes
from .foundation import Attachment as AttachmentGuard, fingerprint, finite
from .workflow import insert, update

UPLOAD_TOKEN = object()
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000
CATEGORIES = ('open_box', 'sealed_parcel', 'shipping_label', 'damage', 'other')
SOFT = {'weight_mismatch': 'allow_weight_exception_approval',
        'missing_product_weight': 'allow_missing_weight_exception_approval',
        'missing_photo': 'allow_missing_photo_exception_approval'}


def weight_kg(value, unit):
    try:
        if isinstance(value, bool) or unit not in ('kg', 'g', 'lb'):
            raise ValueError()
        number = Decimal(str(value))
        if not number.is_finite() or number <= 0:
            raise ValueError()
        result = number * {'kg': Decimal(1), 'g': Decimal('0.001'), 'lb': Decimal('0.45359237')}[unit]
        canonical = float(result)
        if not math.isfinite(canonical) or canonical <= 0:
            raise ValueError()
        return canonical
    except (ValueError, TypeError, ArithmeticError):
        raise ValidationError(_('Enter a positive finite weight in kg, g or lb.')) from None


def evaluate(expected, actual, mode, tolerance):
    finite([expected, actual, tolerance])
    e, a, t = map(lambda v: Decimal(str(v)), (expected, actual, tolerance))
    if mode not in ('percentage', 'absolute') or (mode == 'percentage' and t > 100):
        raise ValidationError(_('Invalid tolerance configuration.'))
    delta = a - e
    variance = abs(delta) / e * 100 if e > 0 else Decimal(0)
    passed = e > 0 and (abs(delta) * 100 <= e * t if mode == 'percentage' else abs(delta) <= t)
    difference, absolute, percent = float(delta), float(abs(delta)), float(variance)
    if not all(math.isfinite(number) for number in (difference, absolute, percent)):
        raise ValidationError(_('Weight calculation exceeds supported numeric range.'))
    return {'difference_kg': difference, 'absolute_difference_kg': absolute,
            'variance_percent': percent, 'outcome': 'passed' if passed else 'mismatch'}


def validate_photo(encoded, mimetype):
    if not isinstance(encoded, str) or len(encoded) > ((MAX_BYTES + 2) // 3) * 4:
        raise ValidationError(_('Photographs must be at most 10 MiB.'))
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > MAX_BYTES:
            raise ValueError()
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                actual_mime = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp'}.get(image.format)
                if not actual_mime or mimetype != actual_mime or image.width * image.height > MAX_PIXELS:
                    raise ValueError()
                if image.width > 16000 or image.height > 16000 or getattr(image, 'n_frames', 1) != 1:
                    raise ValueError()
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                image.load()  # verify alone does not decode every image format
    except (Exception,) as error:
        raise ValidationError(_('Invalid photograph. Use a valid single-frame JPEG, PNG or WebP within image limits.')) from error
    return raw


class Policy(models.Model):
    _inherit = 'gt.packing.policy'
    allow_manual_tare_override = fields.Boolean()
    prohibit_self_approval = fields.Boolean(default=True)

    def _snapshot(self):
        return dict(super()._snapshot(), allow_manual_tare_override=self.allow_manual_tare_override,
                    prohibit_self_approval=self.prohibit_self_approval)


class Line(models.Model):
    _inherit = 'gt.packing.line'
    weight_snapshot = fields.Json()
    weight_snapshot_history = fields.Json(default=list)


class Weight(models.Model):
    _name = 'gt.packing.weight'
    _inherit = 'gt.packing.child'
    _description = 'Immutable parcel weight verification'
    _order = 'id desc'
    parcel_id = fields.Many2one('gt.packing.parcel', required=True, ondelete='restrict', index=True)
    revision = fields.Integer(required=True)
    product_weight_kg = fields.Float(digits=0, min_display_digits=9)
    tare_weight_kg = fields.Float(digits=0, min_display_digits=9)
    expected_weight_kg = fields.Float(digits=0, min_display_digits=9)
    actual_weight_kg = fields.Float(digits=0, min_display_digits=9)
    input_value = fields.Char()
    input_unit = fields.Selection([('kg', 'kg'), ('g', 'g'), ('lb', 'lb')])
    difference_kg = fields.Float(digits=0, min_display_digits=9)
    absolute_difference_kg = fields.Float(digits=0, min_display_digits=9)
    variance_percent = fields.Float(digits=0, min_display_digits=9)
    tolerance_mode = fields.Selection([('percentage', 'Percentage'), ('absolute', 'Absolute')])
    applied_tolerance = fields.Float(digits=0, min_display_digits=9)
    outcome = fields.Selection([(v, v.title()) for v in ('passed', 'mismatch', 'missing')], required=True)
    measured_by = fields.Many2one('res.users', ondelete='restrict')
    measured_at = fields.Datetime()
    evaluated_at = fields.Datetime(required=True)
    input_fingerprint = fields.Char(required=True, index=True)
    input_snapshot = fields.Json(required=True)
    superseded_id = fields.Many2one('gt.packing.weight', ondelete='restrict')
    correction_reason = fields.Text()
    _revision_unique = models.Constraint('UNIQUE(parcel_id,revision)', 'Weight revision already exists.')


class Parcel(models.Model):
    _inherit = 'gt.packing.parcel'
    current_weight_id = fields.Many2one('gt.packing.weight', ondelete='restrict')
    weight_ids = fields.One2many('gt.packing.weight', 'parcel_id')
    tare_source = fields.Char()
    tare_initialized = fields.Boolean()
    tare_history = fields.Json(default=list)


class Evidence(models.Model):
    _inherit = 'gt.packing.evidence'
    original_filename = fields.Char()
    revision = fields.Integer(default=1)
    superseded_id = fields.Many2one('gt.packing.evidence', ondelete='restrict')
    replacement_reason = fields.Text()
    thumbnail = fields.Binary(attachment=False)

    @api.constrains('attachment_id', 'parcel_id', 'session_id')
    def _attachment(self):
        # Identity-only capability cannot be supplied by JSON RPC/import context.
        if self.env.context.get('_packing_upload') is UPLOAD_TOKEN:
            return
        return super()._attachment()


class ExceptionRecord(models.Model):
    _inherit = 'gt.packing.exception'
    input_fingerprint = fields.Char(index=True)
    facts = fields.Json()
    category = fields.Selection([(c, c.replace('_', ' ').title()) for c in CATEGORIES])
    weight_id = fields.Many2one('gt.packing.weight', ondelete='restrict')
    review_history = fields.Json(default=list)
    warehouse_id = fields.Many2one(related='session_id.station_id.warehouse_id', store=True)
    station_id = fields.Many2one(related='session_id.station_id', store=True)
    operator_id = fields.Many2one(related='session_id.operator_id', store=True)
    approval_eligible = fields.Boolean(compute='_eligible')
    activity_id = fields.Many2one('mail.activity', ondelete='set null')
    picking_id = fields.Many2one(related='session_id.picking_id')
    customer_id = fields.Many2one(related='session_id.picking_id.partner_id')
    applied_policy = fields.Json(related='session_id.policy_snapshot')
    photo_ids = fields.One2many(related='parcel_id.evidence_ids')
    scan_ids = fields.One2many(related='session_id.scan_ids')

    def action_review(self):
        self.ensure_one()
        self.session_id._authorize()
        return {'type': 'ir.actions.act_window', 'name': _('Review packing exception'),
                'res_model': 'gt.packing.exception.decision', 'view_mode': 'form', 'target': 'new',
                'context': {'default_exception_id': self.id, 'default_expected_fingerprint': self.input_fingerprint}}

    def action_station(self):
        self.ensure_one()
        return self.session_id.action_station()

    def _eligible(self):
        for record in self:
            record.approval_eligible = bool(record.exception_type in SOFT and
                (record.session_id.policy_snapshot or {}).get(SOFT.get(record.exception_type)) and
                record.state in ('open', 'under_review', 'rejected'))

    @api.constrains('parcel_id', 'session_id', 'state', 'exception_type')
    def _exception_integrity(self):
        for record in self:
            if record.parcel_id and record.parcel_id.session_id != record.session_id:
                raise ValidationError(_('Exception parcel does not match session.'))
            if record.state == 'approved' and (record.exception_type not in SOFT or not record.approval_fingerprint
                    or not record.approved_by or not record.approval_snapshot):
                raise ValidationError(_('Approval requires a policy-controlled exception and server decision snapshot.'))

    def request_review(self, reason):
        self.ensure_one()
        return self.session_id.exception_action(self.id, 'request', reason)


class Session(models.Model):
    _inherit = 'gt.packing.session'
    verified_at = fields.Datetime()
    verified_by = fields.Many2one('res.users', ondelete='restrict')
    final_fingerprint = fields.Char()
    scan_ids = fields.One2many('gt.packing.scan', 'session_id')

    def parcel_action(self, action, parcel_id=False, reference=''):
        result = super().parcel_action(action, parcel_id, reference)
        if action == 'create':
            for parcel in self.parcel_ids.filtered(lambda p: not p.tare_initialized):
                self._initialize_tare(parcel)
            return self.station_state()
        return result

    def _requirements(self):
        values = super()._requirements()
        for value in values:
            product = self.env['product.product'].browse(value['product_id'])
            uom = self.env['uom.uom'].browse(value['product_uom_id'])
            value['weight_snapshot'] = self._product_weight(product, uom)
            value['unit_weight_snapshot'] = value['weight_snapshot']['unit_kg']
            value['weight_known'] = not value['weight_snapshot']['missing']
        return values

    def _integrity_facts(self, code):
        delivery = self._delivery_facts()
        facts = {'type': code, 'revision': self.revision, 'snapshot': self.snapshot_fingerprint,
            'current_delivery': fingerprint(delivery),
            'parcels': self.parcel_ids.sorted('id').ids,
            'requirements': [{'line': line.id, 'product': line.product_id.id, 'lot': line.lot_id.id,
                'expected': line.expected_qty, 'actual': line.verified_qty, 'uom': line.product_uom_id.id,
                'allocations': [(a.id, a.parcel_id.id, a.quantity, a.source_scan_id.id,
                    a.source_scan_id.product_id.id, a.source_scan_id.lot_id.id)
                    for a in line.allocation_ids.sorted('id') if a.quantity > 0]}
                for line in self.line_ids.sorted('id')]}
        if code == 'delivery_changed':
            facts.update(expected_delivery=self.delivery_snapshot, actual_delivery=delivery)
        return facts

    def _exception(self, code, message, parcel=False, persistent=False):
        if not persistent:
            previous_id = max(self.exception_ids.ids, default=0)
            super()._exception(code, message, parcel, persistent)
            created = self.env['gt.packing.exception'].search([('session_id', '=', self.id),
                ('exception_type', '=', code), ('id', '>', previous_id)], order='id desc', limit=1)
            if created:
                attempt = self.env['gt.packing.scan'].search([('session_id', '=', self.id),
                    ('parcel_id', '=', parcel.id if parcel else False), ('result', '=', 'rejected')],
                    order='id desc', limit=1)
                facts = {'type': code, 'revision': self.revision, 'parcel': parcel.id if parcel else False,
                         'attempt': attempt.id, 'payload': attempt.payload_fingerprint}
                update(created, {'facts': facts, 'input_fingerprint': fingerprint(facts)})
            return
        # Hard integrity facts remain separate from policy exceptions and can never be approved.
        facts = self._integrity_facts(code)
        digest = fingerprint(facts)
        existing = self.exception_ids.filtered(lambda e: e.exception_type == code and
            e.state in ('open', 'under_review', 'rejected'))
        if existing.filtered(lambda e: e.input_fingerprint == digest):
            return
        for exception in existing:
            self._decision(exception, 'superseded', _('Integrity facts changed; review the current requirement.'))
        insert(self.env, 'gt.packing.exception', {'session_id': self.id,
            'parcel_id': parcel.id if parcel else False, 'exception_type': code, 'severity': 'blocking',
            'description': message, 'facts': facts, 'input_fingerprint': digest,
            'detected_at': fields.Datetime.now(), 'detected_by': self.env.uid})

    def _sync_integrity_exceptions(self):
        problems = self._item_problems()
        current = self._current()
        for code, message, failed in (
                ('missing_quantity', '\n'.join(problems), bool(problems)),
                ('delivery_changed', _('Delivery changed. Correct the shipment or start an authorized revision.'), not current)):
            if failed:
                self._exception(code, message, persistent=True)
            else:
                for exception in self.exception_ids.filtered(lambda e: e.exception_type == code and
                        e.state in ('open', 'under_review', 'rejected')):
                    self._decision(exception, 'resolved', _('The underlying integrity requirement is now satisfied.'))

    def review_items(self):
        self._lock()
        self._packing()
        self._sync_integrity_exceptions()
        return super().review_items()

    def _product_weight(self, product, uom):
        finite([product.weight])
        source_unit, unit_weight, factor = self._source_weight_kg(product.weight)
        return {'product': product.id, 'reference': product.default_code or '', 'name': product.display_name,
                'source': product.weight, 'source_unit': source_unit.id, 'source_unit_name': source_unit.name,
                'source_factor_kg': factor, 'unit_kg': unit_weight,
                'quantity_uom': uom.id, 'product_uom': product.uom_id.id,
                'quantity_factor': uom._compute_quantity(1, product.uom_id, round=False),
                'missing': product.weight == 0, 'at': fields.Datetime.to_string(fields.Datetime.now())}

    def _source_weight_kg(self, value):
        finite([value])
        source = self.env['product.template']._get_weight_uom_id_from_ir_config_parameter()
        # Installed Odoo's ounce tree rounds 1 lb to .453592 kg. Use the exact SI
        # pound definition for both source weights and manually entered observations.
        if source == self.env.ref('uom.product_uom_lb'):
            factor = Decimal('0.45359237')
        elif source == self.env.ref('uom.product_uom_kgm'):
            factor = Decimal(1)
        else:
            raise ValidationError(_('Unsupported native product weight unit.'))
        normalized = float(Decimal(str(value)) * factor)
        if value > 0 and normalized <= 0:
            raise ValidationError(_('Source weight is too small to represent in kilograms.'))
        return source, normalized, float(factor)

    def _editable_proof(self):
        if self.state not in ('packing', 'review') or not self._current():
            raise ValidationError(_('Reopen verification or revise the changed delivery before changing packing proof.'))
        if not self.station_id.active or self.station_id.company_id != self.company_id or self.picking_id.picking_type_id not in self.station_id.operation_type_ids:
            raise ValidationError(_('Station configuration no longer matches this delivery.'))

    def _content_facts(self, parcel):
        return [(a.id, a.packing_line_id.id, a.quantity, a.source_scan_id.id,
                 a.packing_line_id.product_id.id, a.packing_line_id.lot_id.id, a.packing_line_id.weight_snapshot)
                for a in parcel.allocation_ids.sorted('id') if a.quantity > 0]

    def _initialize_tare(self, parcel):
        if parcel.tare_initialized:
            return
        package_type = parcel.native_package_id.package_type_id
        value = (self.policy_snapshot or {}).get('default_packaging_weight_kg', 0)
        source = 'policy'
        if package_type:
            source_unit, value, factor = self._source_weight_kg(package_type.base_weight)
            source = 'native package type: %s' % package_type.display_name
        finite([value])
        update(parcel, {'packaging_weight_kg': value, 'tare_source': source, 'tare_initialized': True})

    def _weight_facts(self, parcel):
        policy = self.policy_snapshot or {}
        return {'revision': self.revision, 'contents': self._content_facts(parcel),
                'tare': parcel.packaging_weight_kg, 'tare_source': parcel.tare_source,
                'tolerance_mode': policy.get('weight_tolerance_mode', 'absolute'),
                'tolerance': policy.get('weight_tolerance_percent', 0) if policy.get('weight_tolerance_mode') == 'percentage'
                else policy.get('weight_tolerance_kg', 0), 'required': policy.get('require_weight_check', False)}

    def _weight_current(self, parcel):
        return bool(parcel.current_weight_id and parcel.current_weight_id.input_fingerprint == fingerprint(self._weight_facts(parcel)))

    def _totals(self, parcel):
        total = Decimal(0)
        missing = []
        for allocation in parcel.allocation_ids.filtered(lambda a: a.quantity > 0):
            snapshot = allocation.packing_line_id.weight_snapshot or {}
            if not snapshot or snapshot.get('missing'):
                missing.append(allocation.packing_line_id.product_id.id)
                continue
            finite([snapshot['unit_kg'], snapshot['quantity_factor'], allocation.quantity])
            total += Decimal(str(allocation.quantity)) * Decimal(str(snapshot['quantity_factor'])) * Decimal(str(snapshot['unit_kg']))
        return float(total), sorted(set(missing))

    def record_weight(self, parcel_id, value, unit='kg', reason=''):
        self._lock()
        self._editable_proof()
        parcel = self._parcel(parcel_id)
        if not self._content_facts(parcel):
            raise ValidationError(_('An empty parcel cannot have a weight verification.'))
        actual = weight_kg(value, unit)
        if parcel.current_weight_id and (not isinstance(reason, str) or len(reason.strip()) < 5):
            raise ValidationError(_('A meaningful measurement correction reason is required.'))
        self._initialize_tare(parcel)
        self._evaluate_weight(parcel, actual, str(value), unit, reason)
        self._sync_requirements()
        return self.station_state()

    def _evaluate_weight(self, parcel, actual, original, unit, reason, previous_measurement=False):
        product_weight, missing = self._totals(parcel)
        facts = self._weight_facts(parcel)
        expected = float(Decimal(str(product_weight)) + Decimal(str(parcel.packaging_weight_kg)))
        result = evaluate(expected, actual, facts['tolerance_mode'], facts['tolerance'])
        if missing:
            result['outcome'] = 'missing'
        old = parcel.current_weight_id
        measurement = previous_measurement or False
        record = insert(self.env, 'gt.packing.weight', dict(result,
            session_id=self.id, parcel_id=parcel.id, revision=(old.revision + 1 if old else 1),
            product_weight_kg=product_weight, tare_weight_kg=parcel.packaging_weight_kg,
            expected_weight_kg=expected, actual_weight_kg=actual, input_value=original, input_unit=unit,
            tolerance_mode=facts['tolerance_mode'], applied_tolerance=facts['tolerance'],
            measured_by=measurement.measured_by.id if measurement else self.env.uid,
            measured_at=measurement.measured_at if measurement else fields.Datetime.now(), evaluated_at=fields.Datetime.now(),
            input_fingerprint=fingerprint(facts), input_snapshot=facts, superseded_id=old.id, correction_reason=reason))
        update(parcel, {'current_weight_id': record.id, 'expected_product_weight_kg': product_weight,
            'expected_total_weight_kg': expected, 'actual_weight_kg': actual, 'actual_weight_recorded': True,
            'weight_difference_kg': result['difference_kg'], 'weight_variance_percent': result['variance_percent'],
            'weight_status': 'unknown' if missing else ('matched' if result['outcome'] == 'passed' else 'mismatch')})

    def recalculate_weight(self, parcel_id):
        self._lock()
        self._editable_proof()
        parcel = self._parcel(parcel_id)
        self._initialize_tare(parcel)
        old = parcel.current_weight_id
        if old:
            self._evaluate_weight(parcel, old.actual_weight_kg, old.input_value, old.input_unit,
                                  _('Reevaluated current contents and tare; measurement retained.'), old)
        self._sync_requirements()
        return self.station_state()

    def set_tare(self, parcel_id, value, reason):
        self._lock()
        self._editable_proof()
        if not self.env.user.has_group('gt_packing_proof_station.group_supervisor') or not (self.policy_snapshot or {}).get('allow_manual_tare_override'):
            raise AccessError(_('Policy permission and supervisor authorization are required for manual tare.'))
        if not isinstance(reason, str) or len(reason.strip()) < 5:
            raise ValidationError(_('A meaningful tare override reason is required.'))
        try:
            if isinstance(value, bool):
                raise ValueError()
            value = float(value)
        except (ValueError, TypeError, OverflowError):
            raise ValidationError(_('Invalid tare weight.')) from None
        finite([value])
        parcel = self._parcel(parcel_id)
        self._initialize_tare(parcel)
        history = [*(parcel.tare_history or []), {'old': parcel.packaging_weight_kg, 'old_source': parcel.tare_source,
            'new': value, 'reason': reason, 'actor': self.env.uid, 'at': fields.Datetime.to_string(fields.Datetime.now())}]
        update(parcel, {'packaging_weight_kg': value, 'tare_source': 'manual', 'tare_history': history})
        self._invalidate_parcels(parcel, _('Packaging tare changed.'))
        return self.station_state()

    def refresh_product_weights(self, reason):
        self._lock()
        self._editable_proof()
        if not self.env.user.has_group('gt_packing_proof_station.group_manager'):
            raise AccessError(_('Manager required to refresh product weight snapshots.'))
        if not isinstance(reason, str) or len(reason.strip()) < 5:
            raise ValidationError(_('A meaningful weight refresh reason is required.'))
        affected = self.env['gt.packing.parcel']
        for line in self.line_ids:
            new = self._product_weight(line.product_id, line.product_uom_id)
            if {k: v for k, v in new.items() if k != 'at'} == {k: v for k, v in (line.weight_snapshot or {}).items() if k != 'at'}:
                continue
            update(line, {'weight_snapshot_history': [*(line.weight_snapshot_history or []),
                {'snapshot': line.weight_snapshot, 'reason': reason, 'actor': self.env.uid}], 'weight_snapshot': new,
                'unit_weight_snapshot': new['unit_kg'], 'weight_known': not new['missing']})
            affected |= line.allocation_ids.parcel_id
        self._invalidate_parcels(affected, reason)
        self._audit('refresh_product_weights', reason)
        return self.station_state()

    def _invalidate_parcels(self, parcels, reason):
        for parcel in parcels:
            if parcel.current_weight_id:
                update(parcel, {'weight_status': 'pending'})
        update(self, {'verified_at': False, 'verified_by': False, 'final_fingerprint': False})
        self._sync_requirements(reason)

    def correct_scan(self, event_id, reason, destination_parcel_id=False):
        self._authorize()
        if not isinstance(reason, str):
            raise ValidationError(_('A text correction reason is required.'))
        result = super().correct_scan(event_id, reason, destination_parcel_id)
        event = self.env['gt.packing.scan'].browse(event_id)
        parcels = event.parcel_id | (self._parcel(destination_parcel_id) if destination_parcel_id else self.env['gt.packing.parcel'])
        self._invalidate_parcels(parcels, reason)
        return self.station_state()

    def process_barcode(self, parcel_id, barcode, request_uuid, quantity=1, lot_code='',
                        uom_id=False, product_id=False, method='scan', reason=''):
        result = super().process_barcode(parcel_id, barcode, request_uuid, quantity, lot_code,
                                         uom_id, product_id, method, reason)
        if result.get('accepted'):
            parcel = self._parcel(parcel_id)
            if parcel.current_weight_id and not self._weight_current(parcel):
                self._invalidate_parcels(parcel, _('Accepted parcel contents changed.'))
        return result

    def upload_photo(self, parcel_id, category, encoded, filename, mimetype, notes='', replace_id=False, reason=''):
        self._lock()
        self._editable_proof()
        parcel = self._parcel(parcel_id)
        if category not in CATEGORIES or not self._content_facts(parcel):
            raise ValidationError(_('Select a supported category and a nonempty parcel.'))
        raw = validate_photo(encoded, mimetype)
        checksum = hashlib.sha256(raw).hexdigest()
        active = parcel.evidence_ids.filtered('active')
        duplicate = active.filtered(lambda e: e.content_checksum == checksum)
        if duplicate:
            raise ValidationError(_('This photograph already exists in this parcel. A duplicate cannot satisfy another category.'))
        previous = self.env['gt.packing.evidence'].browse(replace_id).exists() if replace_id else self.env['gt.packing.evidence']
        if replace_id:
            previous.check_access('read')
            if previous.parcel_id != parcel or not previous.active or previous.evidence_type != category:
                raise ValidationError(_('Select current evidence in this parcel and category.'))
            if not isinstance(reason, str) or len(reason.strip()) < 5:
                raise ValidationError(_('A meaningful photograph replacement reason is required.'))
        safe_name = re.sub(r'[^A-Za-z0-9_.-]', '_', str(filename).replace('\\', '/').split('/')[-1])[:100]
        safe_name = safe_name.strip('.') or 'photograph'
        stem = safe_name.rsplit('.', 1)[0].strip('.') or 'photograph'
        safe_name = stem[:94] + {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}[mimetype]
        # All relationship creation is atomic, even for an ORM consumer catching errors.
        with self.env.cr.savepoint():
            attachments = self.env['ir.attachment'].sudo().with_context(image_no_postprocess=True)
            attachment = super(AttachmentGuard, attachments).create({'name': safe_name, 'raw': raw,
                'mimetype': mimetype, 'company_id': self.company_id.id, 'res_model': 'gt.packing.evidence',
                'res_id': 0, 'public': False})
            with Image.open(io.BytesIO(raw)) as image:
                thumbnail = image.convert('RGB')
                thumbnail.thumbnail((320, 320))
                buffer = io.BytesIO()
                thumbnail.save(buffer, format='JPEG', quality=80)
            evidence = insert(self.with_context(_packing_upload=UPLOAD_TOKEN).env, 'gt.packing.evidence', {
                'session_id': self.id, 'parcel_id': parcel.id, 'evidence_type': category,
                'attachment_id': attachment.id, 'filename': safe_name, 'original_filename': str(filename)[:255],
                'mimetype': mimetype, 'byte_size': len(raw), 'content_checksum': checksum,
                'uploaded_by': self.env.uid, 'uploaded_at': fields.Datetime.now(), 'notes': str(notes)[:4000],
                'revision': previous.revision + 1 if previous else 1, 'superseded_id': previous.id,
                'replacement_reason': reason, 'thumbnail': BinaryBytes(buffer.getvalue(), filename='preview.jpg')})
            super(AttachmentGuard, attachment).write({'res_id': evidence.id})
            evidence.with_context(_packing_upload=None)._attachment()
            if previous:
                update(previous, {'active': False})
            self._sync_requirements(_('Active photographic evidence changed.'))
        return self.station_state()

    def _item_problems(self):
        problems = []
        if not self.line_ids or not self.parcel_ids:
            problems.append(_('Shipment requirements and parcels are required.'))
        seen_serials = set()
        for line in self.line_ids:
            if line.product_uom_id.compare(line.expected_qty, line.verified_qty):
                problems.append(_('%s: required %s, verified %s', line.product_id.display_name, line.expected_qty, line.verified_qty))
            for allocation in line.allocation_ids.filtered(lambda a: a.quantity > 0):
                event = allocation.source_scan_id
                if (allocation.session_id != self or allocation.parcel_id.session_id != self or
                        not event or event.result != 'accepted' or event.event_type != 'scan' or
                        event.parcel_id != allocation.parcel_id or event.packing_line_id != line or
                        event.product_id != line.product_id or event.lot_id != line.lot_id or
                        line.product_uom_id.compare(event.quantity, allocation.quantity)):
                    problems.append(_('Invalid accepted allocation. Actual correction required.'))
                if line.tracking_snapshot != 'none':
                    if not line.lot_id or line.lot_id.product_id != line.product_id:
                        problems.append(_('Invalid lot or serial identity.'))
                    if line.tracking_snapshot == 'serial':
                        if line.lot_id.id in seen_serials or allocation.quantity != 1:
                            problems.append(_('Duplicate or invalid serial allocation.'))
                        seen_serials.add(line.lot_id.id)
        return problems

    def _proof_requirements(self):
        policy = self.policy_snapshot or {}
        requirements = []
        for parcel in self.parcel_ids:
            contents = self._content_facts(parcel)
            if not contents:
                continue
            active = parcel.evidence_ids.filtered('active')
            # The evidence IDs/checksums tie approvals to this exact active evidence set.
            base = {'parcel': parcel.id, 'revision': self.revision, 'contents': contents, 'policy': policy,
                    'weight': parcel.current_weight_id.id, 'tare': parcel.packaging_weight_kg}
            if parcel.current_weight_id:
                weight = parcel.current_weight_id
                base['measurement'] = {'expected_kg': weight.expected_weight_kg, 'actual_kg': weight.actual_weight_kg,
                    'difference_kg': weight.difference_kg, 'variance_percent': weight.variance_percent,
                    'input_fingerprint': weight.input_fingerprint, 'tolerance': weight.applied_tolerance,
                    'tolerance_mode': weight.tolerance_mode}
            if policy.get('require_weight_check'):
                product_total, missing = self._totals(parcel)
                if missing:
                    requirements.append(('missing_product_weight', parcel, False,
                        dict(base, missing_products=missing), _('Product weight missing for product IDs: %s', missing)))
                elif self._weight_current(parcel) and parcel.current_weight_id.outcome != 'passed':
                    requirements.append(('weight_mismatch', parcel, False, base,
                        _('Parcel weight differs by %s kg (%s%%).', parcel.current_weight_id.difference_kg,
                          parcel.current_weight_id.variance_percent)))
            for category in CATEGORIES[:3]:
                if policy.get('require_%s_photo' % category) and not active.filtered(lambda e: e.evidence_type == category):
                    requirements.append(('missing_photo', parcel, category, dict(base, category=category,
                        evidence=[(e.id, e.evidence_type, e.content_checksum) for e in active.sorted('id')]),
                        _('Required %s photograph missing.', category.replace('_', ' '))))
        return requirements

    def _sync_requirements(self, reason='Underlying packing facts changed.'):
        self._sync_integrity_exceptions()
        current = []
        requirements = self._proof_requirements()
        for code, parcel, category, facts, description in requirements:
            digest = fingerprint(facts)
            existing = self.exception_ids.filtered(lambda e: e.exception_type == code and e.parcel_id == parcel and
                e.category == category and e.input_fingerprint == digest and e.state not in ('resolved', 'superseded'))
            if not existing:
                existing = insert(self.env, 'gt.packing.exception', {'session_id': self.id, 'parcel_id': parcel.id,
                    'exception_type': code, 'severity': 'blocking', 'description': description, 'facts': facts,
                    'input_fingerprint': digest, 'category': category, 'weight_id': parcel.current_weight_id.id,
                    'detected_at': fields.Datetime.now(), 'detected_by': self.env.uid})
            current.extend(existing.ids)
        for exception in self.exception_ids.filtered(lambda e: e.exception_type in SOFT and
                e.state not in ('resolved', 'superseded') and e.id not in current):
            still_missing = any(code == exception.exception_type and parcel == exception.parcel_id and category == exception.category
                for code, parcel, category, facts, description in requirements)
            state = 'superseded' if still_missing else 'resolved'
            self._decision(exception, state, reason)
        return self.exception_ids.filtered(lambda e: e.id in current)

    def _decision(self, exception, state, reason, extra=None):
        was_approved = exception.state == 'approved'
        entry = {'state': state, 'reason': reason, 'actor': self.env.uid,
                 'at': fields.Datetime.to_string(fields.Datetime.now())}
        update(exception, dict({'state': state, 'resolution_reason': reason, 'reviewed_by': self.env.uid,
            'reviewed_at': fields.Datetime.now(), 'review_history': [*(exception.review_history or []), entry]}, **(extra or {})))
        if exception.activity_id and state in ('resolved', 'superseded', 'approved', 'rejected'):
            # Owned activity, created only by this service on the authorized delivery.
            exception.activity_id.sudo().action_feedback(feedback=_('Packing exception %s: %s', state, reason))
        if state == 'rejected' or (was_approved and state in ('resolved', 'superseded')):
            self.picking_id.message_post(body=_('Packing exception %s: %s', state, reason), subtype_xmlid='mail.mt_note')

    def _review_activity(self, exception):
        if exception.activity_id.exists() and not exception.activity_id.date_done:
            return
        managers = self.station_id.authorized_user_ids.filtered(lambda u: u.active and
            self.company_id in u.company_ids and u.has_group('gt_packing_proof_station.group_manager') and
            u.has_group('stock.group_stock_user'))
        managers = managers.filtered(lambda u: not (self.policy_snapshot or {}).get('prohibit_self_approval') or
            u.id not in (self.operator_id.id, exception.weight_id.measured_by.id))
        if not managers:
            return
        activity = self.env['mail.activity'].sudo().with_context(mail_activity_quick_update=True).create({
            'res_model_id': self.env['ir.model']._get_id('stock.picking'), 'res_id': self.picking_id.id,
            'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
            'user_id': managers[0].id, 'summary': _('Packing exception review: %s', exception.exception_type),
            'note': _('Open Packing Proof Exceptions to review %s. No photographs are included.', self.name)})
        update(exception, {'activity_id': activity.id})

    def exception_action(self, exception_id, action, reason, expected_fingerprint=False):
        self._lock()
        if action == 'approve':
            self._editable_proof()
        elif self.state not in ('packing', 'review'):
            raise ValidationError(_('Exception review requires an open packing or review session.'))
        exception = self.env['gt.packing.exception'].browse(exception_id).exists()
        exception.check_access('read')
        if not exception or exception.session_id != self:
            raise AccessError(_('Exception does not belong to this session.'))
        if (action not in ('request', 'return', 'approve', 'reject') or
                not isinstance(reason, str) or len(reason.strip()) < 5):
            raise ValidationError(_('Choose a supported decision and give a meaningful reason.'))
        if action in ('approve', 'reject') and not self.env.user.has_group('gt_packing_proof_station.group_manager'):
            raise AccessError(_('Packing manager required for approval decisions.'))
        if action in ('approve', 'reject') and not expected_fingerprint:
            raise ValidationError(_('Refresh the exception and submit its current facts fingerprint.'))
        if action == 'return' and not self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            raise AccessError(_('Supervisor required to return an issue for correction.'))
        current = self._sync_requirements()
        current |= self.exception_ids.filtered(lambda e: e.exception_type not in SOFT and
            e.state in ('open', 'under_review', 'rejected') and e.input_fingerprint and
            e.input_fingerprint == fingerprint(self._integrity_facts(e.exception_type)))
        if exception not in current or exception.state in ('resolved', 'superseded'):
            raise ValidationError(_('Stale exception. Refresh the review workspace.'))
        if expected_fingerprint and expected_fingerprint != exception.input_fingerprint:
            raise ValidationError(_('Exception facts changed. Refresh before deciding.'))
        if action == 'approve':
            if not exception.approval_eligible or self._item_problems() or not self.item_reviewed_at:
                if exception.state == 'approved' and exception.approval_fingerprint == exception.input_fingerprint:
                    return self.station_state()  # duplicate current decision is idempotent
                raise ValidationError(_('Policy permission, eligible current exception and successful item review are required.'))
            if exception.exception_type == 'weight_mismatch' and not self._weight_current(exception.parcel_id):
                raise ValidationError(_('Current weight measurement required.'))
            if (self.policy_snapshot or {}).get('prohibit_self_approval') and self.env.uid in {
                    self.operator_id.id, exception.weight_id.measured_by.id, exception.detected_by.id}:
                raise AccessError(_('Separation of duties prohibits approving your own packing facts.'))
            snapshot = {'exception': exception.id, 'session': self.id, 'revision': self.revision,
                        'parcel': exception.parcel_id.id, 'facts': exception.facts, 'policy': self.policy_snapshot,
                        'reason': reason, 'actor': self.env.uid, 'at': fields.Datetime.to_string(fields.Datetime.now())}
            self._decision(exception, 'approved', reason, {'approved_by': self.env.uid, 'approved_at': fields.Datetime.now(),
                'approval_snapshot': snapshot, 'approval_fingerprint': exception.input_fingerprint})
        else:
            if exception.state == 'approved':
                raise ValidationError(_('An approved exception requires changed facts before further review.'))
            self._decision(exception, {'request': 'under_review', 'return': 'open', 'reject': 'rejected'}[action], reason)
            if action == 'request':
                self._review_activity(exception)
        self._audit('exception_' + action, reason)
        if action == 'return':
            self.picking_id.message_post(body=_('Packing correction required: %s', reason), subtype_xmlid='mail.mt_note')
        return self.station_state()

    def _valid_approval(self, exception):
        return bool(exception.state == 'approved' and exception.approval_fingerprint == exception.input_fingerprint
                    and (self.policy_snapshot or {}).get(SOFT.get(exception.exception_type)))

    def _readiness(self):
        blockers, weights, photos = [], [], []
        self.parcel_ids.evidence_ids.filtered('active').attachment_id.check_access('read')
        stale = not self._current()
        if stale:
            blockers.append(_('Delivery snapshot is stale. Revise the session and rescan.'))
        if (not self.station_id.active or self.station_id.company_id != self.company_id or
                self.picking_id.company_id != self.company_id or
                self.picking_id.picking_type_id not in self.station_id.operation_type_ids or
                self.station_id.warehouse_id != self.picking_id.picking_type_id.warehouse_id):
            blockers.append(_('Delivery, station, warehouse or company is inconsistent.'))
        blockers.extend(self._item_problems())
        if not self.item_reviewed_at:
            blockers.append(_('Complete item review first.'))
        if self.state not in ('review', 'verified'):
            blockers.append(_('Request review before final packing verification.'))
        current = []
        for code, parcel, category, facts, description in self._proof_requirements():
            found = self.exception_ids.filtered(lambda e: e.exception_type == code and e.parcel_id == parcel and
                e.category == category and e.input_fingerprint == fingerprint(facts) and e.state not in ('resolved', 'superseded'))
            current.extend(found.ids)
            if not any(self._valid_approval(e) for e in found):
                blockers.append('%s: %s' % (parcel.parcel_reference, description))
                if category:
                    photos.append({'parcel': parcel.id, 'category': category})
                elif code in ('weight_mismatch', 'missing_product_weight'):
                    weights.append(parcel.id)
        for parcel in self.parcel_ids.filtered(lambda p: any(a.quantity > 0 for a in p.allocation_ids)):
            if (self.policy_snapshot or {}).get('require_weight_check'):
                if not self._weight_current(parcel):
                    message = _('%s: record or reevaluate parcel weight.', parcel.parcel_reference)
                    blockers.append(message)
                    weights.append(parcel.id)
            for evidence in parcel.evidence_ids.filtered('active'):
                # Immutable private ownership; checksum was verified at ingestion, no full image read on every poll.
                attachment = evidence.attachment_id
                if (not evidence.byte_size or attachment.res_model != 'gt.packing.evidence' or attachment.res_id != evidence.id
                        or attachment.public or attachment.access_token or attachment.company_id != self.company_id):
                    blockers.append(_('Invalid private evidence ownership.'))
        hard = self.exception_ids.filtered(lambda e: e.exception_type not in SOFT and e.state in ('open', 'under_review', 'rejected'))
        blockers.extend(hard.mapped('description'))
        return {'ready': not blockers, 'blocking_requirements': blockers, 'outstanding_weight_checks': sorted(set(weights)),
                'missing_photo_categories': photos, 'open_exceptions': sorted(set(hard.ids +
                    [e.id for e in self.exception_ids if e.id in current and not self._valid_approval(e)])),
                'approved_exception_count': sum(self._valid_approval(e) for e in self.exception_ids if e.id in current),
                'invalidated_approvals': self.exception_ids.filtered(lambda e: e.approved_at and e.state in ('resolved', 'superseded')).ids,
                'stale_snapshot': stale}

    def evaluate_readiness(self):
        self._lock()
        if self.state in ('packing', 'review'):
            self._sync_requirements()
        return self._readiness()

    def complete_verification(self):
        self._lock()
        if self.state != 'review':
            raise ValidationError(_('Final verification requires Review state.'))
        self._sync_requirements()
        readiness = self._readiness()
        if not readiness['ready']:
            # Return, do not raise: newly detected exceptions must survive RPC commit.
            return dict(self.station_state(), verification_error='\n'.join(readiness['blocking_requirements']))
        facts = self._verification_facts()
        update(self, {'state': 'verified', 'verified_at': fields.Datetime.now(), 'verified_by': self.env.uid,
                      'final_fingerprint': fingerprint(facts)})
        self._audit('verified', details={'fingerprint': self.final_fingerprint, 'readiness': readiness})
        return self.station_state()

    def _verification_facts(self):
        self.ensure_one()
        return {'delivery': self.snapshot_fingerprint, 'revision': self.revision,
                 'parcels': [self._weight_facts(p) for p in self.parcel_ids],
                 'measurements': [(p.id, p.current_weight_id.id, p.current_weight_id.actual_weight_kg,
                    p.current_weight_id.input_fingerprint) for p in self.parcel_ids],
                 'evidence': self.parcel_ids.evidence_ids.filtered('active').ids,
                 'approvals': self.exception_ids.filtered(lambda e: self._valid_approval(e)).ids}

    def reopen_verification(self, reason):
        self._lock()
        if not self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            raise AccessError(_('Supervisor required to reopen verification.'))
        if self.state != 'verified' or not isinstance(reason, str) or len(reason.strip()) < 5:
            raise ValidationError(_('Verified session and a meaningful reopening reason required.'))
        update(self, {'state': 'review', 'verified_at': False, 'verified_by': False, 'final_fingerprint': False})
        self._audit('reopen_verification', reason)
        self.picking_id.message_post(body=_('Verified packing session reopened: %s', reason), subtype_xmlid='mail.mt_note')
        return self.station_state()

    def cancel_session(self, reason):
        self._authorize()
        if not isinstance(reason, str):
            raise ValidationError(_('A text cancellation reason is required.'))
        super().cancel_session(reason)
        for exception in self.exception_ids.filtered(lambda e: e.state not in ('resolved', 'superseded')):
            self._decision(exception, 'superseded', _('Session cancelled: %s', reason))
        return self.station_state()

    def supersede_session(self, reason):
        self._authorize()
        if not isinstance(reason, str):
            raise ValidationError(_('A text session revision reason is required.'))
        result = super().supersede_session(reason)
        for exception in self.exception_ids.filtered(lambda e: e.state != 'resolved'):
            self._decision(exception, 'superseded', _('Session revision superseded: %s', reason))
        return result

    def station_state(self):
        data = super().station_state()
        data['proof'] = self._readiness()
        data['step'] = (6 if self.state == 'verified' else 2 if not self.item_reviewed_at else
                        3 if data['proof']['outstanding_weight_checks'] else
                        4 if data['proof']['missing_photo_categories'] else 5)
        data['can_manage'] = self.env.user.has_group('gt_packing_proof_station.group_manager')
        data['can_override_tare'] = data['can_supervise'] and bool((self.policy_snapshot or {}).get('allow_manual_tare_override'))
        requirements = self._proof_requirements()
        current_fingerprints = {fingerprint(facts) for code, parcel, category, facts, description in requirements}
        approved_ids = set(self.exception_ids.filtered(lambda e: self._valid_approval(e) and
            e.input_fingerprint in current_fingerprints).ids)
        labels = dict(self.env['gt.packing.parcel']._fields['weight_status']._description_selection(self.env))
        category_labels = {'open_box': _('Open Box'), 'sealed_parcel': _('Sealed Parcel'),
                           'shipping_label': _('Shipping Label'), 'damage': _('Damage'), 'other': _('Other')}
        data['photo_categories'] = [{'key': c, 'name': category_labels[c],
            'required': bool((self.policy_snapshot or {}).get('require_%s_photo' % c))} for c in CATEGORIES]
        data['exceptions'] = [{'id': e.id, 'type': e.exception_type, 'parcel': e.parcel_id.parcel_reference or '',
            'parcel_id': e.parcel_id.id, 'category': e.category, 'approved_current': e.id in approved_ids,
            'reviewable': e.state in ('open', 'under_review', 'rejected') and bool(e.input_fingerprint) and
                (e.input_fingerprint in current_fingerprints if e.exception_type in SOFT else
                 e.input_fingerprint == fingerprint(self._integrity_facts(e.exception_type))),
            'description': e.description, 'severity': e.severity, 'state': e.state, 'eligible': e.approval_eligible,
            'fingerprint': e.input_fingerprint, 'history': e.review_history or []}
            for e in self.exception_ids.sorted('id', reverse=True)[:60]]
        for parcel_data in data['parcels']:
            parcel = self.parcel_ids.filtered(lambda p: p.id == parcel_data['id'])
            product_weight, missing = self._totals(parcel)
            weight = parcel.current_weight_id
            status = 'not_required'
            if (self.policy_snapshot or {}).get('require_weight_check'):
                status = 'unknown' if missing else ('unrecorded' if not weight else
                    ('pending' if not self._weight_current(parcel) else 'matched' if weight.outcome == 'passed' else 'mismatch'))
                approved = self.exception_ids.filtered(lambda e: e.parcel_id == parcel and e.exception_type in
                    ('weight_mismatch', 'missing_product_weight') and e.id in approved_ids)
                if approved:
                    status = 'exception_approved'
                elif self.exception_ids.filtered(lambda e: e.parcel_id == parcel and e.state == 'under_review' and
                        e.exception_type in ('weight_mismatch', 'missing_product_weight')):
                    status = 'approval_required'
            parcel_data.update(product_weight=product_weight, missing_products=missing, tare=parcel.packaging_weight_kg,
                tare_source=parcel.tare_source or 'policy default (pending evaluation)', expected=product_weight + parcel.packaging_weight_kg,
                actual=weight.actual_weight_kg if weight else None, unit=weight.input_unit if weight else 'kg',
                difference=weight.difference_kg if weight else None, variance=weight.variance_percent if weight else None,
                tolerance=(self.policy_snapshot or {}).get('weight_tolerance_percent' if (self.policy_snapshot or {}).get('weight_tolerance_mode') == 'percentage' else 'weight_tolerance_kg', 0),
                tolerance_unit='%' if (self.policy_snapshot or {}).get('weight_tolerance_mode') == 'percentage' else 'kg',
                weight_status=status, weight_status_label=labels[status], evidence=[{'id': e.id, 'category': e.evidence_type,
                    'time': fields.Datetime.to_string(e.uploaded_at), 'by': e.uploaded_by.display_name,
                    'attachment': e.attachment_id.id} for e in parcel.evidence_ids.filtered('active').sorted('id', reverse=True)[:30]])
        return data


class Attachment(models.Model):
    _inherit = 'ir.attachment'

    def _get_raw_access_token(self):
        self._protect_packing()
        return super()._get_raw_access_token()


class ExceptionDecision(models.TransientModel):
    _name = 'gt.packing.exception.decision'
    _description = 'Controlled packing exception decision'
    exception_id = fields.Many2one('gt.packing.exception', required=True)
    expected_fingerprint = fields.Char(required=True)
    @api.model
    def _decision_options(self):
        choices = [('request', _('Request review'))]
        if self.env.user.has_group('gt_packing_proof_station.group_supervisor'):
            choices.append(('return', _('Return for correction')))
        if self.env.user.has_group('gt_packing_proof_station.group_manager'):
            choices += [('approve', _('Approve specific exception')), ('reject', _('Reject request'))]
        return choices

    decision = fields.Selection(selection='_decision_options', required=True, default='request')
    reason = fields.Text(required=True)

    def action_apply(self):
        self.ensure_one()
        self.exception_id.session_id.exception_action(self.exception_id.id, self.decision,
                                                      self.reason, self.expected_fingerprint)
        return {'type': 'ir.actions.act_window_close'}


class Binary(models.AbstractModel):
    _inherit = 'ir.binary'

    def _find_record(self, xmlid=None, res_model='ir.attachment', res_id=None, access_token=None, field=None):
        # Standard binary routes support capability tokens before normal ACL checks.
        # Protected packing evidence must always require the authenticated owning-record ACL.
        record = self.env.ref(xmlid, False) if xmlid else self.env[res_model].browse(res_id).exists() if res_model in self.env and res_id else False
        if record and (record._name == 'gt.packing.evidence' or
                (record._name == 'ir.attachment' and record.sudo().res_model == 'gt.packing.evidence')):
            if self.env.user._is_public():
                raise AccessError(_('Authentication required for packing photographs.'))
            record.check_access('read')
            return record
        return super()._find_record(xmlid, res_model, res_id, access_token, field)
