import json
import time
from pathlib import Path
from odoo.tests import tagged
from .dashboard_common import DashboardCase


@tagged('post_install', '-at_install', 'phase5')
class TestDashboardPerformance(DashboardCase):
    def test_response_bounds_and_measurement(self):
        before = time.perf_counter()
        data = self.dashboard_data()
        elapsed = time.perf_counter()-before
        payload = json.dumps(data).encode()
        self.assertLessEqual(len(data['recent']), 10)
        self.assertLessEqual(len(data['trend']['rows']), 731)
        Path(__file__).resolve().parents[1].joinpath('.test/p5-dashboard-small.json').write_text(
            json.dumps({'seconds': elapsed, 'response_bytes': len(payload), 'fixture': 'one live session, one parcel, two required units', 'sla': False}, indent=2))

