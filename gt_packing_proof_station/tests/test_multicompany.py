from odoo.exceptions import AccessError
from odoo.tests import tagged
from .common import PackingCase


@tagged('post_install', '-at_install')
class TestMulticompany(PackingCase):
    def test_T17_isolation(self):
        self.assertFalse(self.env['gt.packing.station'].with_user(self.operator).search([('company_id','=',self.company2.id)]))

    def test_T11_company_forgery(self):
        with self.assertRaises(AccessError):
            self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id,'company_id':self.company2.id})
