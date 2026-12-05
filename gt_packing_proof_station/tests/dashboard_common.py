from .completion_common import CompletionCase


class DashboardCase(CompletionCase):
    def setUp(self):
        super().setUp()
        self.dashboard = self.env['gt.packing.dashboard'].with_user(self.manager)
        self.filters = {'company_id': self.company.id, 'station_id': self.station.id, 'period': 'today'}

    def dashboard_data(self, **values):
        return self.dashboard.get_dashboard(dict(self.filters, **values))

    def metric(self, key, **values):
        return next(k for k in self.dashboard_data(**values)['kpis'] if k['key'] == key)

    def assert_drilldown(self, key):
        metric = self.metric(key)
        action = metric['action']
        if action['type'] == 'ir.actions.client':
            action = self.dashboard.get_drilldown(action['params']['filters'], action['params']['path'])
        count = self.env[action['res_model']].with_user(self.manager).with_context(**action.get('context', {})).search_count(action['domain'])
        self.assertEqual(metric['value'], count)

