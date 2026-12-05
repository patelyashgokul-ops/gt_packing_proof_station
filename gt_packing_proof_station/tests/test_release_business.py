"""Release acceptance through public business methods, without enforcement mocks."""
import base64
import io
import uuid

from PIL import Image
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user


@tagged('post_install', '-at_install', 'phase6')
class TestReleaseBusiness(TransactionCase):
    def test_two_company_completed_shipments_and_isolation(self):
        cases = []
        for index in range(2):
            company = self.env['res.company'].create({'name': 'Release fictional company %s' % index})
            env = self.env(context={'allowed_company_ids': company.ids})
            warehouse = env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
            operator = new_test_user(env, login='p6_operator_%s' % index,
                groups='stock.group_stock_user,gt_packing_proof_station.group_operator',
                company_id=company.id, company_ids=[(6, 0, company.ids)])
            manager = new_test_user(env, login='p6_manager_%s' % index,
                groups='stock.group_stock_user,gt_packing_proof_station.group_manager,base.group_allow_export',
                company_id=company.id, company_ids=[(6, 0, company.ids)])
            station = env['gt.packing.station'].create({'name': 'Release station', 'code': 'P6',
                'company_id': company.id, 'warehouse_id': warehouse.id,
                'operation_type_ids': [(6, 0, warehouse.out_type_id.ids)],
                'authorized_user_ids': [(6, 0, (operator | manager).ids)]})
            env['gt.packing.policy'].with_user(manager).create({'name': 'Release enforced proof',
                'company_id': company.id, 'operation_type_id': warehouse.out_type_id.id,
                'active': True, 'delivery_enforcement': True, 'require_weight_check': True,
                'require_open_box_photo': True, 'weight_tolerance_mode': 'percentage',
                'weight_tolerance_percent': 5, 'allow_weight_exception_approval': True})
            product = env['product.product'].create({'name': 'Release fictional item',
                'company_id': company.id, 'barcode': uuid.uuid4().hex, 'is_storable': True, 'weight': 1})
            quant = env['stock.quant'].with_context(inventory_mode=True).create({
                'product_id': product.id, 'location_id': warehouse.lot_stock_id.id, 'inventory_quantity': 10})
            quant.action_apply_inventory()
            customer = env['res.partner'].create({'name': 'Release fictional customer'})
            order = env['sale.order'].create({'partner_id': customer.id, 'company_id': company.id,
                'warehouse_id': warehouse.id, 'order_line': [(0, 0, {'product_id': product.id,
                'product_uom_qty': 2, 'price_unit': 10})]})
            order.action_confirm()
            picking = order.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
            picking.action_assign()
            picking.move_ids.quantity = 2
            with self.assertRaises(ValidationError), self.cr.savepoint():
                picking.with_user(operator).button_validate()
            service = env['gt.packing.session'].with_user(operator)
            session = service.browse(service.start_packing(picking.id, station.id)['id'])
            session.parcel_action('create', reference='P6 parcel')
            parcel = session.parcel_ids
            for _unit in range(2):
                session.process_barcode(parcel.id, product.barcode, str(uuid.uuid4()))
            self.assertTrue(session.review_items()['ok'])
            session.record_weight(parcel.id, 1.5)
            photo = io.BytesIO()
            Image.new('RGB', (16, 16), ('blue', 'orange')[index]).save(photo, format='PNG')
            session.upload_photo(parcel.id, 'open_box', base64.b64encode(photo.getvalue()).decode(),
                'GENERATED-test-fixture.png', 'image/png', 'Synthetic test data, not a real shipment photograph')
            exception = session.exception_ids.filtered(lambda e: e.exception_type == 'weight_mismatch' and e.state == 'open')
            exception.request_review('Release fixture requests independent manager review')
            session.with_user(manager).exception_action(exception.id, 'approve',
                'Release fixture independent contents review authorizes this recorded variance', exception.input_fingerprint)
            self.assertEqual(exception.state, 'approved')
            session.complete_verification()
            self.assertEqual(session.state, 'verified')
            picking.with_user(operator).button_validate()
            self.assertEqual(picking.state, 'done')
            self.assertEqual(session.state, 'completed')
            snapshot = session.shipment_snapshot_ids
            self.assertEqual(len(snapshot), 1)
            self.assertEqual(snapshot.weight_passed, 0)
            self.assertEqual(snapshot.weight_exception, 1)
            self.assertEqual(env['stock.quant']._get_available_quantity(product, warehouse.lot_stock_id), 8)
            picking.with_user(manager).write({'carrier_tracking_ref': 'P6-TRACK-%s' % index})
            protected = [session, parcel, session.line_ids, parcel.allocation_ids, session.scan_ids,
                parcel.evidence_ids, parcel.evidence_ids.attachment_id, exception, snapshot,
                env['gt.packing.weight'].search([('session_id', '=', session.id)]),
                env['gt.packing.audit.event'].search([('session_id', '=', session.id)]),
                env['gt.packing.tracking.event'].search([('session_id', '=', session.id)])]
            self.assertTrue(all(protected))
            cases.append((company, operator, manager, snapshot, protected))
        for company, operator, manager, snapshot, protected in cases:
            other = cases[1 if company == cases[0][0] else 0]
            for records in other[4]:
                with self.subTest(model=records._name, company=company.name):
                    self.assertFalse(records.with_user(manager).with_context(allowed_company_ids=company.ids).search([
                        ('id', 'in', records.ids)]))
                    with self.assertRaises(AccessError):
                        records.with_user(manager).with_context(allowed_company_ids=company.ids).check_access('read')
            report = self.env['report.gt_packing_proof_station.shipment_evidence'].with_user(manager).with_context(allowed_company_ids=company.ids)
            report._get_report_values(snapshot.ids)
            with self.assertRaises(AccessError):
                report._get_report_values((snapshot | other[3]).ids)
            with self.assertRaises(AccessError):
                other[3].with_user(manager).export_data(['name'])
            with self.assertRaises(AccessError):
                self.env['gt.packing.dashboard'].with_user(manager).get_dashboard({'company_id': other[0].id})
        manager = cases[0][2]
        manager.company_ids = [(6, 0, (cases[0][0] | cases[1][0]).ids)]
        for company, _operator, _manager, snapshot, _protected in cases:
            snapshot.with_user(manager).with_context(allowed_company_ids=company.ids).check_access('read')
            self.env['report.gt_packing_proof_station.shipment_evidence'].with_user(manager).with_context(
                allowed_company_ids=company.ids)._get_report_values(snapshot.ids)
