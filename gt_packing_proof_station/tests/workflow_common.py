import uuid
from .common import PackingCase


class WorkflowCase(PackingCase):
    def setUp(self):
        super().setUp()
        self.policy.active = True
        self.picking.action_confirm()
        self.move.quantity = 2
        self.service = self.env['gt.packing.session'].with_user(self.operator)
        self.data = self.service.start_packing(self.picking.id, self.station.id)
        self.session = self.service.browse(self.data['id'])
        self.session.parcel_action('create', reference='Parcel 1')
        self.box = self.session.parcel_ids[0]

    def scan(self, barcode=None, **kwargs):
        return self.session.process_barcode(kwargs.pop('parcel_id', self.box.id),
            barcode if barcode is not None else self.products[0].barcode,
            kwargs.pop('request_uuid', str(uuid.uuid4())), **kwargs)

    def tracked(self, product, lot):
        # Start a separate real assigned stock delivery, leaving the standard fixture intact.
        picking = self.picking.copy({'move_ids': []})
        move = self.env['stock.move'].create({'product_id': product.id, 'product_uom_qty': 1,
            'uom_id': product.uom_id.id, 'picking_id': picking.id,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        picking.action_confirm()
        self.env['stock.move.line'].create({'move_id': move.id, 'picking_id': picking.id,
            'product_id': product.id, 'uom_id': product.uom_id.id, 'quantity': 1,
            'lot_id': lot.id, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id})
        data = self.service.start_packing(picking.id, self.station.id)
        self.session = self.service.browse(data['id'])
        self.session.parcel_action('create', reference='Tracked box')
        self.box = self.session.parcel_ids[0]
        return move
