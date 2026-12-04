import base64
import io
from PIL import Image
from .workflow_common import WorkflowCase
from ..models.workflow import update


class ProofCase(WorkflowCase):
    def setUp(self):
        super().setUp()
        # Existing session configuration is immutable; fixtures explicitly install its snapshot.
        self.policy.write({'require_weight_check': True, 'weight_tolerance_mode': 'percentage',
            'weight_tolerance_percent': 5, 'default_packaging_weight_kg': 0.2,
            'allow_manual_tare_override': True})
        update(self.session, {'policy_snapshot': self.policy._snapshot()})
        update(self.box, {'tare_initialized': False})
        self.session._initialize_tare(self.box)
        self.scan()
        self.scan()
        self.assertTrue(self.session.review_items()['ok'])

    def measure(self, value=2.2, unit='kg', reason=''):
        return self.session.record_weight(self.box.id, value, unit, reason)

    def photo(self, category='open_box', color='red', **kw):
        raw = self.image(color=color)
        return self.session.upload_photo(self.box.id, category, base64.b64encode(raw).decode(),
            'sample-fixture.png', 'image/png', **kw)

    @staticmethod
    def image(color='red', fmt='PNG', size=(8, 8)):
        buffer = io.BytesIO()
        Image.new('RGB', size, color).save(buffer, format=fmt)
        return buffer.getvalue()

    def configure(self, **values):
        self.policy.write(values)
        update(self.session, {'policy_snapshot': self.policy._snapshot()})

    def exception(self, code):
        self.session.evaluate_readiness()
        return self.session.exception_ids.filtered(lambda e: e.exception_type == code and e.state not in ('resolved', 'superseded'))
