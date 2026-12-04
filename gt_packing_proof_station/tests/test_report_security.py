from odoo.tests import tagged
from odoo.exceptions import AccessError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestReportSecurity(CompletionCase):
    def test_T62_unauthorized_report_model(self):
        self.verify()
        snapshot = self.complete()
        with self.assertRaises(AccessError):
            self.env['report.gt_packing_proof_station.shipment_evidence'].with_user(self.stranger)._get_report_values(snapshot.ids)

    def test_draft_unauthorized(self):
        with self.assertRaises(AccessError):
            self.env['report.gt_packing_proof_station.packing_review'].with_user(self.stranger)._get_report_values(self.session.ids)

    def test_T65_mixed_authorized_unauthorized(self):
        self.verify()
        snapshot = self.complete()
        picking, move = self.new_delivery()
        other_station = self.station.copy({'code': 'HIDDEN-STATION',
            'authorized_user_ids': [(6, 0, self.manager.ids)]})
        service = self.service.with_user(self.manager)
        session = service.browse(service.start_packing(picking.id, other_station.id)['id'])
        session.parcel_action('create', reference='Hidden')
        import uuid
        for i in range(2):
            session.process_barcode(session.parcel_ids.id, self.products[0].barcode, str(uuid.uuid4()))
        session.review_items()
        session.complete_verification()
        picking.with_context(skip_backorder=True).button_validate()
        hidden = picking.packing_completed_snapshot_ids
        with self.assertRaises(AccessError):
            self.env['report.gt_packing_proof_station.shipment_evidence'].with_user(self.operator)._get_report_values((snapshot | hidden).ids)
