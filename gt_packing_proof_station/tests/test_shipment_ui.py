from odoo.tests import HttpCase, tagged
from unittest.mock import patch
from .completion_common import CompletionCase
from .test_station_ui import TestStationUi


@tagged('post_install', '-at_install', 'phase4_browser')
class TestShipmentUi(CompletionCase, HttpCase):
    _wait = TestStationUi._wait.replace('750', '5000')

    def browser_js(self, *args, **kwargs):
        # Native Odoo deliberately returns HTML during tests unless this context
        # is explicit. Exercise the real engine through the ordinary HTTP route.
        report_type = type(self.env['ir.actions.report'])
        native_render = report_type._pre_render_qweb_pdf
        def actual_pdf(report, *render_args, **render_kwargs):
            return native_render(report.with_context(force_report_rendering=True), *render_args, **render_kwargs)
        with patch.object(report_type, '_pre_render_qweb_pdf', actual_pdf):
            return super().browser_js(*args, **kwargs)

    def delivery_url(self):
        action = self.env['ir.actions.act_window'].create({'name': 'Shipment acceptance',
            'res_model': 'stock.picking', 'view_mode': 'list,form'})
        return '/odoo/action-%s/%s' % (action.id, self.picking.id)

    def test_T79_delivery_blocker_browser(self):
        packing_session = self.session
        self.session = None
        self.browser_js(self.delivery_url(), self._wait + """
            (async()=>{
                const validate=()=>[...document.querySelectorAll('button[name="button_validate"]')].find(b=>b.offsetParent!==null);
                await until(()=>validate()); validate().click();
                await until(()=>document.querySelector('.modal')?.textContent.includes('requires a verified packing session'));
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=120)
        self.assertNotEqual(self.picking.state, 'done')
        self.assertFalse(packing_session.shipment_snapshot_ids)

    def test_T80_delivery_completion_browser(self):
        self.verify()
        packing_session = self.session
        self.session = None
        self.browser_js(self.delivery_url(), self._wait + """
            (async()=>{
                const validate=()=>[...document.querySelectorAll('button[name="button_validate"]')].find(b=>b.offsetParent!==null);
                await until(()=>validate()); validate().click();
                await until(()=>document.querySelector('.o_statusbar_status')?.textContent.includes('Done') && !validate());
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=120)
        self.assertEqual(self.picking.state, 'done')
        self.assertEqual(packing_session.state, 'completed')
        self.assertEqual(len(packing_session.shipment_snapshot_ids), 1)

    def test_T81_evidence_report_browser(self):
        self.verify()
        self.complete()
        snapshot = self.session.shipment_snapshot_ids
        packing_session = self.session
        self.session = None
        action = self.env.ref('gt_packing_proof_station.action_packed_shipments').id
        self.env['ir.config_parameter'].sudo().set_str('report.url', self.base_url())
        self.browser_js('/odoo/action-%s/%s' % (action, snapshot.id), self._wait + """
            (async()=>{
                await until(()=>document.querySelector('button[name="action_final_report"]'));
                let rendered=false;
                const original=XMLHttpRequest.prototype.open;
                XMLHttpRequest.prototype.open=function(method,url,...rest){
                    if(String(url).includes('/report/download')) this.addEventListener('load',async()=>{
                        if(this.status===200 && this.response instanceof Blob)
                            rendered=(await this.response.slice(0,5).text())==='%PDF-';
                    });
                    return original.call(this,method,url,...rest);
                };
                document.querySelector('button[name="action_final_report"]').click();
                await until(()=>rendered);
                await until(()=>!document.querySelector('.o_blockUI'));
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=150)
        self.assertEqual(packing_session.state, 'completed')
