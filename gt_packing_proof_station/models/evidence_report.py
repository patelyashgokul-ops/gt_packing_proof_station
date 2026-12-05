"""Report authorization is repeated for direct /report/pdf and HTML requests."""
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class FinalReport(models.AbstractModel):
    _name = 'report.gt_packing_proof_station.shipment_evidence'
    _description = 'Authorized final shipment evidence report'

    @api.model
    def _get_report_values(self, docids, data=None):
        docids = docids or []
        if not docids:
            raise ValidationError(_('Select at least one completed shipment.'))
        docs = self.env['gt.packing.shipment.snapshot'].browse(docids).exists()
        if len(docs) != len(set(docids)):
            raise ValidationError(_('Requested shipment evidence does not exist.'))
        docs._report_access()
        # Authorize the entire batch before preparing any photographs.
        entries = []
        for doc in docs:
            photos = self.env['gt.packing.evidence'].browse([p['id'] for p in doc.content['evidence']])
            photos.check_access('read')
            photos.attachment_id.check_access('read')
            entries.append({'record': doc, 'facts': doc.content, 'photos': {p.id: p for p in photos},
                'tracking_events': doc.tracking_event_ids})
        return {'doc_ids': docs.ids, 'doc_model': docs._name, 'docs': docs, 'entries': entries,
            'photo_category_labels': dict(self.env['gt.packing.evidence']._fields['evidence_type']._description_selection(self.env)),
            'draft': False, 'generated_at': fields.Datetime.now()}


class ReviewReport(models.AbstractModel):
    _name = 'report.gt_packing_proof_station.packing_review'
    _description = 'Authorized draft packing review report'

    @api.model
    def _get_report_values(self, docids, data=None):
        docids = docids or []
        if not docids:
            raise ValidationError(_('Select at least one packing session.'))
        docs = self.env['gt.packing.session'].browse(docids).exists()
        if len(docs) != len(set(docids)):
            raise ValidationError(_('Requested packing session does not exist.'))
        docs._report_access(draft=True)
        entries = [{'record': doc, 'facts': doc._shipment_payload(),
            'photos': {p.id: p for p in doc.parcel_ids.evidence_ids.filtered('active')},
            'tracking_events': []} for doc in docs]
        return {'doc_ids': docs.ids, 'doc_model': docs._name, 'docs': docs, 'entries': entries,
            'photo_category_labels': dict(self.env['gt.packing.evidence']._fields['evidence_type']._description_selection(self.env)),
            'draft': True, 'generated_at': fields.Datetime.now()}
