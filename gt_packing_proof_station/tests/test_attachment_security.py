from odoo.tests import tagged, HttpCase
from odoo.exceptions import AccessError
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3')
class TestAttachmentSecurity(ProofCase, HttpCase):
    def setUp(self):
        super().setUp()
        self.photo()
        self.attachment = self.box.evidence_ids.attachment_id

    def test_T42_T43_http_downloads(self):
        raw = bytes(self.attachment.raw)
        for suffix in ('/web/content/%s?download=1', '/web/image/ir.attachment/%s/raw',
                       '/web/image/ir.attachment/%s/raw?access_token=guessed'):
            url = suffix % self.attachment.id
            self.authenticate(self.operator.login, self.operator.login)
            self.assertEqual(self.url_open(url).status_code, 200)
            self.authenticate(self.stranger.login, self.stranger.login)
            response = self.url_open(url)
            self.assertNotEqual(response.content, raw)
            self.assertIn(response.status_code, (403, 404))
            self.authenticate(None, None)
            response = self.url_open(url)
            self.assertNotEqual(response.content, raw)

    def test_T44_cross_company_orm(self):
        self.operator.company_ids = [(4, self.company2.id)]
        attachment = self.attachment.with_user(self.operator).with_context(allowed_company_ids=self.company2.ids)
        with self.assertRaises(AccessError):
            attachment.read(['name', 'raw'])

    def test_T45_T46_T47_direct_mutation(self):
        for values in ({'name': 'fake.png'}, {'raw': b'bad'}, {'public': True}, {'res_id': 0},
                {'res_model': 'res.partner'}, {'access_token': 'public-token'}):
            with self.subTest(values=values), self.assertRaises(AccessError):
                self.attachment.with_user(self.manager).write(values)
        with self.assertRaises(AccessError):
            self.attachment.with_user(self.manager).unlink()
        with self.assertRaises(AccessError):
            self.attachment.with_user(self.manager).generate_access_token()
        with self.assertRaises(AccessError):
            self.box.evidence_ids.with_user(self.manager).write({'attachment_id': False})
