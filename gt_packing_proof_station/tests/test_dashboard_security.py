from odoo.tests import tagged
from odoo.exceptions import AccessError, ValidationError
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestDashboardSecurity(DashboardCase):
    def test_T22_unauthorized_company(self):
        with self.assertRaises(AccessError):
            self.dashboard_data(company_id=self.company2.id)

    def test_T23_unauthorized_warehouse(self):
        with self.assertRaises(AccessError):
            self.dashboard_data(warehouse_id=self.warehouse2.id)

    def test_T24_operator_denied(self):
        for method in ('get_dashboard', 'filter_options'):
            with self.assertRaises(AccessError):
                getattr(self.dashboard.with_user(self.operator), method)({})

    def test_T25_native_stock_rule_is_respected(self):
        rule = self.env['ir.access'].create({'name': 'Phase5 test hidden delivery',
            'model_id': self.env['ir.model']._get_id('stock.picking'),
            'operation': 'r', 'domain': "[('id','!=',%s)]" % self.picking.id})
        try:
            data = self.dashboard_data()
            self.assertEqual(next(k['value'] for k in data['kpis'] if k['key'] == 'packing'), 0)
            self.assertFalse(data['operators'])
        finally:
            rule.unlink()

    def test_T42_recent_respects_record_rules(self):
        self.verify()
        self.complete()
        rule = self.env['ir.access'].create({'name': 'Phase5 hidden completed delivery',
            'model_id': self.env['ir.model']._get_id('stock.picking'),
            'operation': 'r', 'domain': "[('id','!=',%s)]" % self.picking.id})
        try:
            self.assertFalse(self.dashboard_data()['recent'])
        finally:
            rule.unlink()

    def test_hidden_warehouse_cannot_contribute_totals(self):
        rule = self.env['ir.access'].create({'name': 'Phase5 hidden warehouse',
            'model_id': self.env['ir.model']._get_id('stock.warehouse'), 'operation': 'r',
            'domain': "[('id','!=',%s)]" % self.warehouse.id})
        try:
            self.assertEqual(self.metric('packing')['value'], 0)
            self.assertFalse(self.dashboard.filter_options(self.filters)['stations'])
        finally:
            rule.unlink()

    def test_T56_no_dashboard_mutation(self):
        before = self.picking.state
        self.dashboard_data()
        self.assertEqual(self.picking.state, before)
        self.assertEqual(self.session.state, 'packing')

    def test_forged_parameters(self):
        for values in ({'sudo': True}, {'company_id': True}, {'operator_id': -2}, {'date_from': 'invalid', 'period': 'custom'}):
            with self.assertRaises((AccessError, ValidationError)):
                self.dashboard.get_dashboard(values)

    def test_company_context_cannot_grant_access(self):
        with self.assertRaises(AccessError):
            self.dashboard.with_context(allowed_company_ids=[self.company2.id]).get_dashboard({})

    def test_forged_drilldown(self):
        for path in (['recent', 0], ['sudo'], [-1], ['__class__'], []):
            with self.assertRaises(ValidationError):
                self.dashboard.get_drilldown(self.filters, path)
        with self.assertRaises(AccessError):
            self.dashboard.with_user(self.operator).get_drilldown(self.filters, ['kpis', 0, 'action'])

