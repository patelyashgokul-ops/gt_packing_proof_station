from odoo.tests import HttpCase, tagged
from .common import PackingCase


@tagged('post_install','-at_install')
class TestHttpBoundaries(PackingCase, HttpCase):
    def test_rpc_rejects_forged_scan_and_state(self):
        session = self.new_session()
        self.authenticate(self.operator.login,self.operator.login)
        for model,method,args in [
            ('gt.packing.scan','create',[[{'result':'accepted','operator_id':self.manager.id}]]),
            ('gt.packing.session','write',[[session.id],{'state':'completed'}]),
            ('gt.packing.exception','create',[[{'state':'approved'}]]),
        ]:
            response=self.opener.post(self.base_url()+'/web/dataset/call_kw',json={'jsonrpc':'2.0','method':'call','id':1,'params':{'model':model,'method':method,'args':args,'kwargs':{}}})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['error']['data']['name'],'odoo.exceptions.AccessError')

    def test_private_evidence_download(self):
        session=self.new_session()
        evidence=self.evidence(session,self.parcel(session))
        raw=bytes(evidence.attachment_id.raw)
        url='/web/content/%s?download=1' % evidence.attachment_id.id
        self.authenticate(self.operator.login,self.operator.login)
        response=self.url_open(url)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.content,raw)
        self.authenticate(self.stranger.login,self.stranger.login)
        response=self.url_open(url)
        self.assertIn(response.status_code,(403,404))
        self.assertNotEqual(response.content,raw)
        self.authenticate(None,None)
        response=self.url_open(url)
        self.assertNotEqual(response.content,raw)
