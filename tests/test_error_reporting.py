"""Bounded fixture checks; never call the real SDK or system services."""
import os
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'scripts'
INVENTORY = '''S/N :  304467158
State :  "AVAILABLE"
Path :  /dev/i2c-9
ID :  0
Port :  1
Type :  "GMSL"
S/N :  306605936
State :  "AVAILABLE"
Path :  /dev/i2c-10
ID :  1
Port :  2
Type :  "GMSL"
'''


def function(file, name):
    return re.search(r'^' + re.escape(name) + r'\(\) \{.*?^\}',
                     (ROOT / file).read_text(), re.M | re.S).group()


class ReportingTests(unittest.TestCase):
    def inventory(self, output, code=0):
        script = '''LEFT_SERIAL=306605936; LEFT_CAMERA_ID=1; LEFT_PORT=2; LEFT_I2C_PATH=/dev/i2c-10
RIGHT_SERIAL=304467158; RIGHT_CAMERA_ID=0; RIGHT_PORT=1; RIGHT_I2C_PATH=/dev/i2c-9
timeout() { printf '%s\n' "$MOCK_INVENTORY"; return "$MOCK_CODE"; }
sleep() { :; }
'''
        script += function('ros2_common.sh', 'zed_ros_check_hardware_identity')
        script += '\nzed_ros_check_hardware_identity true\n'
        return subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                              timeout=3, env=dict(os.environ, MOCK_INVENTORY=output, MOCK_CODE=str(code)))

    def test_expected_cameras_pass(self):
        self.assertEqual(self.inventory(INVENTORY).returncode, 0)

    def test_missing_inventory_is_not_called_identity_mismatch(self):
        result = self.inventory('No ZED detected')
        self.assertEqual(result.returncode, 1)
        self.assertNotIn('Physical left camera identity mismatch', result.stderr)
        self.assertIn('inventory is unavailable', result.stderr)

    def test_argus_timeout_retries_once_and_fails_clearly(self):
        result = self.inventory('(Argus) Error Timeout: Cannot create camera provider')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.count('retrying inventory once'), 1)
        self.assertIn('inventory is unavailable', result.stderr)

    def test_hung_inventory_is_bounded_and_reported(self):
        result = self.inventory('', 124)
        self.assertEqual(result.returncode, 1)
        self.assertIn('did not answer within 15 seconds', result.stderr)

    def test_real_identity_mismatch_still_rejected(self):
        result = self.inventory(INVENTORY.replace('306605936', '123456789'))
        self.assertEqual(result.returncode, 1)
        self.assertIn('Physical left camera identity mismatch', result.stderr)

    def test_failed_launch_logs_can_be_scoped_to_attempt(self):
        script = 'UNIT=example.service\njournalctl() { printf "<%s>" "$@"; }\n'
        script += function('zed_field_session.sh', 'show_recent_unit_logs')
        result = subprocess.run(['bash', '-c', script + '\nshow_recent_unit_logs 40 @123456\n'],
                                capture_output=True, text=True, check=True)
        self.assertIn('<--since><@123456>', result.stdout)
        self.assertIn('<-n><40>', result.stdout)


if __name__ == '__main__':
    unittest.main()
