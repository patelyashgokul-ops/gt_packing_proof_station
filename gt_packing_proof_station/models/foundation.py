import hashlib
import json
import math
import uuid
import io
from PIL import Image
from odoo.tools.float_utils import float_round
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


def finite(values):
    if any(not math.isfinite(v) or v < 0 for v in values):
        raise ValidationError(_('Values must be finite and nonnegative.'))


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


class Audit(models.AbstractModel):
    _name = 'gt.packing.audit'
    _description = 'Packing audit security boundary'
    _check_company_auto = True

    def read(self, fields=None, load='_classic_read'):
        self.check_access('read')
        for record in self:
            session = record if record._name == 'gt.packing.session' else record.session_id
            session.picking_id.check_access('read')
        return super().read(fields=fields, load=load)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Audit records require a controlled server operation.'))

    def write(self, vals):
        raise AccessError(_('Packing audit records are immutable through direct writes.'))

    def unlink(self):
        raise AccessError(_('Packing history cannot be deleted.'))

    def _authorized_parent(self, session):
        session.check_access('read')
        session.picking_id.check_access('read')
        if session.company_id not in self.env.companies:
            raise AccessError(_('Company access denied.'))


class Station(models.Model):
    _name = 'gt.packing.station'
    _description = 'Packing Station'
    _check_company_auto = True
    name = fields.Char(required=True)
    code = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True)
    warehouse_id = fields.Many2one('stock.warehouse', required=True, check_company=True, ondelete='restrict')
    authorized_user_ids = fields.Many2many('res.users')
    operation_type_ids = fields.Many2many('stock.picking.type', check_company=True)
    _code_unique = models.Constraint('UNIQUE(company_id, code)', 'Station code must be unique within company.')

    @api.constrains('warehouse_id', 'operation_type_ids', 'company_id')
    def _validate_station(self):
        for r in self:
            if r.warehouse_id.company_id != r.company_id or any(t.company_id != r.company_id or t.warehouse_id != r.warehouse_id or t.code != 'outgoing' for t in r.operation_type_ids):
                raise ValidationError(_('Station warehouse and outgoing operations must match its company.'))


class Policy(models.Model):
    _name = 'gt.packing.policy'
    _description = 'Packing Policy (foundation configuration only)'
    _check_company_auto = True
    name = fields.Char(required=True)
    active = fields.Boolean(default=False)
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company, index=True)
    operation_type_id = fields.Many2one('stock.picking.type', required=True, check_company=True, ondelete='restrict')
    require_item_verification = fields.Boolean(default=True)
    require_weight_check = fields.Boolean()
    require_open_box_photo = fields.Boolean()
    require_sealed_parcel_photo = fields.Boolean()
    require_shipping_label_photo = fields.Boolean()
    weight_tolerance_percent = fields.Float()
    weight_tolerance_kg = fields.Float()
    weight_tolerance_mode = fields.Selection([('absolute', 'Absolute'), ('percentage', 'Percentage')], required=True, default='absolute')
    default_packaging_weight_kg = fields.Float()
    allow_weight_exception_approval = fields.Boolean()
    allow_missing_weight_exception_approval = fields.Boolean()
    allow_missing_photo_exception_approval = fields.Boolean()

    def init(self):
        self.env.cr.execute('CREATE UNIQUE INDEX IF NOT EXISTS gt_packing_policy_effective ON gt_packing_policy(company_id, operation_type_id) WHERE active')

    @api.constrains('company_id','operation_type_id','weight_tolerance_percent','weight_tolerance_kg','default_packaging_weight_kg')
    def _validate_policy(self):
        for r in self:
            finite([r.weight_tolerance_percent, r.weight_tolerance_kg, r.default_packaging_weight_kg])
            if r.weight_tolerance_percent > 100 or r.operation_type_id.code != 'outgoing' or r.operation_type_id.company_id != r.company_id:
                raise ValidationError(_('Policy requires an outgoing operation in its company and tolerance at most 100%.'))

    def _tolerance_kg(self, expected):
        self.ensure_one()
        finite([expected])
        value = self.weight_tolerance_kg if self.weight_tolerance_mode == 'absolute' else expected * self.weight_tolerance_percent / 100
        return float_round(value, precision_rounding=0.001, rounding_method='HALF-UP')

    def _snapshot(self):
        self.ensure_one()
        names = ['require_item_verification','require_weight_check','require_open_box_photo','require_sealed_parcel_photo','require_shipping_label_photo','weight_tolerance_percent','weight_tolerance_kg','weight_tolerance_mode','default_packaging_weight_kg','allow_weight_exception_approval','allow_missing_weight_exception_approval','allow_missing_photo_exception_approval']
        return {n: self[n] for n in names}


class Session(models.Model):
    _name = 'gt.packing.session'
    _inherit = 'gt.packing.audit'
    _description = 'Packing Session'
    name = fields.Char(required=True, index=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    picking_id = fields.Many2one('stock.picking', required=True, check_company=True, ondelete='restrict', index=True)
    station_id = fields.Many2one('gt.packing.station', required=True, check_company=True, ondelete='restrict')
    policy_id = fields.Many2one('gt.packing.policy', check_company=True, ondelete='restrict')
    revision = fields.Integer(required=True, default=1)
    previous_session_id = fields.Many2one('gt.packing.session', check_company=True, ondelete='restrict')
    operator_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    started_at = fields.Datetime(required=True)
    completed_at = fields.Datetime()
    state = fields.Selection([(x,x.title()) for x in ['draft','packing','review','verified','completed','cancelled','superseded']], required=True, default='draft', index=True)
    parcel_ids = fields.One2many('gt.packing.parcel','session_id')
    line_ids = fields.One2many('gt.packing.line','session_id')
    exception_ids = fields.One2many('gt.packing.exception','session_id')
    required_qty_summary = fields.Char(compute='_summary')
    verified_qty_summary = fields.Char(compute='_summary')
    policy_snapshot = fields.Json()
    delivery_snapshot = fields.Json()
    snapshot_fingerprint = fields.Char()
    delivery_changed = fields.Boolean(compute='_changed')
    notes = fields.Text()
    _reference_unique = models.Constraint('UNIQUE(company_id,name)', 'Session reference must be unique.')
    _revision_unique = models.Constraint('UNIQUE(picking_id,revision)', 'Delivery revision must be unique.')
    _revision_positive = models.Constraint('CHECK(revision > 0)', 'Revision must be positive.')

    @api.model_create_multi
    def create(self, vals_list):
        records = self.browse()
        for vals in vals_list:
            if set(vals) - {'picking_id', 'station_id', 'notes', 'previous_session_id'}:
                raise AccessError(_('Session metadata is generated by the server.'))
            if not self.env.user.has_group('gt_packing_proof_station.group_operator'):
                raise AccessError(_('Packing role required.'))
            picking = self.env['stock.picking'].browse(vals.get('picking_id')).exists()
            station = self.env['gt.packing.station'].browse(vals.get('station_id')).exists()
            picking.check_access('read')
            station.check_access('read')
            if not picking or not station or picking.company_id not in self.env.companies or self.env.user not in station.authorized_user_ids:
                raise AccessError(_('Authorized delivery and station required.'))
            self.flush_model(['state', 'picking_id', 'revision'])
            picking.flush_recordset()
            self.env.cr.execute('SELECT id FROM stock_picking WHERE id = %s FOR UPDATE', [picking.id])
            previous = self.browse(vals.get('previous_session_id')).exists()
            if previous:
                previous.check_access('read')
            policy = self.env['gt.packing.policy'].search([('company_id','=',picking.company_id.id),('operation_type_id','=',picking.picking_type_id.id),('active','=',True)], limit=1)
            values = dict(vals, name='PPS/' + uuid.uuid4().hex, company_id=picking.company_id.id,
                          operator_id=self.env.uid, started_at=fields.Datetime.now(), state='draft',
                          revision=previous.revision + 1 if previous else 1,
                          policy_id=policy.id, policy_snapshot=policy._snapshot() if policy else {})
            facts = self.new({'picking_id': picking.id})._delivery_facts()
            values.update(delivery_snapshot=facts, snapshot_fingerprint=fingerprint(facts))
            record = super(Audit, self).create([values])
            records |= record
        return records

    def init(self):
        self.env.cr.execute("CREATE UNIQUE INDEX IF NOT EXISTS gt_packing_session_current ON gt_packing_session(picking_id) WHERE state NOT IN ('cancelled','superseded')")

    @api.depends('line_ids.expected_qty','line_ids.verified_qty')
    def _summary(self):
        for r in self:
            r.required_qty_summary = _('%s requirement lines', len(r.line_ids))
            r.verified_qty_summary = _('%s fully verified lines', len(r.line_ids.filtered(lambda l: l.expected_qty > 0 and not l.product_uom_id.compare(l.expected_qty, l.verified_qty))))

    def _delivery_facts(self):
        self.ensure_one()
        return {'picking': self.picking_id.id, 'state': self.picking_id.state, 'operation': self.picking_id.picking_type_id.id, 'partner': self.picking_id.partner_id.id, 'carrier': self.picking_id.carrier_id.id if 'carrier_id' in self.picking_id._fields else False, 'tracking': self.picking_id.carrier_tracking_ref if 'carrier_tracking_ref' in self.picking_id._fields else False, 'moves': [(m.id,m.product_id.id,m.uom_id.id,m.product_uom_qty,m.quantity,m.state) for m in self.picking_id.move_ids.sorted('id')], 'details': [(l.id,l.move_id.id,l.product_id.id,l.uom_id.id,l.quantity,l.lot_id.id,l.package_id.id,l.result_package_id.id) for l in self.picking_id.move_line_ids.sorted('id')]}

    @api.depends('picking_id', 'picking_id.state', 'picking_id.picking_type_id', 'picking_id.partner_id', 'picking_id.carrier_id', 'picking_id.carrier_tracking_ref', 'picking_id.move_ids', 'picking_id.move_line_ids', 'picking_id.move_ids.product_id', 'picking_id.move_ids.uom_id', 'picking_id.move_ids.product_uom_qty', 'picking_id.move_ids.quantity', 'picking_id.move_ids.state', 'picking_id.move_line_ids.move_id', 'picking_id.move_line_ids.product_id', 'picking_id.move_line_ids.uom_id', 'picking_id.move_line_ids.quantity', 'picking_id.move_line_ids.lot_id', 'picking_id.move_line_ids.package_id', 'picking_id.move_line_ids.result_package_id')
    def _changed(self):
        for r in self:
            r.delivery_changed = fingerprint(r._delivery_facts()) != r.snapshot_fingerprint

    @api.constrains('picking_id','company_id','station_id','policy_id','revision','previous_session_id')
    def _validate_session(self):
        for r in self:
            if r.picking_id.company_id != r.company_id or r.picking_id.picking_type_id.code != 'outgoing' or r.picking_id.state in ('done','cancel'):
                raise ValidationError(_('Session requires an eligible outgoing delivery.'))
            if not r.station_id.active or r.station_id.company_id != r.company_id or r.picking_id.picking_type_id not in r.station_id.operation_type_ids:
                raise ValidationError(_('Station is not eligible for this delivery.'))
            if r.policy_id and (r.policy_id.company_id != r.company_id or r.policy_id.operation_type_id != r.picking_id.picking_type_id):
                raise ValidationError(_('Policy does not match delivery.'))
            previous = r.previous_session_id
            if (r.revision == 1 and previous) or (r.revision > 1 and (not previous or previous.picking_id != r.picking_id or previous.revision != r.revision - 1 or previous.state not in ('cancelled','superseded'))):
                raise ValidationError(_('Invalid revision predecessor.'))


class Child(models.AbstractModel):
    _name = 'gt.packing.child'
    _inherit = 'gt.packing.audit'
    _description = 'Session-owned packing audit'
    session_id = fields.Many2one('gt.packing.session', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='session_id.company_id', store=True, index=True)

    @api.constrains('session_id', 'company_id')
    def _parent_integrity(self):
        for record in self:
            for name in ('parcel_id', 'packing_line_id'):
                if name in record._fields and record[name] and record[name].session_id != record.session_id:
                    raise ValidationError(_('All audit parents must belong to the same session.'))



class Parcel(models.Model):
    _name = 'gt.packing.parcel'
    _inherit = 'gt.packing.child'
    _description = 'Packing Parcel'
    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    parcel_reference = fields.Char(required=True)
    native_package_id = fields.Many2one('stock.package', check_company=True, ondelete='restrict')
    packaging_weight_kg = fields.Float()
    expected_product_weight_kg = fields.Float()
    expected_total_weight_kg = fields.Float()
    actual_weight_kg = fields.Float()
    actual_weight_recorded = fields.Boolean()
    weight_difference_kg = fields.Float()
    weight_variance_percent = fields.Float()
    weight_status = fields.Selection([
        ('unrecorded', 'Not Measured'), ('unknown', 'Missing Product Weight'), ('pending', 'Invalidated'),
        ('matched', 'Passed'), ('mismatch', 'Weight Mismatch'), ('not_required', 'Not Required'),
        ('approval_required', 'Approval Required'), ('exception_approved', 'Exception Approved')], default='unrecorded')
    allocation_ids = fields.One2many('gt.packing.allocation','parcel_id')
    evidence_ids = fields.One2many('gt.packing.evidence','parcel_id')
    _reference_unique = models.Constraint('UNIQUE(session_id,parcel_reference)', 'Parcel reference must be unique in session.')

    @api.constrains('native_package_id', 'session_id')
    def _package_integrity(self):
        for parcel in self:
            package = parcel.native_package_id
            if package and ((package.company_id and package.company_id != parcel.company_id)
                    or any(c != parcel.company_id for c in package.sudo().contained_quant_ids.company_id)
                    or package not in parcel.session_id.picking_id.move_line_ids.result_package_id):
                raise ValidationError(_('Native package must belong to this delivery and company.'))

    @api.constrains('packaging_weight_kg','expected_product_weight_kg','expected_total_weight_kg','actual_weight_kg')
    def _weights(self):
        for r in self:
            finite([r.packaging_weight_kg,r.expected_product_weight_kg,r.expected_total_weight_kg,r.actual_weight_kg])


class Line(models.Model):
    _name = 'gt.packing.line'
    _inherit = 'gt.packing.child'
    _description = 'Packing Requirement Line'
    stock_move_id = fields.Many2one('stock.move', required=True, check_company=True, ondelete='restrict')
    stock_move_line_id = fields.Many2one('stock.move.line', check_company=True, ondelete='set null')
    stock_detail_snapshot_id = fields.Integer(index=True)
    product_id = fields.Many2one('product.product', required=True, check_company=True, ondelete='restrict')
    product_uom_id = fields.Many2one('uom.uom', required=True, ondelete='restrict')
    expected_qty = fields.Float(required=True)
    verified_qty = fields.Float(compute='_verified_quantity', store=True)
    product_barcode_snapshot = fields.Char()
    unit_weight_snapshot = fields.Float()
    weight_known = fields.Boolean()
    lot_id = fields.Many2one('stock.lot', check_company=True, ondelete='restrict')
    tracking_snapshot = fields.Selection([('none','None'),('lot','Lot'),('serial','Serial')], required=True)
    verification_status = fields.Selection([('pending','Pending'),('partial','Partial'),('verified','Verified')], default='pending')
    allocation_ids = fields.One2many('gt.packing.allocation','packing_line_id')

    @api.depends('allocation_ids.quantity')
    def _verified_quantity(self):
        for line in self:
            line.verified_qty = sum(line.allocation_ids.mapped('quantity'))

    def init(self):
        self.env.cr.execute('DROP INDEX IF EXISTS gt_packing_requirement_move')
        self.env.cr.execute('CREATE UNIQUE INDEX gt_packing_requirement_move ON gt_packing_line(session_id,stock_move_id) WHERE stock_move_line_id IS NULL AND stock_detail_snapshot_id IS NULL')
        self.env.cr.execute('CREATE UNIQUE INDEX IF NOT EXISTS gt_packing_requirement_detail ON gt_packing_line(session_id,stock_move_line_id) WHERE stock_move_line_id IS NOT NULL')

    def _product_weight_kg(self, product):
        if not product.weight:
            return None
        unit = product.product_tmpl_id._get_weight_uom_id_from_ir_config_parameter()
        return unit._compute_quantity(product.weight, self.env.ref('uom.product_uom_kgm'), round=False)

    def _normalized_qty(self, quantity):
        self.ensure_one()
        finite([quantity])
        # Odoo 20 has a relative-unit tree. Reject unrelated roots explicitly.
        def root(unit):
            while unit.relative_uom_id:
                unit = unit.relative_uom_id
            return unit
        if root(self.product_uom_id) != root(self.product_id.uom_id):
            raise ValidationError(_('Incompatible units of measure.'))
        return self.product_uom_id._compute_quantity(quantity, self.product_id.uom_id, rounding_method='HALF-UP')

    @api.constrains('expected_qty','verified_qty','stock_move_id','stock_move_line_id','product_id','product_uom_id','lot_id','tracking_snapshot','unit_weight_snapshot')
    def _quantities(self):
        peers_by_key = {}
        for peer in self.search([('session_id', 'in', self.session_id.ids), ('stock_move_id', 'in', self.stock_move_id.ids)]):
            key = (peer.session_id.id, peer.stock_move_id.id)
            peers_by_key[key] = peers_by_key.get(key, self.browse()) | peer
        for r in self:
            finite([r.expected_qty,r.verified_qty,r.unit_weight_snapshot])
            if r.product_uom_id.compare(r.expected_qty, r.stock_move_id.product_uom_qty) > 0 or r.product_uom_id.compare(r.verified_qty, r.expected_qty) > 0 or r.stock_move_id.picking_id != r.session_id.picking_id or r.product_id != r.stock_move_id.product_id or r.product_uom_id != r.stock_move_id.uom_id:
                raise ValidationError(_('Invalid requirement identity or quantity.'))
            r._normalized_qty(r.expected_qty)
            peers = peers_by_key.get((r.session_id.id, r.stock_move_id.id), self.browse())
            if r.product_uom_id.compare(sum(peers.mapped('expected_qty')), r.stock_move_id.product_uom_qty) > 0 or (peers.filtered('stock_move_line_id') and peers.filtered(lambda x: not x.stock_move_line_id)):
                raise ValidationError(_('Requirements duplicate delivery demand.'))
            if r.tracking_snapshot == 'serial' and r.expected_qty > 1:
                raise ValidationError(_('Serial requirements must identify a single unit.'))
            if r.stock_move_line_id and (r.stock_move_line_id.move_id != r.stock_move_id or r.stock_move_line_id.lot_id != r.lot_id):
                raise ValidationError(_('Move line identity mismatch.'))
            if r.lot_id and r.lot_id.product_id != r.product_id:
                raise ValidationError(_('Lot product mismatch.'))
            if r.tracking_snapshot != (r.product_id.tracking or 'none') or (r.tracking_snapshot != 'none' and r.verified_qty and not r.lot_id):
                raise ValidationError(_('Tracked verification requires exact lot or serial identity.'))


class Allocation(models.Model):
    _name = 'gt.packing.allocation'
    _inherit = 'gt.packing.child'
    _description = 'Packing Parcel Allocation'
    parcel_id = fields.Many2one('gt.packing.parcel', required=True, ondelete='restrict')
    packing_line_id = fields.Many2one('gt.packing.line', required=True, ondelete='restrict')
    quantity = fields.Float(required=True)

    @api.constrains('session_id','parcel_id','packing_line_id','quantity')
    def _allocation(self):
        for r in self:
            finite([r.quantity])
            if r.parcel_id.session_id != r.session_id or r.packing_line_id.session_id != r.session_id:
                raise ValidationError(_('Allocation parents must share a session.'))
            if r.packing_line_id.product_uom_id.compare(sum(r.packing_line_id.allocation_ids.mapped('quantity')), r.packing_line_id.expected_qty) > 0:
                raise ValidationError(_('Allocation exceeds requirement.'))


class Scan(models.Model):
    _name = 'gt.packing.scan'
    _inherit = 'gt.packing.child'
    _description = 'Packing Scan Event'
    parcel_id = fields.Many2one('gt.packing.parcel', required=True, ondelete='restrict')
    packing_line_id = fields.Many2one('gt.packing.line', ondelete='restrict')
    barcode = fields.Char(required=True)
    product_id = fields.Many2one('product.product', ondelete='restrict')
    lot_id = fields.Many2one('stock.lot', ondelete='restrict')
    quantity = fields.Float()
    event_type = fields.Selection([('scan','Scan'),('reversal','Reversal')], required=True)
    result = fields.Selection([('rejected','Rejected'),('accepted','Accepted')], required=True)
    result_reason = fields.Text()
    operator_id = fields.Many2one('res.users', required=True, ondelete='restrict')
    scanned_at = fields.Datetime(required=True)
    request_uuid = fields.Char(required=True)
    reversed_event_id = fields.Many2one('gt.packing.scan', ondelete='restrict')
    _request_unique = models.Constraint('UNIQUE(session_id,request_uuid)', 'Request already recorded.')
    _reversal_unique = models.Constraint('UNIQUE(reversed_event_id)', 'Event already reversed.')

    @api.constrains('parcel_id','packing_line_id','quantity','reversed_event_id','request_uuid')
    def _event(self):
        for r in self:
            finite([r.quantity])
            try:
                uuid.UUID(r.request_uuid)
            except ValueError:
                raise ValidationError(_('Invalid request UUID.'))
            if r.parcel_id.session_id != r.session_id or (r.packing_line_id and r.packing_line_id.session_id != r.session_id):
                raise ValidationError(_('Scan parent mismatch.'))
            if r.result == 'accepted' and (not r.packing_line_id or r.product_id != r.packing_line_id.product_id or r.lot_id != r.packing_line_id.lot_id or (r.product_id.tracking and not r.lot_id)):
                raise ValidationError(_('Accepted events require exact requirement identity.'))
            e = r.reversed_event_id
            if bool(e) != (r.event_type == 'reversal') or (e and (e == r or r.result != 'accepted' or e.parcel_id != r.parcel_id or e.session_id != r.session_id or e.result != 'accepted' or e.event_type != 'scan' or e.packing_line_id != r.packing_line_id or e.quantity != r.quantity)):
                raise ValidationError(_('Invalid compensating event.'))


class Evidence(models.Model):
    _name = 'gt.packing.evidence'
    _inherit = 'gt.packing.child'
    _description = 'Packing Photo Evidence'
    parcel_id = fields.Many2one('gt.packing.parcel', required=True, ondelete='restrict')
    evidence_type = fields.Selection([(x,x.replace('_',' ').title()) for x in ['open_box','sealed_parcel','shipping_label','damage','other']], required=True)
    attachment_id = fields.Many2one('ir.attachment', required=True, ondelete='restrict')
    filename = fields.Char(required=True)
    mimetype = fields.Char(required=True)
    byte_size = fields.Integer(required=True)
    content_checksum = fields.Char(required=True)
    uploaded_by = fields.Many2one('res.users', required=True, ondelete='restrict')
    uploaded_at = fields.Datetime(required=True)
    notes = fields.Text()
    active = fields.Boolean(default=True)

    @api.constrains('attachment_id','parcel_id','session_id')
    def _attachment(self):
        for r in self:
            a = r.attachment_id
            if r.parcel_id.session_id != r.session_id or a.company_id != r.company_id or a.public or a.access_token or a.res_model != r._name or a.res_id != r.id:
                raise ValidationError(_('Evidence requires private, exclusively owned attachment storage.'))
            raw = bytes(a.raw) if a.raw else b''
            if not raw or hashlib.sha256(raw).hexdigest() != r.content_checksum or len(raw) != r.byte_size or a.mimetype != r.mimetype or a.name != r.filename:
                raise ValidationError(_('Evidence metadata or checksum does not match stored content.'))
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.width * image.height > 25000000 or image.format not in ('JPEG','PNG','WEBP'):
                        raise ValueError('Invalid image')
                    image.verify()
            except Exception as error:
                raise ValidationError(_('Invalid or oversized evidence image.')) from error
            if a.mimetype not in ('image/jpeg','image/png','image/webp') or a.file_size > 10 * 1024 * 1024:
                raise ValidationError(_('Images must be JPEG, PNG or WebP up to 10 MiB.'))

    _attachment_unique = models.Constraint('UNIQUE(attachment_id)', 'An attachment can belong to only one evidence record.')


class ExceptionRecord(models.Model):
    _name = 'gt.packing.exception'
    _inherit = 'gt.packing.child'
    _description = 'Packing Exception'
    parcel_id = fields.Many2one('gt.packing.parcel', ondelete='restrict')
    exception_type = fields.Selection([(x,x.replace('_',' ').title()) for x in ['unknown_barcode','wrong_product','excess_quantity','missing_quantity','lot_serial_mismatch','missing_product_weight','weight_mismatch','missing_photo','delivery_changed']], required=True)
    severity = fields.Selection([('warning','Warning'),('blocking','Blocking')], required=True)
    description = fields.Text(required=True)
    detected_at = fields.Datetime(required=True)
    detected_by = fields.Many2one('res.users', required=True, ondelete='restrict')
    state = fields.Selection([(x,x.replace('_',' ').title()) for x in ['open','under_review','resolved','approved','rejected','superseded']], default='open', required=True)
    resolution_reason = fields.Text()
    reviewed_by = fields.Many2one('res.users', ondelete='restrict')
    reviewed_at = fields.Datetime()
    approved_by = fields.Many2one('res.users', ondelete='restrict')
    approved_at = fields.Datetime()
    approval_snapshot = fields.Json()
    approval_fingerprint = fields.Char()

    @api.constrains('parcel_id', 'session_id', 'state', 'exception_type')
    def _exception_integrity(self):
        for record in self:
            if record.parcel_id and record.parcel_id.session_id != record.session_id:
                raise ValidationError(_('Exception parcel does not match session.'))
            if record.state == 'approved':
                raise ValidationError(_('Exception approval is unavailable in Phase 1.'))



class Attachment(models.Model):
    _inherit = 'ir.attachment'

    def _protect_packing(self, vals=None):
        if any(a.res_model == 'gt.packing.evidence' for a in self) or (vals or {}).get('res_model') == 'gt.packing.evidence':
            raise AccessError(_('Packing attachment changes require the evidence service.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._protect_packing(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._protect_packing(vals)
        return super().write(vals)

    def unlink(self):
        self._protect_packing()
        return super().unlink()


class Picking(models.Model):
    _inherit = 'stock.picking'
    packing_session_ids = fields.One2many('gt.packing.session','picking_id', groups='gt_packing_proof_station.group_operator')
    packing_session_count = fields.Integer(compute='_packing_info', groups='gt_packing_proof_station.group_operator')
    current_packing_session_id = fields.Many2one('gt.packing.session', compute='_packing_info', groups='gt_packing_proof_station.group_operator')
    packing_requirement_configured = fields.Boolean(compute='_packing_info', groups='gt_packing_proof_station.group_operator')
    packing_status_summary = fields.Char(compute='_packing_info', groups='gt_packing_proof_station.group_operator')

    def _packing_info(self):
        for r in self:
            sessions = r.packing_session_ids
            r.packing_session_count = len(sessions)
            r.current_packing_session_id = sessions.filtered(lambda s: s.state not in ('cancelled','superseded'))[:1]
            r.packing_requirement_configured = r.state not in ('done','cancel') and bool(self.env['gt.packing.policy'].search_count([('operation_type_id','=',r.picking_type_id.id),('company_id','=',r.company_id.id),('active','=',True)]))
            r.packing_status_summary = _('Foundation only â€” delivery enforcement unavailable')

    def action_packing_sessions(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('gt_packing_proof_station.group_operator'):
            raise AccessError(_('Packing access required.'))
        return {'type':'ir.actions.act_window','name':_('Packing Sessions'),'res_model':'gt.packing.session','view_mode':'list,form','domain':[('picking_id','=',self.id)]}


class PickingType(models.Model):
    _inherit = 'stock.picking.type'
    packing_policy_ids = fields.One2many('gt.packing.policy','operation_type_id', groups='gt_packing_proof_station.group_manager')
