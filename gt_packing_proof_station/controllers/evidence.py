"""Keep standard binary routes private for packing evidence, including token queries."""
from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError
from odoo.addons.web.controllers.binary import Binary


class PackingBinary(Binary):
    def _packing_request(self, xmlid=None, model='ir.attachment', id=None, **kwargs):
        if xmlid:
            record = request.env.ref(xmlid, False)
        elif model in request.env and id:
            record = request.env[model].browse(int(id)).exists()
        else:
            return False
        protected = record and (record._name == 'gt.packing.evidence' or
            (record._name == 'ir.attachment' and record.sudo().res_model == 'gt.packing.evidence'))
        if protected:
            # Preflight outside native image placeholder handling. No token/cache bypass.
            try:
                if request.env.user._is_public():
                    raise AccessError('Authentication required')
                record.check_access('read')
            except AccessError as error:
                raise request.not_found() from error
        return protected

    def _private_response(self, response, protected):
        if protected:
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Vary'] = 'Cookie'
            response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @http.route()
    def content_common(self, **kwargs):
        protected = self._packing_request(**kwargs)
        return self._private_response(super().content_common(**kwargs), protected)

    @http.route()
    def content_image(self, **kwargs):
        protected = self._packing_request(**kwargs)
        return self._private_response(super().content_image(**kwargs), protected)
