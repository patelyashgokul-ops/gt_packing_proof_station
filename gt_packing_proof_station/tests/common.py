from odoo.tests.common import TransactionCase, new_test_user
from odoo import fields


class PackingCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company2 = cls.env['res.company'].create({'name':'Packing isolated company'})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id','=',cls.company.id)], limit=1)
        cls.warehouse2 = cls.env['stock.warehouse'].search([('company_id','=',cls.company2.id)], limit=1)
        cls.operation = cls.warehouse.out_type_id
        cls.operator = new_test_user(cls.env, login='pps_operator', groups='stock.group_stock_user,gt_packing_proof_station.group_operator')
        cls.supervisor = new_test_user(cls.env, login='pps_supervisor', groups='stock.group_stock_user,gt_packing_proof_station.group_supervisor')
        cls.manager = new_test_user(cls.env, login='pps_manager', groups='stock.group_stock_user,gt_packing_proof_station.group_manager')
        cls.stranger = new_test_user(cls.env, login='pps_stranger', groups='base.group_user')
        cls.station = cls.env['gt.packing.station'].create({'name':'Test Station','code':'TEST','company_id':cls.company.id,'warehouse_id':cls.warehouse.id,'operation_type_ids':[(6,0,cls.operation.ids)],'authorized_user_ids':[(6,0,[cls.operator.id,cls.manager.id])]})
        cls.policy = cls.env['gt.packing.policy'].create({'name':'Test Policy','company_id':cls.company.id,'operation_type_id':cls.operation.id})
        cls.products = cls.env['product.product'].create([{'name':name,'barcode':barcode,'tracking':tracking if tracking != 'none' else False,'weight':weight} for name,barcode,tracking,weight in [('Standard','PPS001','none',1),('Missing weight','PPS002','none',0),('Lot product','PPS003','lot',1),('Serial product','PPS004','serial',1)]])
        cls.picking = cls.env['stock.picking'].create({'picking_type_id':cls.operation.id,'location_id':cls.warehouse.lot_stock_id.id,'location_dest_id':cls.env.ref('stock.stock_location_customers').id})
        cls.move = cls.env['stock.move'].create({'name':'Packing test','product_id':cls.products[0].id,'product_uom_qty':2,'uom_id':cls.products[0].uom_id.id,'picking_id':cls.picking.id,'location_id':cls.picking.location_id.id,'location_dest_id':cls.picking.location_dest_id.id})

    def session(self):
        return self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id})
