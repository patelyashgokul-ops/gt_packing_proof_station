from odoo.tests import tagged, HttpCase
from odoo.exceptions import AccessError
from .proof_common import ProofCase


@tagged('post_install', '-at_install', 'phase3')
class TestAttachmentSecurity(ProofCase, HttpCase):
    def setUp(self):
        super().setUp()
        self.photo()
        self.attachment = self.box.evidence_ids.attachment_id
        # HttpCase reserves `session` for its HTTP cookie session, unlike WorkflowCase.
        self.packing_session = self.session
        self.session = None

    def test_T42_T43_http_downloads(self):
        raw = bytes(self.attachment.raw)
        for suffix in ('/web/content/%s?download=1', '/web/image/ir.attachment/%s/raw',
                       '/web/image/ir.attachment/%s/raw?access_token=guessed'):
            url = suffix % self.attachment.id
            self.authenticate(self.operator.login, self.operator.login)
            authorized = self.url_open(url)
            self.assertEqual(authorized.status_code, 200)
            self.assertEqual(authorized.content, raw)
            self.assertEqual(authorized.headers.get('Cache-Control'), 'private, no-store')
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
        with self.assertRaises(AccessError):
            self.packing_session.with_user(self.operator).with_context(allowed_company_ids=self.company2.ids).record_weight(self.box.id, 2)
        with self.assertRaises(AccessError):
            self.packing_session.with_user(self.operator).with_context(allowed_company_ids=self.company2.ids).upload_photo(
                self.box.id, 'shipping_label', '', 'cross-company.png', 'image/png')

    def test_private_thumbnail_routes(self):
        evidence = self.box.evidence_ids
        self.authenticate(self.operator.login, self.operator.login)
        url = '/web/image/gt.packing.evidence/%s/thumbnail' % evidence.id
        self.assertEqual(self.url_open(url).status_code, 200)
        self.authenticate(self.stranger.login, self.stranger.login)
        self.assertIn(self.url_open(url).status_code, (403, 404))

    def test_cross_company_http_download(self):
        from odoo.tests.common import new_test_user
        outsider = new_test_user(self.env, login='p3_other_company',
            groups='stock.group_stock_user,gt_packing_proof_station.group_manager',
            company_id=self.company2.id, company_ids=[(6, 0, self.company2.ids)])
        self.authenticate(outsider.login, outsider.login)
        response = self.url_open('/web/content/%s?download=1' % self.attachment.id)
        self.assertIn(response.status_code, (403, 404))
        self.assertNotEqual(response.content, bytes(self.attachment.raw))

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
