"""Permission-preserving operational analytics. No SQL views or elevated reads."""
from datetime import datetime, time, timedelta
import pytz

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from .verification import SOFT, CATEGORIES


LIVE = ['draft', 'packing', 'review', 'verified']
NAV_IDENTITY = ('key', 'category', 'state', 'station', 'warehouse', 'label', 'id', 'name')


def elapsed_minutes(payload):
    try:
        start, end = payload.get('started_at'), payload.get('verified_at')
        value = (fields.Datetime.to_datetime(end)-fields.Datetime.to_datetime(start)).total_seconds()/60 if start and end else -1
        return value if value >= 0 else None
    except (ValueError, TypeError):
        return None


class SnapshotAnalytics(models.Model):
    _inherit = 'gt.packing.shipment.snapshot'

    session_revision = fields.Integer(aggregator=None)
    snapshot_version = fields.Integer(aggregator=None)
    parcel_count = fields.Integer(aggregator=None, string='Configured logical parcels')
    warehouse_id = fields.Many2one('stock.warehouse', compute='_analytics', store=True, index=True)
    operation_id = fields.Many2one('stock.picking.type', compute='_analytics', store=True, index=True)
    station_id = fields.Many2one(related='session_id.station_id', store=True, index=True)
    operator_id = fields.Many2one(related='session_id.operator_id', store=True, index=True)
    elapsed_minutes = fields.Float(compute='_analytics', store=True, aggregator=None)
    duration_valid = fields.Boolean(compute='_analytics', store=True)
    clean_shipment = fields.Integer(compute='_analytics', store=True)
    first_pass_shipment = fields.Integer(compute='_analytics', store=True)
    required_categories = fields.Integer(compute='_analytics', store=True)
    collected_categories = fields.Integer(compute='_analytics', store=True)
    weight_required = fields.Integer(compute='_analytics', store=True)
    weight_passed = fields.Integer(compute='_analytics', store=True)
    weight_missing = fields.Integer(compute='_analytics', store=True)
    weight_exception = fields.Integer(compute='_analytics', store=True)
    verified_parcel_count = fields.Integer(compute='_analytics', store=True)
    analytics_version = fields.Integer(compute='_analytics', store=True, aggregator=None)

    @api.depends('content')
    def _analytics(self):
        bad_deliveries = {picking.id for picking, in self.env['gt.packing.scan']._read_group([
            ('session_id.picking_id', 'in', self.picking_id.ids),
            '|', ('result', '=', 'rejected'), ('event_type', '=', 'reversal')], ['session_id.picking_id'], [])}
        for model, domain in [
            ('gt.packing.audit.event', ['|', ('result', '=', 'rejected'), ('event_type', 'in', ['photo_replaced', 'session_reopened', 'exception_rejected'])]),
            ('gt.packing.weight', [('correction_reason', '!=', False), ('superseded_id.measured_at', '!=', False)]),
            ('gt.packing.exception', [('exception_type', 'in', ['missing_quantity', 'delivery_changed'])])]:
            bad_deliveries.update(picking.id for picking, in self.env[model]._read_group(
                [('session_id.picking_id', 'in', self.picking_id.ids)] + domain, ['session_id.picking_id'], []))
        for record in self:
            payload = record.content or {}
            policy = payload.get('policy', {})
            parcels = {p['parcel_id'] for p in payload.get('products', [])}
            required = {c for c in CATEGORIES if policy.get('require_%s_photo' % c)}
            collected = {(p['parcel_id'], p['category']) for p in payload.get('evidence', [])
                         if p['parcel_id'] in parcels and p['category'] in required}
            duration = elapsed_minutes(payload)
            record.duration_valid = duration is not None
            record.elapsed_minutes = duration or 0
            record.verified_parcel_count = len(parcels)
            record.analytics_version = 1
            original_scope = record.session_id.delivery_snapshot or {}
            record.warehouse_id = original_scope.get('warehouse') or False
            record.operation_id = original_scope.get('operation') or False
            # Include corrections/rejections in all revisions of this delivery.
            record.clean_shipment = int(record.picking_id.id not in bad_deliveries)
            record.first_pass_shipment = int(bool(record.clean_shipment) and not record.approved_exception_count)
            record.required_categories = len(required) * len(parcels)
            record.collected_categories = len(collected)
            weights = [p for p in payload.get('parcels', []) if p['id'] in parcels and policy.get('require_weight_check')]
            record.weight_required = len(weights)
            record.weight_passed = sum(p.get('weight_result') == 'passed' for p in weights)
            record.weight_missing = sum(p.get('weight_result') == 'missing' for p in weights)
            record.weight_exception = sum(e.get('type') in ('weight_mismatch', 'missing_product_weight') for e in payload.get('exceptions', []))


class Dashboard(models.AbstractModel):
    _name = 'gt.packing.dashboard'
    _description = 'Packing management analytics service'

    def _authorize(self):
        if not self.env.user.has_group('gt_packing_proof_station.group_manager') or not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Packing manager and Inventory access are required for analytics.'))

    def _filters(self, values):
        self._authorize()
        values = values or {}
        if not isinstance(values, dict) or set(values) - {'company_id', 'warehouse_id', 'station_id', 'operation_id', 'operator_id', 'period', 'date_from', 'date_to'}:
            raise ValidationError(_('Unsupported dashboard filters.'))
        companies = self.env.companies
        selected = {}
        for key, model in [('company_id', 'res.company'), ('warehouse_id', 'stock.warehouse'),
                           ('station_id', 'gt.packing.station'), ('operation_id', 'stock.picking.type'), ('operator_id', 'res.users')]:
            value = values.get(key)
            if not value:
                continue
            if isinstance(value, bool) or not str(value).isdigit():
                raise ValidationError(_('Filter identifiers must be positive integers.'))
            record = self.env[model].browse(int(value)).exists()
            record.check_access('read')
            if not record or (key == 'company_id' and record not in companies):
                raise AccessError(_('Filter is outside the authorized reporting scope.'))
            selected[key] = record
        if 'company_id' in selected:
            companies = selected['company_id']
        for key in ('warehouse_id', 'station_id', 'operation_id'):
            record = selected.get(key)
            if record and record.company_id not in companies:
                raise AccessError(_('Filter company is outside the selected scope.'))
        warehouse = selected.get('warehouse_id')
        if warehouse and any(selected.get(k) and selected[k].warehouse_id != warehouse for k in ('station_id', 'operation_id')):
            raise ValidationError(_('Station and operation must belong to the selected warehouse.'))
        zone = pytz.timezone(self.env.user.tz or 'UTC')
        today = datetime.now(zone).date()
        period = values.get('period', 'last30')
        first = today.replace(day=1)
        ranges = {'today': (today, today), 'yesterday': (today-timedelta(days=1), today-timedelta(days=1)),
                  'last7': (today-timedelta(days=6), today), 'last30': (today-timedelta(days=29), today),
                  'month': (first, today), 'last_month': ((first-timedelta(days=1)).replace(day=1), first-timedelta(days=1))}
        try:
            start, end = (fields.Date.to_date(values.get('date_from')), fields.Date.to_date(values.get('date_to'))) if period == 'custom' else ranges[period]
            if not start or not end or start > end or (end-start).days > 730:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise ValidationError(_('Choose a valid date range of at most 731 days.'))
        utc = lambda day: zone.localize(datetime.combine(day, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
        dates = (fields.Datetime.to_string(utc(start)), fields.Datetime.to_string(utc(end+timedelta(days=1))))
        authorized_warehouses = self.env['stock.warehouse'].with_context(active_test=False).search([('company_id', 'in', companies.ids)])
        scope = [('company_id', 'in', companies.ids), ('station_id.warehouse_id', 'in', authorized_warehouses.ids)]
        for key, path in [('warehouse_id', 'station_id.warehouse_id'), ('station_id', 'station_id'),
                          ('operation_id', 'picking_id.picking_type_id'), ('operator_id', 'operator_id')]:
            if selected.get(key):
                scope.append((path, '=', selected[key].id))
        if selected.get('operator_id') and not self.env['gt.packing.session'].search_count(scope):
            raise AccessError(_('Operator has no accessible sessions in this scope.'))
        return selected, companies, scope, dates, start, end

    @api.model
    def filter_options(self, values=None):
        self = self.with_context(active_test=False)
        selected, companies, scope, dates, start, end = self._filters(values)
        options = lambda records: [{'id': r.id, 'name': _('%s (Archived)', r.display_name)
            if 'active' in r._fields and not r.active else r.display_name} for r in records]
        warehouses = self.env['stock.warehouse'].search([('company_id', 'in', companies.ids)])
        station_domain = [('company_id', 'in', companies.ids), ('warehouse_id', 'in', warehouses.ids)]
        if selected.get('warehouse_id'):
            station_domain.append(('warehouse_id', '=', selected['warehouse_id'].id))
        operators = self.env['gt.packing.session']._read_group([term for term in scope if term[0] != 'operator_id'], ['operator_id'], [])
        return {'companies': options(self.env.companies), 'warehouses': options(warehouses),
                'stations': options(self.env['gt.packing.station'].search(station_domain)),
                'operations': options(self.env['stock.picking.type'].search(station_domain + [('code', '=', 'outgoing')])),
                'operators': options(self.env['res.users'].browse([row[0].id for row in operators if row[0]]))}

    @api.model
    def get_dashboard(self, values=None):
        result = self._dashboard(values)
        # Defer potentially long ID domains until the user actually drills down.
        def replace_actions(node, path):
            if isinstance(node, dict):
                for key, value in list(node.items()):
                    location = path + [key]
                    if key == 'action' and isinstance(value, dict) and value.get('type') == 'ir.actions.act_window':
                        node[key] = {'type': 'ir.actions.client', 'tag': 'gt_packing_drilldown',
                                     'params': {'filters': values or {}, 'path': location,
                                                'identity': {k: node[k] for k in NAV_IDENTITY if k in node}}}
                    else:
                        replace_actions(value, location)
            elif isinstance(node, list):
                for index, item in enumerate(node):
                    replace_actions(item, path + [index])
        replace_actions(result, [])
        return result

    @api.model
    def get_drilldown(self, values, path, identity=None):
        self._authorize()
        if not isinstance(path, list) or not 1 <= len(path) <= 8:
            raise ValidationError(_('Invalid analytics navigation.'))
        result = self._dashboard(values)
        try:
            parent = None
            for part in path:
                if type(part) not in (str, int) or (isinstance(part, int) and part < 0):
                    raise ValueError()
                parent, result = result, result[part]
            if identity is not None and (not isinstance(parent, dict) or {k: parent[k] for k in NAV_IDENTITY if k in parent} != identity):
                raise ValueError()
            if not isinstance(result, dict) or result.get('type') != 'ir.actions.act_window':
                raise ValueError()
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValidationError(_('This reporting result changed. Refresh the dashboard and retry.'))
        return result

    def _dashboard(self, values=None):
        self = self.with_context(active_test=False)
        selected, companies, scope, dates, start, end = self._filters(values)
        sessions = self.env['gt.packing.session']
        snapshots = self.env['gt.packing.shipment.snapshot']
        children = lambda domain: [('session_id.' + field, op, val) for field, op, val in domain]
        dated = lambda field: [(field, '>=', dates[0]), (field, '<', dates[1])]
        live = scope + [('state', 'in', LIVE), ('picking_id.state', 'not in', ['done', 'cancel'])]
        current = children(live)
        historical_paths = {'station_id.warehouse_id': 'warehouse_id', 'picking_id.picking_type_id': 'operation_id'}
        history = [(historical_paths.get(f, f), op, val) for f, op, val in scope] + dated('completed_at')
        kpis = []
        def card(key, label, model, domain, definition, historical=False, value=None, unit=''):
            if value is None and not unit:
                value = self.env[model].search_count(domain)
            kpis.append({'key': key, 'label': label, 'value': value, 'unit': unit, 'historical': historical,
                         'definition': definition, 'action': self._action(label, model, domain)})
        # Pending means eligible enforced outgoing stock operations with no current session.
        policy_types = self.env['gt.packing.policy'].search([('company_id', 'in', companies.ids), ('active', '=', True), ('delivery_enforcement', '=', True)]).operation_type_id.ids
        pending = [('company_id', 'in', companies.ids), ('picking_type_id', 'in', policy_types),
                   ('picking_type_id.warehouse_id', 'in', self.env['stock.warehouse'].search([('company_id', 'in', companies.ids)]).ids),
                   ('state', 'not in', ['done', 'cancel']), ('location_id.usage', '=', 'internal'),
                   ('location_dest_id.usage', '=', 'customer'),
                   ('move_ids', 'any', [('state', 'not in', ['done', 'cancel']), ('product_uom_qty', '>', 0)]),
                   ('packing_session_ids', 'not any', [('state', 'in', LIVE + ['completed'])])]
        for key, path in [('warehouse_id', 'picking_type_id.warehouse_id'), ('operation_id', 'picking_type_id')]:
            if selected.get(key):
                pending.append((path, '=', selected[key].id))
        if selected.get('station_id'):
            pending.append(('picking_type_id', 'in', selected['station_id'].operation_type_ids.ids))
        if selected.get('operator_id'):
            pending.append(('id', '=', 0))  # Unassigned deliveries have no session owner.
        card('pending', _('Pending Deliveries'), 'stock.picking', pending, _('Enforced eligible outgoing deliveries without a current session; unassigned deliveries are excluded by an operator filter.'))
        card('packing', _('In Packing'), sessions._name, live + [('state', 'in', ['draft', 'packing'])], _('Current draft or packing sessions.'))
        card('review', _('Awaiting Review'), sessions._name, live + [('state', '=', 'review')], _('Current sessions in review, including item and final packing review.'))
        card('verified', _('Verified Shipments'), sessions._name, live + [('state', '=', 'verified')], _('Verified sessions awaiting standard delivery completion.'))
        card('completed', _('Completed Shipments'), snapshots._name, history, _('One immutable snapshot per completed delivery, by completion date.'), True)
        exceptions = self.env['gt.packing.exception']
        unresolved = current + [('state', 'in', ['open', 'under_review', 'rejected'])]
        card('exceptions', _('Open Exceptions'), exceptions._name, unresolved, _('Unresolved current issues, including rejected review decisions; historical rejected scans are separate events.'))
        reviews = exceptions.search(current + [('state', '=', 'under_review')]).filtered('approval_eligible')
        card('approvals', _('Pending Manager Approvals'), exceptions._name, [('id', 'in', reviews.ids)], _('Current eligible exceptions explicitly submitted for manager review.'))
        parcels = self.env['gt.packing.parcel'].search(current + [('allocation_ids', 'any', [('quantity', '>', 0)])])
        weight = {key: [] for key in ('passed', 'pending', 'mismatch', 'exception', 'missing', 'not_required', 'invalidated', 'measured', 'required', 'unmeasured', 'missing_product_weight')}
        photo = {key: [] for key in ('required', 'complete', 'missing', 'approved', *CATEGORIES[:3])}
        required_count = collected_count = 0
        for parcel in parcels:
            session = parcel.session_id
            policy = session.policy_snapshot or {}
            approved = session.exception_ids.filtered(lambda e: e.parcel_id == parcel and session._valid_approval(e))
            measurement = parcel.current_weight_id
            if policy.get('require_weight_check'):
                weight['required'].append(parcel.id)
                if any(a.quantity > 0 and (a.packing_line_id.weight_snapshot or {}).get('missing') for a in parcel.allocation_ids):
                    weight['missing_product_weight'].append(parcel.id)
                if not measurement or not measurement.measured_at:
                    weight['unmeasured'].append(parcel.id)
            if measurement and measurement.measured_at:
                weight['measured'].append(parcel.id)
            if not policy.get('require_weight_check'):
                status = 'not_required'
            elif not measurement or not session._weight_current(parcel):
                status = 'pending'
                if measurement and not session._weight_current(parcel):
                    weight['invalidated'].append(parcel.id)
            elif approved.filtered(lambda e: e.exception_type in ('missing_product_weight', 'weight_mismatch')):
                status = 'exception'
            else:
                status = 'missing' if measurement.outcome == 'missing' else (
                    'pending' if not measurement.measured_at else measurement.outcome)
            weight[status].append(parcel.id)
            required = {c for c in CATEGORIES if policy.get('require_%s_photo' % c)}
            collected = set(parcel.evidence_ids.filtered(lambda e: e.active and e.byte_size > 0).mapped('evidence_type')) & required
            required_count += len(required)
            collected_count += len(collected)
            if required:
                photo['required'].append(parcel.id)
                photo['complete' if required <= collected else 'missing'].append(parcel.id)
            for category in required - collected:
                photo[category].append(parcel.id)
            if approved.filtered(lambda e: e.exception_type == 'missing_photo' and e.category in required-collected):
                photo['approved'].append(parcel.id)
        card('weight', _('Weight Mismatches'), 'gt.packing.parcel', [('id', 'in', weight['mismatch'])], _('Nonempty current parcels with a current unapproved measured mismatch.'))
        card('evidence', _('Missing Evidence'), 'gt.packing.parcel', [('id', 'in', photo['missing'])], _('Nonempty current parcels missing any mandatory photo category; approved omissions remain missing.'))
        total = kpis[4]['value']
        clean = snapshots.search_count(history + [('clean_shipment', '=', True)])
        approved = snapshots.search_count(history + [('approved_exception_count', '>', 0)])
        average = snapshots._read_group(history + [('duration_valid', '=', True)], [], ['elapsed_minutes:avg'])[0][0]
        card('accuracy', _('Packing Accuracy Rate'), snapshots._name, history + [('clean_shipment', '=', True)], _('Completed deliveries without a recorded rejected scan or review decision, scan correction, reweigh correction, photo replacement, reopened verification, failed item review or stale-delivery incident in any revision / completed deliveries. Initial measurements and pending photo collection are not corrections. This is not independently verified customer delivery accuracy.'), True, 100*clean/total if total else None, '%')
        card('duration', _('Average Packing Duration'), snapshots._name, history + [('duration_valid', '=', True)], _('Mean start-to-final-verification elapsed minutes for completed shipments with valid nonnegative durations. Includes interruptions and review delays; not labor time.'), True, average if average is not False else None, 'min')
        card('exception_rate', _('Approved Exception Rate'), snapshots._name, history + [('approved_exception_count', '>', 0)], _('Completed deliveries with at least one approved exception / completed deliveries.'), True, 100*approved/total if total else None, '%')
        breakdown = [{'category': category, 'state': state, 'count': count, 'hard': category not in SOFT,
                      'action': self._action(_('Exceptions'), exceptions._name, current + [('exception_type', '=', category), ('state', '=', state)])}
                     for category, state, count in exceptions._read_group(current, ['exception_type', 'state'], ['__count'])]
        recent = snapshots.search(history, order='completed_at desc, id desc', limit=10)
        rows = [{'id': r.id, 'delivery': r.delivery_reference, 'customer': r.customer_snapshot,
                 'parcels': r.verified_parcel_count, 'operator': r.packing_operator_snapshot,
                 'outcome': _('Exception Approved') if r.approved_exception_count else _('Verified'),
                 'exceptions': r.approved_exception_count, 'tracking': r.tracking_snapshot,
                 'completed_at': fields.Datetime.to_string(r.completed_at), 'picking_id': r.picking_id.id,
                 'session_id': r.session_id.id} for r in recent]
        performance = []
        durations = {(warehouse.id, station.id): avg for warehouse, station, avg in snapshots._read_group(
            history + [('duration_valid', '=', True)], ['warehouse_id', 'station_id'], ['elapsed_minutes:avg'])}
        by_station = {}
        for warehouse, station, count, parcel_count, duration, required, collected, clean_count, approved_count in snapshots._read_group(
                history, ['warehouse_id', 'station_id'], ['__count', 'verified_parcel_count:sum', 'elapsed_minutes:avg', 'required_categories:sum', 'collected_categories:sum', 'first_pass_shipment:sum', 'approved_exception_count:sum']):
            by_station[(warehouse.id, station.id)] = {'key': '%s:%s' % (warehouse.id, station.id), 'station': station.display_name, 'warehouse': warehouse.display_name,
                'shipments': count, 'parcels': parcel_count, 'elapsed_minutes': durations.get((warehouse.id, station.id)),
                'evidence': 100*collected/required if required else None, 'first_pass': 100*clean_count/count if count else None,
                'approved_exceptions': approved_count, 'accepted_scans': 0, 'rejected_scans': 0, 'open_exceptions': 0,
                'insufficient': count < 30, 'action': self._action(_('Completed shipments'), snapshots._name, history + [('warehouse_id', '=', warehouse.id), ('station_id', '=', station.id)])}
        def station_row(warehouse, station):
            return by_station.setdefault((warehouse.id, station.id), {'key': '%s:%s' % (warehouse.id, station.id), 'station': station.display_name, 'warehouse': warehouse.display_name,
                'shipments': 0, 'parcels': 0, 'elapsed_minutes': None, 'evidence': None, 'first_pass': None,
                'approved_exceptions': 0, 'accepted_scans': 0, 'rejected_scans': 0, 'open_exceptions': 0,
                'insufficient': True, 'action': self._action(_('Completed shipments'), snapshots._name, history + [('warehouse_id', '=', warehouse.id), ('station_id', '=', station.id)])})
        event_scope = [(historical_paths.get(f, 'owner_id' if f == 'operator_id' else f), op, val) for f, op, val in scope]
        for warehouse, station, result, count in self.env['gt.packing.operator.activity']._read_group(
                event_scope + dated('event_at') + [('event_kind', 'in', ['accepted', 'rejected'])], ['warehouse_id', 'station_id', 'event_kind'], ['event_count:sum']):
            station_row(warehouse, station)[result + '_scans'] = count
        for station, count in exceptions._read_group(unresolved, ['session_id.station_id'], ['__count']):
            station_row(station.warehouse_id, station)['open_exceptions'] = count
        performance = sorted(by_station.values(), key=lambda row: (row['warehouse'], row['station']))
        actions = []
        live_sessions = sessions.search(live)
        missing_items = live_sessions.filtered(lambda s: any(l.product_uom_id.compare(l.expected_qty, l.verified_qty) > 0 for l in s.line_ids))
        stale = live_sessions.filtered(lambda s: not s._current())
        action_specs = [
            (_('Deliveries awaiting packing'), 'stock.picking', pending),
            (_('Sessions missing products'), sessions._name, [('id', 'in', missing_items.ids)]),
            (_('Stale delivery snapshots'), sessions._name, [('id', 'in', stale.ids)]),
            (_('Parcels awaiting weight measurement'), 'gt.packing.parcel', [('id', 'in', weight['unmeasured'])]),
            (_('Weight Mismatches'), 'gt.packing.parcel', [('id', 'in', weight['mismatch'])]),
            (_('Missing Evidence'), 'gt.packing.parcel', [('id', 'in', photo['missing'])]),
            (_('Pending Manager Approvals'), exceptions._name, [('id', 'in', reviews.ids)]),
            (_('Verified Shipments'), sessions._name, live + [('state', '=', 'verified')]),
        ]
        for label, model, domain in action_specs:
            count = self.env[model].search_count(domain)
            if not count:
                continue
            sample = self.env[model].search(domain, limit=5)
            items = []
            for record in sample:
                session = record if model == sessions._name else record.session_id if model != 'stock.picking' else False
                picking = record if model == 'stock.picking' else session.picking_id
                items.append({'id': record.id, 'delivery': picking.name, 'session': session.name if session else '',
                    'parcel': record.parcel_reference if model == 'gt.packing.parcel' else '',
                    'state': record.state if model != 'gt.packing.parcel' else session.state,
                    'action': dict(self._action(label, model, [('id', '=', record.id)]), res_id=record.id, views=[(False, 'form')])})
            actions.append({'label': label, 'count': count, 'items': items, 'action': self._action(label, model, domain)})
        parcel_summary = lambda mapping: [{'key': key, 'count': len(ids), 'action': self._action(key, 'gt.packing.parcel', [('id', 'in', ids)])} for key, ids in mapping.items()]
        return {'kpis': kpis, 'workflow': kpis[:5], 'exceptions': breakdown,
                'weight': parcel_summary(weight), 'photo': parcel_summary(photo),
                'evidence_percent': 100*collected_count/required_count if required_count else None,
                'weight_pass_percent': 100*len(weight['passed'])/len(weight['required']) if weight['required'] else None,
                'required_categories': required_count, 'collected_categories': collected_count,
                'recent': rows, 'performance': performance[:100], 'performance_total': len(performance), 'actions': actions,
                'trend': self._trend(scope, history, dates, start, end),
                'operators': self._operators(scope, history, dates),
                'date_from': str(start), 'date_to': str(end), 'timezone': self.env.user.tz or 'UTC'}

    def _action(self, name, model, domain):
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': model,
                'views': [(False, 'list'), (False, 'form')], 'domain': domain, 'target': 'current',
                'context': {'active_test': False}}

    def _trend(self, scope, history, dates, start, end):
        interval = 'week' if (end-start).days > 60 else 'day'
        bucket_start = start-timedelta(days=start.weekday()) if interval == 'week' else start
        buckets = {}
        day = bucket_start
        while day <= end:
            buckets[str(day)] = {'date': str(day), 'shipments': 0, 'parcels': 0, 'rejected': 0, 'approved': 0}
            day += timedelta(days=7 if interval == 'week' else 1)
        # Use captured event scope, so a later station reconfiguration cannot move
        # an older final verification into a different warehouse.
        verified_scope = self._event_scope(scope) + [('event_kind', '=', 'verified'),
            ('session_id.state', 'in', ['verified', 'completed']),
            ('session_id.verified_at', '>=', dates[0]), ('session_id.verified_at', '<', dates[1])]
        verified_ids = [session.id for session, in self.env['gt.packing.operator.activity']._read_group(verified_scope, ['session_id'], [])]
        for model, timestamp, domain, measures, names in [
            ('gt.packing.shipment.snapshot', 'completed_at', history, ['__count'], ['shipments']),
            ('gt.packing.parcel', 'session_id.verified_at', [('session_id', 'in', verified_ids), ('allocation_ids', 'any', [('quantity', '>', 0)])], ['__count'], ['parcels']),
            ('gt.packing.scan', 'scanned_at', [('session_id.'+f, op, v) for f, op, v in scope] + [('result', '=', 'rejected')], ['__count'], ['rejected']),
            ('gt.packing.exception', 'approved_at', [('session_id.'+f, op, v) for f, op, v in scope] + [('approved_at', '!=', False)], ['__count'], ['approved'])]:
            domain = domain + [(timestamp, '>=', dates[0]), (timestamp, '<', dates[1])]
            for row in self.env[model].with_context(tz=self.env.user.tz or 'UTC')._read_group(domain, [timestamp+':'+interval], measures):
                key = str(row[0].date())
                if key in buckets:
                    for name, value in zip(names, row[1:]):
                        buckets[key][name] = value
        return {'interval': interval, 'rows': list(buckets.values())}

    def _event_scope(self, scope):
        paths = {'station_id.warehouse_id': 'warehouse_id', 'picking_id.picking_type_id': 'operation_id', 'operator_id': 'owner_id'}
        return [(paths.get(f, f), op, val) for f, op, val in scope]

    def _operators(self, scope, history, dates):
        rows = {}
        domain = self._event_scope(scope) + [('event_at', '>=', dates[0]), ('event_at', '<', dates[1])]
        report = self.env['gt.packing.operator.activity']
        names = {'correction': 'corrections', 'measurement': 'measurements', 'photo': 'photos'}
        for operator, kind, count, elapsed in report._read_group(domain, ['actor_id', 'event_kind'], ['event_count:sum', 'elapsed_minutes:avg']):
            if operator:
                row = rows.setdefault(operator.id, {'id': operator.id, 'name': operator.display_name})
                row[names.get(kind, kind)] = count
                row['action'] = self._action(_('Operator recorded activity'), report._name, domain + [('actor_id', '=', operator.id)])
                if kind == 'completed':
                    row['elapsed_minutes'] = elapsed if elapsed is not False else None
        # Verification audit rows are actual actions; the dashboard's requested
        # "sessions verified" column counts distinct sessions per actor/period.
        for operator, count in report._read_group(domain + [('event_kind', '=', 'verified')], ['actor_id'], ['session_id:count_distinct']):
            if operator:
                rows[operator.id]['verified'] = count
        return sorted(rows.values(), key=lambda row: row['name'])[:100]
