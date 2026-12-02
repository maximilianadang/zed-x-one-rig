"""Exercise the shell validators without ROS, cameras, or real recordings."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
INFO = """-inf option detected
Encrypted :  No
SVO Infos : SVO v 2
Image Size : [ 1920  x  1200 ]
Framerate :  15
Number of Frames :  {frames}
{serial_line}
Compression mode :  "Lossless compression (png)"
Camera model :  "Virtual ZED-X"
"""
SHIMS = r"""
set -euo pipefail
VIRTUAL_SERIAL=117941018
MACHINE=true
STATE_DIR="${TEST_RECORDING%/*}"
lock_commands() { :; }
unit_active() { return 0; }
source_ros() { :; }
clear_recording_state() { :; }
write_state() { :; }
sleep() { :; }
state_value() {
  case "$1" in
    recording.path) printf '%s' "$TEST_RECORDING" ;;
    recording.final) printf '%s' "$TEST_FINAL" ;;
  esac
}
call_stop_service() {
  if [[ "$TEST_STOP_CONFIRMED" == yes ]]; then
    printf 'success=True\n'
  else
    printf 'success=False\n'
    return 1
  fi
}
recording_diagnostic() { printf 'ACTIVE\n'; }
ZED_SVO_Editor() {
  cat "$TEST_INFO"
  return "$TEST_EDITOR_EXIT"
}
SVO="$TEST_RECORDING"
"""


def shell_function(path, name):
    source = (ROOT / 'scripts' / path).read_text()
    match = re.search(rf'^{name}\(\) \{{\n.*?^\}}', source, re.M | re.S)
    if not match:
        raise AssertionError(f'Missing shell function: {path}:{name}')
    return match.group() + '\n' + name + (' "$SVO"' if name == 'validate_svo' else '')


def validator(kind):
    if kind == 'record':
        return shell_function('zed_field_session.sh', 'record_stop')
    if kind == 'replay_session':
        return shell_function('zed_replay_session.sh', 'validate_svo')
    source = (ROOT / 'scripts/play_svo_ros2.sh').read_text()
    start = source.index('info="$(ZED_SVO_Editor -inf "$SVO" 2>&1)"')
    return source[start:source.index('\nif $CONTROLLED;', start)]


class SvoValidationTests(unittest.TestCase):
    def run_validator(self, kind, serial='116863460', frames='258', editor_exit=0,
                      stop_confirmed=True, final_exists=False, info=None):
        with tempfile.TemporaryDirectory(prefix='zed-svo-validation-') as directory:
            root = Path(directory)
            recording = root / 'capture.recording.svo2'
            final = root / 'capture.svo2'
            recording.write_bytes(b'preserved test recording')
            if final_exists:
                final.write_bytes(b'existing saved recording')
            metadata = root / 'editor-info.txt'
            metadata.write_text(info if info is not None else INFO.format(
                frames=frames, serial_line='' if serial is None else
                f'ZED Serial Number :  {serial}'))
            result = subprocess.run(
                ['bash', '-c', SHIMS + '\n' + validator(kind)],
                env={**os.environ, 'TEST_RECORDING': str(recording),
                     'TEST_FINAL': str(final), 'TEST_INFO': str(metadata),
                     'TEST_EDITOR_EXIT': str(editor_exit),
                     'TEST_STOP_CONFIRMED': 'yes' if stop_confirmed else 'no'},
                capture_output=True, text=True, timeout=10)
            return (result, recording.exists(),
                    final.read_bytes() if final.exists() else None)

    def test_serial_is_not_a_recording_or_replay_gate(self):
        # Reproduce the real capture/calibration mismatch, and ensure this is
        # not merely replaced with another serial allowlist.
        for kind in ('record', 'replay_session', 'replay_launch'):
            for serial in ('116863460', '117941018', '987654321', None):
                with self.subTest(kind=kind, serial=serial):
                    result, preserved, saved = self.run_validator(kind, serial=serial)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    if kind == 'record':
                        self.assertFalse(preserved)
                        self.assertEqual(saved, b'preserved test recording')
                        self.assertIn('FRAMES=258', result.stdout)

    def test_empty_recordings_are_still_rejected(self):
        for kind in ('record', 'replay_session', 'replay_launch'):
            with self.subTest(kind=kind):
                result, preserved, saved = self.run_validator(kind, frames='0')
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(preserved)
                self.assertIsNone(saved)

    def test_editor_failure_preserves_the_file(self):
        for kind in ('record', 'replay_session', 'replay_launch'):
            with self.subTest(kind=kind):
                result, preserved, saved = self.run_validator(kind, editor_exit=2)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(preserved)
                self.assertIsNone(saved)

    def test_native_lossless_format_checks_remain(self):
        info = INFO.format(frames='258', serial_line='')
        for before, after in (('SVO v 2', 'SVO v 1'),
                              ('1920  x  1200', '1280  x  720'),
                              ('Framerate :  15', 'Framerate :  30'),
                              ('Lossless compression (png)', 'H264')):
            with self.subTest(field=before):
                result, preserved, saved = self.run_validator(
                    'record', info=info.replace(before, after))
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(preserved)
                self.assertIsNone(saved)

    def test_unconfirmed_stop_does_not_promote_an_active_recording(self):
        result, preserved, saved = self.run_validator('record', stop_confirmed=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(preserved)
        self.assertIsNone(saved)
        self.assertIn('Finalization was not confirmed', result.stderr)

    def test_existing_saved_file_is_not_overwritten(self):
        result, preserved, saved = self.run_validator('record', final_exists=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(preserved)
        self.assertEqual(saved, b'existing saved recording')


if __name__ == '__main__':
    unittest.main()
