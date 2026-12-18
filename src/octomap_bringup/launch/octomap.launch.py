"""走行しながら OctoMap を作って表示する（octomap_server と rviz2）。

起動：ros2 launch octomap_bringup octomap.launch.py site:=gazebo rviz:=true（log_level・throttle は省略可）
  site ：場所。共通の config/octomap.yaml に config/sites/<site>.yaml を重ねて、各ノードに渡す（既定 gazebo）
  rviz ：rviz2 を起動するか（既定 true）
  log_level ：octomap_server のロガーのレベル（既定 info。debug で点群の挿入・地図の配信にかかった時間を出す）
  throttle ：点群を topic_tools の throttle で間引いてから octomap_server に渡すか（既定 false。レートは yaml の cloud_throttle）
  resolution ：octomap_server のボクセルの大きさ [m]（既定 ""。空なら yaml の値。比べるときに yaml を直さずに変える）
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

# ---------- 定数 ----------
PKG = 'octomap_bringup'                                    # このパッケージ（launch・config・rviz を share に入れる）
SHARE_DIR = get_package_share_directory(PKG)
CONFIG_DIR = os.path.join(SHARE_DIR, 'config')
COMMON_PARAMS = os.path.join(CONFIG_DIR, 'octomap.yaml')  # 共通の設定（octomap_server・rviz2・cloud_throttle の節）
SITE_DIR = os.path.join(CONFIG_DIR, 'sites')               # 場所ごとの差分（<site>.yaml。共通の後に重ねて上書きする）
RVIZ_CONFIG = os.path.join(SHARE_DIR, 'rviz', 'octomap.rviz')
DEFAULT_SITE = 'gazebo'                                    # 場所の既定
DEFAULT_RVIZ = 'true'                                      # rviz2 を起動するかの既定
DEFAULT_LOG_LEVEL = 'info'                                 # octomap_server のロガーのレベルの既定
DEFAULT_THROTTLE = 'false'                                 # 点群を間引くかの既定
DEFAULT_RESOLUTION = ''                                    # 空なら yaml の resolution を使う
CLOUD_TOPIC = '/velodyne_points'                           # octomap_server の cloud_in の付け替え先
THROTTLED_TOPIC = '/velodyne_points_throttle'              # 間引いた点群（throttle:=true のとき cloud_in をこちらにする）
OCTOMAP_PKG = 'octomap_server'
OCTOMAP_EXEC = 'octomap_server_node'
OCTOMAP_NODE = 'octomap_server'                            # yaml の節の名前と同じにする
RVIZ_NODE = 'rviz2'                                        # 同上
THROTTLE_NODE = 'cloud_throttle'                           # 同上
THROTTLE_TYPE = 'messages'                                 # 間引き方（メッセージの数。throttle の実行ファイルは最初の引数で受け取る）


def launch_nodes(context):
    """launch 引数の値から起動するノードを作る。入力：context（launch 引数 site・rviz・log_level・throttle・resolution の値）。
    出力：octomap_server と（rviz:=true なら）rviz2、（throttle:=true なら）点群の throttle の Node のリスト。"""
    site, rviz, log_level, throttle, resolution = (
        LaunchConfiguration(name).perform(context) for name in ('site', 'rviz', 'log_level', 'throttle', 'resolution'))
    # 共通の後に場所の yaml を渡す（後のファイルの値が前の値を上書きする）
    params = [COMMON_PARAMS, os.path.join(SITE_DIR, f'{site}.yaml')]
    # resolution:= を与えたときだけ、octomap_server の resolution をさらに上書きする
    server_params = params + [{'resolution': float(resolution)}] if resolution else params
    nodes = [
        Node(package=OCTOMAP_PKG, executable=OCTOMAP_EXEC, name=OCTOMAP_NODE, parameters=server_params,
             remappings=[('cloud_in', THROTTLED_TOPIC if throttle == 'true' else CLOUD_TOPIC)], output='screen',
             arguments=['--ros-args', '--log-level', f'{OCTOMAP_NODE}:={log_level}']),
    ]
    if throttle == 'true':
        nodes.append(Node(package='topic_tools', executable='throttle', name=THROTTLE_NODE, arguments=[THROTTLE_TYPE],
                          parameters=[*params, {'throttle_type': THROTTLE_TYPE, 'input_topic': CLOUD_TOPIC,
                                                'output_topic': THROTTLED_TOPIC}], output='screen'))
    if rviz == 'true':
        nodes.append(Node(package='rviz2', executable='rviz2', name=RVIZ_NODE,
                          arguments=['-d', RVIZ_CONFIG], parameters=params, output='screen'))
    return nodes


def generate_launch_description():
    """launch の記述を返す。入力：なし（launch 引数は launch_nodes が読む）。出力：引数の宣言と launch_nodes の LaunchDescription。"""
    return LaunchDescription([
        DeclareLaunchArgument('site', default_value=DEFAULT_SITE,
                              description='場所の名前（config/sites/<site>.yaml を共通の設定に重ねる）'),
        DeclareLaunchArgument('rviz', default_value=DEFAULT_RVIZ,
                              description='rviz2 を起動するか'),
        DeclareLaunchArgument('log_level', default_value=DEFAULT_LOG_LEVEL,
                              description='octomap_server のロガーのレベル（debug で処理時間を出す）'),
        DeclareLaunchArgument('throttle', default_value=DEFAULT_THROTTLE,
                              description='点群を間引いてから octomap_server に渡すか（レートは yaml の cloud_throttle）'),
        DeclareLaunchArgument('resolution', default_value=DEFAULT_RESOLUTION,
                              description='octomap_server のボクセルの大きさ [m]（空なら yaml の値）'),
        OpaqueFunction(function=launch_nodes),
    ])
