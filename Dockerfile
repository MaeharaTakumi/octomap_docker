# syntax=docker/dockerfile:1
# OctoMap を作って RViz2 で表示するコンテナ（ROS 2 Humble。Gazebo（20261002）・自己位置推定（test）と同じ版）
# /root/ros2_ws/src に、起動用のパッケージ octomap_bringup（launch・設定・RViz）と、OpenMP にした octomap_server（パッチを当てたソース）を置いて colcon でビルドし、
# docker-compose.yml でホストの src/octomap_bringup を同じ場所に割り当てる（--symlink-install なので、ホストで直したファイルが使われる）
FROM ubuntu:22.04

ENV TZ=Asia/Tokyo
ENV DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-c"]

# ---------- ROS 2 Humble（apt リポジトリの追加は localization の Dockerfile と同じ手順） ----------
RUN apt-get update && \
    apt-get install -y \
    curl \
    gnupg \
    tzdata \
    software-properties-common && \
    ln -sf /usr/share/zoneinfo/$TZ /etc/localtime && \
    dpkg-reconfigure -f noninteractive tzdata && \
    add-apt-repository universe && \
    curl -sSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key -o /usr/share/keyrings/ros-archive-keyring.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu $(. /etc/os-release && echo $UBUNTU_CODENAME) main" > /etc/apt/sources.list.d/ros2.list && \
    apt-get update && \
    apt-get install -y \
    ros-humble-ros-base \
    ros-humble-rviz2 \
    ros-humble-octomap-server \
    ros-humble-octomap-rviz-plugins \
    ros-humble-topic-tools \
    mesa-utils && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# ---------- bashrc（localization の Dockerfile と同じ） ----------
RUN cat >> ~/.bashrc <<'EOF'
source /opt/ros/humble/setup.bash
source /root/ros2_ws/install/setup.bash
export ROS_DOMAIN_ID=11

# 通信設定。使う方だけを有効にし、新しい端末を開く（既存の端末には反映されない）
# --- 実機（LiDAR PC と LAN 越しに通信する） ---
# export FASTDDS_BUILTIN_TRANSPORTS=UDPv4
# unset RMW_IMPLEMENTATION FASTRTPS_DEFAULT_PROFILES_FILE ROS_LOCALHOST_ONLY
# --- Gazebo（同じ PC 内だけで通信し、LAN には出ない） ---
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export FASTRTPS_DEFAULT_PROFILES_FILE=/root/fastdds_localhost.xml
export ROS_LOCALHOST_ONLY=0   # 1 だと共有メモリが追加され、gazebo コンテナと通信できない
unset FASTDDS_BUILTIN_TRANSPORTS
EOF

# ---------- colcon・git（ROS のパッケージとは別の層で入れる。上の層を変えないので、ROS のパッケージは octomap_maehara:apt と同じ版のまま） ----------
RUN apt-get update && \
    apt-get install -y \
    python3-colcon-common-extensions \
    git && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# ---------- octomap_server（OpenMP で insertScan の光線の計算を並列にしたもの） ----------
# apt 版と同じ 2.3.1 のソースに patches/octomap_server_omp.patch を当てて、/root/ros2_ws でビルドする。
# install/setup.bash を読むとこちらが使われる（apt 版は /opt/ros/humble に残る。比べ方は tools/octomap_bench.sh）
ARG OCTOMAP_MAPPING_TAG=2.3.1
ARG OCTOMAP_SERVER_BUILD_TYPE=RelWithDebInfo
COPY patches/octomap_server_omp.patch /tmp/octomap_server_omp.patch
RUN git clone --depth 1 -b ${OCTOMAP_MAPPING_TAG} https://github.com/OctoMap/octomap_mapping.git /root/ros2_ws/src/octomap_mapping && \
    git -C /root/ros2_ws/src/octomap_mapping apply /tmp/octomap_server_omp.patch && \
    cd /root/ros2_ws && \
    source /opt/ros/humble/setup.bash && \
    colcon build --packages-select octomap_server --cmake-args -DCMAKE_BUILD_TYPE=${OCTOMAP_SERVER_BUILD_TYPE}

# ---------- 起動用のパッケージ（ros2 launch octomap_bringup octomap.launch.py） ----------
COPY src/octomap_bringup /root/ros2_ws/src/octomap_bringup
RUN cd /root/ros2_ws && \
    source /opt/ros/humble/setup.bash && \
    colcon build --symlink-install --packages-select octomap_bringup

COPY src/aliases.txt /root/.bash_aliases
COPY src/fastdds_localhost.xml /root/fastdds_localhost.xml
# bag を再生するとき用（共有メモリも使う。nvblox の src/ から複製、内容は変えない。dev_log.md の 7）
COPY src/fastdds_localhost_shm.xml /root/fastdds_localhost_shm.xml
# この README（コマンドの一覧など）をコンテナの中でも読めるようにする
COPY README.md /root/ros2_ws/README.md
