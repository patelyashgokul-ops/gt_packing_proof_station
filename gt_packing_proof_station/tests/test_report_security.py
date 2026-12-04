from odoo.tests import HttpCase, tagged
from odoo.exceptions import AccessError
from .completion_common import CompletionCase


@tagged('post_install', '-at_install', 'phase4')
class TestReportSecurity(CompletionCase):
    def test_T63_cross_company_report(self):
        self.verify()
        snapshot = self.complete()
        self.manager.company_ids = [(4, self.company2.id)]
        service = self.env['report.gt_packing_proof_station.shipment_evidence'].with_user(self.manager).with_context(allowed_company_ids=[self.company2.id])
        with self.assertRaises(AccessError):
            service._get_report_values(snapshot.ids)

    def test_T83_cross_company_stock_and_tracking(self):
        self.manager.company_ids = [(4, self.company2.id)]
        wrong_company = self.picking.with_user(self.manager).with_context(allowed_company_ids=[self.company2.id])
        with self.assertRaises(AccessError):
            wrong_company.with_context(skip_backorder=True).button_validate()
        self.verify()
        self.complete()
        with self.assertRaises(AccessError):
            wrong_company.write({'carrier_tracking_ref': 'UNAUTHORIZED'})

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


@tagged('post_install', '-at_install', 'phase4')
class TestShipmentHttp(CompletionCase, HttpCase):
    def test_cross_company_direct_pdf_http(self):
        import json
        from urllib.parse import quote
        self.verify()
        snapshot = self.complete()
        self.manager.company_ids = [(4, self.company2.id)]
        self.session = None
        self.authenticate(self.manager.login, self.manager.login)
        response = self.url_open('/report/pdf/gt_packing_proof_station.shipment_evidence/%s?context=%s' %
            (snapshot.id, quote(json.dumps({'allowed_company_ids': [self.company2.id]}))))
        self.assertNotEqual(response.status_code, 200)
        self.assertFalse(response.content.startswith(b'%PDF-'))

    def test_mixed_record_direct_pdf_http(self):
        import uuid
        self.verify()
        visible = self.complete()
        picking, move = self.new_delivery()
        station = self.station.copy({'code': 'HTTP-HIDDEN', 'authorized_user_ids': [(6, 0, self.manager.ids)]})
        service = self.service.with_user(self.manager)
        record = service.browse(service.start_packing(picking.id, station.id)['id'])
        record.parcel_action('create', reference='Restricted parcel')
        for i in range(2):
            record.process_barcode(record.parcel_ids.id, self.products[0].barcode, str(uuid.uuid4()))
        record.review_items()
        record.complete_verification()
        picking.with_context(skip_backorder=True).button_validate()
        hidden = picking.packing_completed_snapshot_ids
        self.session = None
        self.authenticate(self.operator.login, self.operator.login)
        response = self.url_open('/report/pdf/gt_packing_proof_station.shipment_evidence/%s,%s' % (visible.id, hidden.id))
        self.assertNotEqual(response.status_code, 200)
        self.assertFalse(response.content.startswith(b'%PDF-'))

    def test_T62_direct_http_report_rejected(self):
        self.verify()
        snapshot = self.complete()
        self.session = None  # HttpCase reserves this attribute for the HTTP login session.
        self.authenticate(self.stranger.login, self.stranger.login)
        response = self.url_open('/report/pdf/gt_packing_proof_station.shipment_evidence/%s' % snapshot.id)
        self.assertFalse(response.content.startswith(b'%PDF-'))
        self.assertNotEqual(response.status_code, 200)

    def test_T73_rpc_stock_guard(self):
        self.session = None
        self.authenticate(self.operator.login, self.operator.login)
        response = self.opener.post(self.base_url() + '/web/dataset/call_kw', json={
            'jsonrpc': '2.0', 'method': 'call', 'id': 1, 'params': {'model': 'stock.picking',
                'method': 'button_validate', 'args': [self.picking.ids], 'kwargs': {
                    'context': {'skip_packing': True, 'skip_backorder': True}}}})
        self.assertEqual(response.status_code, 200)
        error = response.json()['error']['data']
        self.assertEqual(error['name'], 'odoo.exceptions.ValidationError')
        self.assertNotEqual(self.picking.state, 'done')
