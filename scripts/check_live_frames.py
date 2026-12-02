"""Check real stereo/depth progress and publish a short-lived readiness heartbeat."""
import json
import os
import sys
from pathlib import Path
import time

STARTUP_SECONDS = 75
STALE_SECONDS = 10
HEARTBEAT = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'zed-field-console/live-frames.json'
TOPICS = {
    'left': '/zed/zed_node/left/color/rect/image/compressed',
    'right': '/zed/zed_node/right/color/rect/image/compressed',
    'depth': '/zed/zed_node/depth/depth_registered/compressedDepth',
}


def update_frame(progress, name, stamp, has_data, now):
    previous = progress.get(name)
    if not has_data or (previous and stamp == previous['stamp_ns']):
        return
    # The SDK can reset source timestamps during recovery. Two advancing frames
    # re-establish readiness; do not ignore the new clock until it catches up.
    count = previous['count'] + 1 if previous and stamp > previous['stamp_ns'] else 1
    progress[name] = {'stamp_ns': stamp, 'received': now, 'count': count}


def frame_health(progress, baseline, now, began, was_ready):
    fresh = all(name in progress and progress[name]['count'] >= 2 and
                now - progress[name]['received'] < STALE_SECONDS for name in TOPICS)
    calibrated = baseline is not None and abs(baseline - 0.2444108) < 0.002
    if fresh and calibrated:
        return 'ready'
    if not was_ready and now - began >= STARTUP_SECONDS:
        raise RuntimeError('Startup did not produce calibrated stereo/depth frames within 75 seconds')
    # After startup this monitor reports health only. A preview stall must not
    # kill an open camera, interrupt a recording, or prevent SDK auto-recovery.
    return 'degraded' if was_ready else 'starting'


def read_frame_status(path=HEARTBEAT, now=None):
    try:
        health = json.loads(path.read_text())
        age = (time.monotonic() if now is None else now) - health['monotonic']
        if not 0 <= age < 5:
            return 'degraded'
        if health.get('healthy') is True:
            return 'ready'
        state = health.get('state')
        return state if state in ('starting', 'degraded') else 'degraded'
    except FileNotFoundError:
        return 'starting'
    except (OSError, ValueError, KeyError, TypeError):
        return 'degraded'


def main():
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import CameraInfo, CompressedImage

    HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
    HEARTBEAT.unlink(missing_ok=True)
    rclpy.init()
    node = rclpy.create_node('zed_live_health')
    progress = {}
    baseline = None
    subscriptions = []
    began = time.monotonic()
    ready = False
    previous_state = None
    published = 0.0

    def frame(name, message):
        stamp = message.header.stamp.sec * 10**9 + message.header.stamp.nanosec
        update_frame(progress, name, stamp, bool(message.data), time.monotonic())

    def calibration(message):
        nonlocal baseline
        if message.p[0]:
            baseline = -message.p[3] / message.p[0]

    for name, topic in TOPICS.items():
        subscriptions.append(node.create_subscription(
            CompressedImage, topic, lambda message, name=name: frame(name, message),
            qos_profile_sensor_data))
    subscriptions.append(node.create_subscription(
        CameraInfo, '/zed/zed_node/right/color/rect/camera_info', calibration,
        qos_profile_sensor_data))
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
            now = time.monotonic()
            state = frame_health(progress, baseline, now, began, ready)
            if state != previous_state:
                if state == 'ready':
                    print(f'Live stereo/depth frames verified; baseline {baseline * 1000:.3f} mm', flush=True)
                    ready = True
                elif state == 'degraded':
                    print('Live frames are stale; keeping the camera session running for SDK recovery. No recording was stopped.', flush=True)
                previous_state = state
            if now - published >= 1:
                temporary = HEARTBEAT.with_suffix('.tmp')
                temporary.write_text(json.dumps({'monotonic': now, 'baseline_m': baseline,
                                                 'streams': progress, 'healthy': state == 'ready',
                                                 'state': state}))
                temporary.replace(HEARTBEAT)
                published = now
    finally:
        HEARTBEAT.unlink(missing_ok=True)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--status', action='store_true', help='Read the heartbeat only; do not start a ROS node')
    group.add_argument('--is-ready', action='store_true', help='Exit successfully only if the heartbeat reports fresh frames')
    args = parser.parse_args()
    if args.status:
        print(read_frame_status())
        raise SystemExit(0)
    if args.is_ready:
        raise SystemExit(0 if read_frame_status() == 'ready' else 1)
    try:
        main()
    except KeyboardInterrupt:
        pass
    except RuntimeError as error:
        print(f'ZED live health: {error}', file=sys.stderr)
        raise SystemExit(1)
