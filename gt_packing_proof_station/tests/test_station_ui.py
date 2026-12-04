"""Native HttpCase browser tests; require a usable Chromium executable (ODOO_BROWSER_BIN)."""
from odoo.tests import HttpCase, tagged
from .common import PackingCase


@tagged('post_install', '-at_install')
class TestStationUi(PackingCase, HttpCase):
    def _station_fixture(self):
        self.picking.action_confirm()
        self.move.quantity = 2
        service = self.env['gt.packing.session'].with_user(self.operator)
        data = service.start_packing(self.picking.id, self.station.id)
        record = service.browse(data['id'])
        record.parcel_action('create', reference='Browser parcel')
        action = self.env.ref('gt_packing_proof_station.action_packing_station').id
        return record, '/odoo/action-%s?packing_session_id=%s' % (action, record.id)

    _wait = """
        async function until(fn) {
            for (let i=0; i<750; i++) { if (fn()) return; await new Promise(r=>setTimeout(r,20)); }
            throw new Error('Packing UI condition timed out');
        }
        function enterBarcode(value) {
            const input=document.querySelector('#pps_barcode');
            input.value=value;
            input.dispatchEvent(new Event('input',{bubbles:true}));
            input.form.requestSubmit();
        }
    """

    def test_T51_scanner_keyboard(self):
        record, url = self._station_fixture()
        self.browser_js(url, self._wait + """
            (async()=>{
                await until(()=>document.querySelector('#pps_barcode:not(:disabled)'));
                const input=document.querySelector('#pps_barcode');
                input.value='PPS001'; input.dispatchEvent(new Event('input',{bubbles:true}));
                input.focus();
                // Chromium form submission from the focused scanner field.
                input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
                input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
                await until(()=>document.querySelector('.alert-success') && document.querySelector('[data-testid="packing-scan-history"] tbody tr'));
                await until(()=>document.activeElement===input && !input.disabled);
                if(document.querySelectorAll('[data-testid="packing-scan-history"] tbody tr').length!==1) throw new Error('Duplicate keyboard submission');
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=90)
        record.invalidate_recordset()
        self.assertEqual(record.line_ids.verified_qty, 1)

    def test_T52_refresh(self):
        import uuid
        record, url = self._station_fixture()
        record.process_barcode(record.parcel_ids.id, 'PPS001', str(uuid.uuid4()))
        # A fresh webclient load must obtain its ledger and session selection from the server/URL.
        self.browser_js(url, self._wait + """
            (async()=>{
                await until(()=>document.querySelector('#pps_barcode:not(:disabled)'));
                const row=[...document.querySelectorAll('tbody tr')].find(r=>r.textContent.includes('PPS001'));
                if(!row || row.querySelectorAll('td')[3].textContent.trim()!=='1') throw new Error('Refresh lost verified quantity');
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=90)

    def test_T53_uncertain_network_retry(self):
        record, url = self._station_fixture()
        self.browser_js(url, self._wait + """
            (async()=>{
                await until(()=>document.querySelector('#pps_barcode:not(:disabled)'));
                const originalOpen=XMLHttpRequest.prototype.open, originalSend=XMLHttpRequest.prototype.send;
                XMLHttpRequest.prototype.open=function(method,url,...rest){this.packingUrl=url;return originalOpen.call(this,method,url,...rest);};
                let dropped=false, originalUuid=null, lostResponse=null;
                XMLHttpRequest.prototype.send=function(body){
                    if(!dropped && String(body).includes('process_barcode')){
                        dropped=true;
                        originalUuid=JSON.parse(body).params.args[3];
                        // Actually process/commit on server, then simulate losing the successful response.
                        fetch(this.packingUrl,{method:'POST',headers:{'Content-Type':'application/json'},body,credentials:'same-origin'})
                          .then(response=>response.json()).then(response=>{
                              if(!response.result?.accepted) throw new Error('The lost response was not a real accepted scan');
                              lostResponse=response.result;
                              this.dispatchEvent(new Event('error'));
                          });
                        return;
                    }
                    if(String(body).includes('process_barcode') && JSON.parse(body).params.args[3]!==originalUuid) {
                        throw new Error('Retry changed the original request UUID');
                    }
                    return originalSend.call(this,body);
                };
                enterBarcode('PPS001');
                await until(()=>[...document.querySelectorAll('button')].some(b=>b.textContent.includes('Retry original') && !b.disabled));
                XMLHttpRequest.prototype.open=originalOpen; XMLHttpRequest.prototype.send=originalSend;
                [...document.querySelectorAll('button')].find(b=>b.textContent.includes('Retry original')).click();
                await until(()=>document.querySelector('.alert-success') && document.querySelector('[data-testid="packing-scan-history"] tbody tr'));
                if(!lostResponse?.accepted) throw new Error('No real accepted response was lost');
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=90)
        record.invalidate_recordset()
        self.assertEqual(record.line_ids.verified_qty, 1)
        self.assertEqual(self.env['gt.packing.scan'].search_count([('session_id', '=', record.id)]), 1)
