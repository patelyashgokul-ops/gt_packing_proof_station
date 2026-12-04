import math
from psycopg2 import IntegrityError
from odoo.exceptions import ValidationError, AccessError
from odoo.tests import tagged
from .common import PackingCase


@tagged('post_install', '-at_install')
class TestFoundation(PackingCase):
    def test_T02_station(self):
        self.assertEqual(self.station.company_id, self.company)

    def test_T03_duplicate_station(self):
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.station.copy({'code':'TEST'})

    def test_T04_station_company(self):
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.station.write({'company_id':self.company2.id})

    def test_T05_policy(self):
        self.assertFalse(self.policy.active)
        self.assertEqual(self.policy._snapshot()['weight_tolerance_mode'], 'absolute')

    def test_T06_negative_policy(self):
        for name in ['weight_tolerance_kg','weight_tolerance_percent','default_packaging_weight_kg']:
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self.policy.write({name:-1})

    def test_T07_effective_policy(self):
        self.policy.active = True
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.policy.copy({'active':True})

    def test_T08_ineligible_delivery(self):
        self.picking.picking_type_id = self.warehouse.in_type_id
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.new_session()

    def test_T09_current_unique(self):
        self.new_session()
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.new_session()

    def test_session_snapshot(self):
        session = self.new_session()
        self.assertEqual(session.operator_id, self.operator)
        self.assertFalse(session.delivery_changed)
        self.move.product_uom_qty = 3
        session.invalidate_recordset()
        self.assertTrue(session.delivery_changed)

    def test_T20_revision(self):
        with self.assertRaises(AccessError):
            self.env['gt.packing.session'].with_user(self.operator).create({'picking_id':self.picking.id,'station_id':self.station.id,'revision':2})

    def test_T24_metadata(self):
        from odoo.modules.module import get_manifest
        manifest = get_manifest('gt_packing_proof_station')
        self.assertEqual(manifest['version'], '20.0.1.0.0')
        self.assertEqual(manifest['license'], 'OPL-1')
        self.assertFalse(any('enterprise' in d for d in manifest['depends']))

    def test_T26_nonfinite(self):
        for value in [float('nan'),float('inf'),float('-inf'),-1]:
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self.policy.weight_tolerance_kg = value

    def test_T19_invalid_quantities(self):
        from ..models.foundation import Audit
        session = self.new_session()
        for verified in (-1, 3):
            with self.assertRaises(AccessError):
                self.env['gt.packing.line'].with_user(self.operator).create({'session_id':session.id,'verified_qty':verified})
        for expected, verified in [(-1,0),(3,0),(float('inf'),0)]:
            with self.assertRaises(ValidationError), self.cr.savepoint():
                model = self.env['gt.packing.line']
                super(Audit, model).create({'session_id':session.id,'stock_move_id':self.move.id,'product_id':self.products[0].id,'product_uom_id':self.move.uom_id.id,'expected_qty':expected,'verified_qty':verified,'tracking_snapshot':'none'})

    def test_T23_unconfigured_delivery(self):
        self.assertFalse(self.policy.active)
        self.picking.action_confirm()
        self.move.quantity = 2
        self.picking.button_validate()
        self.assertEqual(self.picking.state, 'done')
