import uuid
from odoo.tests import tagged
from odoo.exceptions import AccessError
from .workflow_common import WorkflowCase


@tagged('post_install', '-at_install')
class TestPackingSecurity(WorkflowCase):
    def test_T39_unauthorized(self):
        with self.assertRaises(AccessError):
            self.session.with_user(self.stranger).station_state()

    def test_T40_cross_company(self):
        with self.assertRaises(AccessError):
            self.session.with_context(allowed_company_ids=[self.company2.id]).process_barcode(
                self.box.id, self.products[0].barcode, str(uuid.uuid4()))

    def test_T41_direct_quantities(self):
        with self.assertRaises(AccessError):
            self.session.line_ids.write({'verified_qty': 2})
        with self.assertRaises(AccessError):
            self.env['gt.packing.allocation'].with_user(self.operator).create({'quantity': 2})

    def test_T42_forged_scan(self):
        with self.assertRaises(AccessError):
            self.env['gt.packing.scan'].with_user(self.operator).create({'result': 'accepted'})

    def test_T43_transitions(self):
        with self.assertRaises(AccessError):
            self.session.write({'state': 'review'})
        with self.assertRaises(AccessError):
            self.session.cancel_session('Operator cannot cancel')

    def test_foreign_uuid_result(self):
        key = str(uuid.uuid4())
        self.scan(request_uuid=key)
        with self.assertRaises(AccessError):
            self.session.with_user(self.manager).process_barcode(self.box.id, self.products[0].barcode, key)

    def test_station_revocation(self):
        self.station.authorized_user_ids = [(6, 0, self.manager.ids)]
        with self.assertRaises(AccessError):
            self.scan()
