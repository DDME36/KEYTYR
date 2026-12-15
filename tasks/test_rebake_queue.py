"""Queue clock integration with the on-disk worker heartbeat, no GPU required."""
from pathlib import Path
import json
import runpy
import tempfile
import unittest
from unittest.mock import patch


class BuildQueueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / 'handoff-bundle' / 'serve-viewer.py'
        cls.api = runpy.run_path(str(path))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.status = Path(folder.name) / 'worker.status.json'
        self.jobs = self.api['REBAKE_JOBS']
        self.jobs[:] = [
            dict(id='a', status='running', statusPath=str(self.status), startedAt=100, etaSec=821),
            dict(id='b', status='queued', estimatedTotalSec=60),
        ]
        self.addCleanup(self.jobs.clear)
        self.write(etaSec=511)

    def write(self, **fields):
        payload = dict(stepIndex=2, pct=82, updatedAt=346, elapsedSec=246, **fields)
        self.status.write_text(json.dumps(payload), encoding='utf-8')

    def snapshot(self, now):
        with patch('time.time', return_value=now):
            return self.api['_queue_payload_locked']()

    def test_count_down_from_worker_sample(self):
        q = self.snapshot(348)
        self.assertEqual(q['jobs'][0]['elapsedSec'], 248)
        self.assertEqual(q['jobs'][0]['etaSec'], 509)
        self.assertEqual(q['totalEtaSec'], 569)
        self.assertFalse(q['jobs'][0]['stale'])
        self.assertEqual(self.snapshot(349)['totalEtaSec'], 568)

    def test_stop_guessing_when_the_worker_stops_reporting(self):
        q = self.snapshot(358)
        self.assertTrue(q['jobs'][0]['stale'])
        self.assertIsNone(q['jobs'][0]['etaSec'])
        self.assertIsNone(q['totalEtaSec'])
        self.status.write_text(json.dumps(dict(updatedAt=359, stepIndex=3, etaSec=481)), encoding='utf-8')
        q = self.snapshot(360)
        self.assertFalse(q['jobs'][0]['stale'])
        self.assertEqual(q['totalEtaSec'], 540)

    def test_no_fallback_to_original_estimate_after_overrun(self):
        for eta in (0, 1, None):
            self.write(etaSec=eta)
            q = self.snapshot(348)
            self.assertIsNone(q['jobs'][0]['etaSec'])
            self.assertIsNone(q['totalEtaSec'])
            self.assertEqual(q['jobs'][0]['status'], 'running')

    def test_queued_or_finished_jobs_dont_count_down(self):
        for terminal in ('cancelled', 'error', 'done'):
            self.jobs[0]['status'] = terminal
            self.assertEqual(self.snapshot(600)['totalEtaSec'], 60)
            self.assertEqual(self.snapshot(700)['totalEtaSec'], 60)

    def test_startup_grace_before_first_heartbeat(self):
        self.status.unlink()
        self.assertFalse(self.snapshot(120)['jobs'][0]['stale'])
        self.assertTrue(self.snapshot(130)['jobs'][0]['stale'])

    def test_static_path_and_origin_guards(self):
        from types import SimpleNamespace
        handler_cls = self.api['ViewerHandler']
        self.assertTrue(handler_cls._is_blocked_static_path('/.git/config'))
        self.assertTrue(handler_cls._is_blocked_static_path('/%2evenv-gpu/pyvenv.cfg'))
        self.assertTrue(handler_cls._is_blocked_static_path('/.claude/launch.json'))
        self.assertFalse(handler_cls._is_blocked_static_path('/handoff-bundle/hand-solver/studio-app.html'))

        def make(headers):
            h = handler_cls.__new__(handler_cls)
            h.server = SimpleNamespace(server_address=('127.0.0.1', 8000))
            h.headers = headers
            return h

        self.assertTrue(make({'Host': '127.0.0.1:8000', 'Origin': 'http://127.0.0.1:8000', 'Sec-Fetch-Site': 'same-origin'})._is_same_origin())
        self.assertTrue(make({'Host': 'localhost:8000'})._is_same_origin())
        self.assertFalse(make({'Host': '127.0.0.1:8000', 'Origin': 'https://evil.example'})._is_same_origin())
        self.assertFalse(make({'Host': '127.0.0.1:8000', 'Origin': 'null'})._is_same_origin())
        self.assertFalse(make({'Host': '127.0.0.1:8000', 'Sec-Fetch-Site': 'cross-site'})._is_same_origin())
        self.assertFalse(make({'Host': 'evil.example:8000'})._is_same_origin())

    def test_worker_survives_popen_failure(self):
        import threading
        import time
        cond = self.api['REBAKE_COND']
        worker = self.api['_rebake_queue_worker']
        with cond:
            self.jobs[:] = [
                dict(id='bad', status='queued', cmd=['missing-exe'], statusPath=str(self.status)),
                dict(id='ok', status='queued', cmd=['missing-exe-2'], statusPath=str(self.status)),
            ]
        with patch('subprocess.Popen', side_effect=OSError('spawn failed')):
            t = threading.Thread(target=worker, daemon=True)
            t.start()
            deadline = time.monotonic() + 2.0
            with cond:
                while any(j['status'] == 'queued' for j in self.jobs) and time.monotonic() < deadline:
                    cond.wait(timeout=0.05)
                statuses = [j['status'] for j in self.jobs]
                errors = [j.get('error', '') for j in self.jobs]
            self.assertTrue(t.is_alive())
            self.assertEqual(statuses, ['error', 'error'])
            self.assertTrue(all('spawn failed' in e for e in errors))


if __name__ == '__main__':
    unittest.main()
