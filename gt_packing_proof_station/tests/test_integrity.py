import uuid
from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.service.model import call_kw
from psycopg2 import IntegrityError
from .common import PackingCase
from ..models.foundation import Audit, Attachment


@tagged('post_install','-at_install')
class TestIntegrity(PackingCase):
    def test_T11_parcel_company(self):
        session = self.new_session()
        package = self.env['stock.package'].create({'name':'Other company package','company_id':self.company2.id})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            super(Audit,self.env['gt.packing.parcel']).create({'session_id':session.id,'name':'Invalid','parcel_reference':'BAD','native_package_id':package.id})

    def test_T17_audit_isolation(self):
        session = self.new_session()
        parcel = self.parcel(session)
        evidence = self.evidence(session,parcel)
        self.operator.company_ids = [(4,self.company2.id)]
        self.supervisor.company_ids = [(4,self.company2.id)]
        for record in (session,parcel,evidence,evidence.attachment_id):
            with self.assertRaises(AccessError):
                record.with_user(self.operator).with_context(allowed_company_ids=[self.company2.id]).read(['id'])
        self.assertFalse(session.with_user(self.supervisor).with_context(allowed_company_ids=[self.company2.id]).search([('id','=',session.id)]))

    def test_T18_attachment_read_and_download_authorization(self):
        session = self.new_session()
        evidence = self.evidence(session,self.parcel(session))
        for user in (self.stranger,self.supervisor):
            # Supervisor is authorized; internal stranger is not.
            if user == self.supervisor:
                self.assertEqual(bytes(evidence.attachment_id.with_user(user).raw),bytes(evidence.attachment_id.raw))
            else:
                with self.assertRaises(AccessError):
                    evidence.attachment_id.with_user(user).read(['raw'])
        with self.assertRaises(AccessError):
            self.env['ir.binary'].with_user(self.stranger)._find_record(res_model='ir.attachment',res_id=evidence.attachment_id.id,field='raw')
        download = self.env['ir.binary'].with_user(self.operator)._find_record(res_model='ir.attachment',res_id=evidence.attachment_id.id,field='raw')
        self.assertEqual(download.id,evidence.attachment_id.id)
        with self.assertRaises(AccessError):
            evidence.attachment_id.with_user(self.operator).write({'company_id':self.company2.id})
        with self.assertRaises(AccessError):
            evidence.write({'session_id':999999})

    def test_T20_revision_lineage(self):
        session = self.new_session()
        super(Audit,session.sudo()).write({'state':'superseded'})
        second = self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id,'previous_session_id':session.id})
        self.assertEqual(second.revision,2)
        self.assertEqual(second.previous_session_id,session)
        super(Audit,second.sudo()).write({'state':'superseded'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            super(Audit,self.env['gt.packing.session']).create({'name':'INVALID-REV','company_id':self.company.id,'picking_id':self.picking.id,'station_id':self.station.id,'operator_id':self.operator.id,'started_at':fields.Datetime.now(),'revision':4,'previous_session_id':session.id})

    def test_T22_completed_evidence(self):
        session = self.new_session()
        evidence = self.evidence(session,self.parcel(session))
        super(Audit,session.sudo()).write({'state':'completed'})
        for values in ({'raw':b'changed'},{'name':'changed'},{'res_id':0},{'public':True},{'access_token':'token'},{'res_model':'stock.picking'}):
            with self.assertRaises(AccessError):
                evidence.attachment_id.write(values)
        for values in ({'attachment_id':False},{'notes':'changed'},{'parcel_id':False},{'active':False}):
            with self.assertRaises(AccessError):
                evidence.write(values)
        with self.assertRaises(AccessError):
            evidence.attachment_id.generate_access_token()
        self.assertEqual(evidence.attachment_id.name,'label.png')

    def test_T26_parcel_nonfinite(self):
        session = self.new_session()
        for field in ('packaging_weight_kg','expected_product_weight_kg','expected_total_weight_kg','actual_weight_kg'):
            for value in (-1,float('nan'),float('inf'),float('-inf')):
                with self.assertRaises(ValidationError), self.cr.savepoint():
                    super(Audit,self.env['gt.packing.parcel']).create({'session_id':session.id,'name':'Invalid','parcel_reference':str(uuid.uuid4()),field:value})
        parcel = self.parcel(session)
        self.assertFalse(parcel.actual_weight_recorded)
        self.assertEqual(parcel.actual_weight_kg,0)

    def test_T27_child_history(self):
        session = self.new_session()
        parcel = self.parcel(session)
        evidence = self.evidence(session,parcel)
        for record in (parcel,evidence,evidence.attachment_id):
            with self.assertRaises(AccessError):
                record.unlink()

    def test_rpc_and_import_boundaries(self):
        session = self.new_session()
        with self.assertRaises(AccessError):
            call_kw(session.with_user(self.operator),'write',[[session.id],{'state':'completed'}],{})
        with self.assertRaises(AccessError):
            call_kw(self.env['gt.packing.scan'].with_user(self.operator),'create',[[{'result':'accepted'}]],{})
        result = self.env['gt.packing.policy'].with_user(self.operator).load(['name','operation_type_id/id'],[['Forbidden','stock.picking_type_out']])
        self.assertTrue(result['messages'])
        self.assertFalse(result.get('ids'))
        with self.assertRaises(AccessError):
            self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id,'started_at':'2000-01-01'})

    def test_tolerance_and_variants(self):
        self.policy.write({'weight_tolerance_mode':'percentage','weight_tolerance_percent':5})
        self.assertEqual(self.policy._tolerance_kg(1.01),0.051)
        self.assertEqual(len(set(self.variants.mapped('barcode'))),2)
        self.assertEqual(self.lot.product_id,self.products[2])
        self.assertEqual(self.serial.product_id,self.products[3])

    def requirement(self, session):
        return super(Audit,self.env['gt.packing.line']).create({'session_id':session.id,'stock_move_id':self.move.id,'product_id':self.move.product_id.id,'product_uom_id':self.move.uom_id.id,'expected_qty':2,'tracking_snapshot':'none'})

    def test_split_allocations_and_identity(self):
        session = self.new_session()
        line = self.requirement(session)
        parcels = [self.parcel(session,reference) for reference in ('A','B')]
        for parcel in parcels:
            super(Audit,self.env['gt.packing.allocation']).create({'session_id':session.id,'parcel_id':parcel.id,'packing_line_id':line.id,'quantity':1})
        self.assertEqual(line.verified_qty,2)
        self.assertEqual(line._normalized_qty(2),2)
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,self.env['gt.packing.allocation']).create({'session_id':session.id,'parcel_id':parcels[0].id,'packing_line_id':line.id,'quantity':1})

    def test_scan_idempotency_and_reversal(self):
        session = self.new_session()
        parcel = self.parcel(session)
        line = self.requirement(session)
        values = {'session_id':session.id,'parcel_id':parcel.id,'packing_line_id':line.id,'barcode':'PPS001','product_id':line.product_id.id,'quantity':1,'event_type':'scan','result':'accepted','operator_id':self.operator.id,'scanned_at':fields.Datetime.now(),'request_uuid':str(uuid.uuid4())}
        events = self.env['gt.packing.scan']
        event = super(Audit,events).create(values)
        with self.assertRaises(IntegrityError),self.cr.savepoint():
            super(Audit,events).create(values)
        repeat = super(Audit,events).create(dict(values,request_uuid=str(uuid.uuid4())))
        self.assertNotEqual(event,repeat)
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,events).create(dict(values,request_uuid=str(uuid.uuid4()),event_type='reversal',reversed_event_id=event.id,quantity=2))
        wrong_parcel = self.parcel(session,'WRONG-REVERSAL')
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,events).create(dict(values,request_uuid=str(uuid.uuid4()),event_type='reversal',reversed_event_id=event.id,parcel_id=wrong_parcel.id))
        reverse = super(Audit,events).create(dict(values,request_uuid=str(uuid.uuid4()),event_type='reversal',reversed_event_id=event.id))
        self.assertEqual(reverse.reversed_event_id,event)
        with self.assertRaises(AccessError):
            reverse.unlink()

    def test_evidence_checksum_validation(self):
        session = self.new_session()
        evidence = self.evidence(session,self.parcel(session))
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,evidence).write({'attachment_id':evidence.attachment_id.id,'content_checksum':'forged'})

    def test_no_generic_tracked_acceptance(self):
        session = self.new_session()
        parcel = self.parcel(session)
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,self.env['gt.packing.scan']).create({'session_id':session.id,'parcel_id':parcel.id,'barcode':self.products[2].barcode,'product_id':self.products[2].id,'quantity':1,'event_type':'scan','result':'accepted','operator_id':self.operator.id,'scanned_at':fields.Datetime.now(),'request_uuid':str(uuid.uuid4())})

    def test_weight_units_and_missing_weight(self):
        lines=self.env['gt.packing.line']
        self.assertIsNone(lines._product_weight_kg(self.products[1]))
        self.env['ir.config_parameter'].set_str('product.weight_in_lbs','1')
        self.assertAlmostEqual(lines._product_weight_kg(self.products[0]),0.45359237,places=6)

    def test_cross_company_parents(self):
        self.operator.company_ids = [(4,self.company2.id)]
        station = self.env['gt.packing.station'].create({'name':'Company 2','code':'OTHER','company_id':self.company2.id,'warehouse_id':self.warehouse2.id,'operation_type_ids':[(6,0,self.warehouse2.out_type_id.ids)],'authorized_user_ids':[(6,0,self.operator.ids)]})
        picking = self.env['stock.picking'].create({'company_id':self.company2.id,'picking_type_id':self.warehouse2.out_type_id.id,'location_id':self.warehouse2.lot_stock_id.id,'location_dest_id':self.env.ref('stock.stock_location_customers').id})
        other = self.env['gt.packing.session'].with_user(self.operator).with_context(allowed_company_ids=[self.company.id,self.company2.id]).create({'picking_id':picking.id,'station_id':station.id})
        session = self.new_session()
        parcel = self.parcel(other)
        line = self.requirement(session)
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,self.env['gt.packing.allocation']).create({'session_id':session.id,'parcel_id':parcel.id,'packing_line_id':line.id,'quantity':1})
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,self.env['gt.packing.exception']).create({'session_id':session.id,'parcel_id':parcel.id,'exception_type':'missing_photo','severity':'warning','description':'Invalid parents','detected_at':fields.Datetime.now(),'detected_by':self.operator.id})
        evidence = self.evidence(session,self.parcel(session))
        with self.assertRaises(ValidationError),self.cr.savepoint():
            super(Audit,evidence).write({'session_id':other.id,'parcel_id':parcel.id})

    def test_inherited_stock_restriction(self):
        session = self.new_session()
        self.env['ir.access'].create({'name':'Test delivery restriction','model_id':self.env['ir.model']._get_id('stock.picking'),'operation':'r','domain':repr([('id','!=',self.picking.id)])})
        with self.assertRaises(AccessError):
            session.with_user(self.operator).read(['name'])
        self.assertFalse(self.env['gt.packing.session'].with_user(self.operator).search([('id','=',session.id)]))

    def test_archived_station_and_unassigned_operator(self):
        self.station.active=False
        with self.assertRaises(ValidationError),self.cr.savepoint():
            self.new_session()
        self.station.active=True
        self.station.authorized_user_ids=[(6,0,self.manager.ids)]
        with self.assertRaises(AccessError):
            self.new_session()

    def test_snapshot_cache_invalidation(self):
        session=self.new_session()
        self.assertFalse(session.delivery_changed)
        self.picking.partner_id=self.env['res.partner'].create({'name':'Changed recipient'})
        self.assertTrue(session.delivery_changed)
