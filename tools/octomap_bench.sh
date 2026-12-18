#!/bin/bash
# bag を再生して octomap_server の地図の更新・遅れ・CPU・大きさ・処理時間を測り、1 回ごとのフォルダ /root/ros2_ws/results/<年_月日_時分秒>_<名前>/ に書く（コンテナの中で使う）。
# 使い方：octomap_bench.sh <場所> <bag のフォルダ> <resolution [m]> [rviz（true（既定）|false）] [測る地図のトピック（既定 /octomap_full）]
#   例：octomap_bench.sh bldg10_bag /root/data/10号館通路1周/rosbag2_2026_12_01-14_50_53 0.05
#   測る地図のトピックは tools/octomap_measure.py の MAP_TYPES のどれか（そのトピックだけを購読する）。
# 通信は domain 12・SHM（nvblox が同じ bag を domain 10 で流していても混ざらないよう、octomap_bag_env の既定 10 とは分ける）。bag は先頭から PLAY_S 秒だけ 1 倍速で流し、最初の点群の WINDOW_START_S 秒後から数える。
# フォルダの中身：run_info.txt（引数・環境）、octomap.log（launch のログ。octomap_server は DEBUG）、clouds.csv・maps.csv・cpu.csv・summary.json（octomap_measure.py）

# ---------- 定数 ----------
WS=/root/ros2_ws
RESULTS_DIR=${WS}/results
MEASURE=${WS}/tools/octomap_measure.py
BAG_DOMAIN=12                                   # nvblox（domain 10）・Gazebo と test（domain 11）と混ざらない番号
BAG_PROFILE=/root/fastdds_localhost_shm.xml
BAG_TOPICS=(/velodyne_points /tf /tf_static /initial_map)
CLOCK_HZ=100                                    # ros2 bag play --clock の周期
PLAY_S=150                                      # bag を流す長さ（壁時計）[s]
WINDOW_START_S=30.0                             # 数え始め（最初の点群から）[s]（ROS のパラメータは小数）
STARTUP_S=6                                     # launch・測るノードが立ち上がるまで待つ [s]
SETTLE_S=3                                      # bag を止めてから測るノードを止めるまで待つ [s]
USAGE="Usage: octomap_bench.sh <site> <bag dir> <resolution> [rviz] [map topic]"

SITE=${1:?"$USAGE"}
BAG=${2:?"$USAGE"}
RES=${3:?"$USAGE"}
RVIZ=${4:-true}
MAP_TOPIC=${5:-/octomap_full}
[ -d "$BAG" ] || { echo "Error: no bag ${BAG}"; exit 1; }

source ${WS}/install/setup.bash
export ROS_DOMAIN_ID=$BAG_DOMAIN FASTRTPS_DEFAULT_PROFILES_FILE=$BAG_PROFILE RMW_IMPLEMENTATION=rmw_fastrtps_cpp

RUN=${RESULTS_DIR}/$(date +%Y_%m%d_%H%M%S)_${SITE}_${RES}_rviz${RVIZ}${MAP_TOPIC//\//_}
mkdir -p "$RUN"
{
  echo "site: ${SITE}"
  echo "bag: ${BAG} (${PLAY_S} s, window from ${WINDOW_START_S} s)"
  echo "resolution: ${RES}"
  echo "rviz: ${RVIZ}"
  echo "map topic: ${MAP_TOPIC}"
  echo "ROS_DOMAIN_ID: ${ROS_DOMAIN_ID}, FASTRTPS_DEFAULT_PROFILES_FILE: ${FASTRTPS_DEFAULT_PROFILES_FILE}"
} > "$RUN/run_info.txt"
echo "run folder: ${RUN}"

# launch と測るノードは、それぞれ自分のプロセスグループで動かし、最後にグループごと止める
setsid ros2 launch octomap_bringup octomap.launch.py site:="$SITE" rviz:="$RVIZ" log_level:=debug resolution:="$RES" \
  > "$RUN/octomap.log" 2>&1 &
LAUNCH_PID=$!
setsid python3 "$MEASURE" --ros-args -p use_sim_time:=true -p map_topic:="$MAP_TOPIC" -p out_dir:="$RUN" \
  -p window_start_s:="$WINDOW_START_S" -p server_log:="$RUN/octomap.log" > "$RUN/measure.log" 2>&1 &
MEASURE_PID=$!
sleep "$STARTUP_S"

timeout -s INT "$PLAY_S" ros2 bag play "$BAG" --clock "$CLOCK_HZ" --topics "${BAG_TOPICS[@]}" > "$RUN/bag_play.log" 2>&1
sleep "$SETTLE_S"

kill -INT -- -"$MEASURE_PID"
wait "$MEASURE_PID"
kill -INT -- -"$LAUNCH_PID"
sleep "$SETTLE_S"
kill -KILL -- -"$LAUNCH_PID" 2>/dev/null    # rviz2 は SIGINT で止まらないことがある
wait "$LAUNCH_PID"
python3 -c "import json,sys; s=json.load(open(sys.argv[1])); print(json.dumps({k: s[k] for k in ('maps_per_cloud','map_hz','delay_s','cpu_percent','insert_s','publish_s','map_bytes_last') if k in s}, ensure_ascii=False))" "$RUN/summary.json"
