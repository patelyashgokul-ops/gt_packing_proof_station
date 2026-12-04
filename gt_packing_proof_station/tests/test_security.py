from odoo.exceptions import AccessError
from odoo.tests import tagged
from .common import PackingCase


@tagged('post_install', '-at_install')
class TestSecurity(PackingCase):
    def test_T12_policy_configuration(self):
        with self.assertRaises(AccessError):
            self.policy.with_user(self.operator).write({'active':True})

    def test_T13_exception_forgery(self):
        with self.assertRaises(AccessError):
            self.env['gt.packing.exception'].with_user(self.operator).create({'state':'approved'})

    def test_T14_scan_forgery(self):
        with self.assertRaises(AccessError):
            self.env['gt.packing.scan'].with_user(self.operator).create({'result':'accepted'})

    def test_T15_audit_forgery(self):
        with self.assertRaises(AccessError):
            self.new_session().write({'operator_id':self.manager.id})

    def test_T16_unauthorized(self):
        record = self.new_session()
        with self.assertRaises(AccessError):
            record.with_user(self.stranger).read(['name'])

    def test_T21_state(self):
        with self.assertRaises(AccessError):
            self.new_session().write({'state':'verified'})

    def test_T22_attachment_protection(self):
        with self.assertRaises(AccessError):
            self.env['ir.attachment'].create({'name':'label','res_model':'gt.packing.evidence','res_id':1})

    def test_T27_deletion(self):
        with self.assertRaises(AccessError):
            self.new_session().unlink()

    def test_T28_no_stock_grant(self):
        self.assertFalse(self.stranger.has_group('stock.group_stock_user'))
        self.stranger.group_ids = [(4,self.env.ref('gt_packing_proof_station.group_operator').id)]
        self.assertFalse(self.stranger.has_group('stock.group_stock_user'))
        with self.assertRaises(AccessError):
            self.picking.with_user(self.stranger).read(['name'])

    def test_completed_evidence_immutable(self):
        from ..models.foundation import Audit
        from odoo import fields
        session = self.new_session()
        super(Audit, session.sudo()).write({'state':'completed','completed_at':fields.Datetime.now()})
        with self.assertRaises(AccessError):
            session.write({'notes':'replace history'})
        with self.assertRaises(AccessError):
            session.unlink()
