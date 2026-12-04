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
        cls.lot = cls.env['stock.lot'].create({'name':'PPS-LOT','product_id':cls.products[2].id,'company_id':cls.company.id})
        cls.serial = cls.env['stock.lot'].create({'name':'PPS-SERIAL','product_id':cls.products[3].id,'company_id':cls.company.id})
        attribute = cls.env['product.attribute'].create({'name':'Packing test size','value_ids':[(0,0,{'name':'Small'}),(0,0,{'name':'Large'})]})
        template = cls.env['product.template'].create({'name':'Variant fixture','attribute_line_ids':[(0,0,{'attribute_id':attribute.id,'value_ids':[(6,0,attribute.value_ids.ids)]})]})
        cls.variants = template.product_variant_ids
        for index, variant in enumerate(cls.variants):
            variant.barcode = 'PPS-VARIANT-%s' % index
        cls.picking = cls.env['stock.picking'].create({'picking_type_id':cls.operation.id,'location_id':cls.warehouse.lot_stock_id.id,'location_dest_id':cls.env.ref('stock.stock_location_customers').id})
        cls.move = cls.env['stock.move'].create({'product_id':cls.products[0].id,'product_uom_qty':2,'uom_id':cls.products[0].uom_id.id,'picking_id':cls.picking.id,'location_id':cls.picking.location_id.id,'location_dest_id':cls.picking.location_dest_id.id})

    def new_session(self):
        return self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id})


    def parcel(self, session, reference='BOX'):
        from ..models.foundation import Audit
        return super(Audit, self.env['gt.packing.parcel']).create({'name':reference,'parcel_reference':reference,'session_id':session.id})

    def evidence(self, session, parcel):
        # Trusted fixture construction only. Production has no upload service in Phase 1.
        import io, hashlib
        from PIL import Image
        from ..models.foundation import Attachment
        image = io.BytesIO()
        Image.new('RGB',(2,2),'white').save(image,format='PNG')
        raw = image.getvalue()
        attachment = self.env['ir.attachment'].create({'name':'label.png','raw':raw,'mimetype':'image/png','company_id':session.company_id.id})
        self.cr.execute("INSERT INTO gt_packing_evidence (session_id,company_id,parcel_id,evidence_type,attachment_id,filename,mimetype,byte_size,content_checksum,uploaded_by,uploaded_at,active) VALUES (%s,%s,%s,'shipping_label',%s,'label.png','image/png',%s,%s,%s,NOW(),true) RETURNING id", [session.id,session.company_id.id,parcel.id,attachment.id,len(raw),hashlib.sha256(raw).hexdigest(),self.env.uid])
        record = self.env['gt.packing.evidence'].browse(self.cr.fetchone()[0])
        super(Attachment, attachment).write({'res_model':record._name,'res_id':record.id})
        record._attachment()
        return record
