"""One immutable operational event per row, protected by parent access rules."""
from odoo import fields, models, tools


class OperatorActivity(models.Model):
    _name = 'gt.packing.operator.activity'
    _inherit = 'gt.packing.audit'
    _description = 'Packing Operator Activity (event attribution)'
    _auto = False
    _order = 'event_at desc, id desc'

    session_id = fields.Many2one('gt.packing.session', readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', readonly=True)
    station_id = fields.Many2one('gt.packing.station', readonly=True)
    operation_id = fields.Many2one('stock.picking.type', readonly=True)
    owner_id = fields.Many2one('res.users', readonly=True, string='Session owner')
    actor_id = fields.Many2one('res.users', readonly=True, string='Event actor')
    event_at = fields.Datetime(readonly=True)
    event_kind = fields.Selection([(key, label) for key, label in [
        ('started', 'Session started'), ('verified', 'Session verified'), ('completed', 'Shipment completed (owner)'),
        ('accepted', 'Accepted scan'), ('rejected', 'Rejected scan'), ('correction', 'Packing correction'),
        ('measurement', 'Recorded weight measurement'), ('photo', 'Photograph uploaded')]], readonly=True)
    event_count = fields.Integer(readonly=True)
    elapsed_minutes = fields.Float(readonly=True, aggregator=None, string='Elapsed session minutes (includes delays)')

    def init(self):
        # Static source identifiers only. ID reserves four bits for event source type.
        definitions = [
            (1, 'gt_packing_session', 'r.id', 'r.operator_id', 'r.started_at', "'started'", 'NULL::double precision', 'TRUE'),
            (2, 'gt_packing_session', 'r.id', 'r.verified_by', 'r.verified_at', "'verified'", 'NULL::double precision', "r.verified_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM gt_packing_audit_event recorded WHERE recorded.session_id = r.id AND recorded.event_type = 'session_verified')"),
            (3, 'gt_packing_shipment_snapshot', 'r.session_id', 's.operator_id', 'r.completed_at', "'completed'", 'CASE WHEN r.duration_valid THEN r.elapsed_minutes ELSE NULL END', 'TRUE'),
            (4, 'gt_packing_scan', 'r.session_id', 'r.operator_id', 'r.scanned_at', "CASE WHEN r.event_type = 'reversal' THEN 'correction' ELSE r.result END", 'NULL::double precision', 'TRUE'),
            (5, 'gt_packing_weight', 'r.session_id', 'r.measured_by', 'r.measured_at', "'measurement'", 'NULL::double precision', 'r.measured_at IS NOT NULL'),
            (6, 'gt_packing_evidence', 'r.session_id', 'r.uploaded_by', 'r.uploaded_at', "'photo'", 'NULL::double precision', 'TRUE'),
            (7, 'gt_packing_weight', 'r.session_id', 'r.measured_by', 'r.measured_at', "'correction'", 'NULL::double precision', "r.correction_reason IS NOT NULL AND r.measured_at IS NOT NULL AND EXISTS (SELECT 1 FROM gt_packing_weight previous WHERE previous.id = r.superseded_id AND previous.measured_at IS NOT NULL)"),
            (8, 'gt_packing_evidence', 'r.session_id', 'r.uploaded_by', 'r.uploaded_at', "'correction'", 'NULL::double precision', 'r.superseded_id IS NOT NULL'),
            (9, 'gt_packing_audit_event', 'r.session_id', 'r.actor_id', 'r.event_timestamp', "'verified'", 'NULL::double precision', "r.event_type = 'session_verified'"),
        ]
        parts = []
        for tag, table, session, actor, timestamp, kind, duration, condition in definitions:
            parts.append(f'''SELECT r.id::bigint * 16 + {tag} AS id, s.id AS session_id,
                s.company_id, s.station_id, NULLIF(s.delivery_snapshot->>'warehouse', '')::integer AS warehouse_id,
                NULLIF(s.delivery_snapshot->>'operation', '')::integer AS operation_id,
                s.operator_id AS owner_id, {actor} AS actor_id, {timestamp} AS event_at,
                {kind} AS event_kind, 1 AS event_count, {duration} AS elapsed_minutes
                FROM {table} r JOIN gt_packing_session s ON s.id = {session}
                JOIN gt_packing_station station ON station.id = s.station_id
                JOIN stock_picking picking ON picking.id = s.picking_id WHERE {condition}''')
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute('CREATE VIEW gt_packing_operator_activity AS ' + ' UNION ALL '.join(parts))
