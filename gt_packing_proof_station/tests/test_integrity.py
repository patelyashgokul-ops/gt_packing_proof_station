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
        session = self.session()
        package = self.env['stock.package'].create({'name':'Other company package','company_id':self.company2.id})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            super(Audit,self.env['gt.packing.parcel']).create({'session_id':session.id,'name':'Invalid','parcel_reference':'BAD','native_package_id':package.id})

    def test_T17_audit_isolation(self):
        session = self.session()
        parcel = self.parcel(session)
        evidence = self.evidence(session,parcel)
        self.operator.company_ids = [(4,self.company2.id)]
        for record in (session,parcel,evidence,evidence.attachment_id):
            with self.assertRaises(AccessError):
                record.with_user(self.operator).with_context(allowed_company_ids=[self.company2.id]).read(['id'])
        self.assertFalse(session.with_user(self.supervisor).with_context(allowed_company_ids=[self.company2.id]).search([('id','=',session.id)]))

    def test_T18_attachment_read_and_download_authorization(self):
        session = self.session()
        evidence = self.evidence(session,self.parcel(session))
        for user in (self.stranger,self.supervisor):
            # Supervisor is authorized; internal stranger is not.
            if user == self.supervisor:
                self.assertEqual(evidence.attachment_id.with_user(user).raw,evidence.attachment_id.raw)
            else:
                with self.assertRaises(AccessError):
                    evidence.attachment_id.with_user(user).read(['raw'])
        with self.assertRaises(AccessError):
            evidence.attachment_id.with_user(self.operator).write({'company_id':self.company2.id})
        with self.assertRaises(AccessError):
            evidence.write({'session_id':999999})

    def test_T20_revision_lineage(self):
        session = self.session()
        super(Audit,session.sudo()).write({'state':'superseded'})
        second = self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id,'previous_session_id':session.id})
        self.assertEqual(second.revision,2)
        self.assertEqual(second.previous_session_id,session)
        super(Audit,second.sudo()).write({'state':'superseded'})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            super(Audit,self.env['gt.packing.session']).create({'name':'INVALID-REV','company_id':self.company.id,'picking_id':self.picking.id,'station_id':self.station.id,'operator_id':self.operator.id,'started_at':fields.Datetime.now(),'revision':4,'previous_session_id':session.id})

    def test_T22_completed_evidence(self):
        session = self.session()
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
        session = self.session()
        for field in ('packaging_weight_kg','expected_product_weight_kg','expected_total_weight_kg','actual_weight_kg'):
            for value in (-1,float('nan'),float('inf'),float('-inf')):
                with self.assertRaises(ValidationError), self.cr.savepoint():
                    super(Audit,self.env['gt.packing.parcel']).create({'session_id':session.id,'name':'Invalid','parcel_reference':str(uuid.uuid4()),field:value})
        parcel = self.parcel(session)
        self.assertFalse(parcel.actual_weight_recorded)
        self.assertEqual(parcel.actual_weight_kg,0)

    def test_T27_child_history(self):
        session = self.session()
        parcel = self.parcel(session)
        evidence = self.evidence(session,parcel)
        for record in (parcel,evidence,evidence.attachment_id):
            with self.assertRaises(AccessError):
                record.unlink()

    def test_rpc_and_import_boundaries(self):
        session = self.session()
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
