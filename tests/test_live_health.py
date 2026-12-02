"""Health policy regressions; no ROS, cameras, or services are started."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('health', Path(__file__).resolve().parents[1] / 'scripts/check_live_frames.py')
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)


class LiveHealthTests(unittest.TestCase):
    def progress(self, now=1, stamp=100):
        progress = {}
        for name in health.TOPICS:
            health.update_frame(progress, name, stamp, True, now)
            health.update_frame(progress, name, stamp + 1, True, now + .1)
        return progress

    def test_startup_requires_two_real_frames_for_every_stream(self):
        progress = self.progress()
        self.assertEqual(health.frame_health(progress, .2444108, 2, 0, False), 'ready')
        del progress['right']
        self.assertEqual(health.frame_health(progress, .2444108, 2, 0, False), 'starting')

    def test_temporary_or_long_stall_never_terminates_open_session(self):
        progress = self.progress()
        for now in (12, 75, 3600):
            with self.subTest(now=now):
                self.assertEqual(health.frame_health(progress, .2444108, now, 0, True), 'degraded')

    def test_stalled_session_recovers_without_restart(self):
        progress = self.progress()
        self.assertEqual(health.frame_health(progress, .2444108, 20, 0, True), 'degraded')
        for name in health.TOPICS:
            health.update_frame(progress, name, 200, True, 21)
        self.assertEqual(health.frame_health(progress, .2444108, 21, 0, True), 'ready')

    def test_sdk_timestamp_reset_recovers_after_two_new_frames(self):
        progress = self.progress(stamp=100000)
        for name in health.TOPICS:
            health.update_frame(progress, name, 1, True, 20)
        self.assertEqual(health.frame_health(progress, .2444108, 20, 0, True), 'degraded')
        for name in health.TOPICS:
            health.update_frame(progress, name, 2, True, 21)
        self.assertEqual(health.frame_health(progress, .2444108, 21, 0, True), 'ready')

    def test_duplicates_and_empty_messages_do_not_fake_freshness(self):
        progress = self.progress()
        for name in health.TOPICS:
            health.update_frame(progress, name, 101, True, 20)
            health.update_frame(progress, name, 102, False, 20)
        self.assertEqual(health.frame_health(progress, .2444108, 20, 0, True), 'degraded')

    def test_initial_failure_is_bounded_and_wrong_calibration_is_not_ready(self):
        progress = self.progress(now=74)
        with self.assertRaises(RuntimeError):
            health.frame_health({}, .2444108, 75, 0, False)
        with self.assertRaises(RuntimeError):
            health.frame_health(progress, .851, 75, 0, False)

    def test_status_checks_freshness_and_explicit_health_not_just_process(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'heartbeat.json'
            self.assertEqual(health.read_frame_status(path, now=10), 'starting')
            for payload, expected in [
                ({'monotonic': 9, 'healthy': True, 'state': 'ready'}, 'ready'),
                ({'monotonic': 9, 'healthy': False, 'state': 'degraded'}, 'degraded'),
                ({'monotonic': 9, 'healthy': False, 'state': 'ready'}, 'degraded'),
                ({'monotonic': 1, 'healthy': True, 'state': 'ready'}, 'degraded'),
                ({'monotonic': 11, 'healthy': True, 'state': 'ready'}, 'degraded'),
                ({'monotonic': 9}, 'degraded'),
            ]:
                path.write_text(json.dumps(payload))
                self.assertEqual(health.read_frame_status(path, now=10), expected)


if __name__ == '__main__':
    unittest.main()
