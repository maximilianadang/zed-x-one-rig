"""Live-only supervision: end the whole session if a required process exits."""
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import EmitEvent, ExecuteProcess, IncludeLaunchDescription, RegisterEventHandler, SetLaunchConfiguration
from launch.event_handlers import OnProcessExit
from launch.events import Shutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def process_exited(event, context):
    if context.is_shutdown:
        return []
    return [EmitEvent(event=Shutdown(reason=f'Required live process exited: {event.action.name} ({event.returncode})'))]


def generate_launch_description():
    wrapper = Path(get_package_share_directory('zed_wrapper')) / 'launch/zed_camera.launch.py'
    health = Path(__file__).with_name('check_live_frames.py')
    arguments = ('camera_model', 'camera_name', 'serial_numbers', 'camera_ids',
                 'ros_params_override_path', 'publish_urdf', 'publish_tf',
                 'publish_map_tf', 'publish_imu_tf', 'enable_ipc', 'node_log_type')
    return LaunchDescription([
        # Let the SDK release GMSL/Argus resources before escalating signals.
        SetLaunchConfiguration('sigterm_timeout', '30'),
        SetLaunchConfiguration('sigkill_timeout', '15'),
        RegisterEventHandler(OnProcessExit(on_exit=process_exited)),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(str(wrapper)),
                                 launch_arguments={name: LaunchConfiguration(name)
                                                   for name in arguments}.items()),
        ExecuteProcess(cmd=['/usr/bin/python3', '-u', str(health)], output='screen'),
    ])
