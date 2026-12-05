from odoo.tests import HttpCase, tagged
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5_browser')
class TestDashboardUi(DashboardCase, HttpCase):
    def setUp(self):
        super().setUp()
        self.packing_record = self.session
        self.session = None  # HttpCase owns this attribute for its authenticated HTTP session.

    _wait = '''
        async function until(fn) {
            for (let i=0;i<1000;i++) { if (fn()) return; await new Promise(r=>setTimeout(r,20)); }
            throw new Error('Dashboard condition timed out');
        }
    '''

    def url(self):
        return '/odoo/action-%s' % self.env.ref('gt_packing_proof_station.action_dashboard').id

    def test_T45_dashboard_empty_history(self):
        self.browser_js(self.url(), self._wait + '''(async()=>{
            await until(()=>document.querySelectorAll('.pps_kpi').length===12);
            // Isolate the empty-history assertion from genuine pre-existing
            // completed shipments when running on a populated upgrade fixture.
            const station=[...document.querySelectorAll('.pps_filters label')].find(e=>e.textContent.includes('Packing station')).querySelector('select');
            station.value='STATION_FIXTURE_ID';
            station.dispatchEvent(new Event('change',{bubbles:true}));
            await until(()=>document.querySelectorAll('.pps_kpi').length===12 && document.querySelector('.o_pps_dashboard').textContent.includes('No completed shipments for this period.'));
            const root=document.querySelector('.o_pps_dashboard');
            if(!root.textContent.includes('No completed shipments for this period.')) throw new Error('Missing empty history state');
            if(!root.textContent.includes('N/A')) throw new Error('Empty denominator must show N/A');
            if(root.querySelector('img')) throw new Error('Dashboard unexpectedly loads photographs');
            console.log('test successful');
        })();'''.replace('STATION_FIXTURE_ID', str(self.station.id)), login=self.manager.login, timeout=90)

    def test_filters_and_drilldown(self):
        self.browser_js(self.url(), self._wait + '''(async()=>{
            await until(()=>document.querySelectorAll('.pps_kpi').length===12);
            const buttons=[...document.querySelectorAll('.pps_kpi')];
            const packing=buttons.find(b=>b.textContent.includes('In Packing'));
            if(!packing) throw new Error('Missing packing KPI');
            packing.querySelector('button').click();
            await until(()=>document.querySelector('.o_list_view'));
            console.log('test successful');
        })();''', login=self.manager.login, timeout=90)

    def test_operator_cannot_open_analytics(self):
        self.browser_js(self.url(), self._wait + '''(async()=>{
            await until(()=>document.querySelector('.o_pps_dashboard [role="alert"]'));
            if(document.querySelectorAll('.pps_kpi').length) throw new Error('Operator analytics leak');
            console.log('test successful');
        })();''', login=self.operator.login, timeout=90)

    def test_duplicate_station_names_render_independently(self):
        import uuid
        self.station.name = 'AAA duplicate station release regression'
        other = self.station.copy({'code': 'P6-OTHER', 'name': self.station.name})
        picking, _move = self.new_delivery()
        state = self.service.start_packing(picking.id, other.id)
        second = self.service.browse(state['id'])
        second.parcel_action('create', reference='Duplicate-name parcel')
        for session in (self.packing_record, second):
            session.process_barcode(session.parcel_ids.id, self.products[0].barcode, str(uuid.uuid4()))
        data = self.dashboard.get_dashboard({'company_id': self.company.id, 'period': 'today'})
        rows = [r for r in data['performance'] if r['station'] == self.station.name]
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r['key'] for r in rows}), 2)
        self.browser_js(self.url(), self._wait + '''(async()=>{
            await until(()=>document.querySelectorAll('.pps_kpi').length===12);
            const rows=[...document.querySelectorAll('tr')].filter(r=>r.textContent.includes('AAA duplicate station release regression'));
            if(rows.length!==2) throw new Error('Same-name station rows did not render independently');
            console.log('test successful');
        })();''', login=self.manager.login, timeout=90)
