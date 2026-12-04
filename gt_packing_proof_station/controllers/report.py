"""Packing reports retain authenticated native routes with private response caching."""
from odoo import http
from odoo.addons.web.controllers.report import ReportController


class PackingReportController(ReportController):
    @http.route()
    def report_routes(self, reportname, docids=None, converter=None, **data):
        response = super().report_routes(reportname, docids=docids, converter=converter, **data)
        if reportname in ('gt_packing_proof_station.shipment_evidence', 'gt_packing_proof_station.packing_review'):
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Vary'] = 'Cookie'
            response.headers['X-Content-Type-Options'] = 'nosniff'
        return response
