import base64
import uuid
from odoo.tests import HttpCase, tagged
from .common import PackingCase
from .test_station_ui import TestStationUi
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3_browser')
class TestProofStationUi(PackingCase, HttpCase):
    _wait = TestStationUi._wait

    def fixture(self, mismatch=False):
        self.policy.write({'active': True, 'require_weight_check': True,
            'weight_tolerance_mode': 'percentage', 'weight_tolerance_percent': 5,
            'require_open_box_photo': True, 'allow_weight_exception_approval': True})
        record, url = TestStationUi._station_fixture(self)
        for i in range(2):
            record.process_barcode(record.parcel_ids.id, 'PPS001', str(uuid.uuid4()))
        self.assertTrue(record.review_items()['ok'])
        if mismatch:
            record.record_weight(record.parcel_ids.id, 1)
        return record, url

    def test_T78_browser_photo_upload(self):
        record, url = self.fixture()
        encoded = base64.b64encode(ProofCase.image()).decode()
        self.browser_js(url, self._wait + """
            (async()=>{
                await until(()=>document.querySelector('#pps_photo'));
                const bytes=Uint8Array.from(atob('%s'), c=>c.charCodeAt(0));
                const dt=new DataTransfer(); dt.items.add(new File([bytes],'sample-fixture.png',{type:'image/png'}));
                const input=document.querySelector('#pps_photo'); input.files=dt.files;
                input.dispatchEvent(new Event('change',{bubbles:true}));
                const panel=document.querySelector('[data-testid="packing-photos"]');
                const button=()=>[...panel.querySelectorAll('button')].find(b=>b.textContent.includes('Upload photograph'));
                await until(()=>button() && !button().disabled && panel.querySelector('img[alt="Selected photograph preview"]'));
                button().click();
                await until(()=>panel.querySelector('a[aria-label="Preview photograph"]'));
                if(!panel.textContent.includes('Uploaded')) throw new Error('Uploaded state missing');
                console.log('test successful');
            })();
        """ % encoded, login=self.operator.login, timeout=100)
        self.assertEqual(len(record.parcel_ids.evidence_ids), 1)

    def test_T79_browser_weight_measurement(self):
        record, url = self.fixture()
        self.browser_js(url, self._wait + """
            (async()=>{
                await until(()=>document.querySelector('#pps_weight'));
                const input=document.querySelector('#pps_weight');
                input.value='2'; input.dispatchEvent(new Event('input',{bubbles:true}));
                input.form.requestSubmit();
                await until(()=>document.querySelector('[data-testid="packing-weight"]').textContent.includes('Passed'));
                console.log('test successful');
            })();
        """, login=self.operator.login, timeout=100)
        self.assertEqual(record.parcel_ids.current_weight_id.outcome, 'passed')

    def test_T80_manager_review_workspace(self):
        record, url = self.fixture(mismatch=True)
        exception = record.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch')
        action = self.env.ref('gt_packing_proof_station.action_exception').id
        review_url = '/odoo/action-%s/%s' % (action, exception.id)
        self.browser_js(review_url, self._wait + """
            (async()=>{
                await until(()=>document.querySelector('button[name="action_review"]'));
                document.querySelector('button[name="action_review"]').click();
                await until(()=>document.querySelector('.modal [name="decision"] .o_select_menu_toggler'));
                document.querySelector('.modal [name="decision"] .o_select_menu_toggler').click();
                const approvalOption=()=>[...document.querySelectorAll('[role="menuitem"]')]
                    .find(option=>option.textContent.trim()==='Approve specific exception');
                await until(()=>approvalOption());
                approvalOption().click();
                await new Promise(resolve=>setTimeout(resolve,100));
                const reason=document.querySelector('.modal textarea');
                reason.focus();
                reason.value='Independent manager confirms contents and permits variance';
                reason.dispatchEvent(new Event('input',{bubbles:true}));
                reason.dispatchEvent(new Event('change',{bubbles:true}));
                reason.blur();
                await new Promise(resolve=>setTimeout(resolve,100));
                document.querySelector('.modal button[name="action_apply"]').click();
                try {
                    await until(()=>!document.querySelector('.modal'));
                } catch(error) {
                    const fields=[...document.querySelectorAll('.modal .o_field_widget')].map(field=>({
                        name:field.getAttribute('name'),classes:field.className,
                        value:field.querySelector('input,textarea,select')?.value}));
                    throw new Error(error.message + ' Wizard fields: ' + JSON.stringify(fields) +
                        ' Dialogs: ' + [...document.querySelectorAll('.modal')].map(node=>node.textContent).join(' | '));
                }
                await until(()=>document.querySelector('.o_form_view').textContent.includes('Approved'));
                console.log('test successful');
            })();
        """, login=self.manager.login, timeout=100)
        exception.invalidate_recordset()
        self.assertEqual(exception.state, 'approved')
