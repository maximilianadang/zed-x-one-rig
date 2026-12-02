"""Apply the rig's narrow, idempotent compatibility fix to the pinned wrapper."""
from pathlib import Path
import sys

path = Path(sys.argv[1]) / 'zed_components/src/zed_camera/src/zed_camera_component_main.cpp'
text = path.read_text()
anchor = '    mConnStatus = mZed->open(mInitParams);\n\n'
fix = '''    // The SDK can return this warning after successfully opening the camera.
    // Retrying open() on that open instance produces INVALID_FUNCTION_CALL.
    // Retain the warning in logs, but let acquisition prove frame health.
    if (mConnStatus == sl::ERROR_CODE::POTENTIAL_CALIBRATION_ISSUE && mZed->isOpened()) {
      RCLCPP_WARN(
        get_logger(),
        "SDK reports POTENTIAL_CALIBRATION_ISSUE with camera open; continuing with the selected calibration. Verify depth accuracy.");
      mConnStatus = sl::ERROR_CODE::SUCCESS;
    }

'''
if anchor + fix in text:
    print('Wrapper open-warning fix already applied')
elif text.count(anchor) == 1 and fix not in text:
    path.write_text(text.replace(anchor, anchor + fix, 1))
    print('Applied wrapper open-warning fix')
else:
    raise SystemExit('Unrecognized wrapper source; refusing to patch')

# Keep live SDK exposure telemetry when rebuilding the pinned wrapper.
text = path.read_text()
anchor = "  stat.addf(\"Uptime\", \"%s\", sl_tools::seconds2str(mUptimer.toc()).c_str());\n"
fix = "\n  // Read actual SDK controls, including when auto-exposure is enabled.\n  // Do not disturb acquisition or report live values for recorded playback.\n  if (!mSvoMode && !mSimMode) {\n    {\n      int value = 0;\n      if (mZed->getCameraSettings(sl::VIDEO_SETTINGS::EXPOSURE_TIME, value) == sl::ERROR_CODE::SUCCESS && value > 0) {\n        stat.add(\"Exposure time (us)\", value);\n      }\n      if (mZed->getCameraSettings(sl::VIDEO_SETTINGS::ANALOG_GAIN, value) == sl::ERROR_CODE::SUCCESS && value > 0) {\n        stat.add(\"Analog gain (mDB)\", value);\n      }\n      if (mZed->getCameraSettings(sl::VIDEO_SETTINGS::DIGITAL_GAIN, value) == sl::ERROR_CODE::SUCCESS && value > 0) {\n        stat.add(\"Digital gain\", value);\n      }\n    }\n  }\n"
if anchor + fix not in text:
    if text.count(anchor) != 1 or fix in text:
        raise SystemExit('Unrecognized diagnostics source; refusing to patch')
    path.write_text(text.replace(anchor, anchor + fix, 1))
print('Wrapper live exposure telemetry applied')
