#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# The camera publisher crosses a 1500-byte field LAN. Select the sender profile
# before ros2_common assigns its general workstation/loopback default.
export CYCLONEDDS_URI="${CYCLONEDDS_URI:-file://$ROOT/config/ros2/cyclonedds-jetson.xml}"
# shellcheck disable=SC1091
source "$ROOT/scripts/ros2_common.sh"

DRY_RUN=false
PROFILE="$ZED_ROS_PROFILE"

usage() {
  cat <<EOF
Publish this calibrated dual ZED X One rig over ROS 2.

Copy/paste field launch:
  $ROOT/scripts/start_ros2_virtual_stereo.sh

Copy/paste sky-heavy outdoor launch:
  $ROOT/scripts/start_ros2_virtual_stereo.sh --profile $ROOT/config/ros2/outdoor.yaml

On the remote Ubuntu 22.04 workstation:
  $ROOT/scripts/start_ros2_rviz.sh

Options:
  --profile PATH  ROS parameter override (default: $PROFILE)
  --dry-run       Validate and print the exact command without opening cameras
  -h, --help      Show this help

Native processing is HD1200 at 15 FPS with NEURAL depth. The field profile
publishes 960x600 image/depth at 5 FPS and a reduced point cloud at 2 FPS.
This foreground process owns both cameras. Press Ctrl+C and wait for shutdown.
EOF
}

while (($#)); do
  case "$1" in
    --profile) PROFILE="$2"; shift ;;
    --dry-run) DRY_RUN=true ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

[[ -r "$PROFILE" ]] || { echo "Missing ROS profile: $PROFILE" >&2; exit 1; }
[[ "$VIRTUAL_INPUT_MODE" == camera_ids ]] || {
  echo "Unsupported virtual input mode in config/rig.env: $VIRTUAL_INPUT_MODE" >&2
  exit 1
}
zed_ros_check_calibration
zed_ros_source_environment
zed_ros_require_no_owner

# Camera-ID input may resolve to an older SDK virtual serial. Explicitly load
# the reviewed OpenCV calibration for live capture rather than trusting that
# serial's settings file. Keep replay profiles unchanged (SVO embeds calibration).
LIVE_CALIBRATION="$ROOT/calibration/active/zed_calibration_${VIRTUAL_SERIAL}.yml"
expected_calibration=937aef4a4b8735a582a624539faa7211d95cb98710ea5c9ac9467493352e69f0
[[ -r "$LIVE_CALIBRATION" ]] || { echo "Missing live calibration: $LIVE_CALIBRATION" >&2; exit 1; }
[[ "$(sha256sum "$LIVE_CALIBRATION" | awk '{print $1}')" == "$expected_calibration" ]] || {
  echo "Live OpenCV calibration checksum mismatch: $LIVE_CALIBRATION" >&2
  exit 1
}
live_state="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/zed-live-calibration"
mkdir -p "$live_state"
chmod 0700 "$live_state"
LIVE_PROFILE="$live_state/profile.yaml"
python3 - "$PROFILE" "$LIVE_CALIBRATION" "$LIVE_PROFILE" <<'PY'
import os
import sys
import yaml
source, calibration, destination = sys.argv[1:]
with open(source) as handle:
    profile = yaml.safe_load(handle)
general = profile['/**']['ros__parameters'].setdefault('general', {})
general['optional_opencv_calibration_file'] = calibration
temporary = destination + '.tmp'
with open(temporary, 'w') as handle:
    yaml.safe_dump(profile, handle, sort_keys=False)
os.replace(temporary, destination)
PY

command=(
  ros2 launch "$ROOT/scripts/zed_live.launch.py"
  camera_model:=virtual
  camera_name:=zed
  "serial_numbers:=[]"
  "camera_ids:=[$LEFT_CAMERA_ID,$RIGHT_CAMERA_ID]"
  "ros_params_override_path:=$LIVE_PROFILE"
  publish_urdf:=true
  publish_tf:=false
  publish_map_tf:=false
  publish_imu_tf:=false
  enable_ipc:=true
  node_log_type:=both
)

if $DRY_RUN; then
  echo "Validated ROS 2 live command:"
  printf ' %q' "${command[@]}"
  echo
  zed_ros_print_network_environment
  exit 0
fi

zed_ros_check_hardware_identity true

echo "Starting ROS 2 calibrated virtual stereo"
echo "  Left:        $LEFT_SERIAL (ID $LEFT_CAMERA_ID, port $LEFT_PORT)"
echo "  Right:       $RIGHT_SERIAL (ID $RIGHT_CAMERA_ID, port $RIGHT_PORT)"
echo "  Virtual:     $VIRTUAL_SERIAL"
echo "  Native:      ${WIDTH}x${HEIGHT} @ ${FPS} FPS"
echo "  Depth:       NEURAL"
echo "  Profile:     $PROFILE"
echo "  Calibration: $LIVE_CALIBRATION"
echo "  ROS domain:  $ROS_DOMAIN_ID"
echo "  Middleware:  $RMW_IMPLEMENTATION"
echo
echo "Press Ctrl+C and wait for ROS shutdown before recording or opening another tool."

exec "${command[@]}"
