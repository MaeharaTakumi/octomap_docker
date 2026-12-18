#!/usr/bin/env python3
"""bag を再生している間の octomap_server の地図の更新・遅れ・CPU・メッセージの大きさを測る（コンテナの中で tools/octomap_bench.sh が起動する）。

点群と地図は raw（直列化したまま）で受け、先頭の header.stamp だけを読む（20 MB の地図を Python の型に直さないため）。
終わるとき（SIGINT）に out_dir へ次を書く：
  clouds.csv … 点群ごとの stamp と、受けたときの sim time
  maps.csv   … 地図ごとの stamp・受けたときの sim time・遅れ（sim time − stamp）・大きさ [byte]
  cpu.csv    … 1 s（壁時計）ごとの sim time・壁時計・プロセスごとの CPU [%]（1 コア = 100 %）・PC 全体の CPU [%]（全コア = 100 % × コアの数。他の作業の重さを見る）
  summary.json … 窓（最初の点群の stamp + window_start_s 〜 最後の点群）の集計（dev_log 3 と同じ指標と、ログの処理時間）
"""
import csv
import json
import os
import re
import struct
import time

import numpy as np
import rclpy
from nav_msgs.msg import OccupancyGrid
from octomap_msgs.msg import Octomap
from rclpy.clock import Clock, ClockType
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import PointCloud2

# ---------- 定数 ----------
NODE_NAME = 'octomap_measure'
MAP_TYPES = {                                  # 測る地図のトピックと型（どれも先頭が std_msgs/Header）
    '/octomap_full': Octomap,
    '/octomap_binary': Octomap,
    '/projected_map': OccupancyGrid,
    '/octomap_point_cloud_centers': PointCloud2,
}
DEFAULT_PARAMS = {
    'map_topic': '/octomap_full',
    'cloud_topic': '/velodyne_points',
    'out_dir': '/tmp/octomap_measure',
    'window_start_s': 30.0,                    # 最初の点群から何 s 後から数えるか（bag の最初の約 19 s は TF が遅れて記録されている。nvblox の dev_log 15）
    'server_log': '',                          # octomap_server のログ（log_level:=debug）。空なら処理時間は読まない
    'procs': ['octomap_server_node', 'rviz2'],  # CPU を測るプロセス（/proc/<pid>/cmdline の 1 つ目の語の末尾）
}
CPU_PERIOD_S = 1.0                             # CPU を読む周期（壁時計）[s]
CLOUD_QOS = QoSProfile(depth=100, reliability=ReliabilityPolicy.BEST_EFFORT)
MAP_QOS = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
CDR_STAMP = struct.Struct('<iI')               # CDR（little endian）の 4 byte の頭の後の header.stamp（sec・nanosec）
CDR_HEADER_BYTES = 4
CLK_TCK = os.sysconf('SC_CLK_TCK')             # /proc/<pid>/stat・/proc/stat の時間の単位 [1/s]
HOST_KEY = 'host'                              # cpu.csv・summary の PC 全体の CPU の列の名前
# octomap_server の DEBUG ログ（src/octomap_server.cpp）。[壁時計の時刻] と秒を取り出す
LOG_PATTERNS = {
    'insert_s': re.compile(r'\[(\d+\.\d+)\] \[octomap_server\]: Pointcloud insertion in OctomapServer done .*, ([\d.]+) sec\)'),
    'publish_s': re.compile(r'\[(\d+\.\d+)\] \[octomap_server\]: Map publishing in OctomapServer took ([\d.]+) sec'),
}
LIB_NAME = 'liboctomap_server.so'              # どちらの octomap_server（apt か ros2_ws）を読んだかを /proc/<pid>/maps で見る


def stamp_of(raw):
    """直列化したメッセージの header.stamp を返す。入力：raw（bytes）。出力：stamp [s]（float）"""
    sec, nsec = CDR_STAMP.unpack_from(raw, CDR_HEADER_BYTES)
    return sec + nsec * 1e-9


def find_pid(name):
    """cmdline の 1 つ目の語が name で終わるプロセスの pid を返す。入力：name。出力：pid（無ければ None）"""
    for pid in filter(str.isdigit, os.listdir('/proc')):
        with open(f'/proc/{pid}/cmdline', 'rb') as f:
            exe = f.read().split(b'\0')[0].decode(errors='replace')
        if exe.endswith(name):
            return int(pid)
    return None


def cpu_ticks(pid):
    """プロセスの CPU 時間（utime + stime）を返す。入力：pid。出力：ticks（1/CLK_TCK s）"""
    with open(f'/proc/{pid}/stat') as f:
        fields = f.read().rsplit(')', 1)[1].split()
    return int(fields[11]) + int(fields[12])   # stat の 14・15 番目（comm の後の 12・13 番目）


def host_busy_ticks():
    """PC 全体（全コア）の、休んでいない CPU 時間を返す（/proc/stat はコンテナの中でもホスト全体）。入力：なし。出力：ticks"""
    with open('/proc/stat') as f:
        user, nice, system, idle, iowait, irq, softirq, steal = map(int, f.readline().split()[1:9])
    return user + nice + system + irq + softirq + steal


def loaded_lib(pid):
    """プロセスが読んだ liboctomap_server.so のパスを返す。入力：pid。出力：パス（無ければ ''）"""
    with open(f'/proc/{pid}/maps') as f:
        paths = {line.split()[-1] for line in f if line.rstrip().endswith(LIB_NAME)}
    return ' '.join(sorted(paths))


def stats(values):
    """平均・95 % 点・最大を返す。入力：数のリスト。出力：dict（空なら None）"""
    a = np.asarray(values, dtype=float)
    return {'mean': float(a.mean()), 'p95': float(np.percentile(a, 95)), 'max': float(a.max()), 'n': int(a.size)} if a.size else None


class Measure(Node):
    """点群・地図を受けて記録し、CPU を周期的に読むノード。"""

    def __init__(self):
        """パラメータを宣言し、購読と CPU のタイマーを作る。入力・出力：なし"""
        super().__init__(NODE_NAME)
        p = {k: self.declare_parameter(k, v).value for k, v in DEFAULT_PARAMS.items()}
        self.p = p
        self.clouds, self.maps, self.cpu = [], [], []
        self.pids, self.last_ticks, self.libs = {}, {}, {}
        self.last_host = (time.time(), host_busy_ticks())
        self.create_subscription(PointCloud2, p['cloud_topic'], self.on_cloud, CLOUD_QOS, raw=True)
        self.create_subscription(MAP_TYPES[p['map_topic']], p['map_topic'], self.on_map, MAP_QOS, raw=True)
        self.create_timer(CPU_PERIOD_S, self.on_cpu, clock=Clock(clock_type=ClockType.STEADY_TIME))

    def sim_now(self):
        """今の sim time を返す。入力：なし。出力：[s]"""
        return self.get_clock().now().nanoseconds * 1e-9

    def on_cloud(self, raw):
        """点群の stamp と受けた sim time を記録する。入力：raw（bytes）。出力：なし"""
        self.clouds.append((stamp_of(raw), self.sim_now()))

    def on_map(self, raw):
        """地図の stamp・受けた sim time・大きさを記録する。入力：raw（bytes）。出力：なし"""
        self.maps.append((stamp_of(raw), self.sim_now(), len(raw)))

    def on_cpu(self):
        """各プロセスの前回からの CPU [%] を記録する（pid はまだ見つかっていなければ探す）。入力・出力：なし"""
        wall = time.time()
        host = host_busy_ticks()
        row = {'sim': self.sim_now(), 'wall': wall,
               HOST_KEY: 100.0 * (host - self.last_host[1]) / CLK_TCK / (wall - self.last_host[0])}
        self.last_host = (wall, host)
        for name in self.p['procs']:
            pid = self.pids.get(name) or find_pid(name)
            if pid is None:
                continue
            ticks = cpu_ticks(pid)
            if name in self.last_ticks:
                last_wall, last = self.last_ticks[name]
                row[name] = 100.0 * (ticks - last) / CLK_TCK / (wall - last_wall)
            self.pids[name] = pid
            self.libs.setdefault(name, loaded_lib(pid))
            self.last_ticks[name] = (wall, ticks)
        self.cpu.append(row)

    def write(self):
        """記録を CSV に書き、窓の集計を summary.json に書く。入力・出力：なし"""
        out = self.p['out_dir']
        os.makedirs(out, exist_ok=True)
        with open(f'{out}/clouds.csv', 'w', newline='') as f:
            csv.writer(f).writerows([('stamp', 'recv_sim')] + self.clouds)
        with open(f'{out}/maps.csv', 'w', newline='') as f:
            csv.writer(f).writerows([('stamp', 'recv_sim', 'delay_s', 'bytes')] +
                                    [(s, r, r - s, b) for s, r, b in self.maps])
        procs = self.p['procs']
        with open(f'{out}/cpu.csv', 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=['sim', 'wall', HOST_KEY, *procs])
            w.writeheader()
            w.writerows(self.cpu)
        with open(f'{out}/summary.json', 'w') as f:
            json.dump(self.summary(), f, indent=2, ensure_ascii=False)

    def summary(self):
        """窓（最初の点群 + window_start_s 〜 最後の点群、bag の時刻）で集計する。入力：なし。出力：dict"""
        t0 = self.clouds[0][0]
        t_start, t_end = t0 + self.p['window_start_s'], self.clouds[-1][0]
        span = t_end - t_start
        clouds = [s for s, _ in self.clouds if t_start <= s <= t_end]
        maps = [m for m in self.maps if t_start <= m[0] <= t_end]
        cpu = [c for c in self.cpu if t_start <= c['sim'] <= t_end]
        result = {
            'window_s': [round(t_start - t0, 3), round(t_end - t0, 3)],
            'clouds': len(clouds), 'cloud_hz': len(clouds) / span,
            'maps': len(maps), 'map_hz': len(maps) / span, 'maps_per_cloud': len(maps) / len(clouds),
            'delay_s': stats([r - s for s, r, _ in maps]),
            'map_bytes': stats([b for _, _, b in maps]), 'map_bytes_last': maps[-1][2] if maps else None,
            'cpu_percent': {name: stats([c[name] for c in cpu if name in c]) for name in [*self.p['procs'], HOST_KEY]},
            'loaded': self.libs,
            'env': {k: os.environ.get(k, '') for k in ('OMP_NUM_THREADS', 'ROS_DOMAIN_ID', 'FASTRTPS_DEFAULT_PROFILES_FILE')},
        }
        if self.p['server_log'] and cpu:
            result.update(self.log_times(cpu[0]['wall'], cpu[-1]['wall']))
        return result

    def log_times(self, wall_start, wall_end):
        """octomap_server の DEBUG ログから、窓の中（壁時計）の点群の挿入・地図の配信の時間を集計する。
        入力：窓の始まり・終わりの壁時計 [s]。出力：{'insert_s': stats, 'publish_s': stats}"""
        times = {k: [] for k in LOG_PATTERNS}
        with open(self.p['server_log'], errors='replace') as f:
            for line in f:
                for k, pattern in LOG_PATTERNS.items():
                    m = pattern.search(line)
                    if m and wall_start <= float(m.group(1)) <= wall_end:
                        times[k].append(float(m.group(2)))
        return {k: stats(v) for k, v in times.items()}


def main():
    """ノードを動かし、SIGINT で止まったら記録を書く。入力・出力：なし"""
    rclpy.init()
    node = Measure()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):   # SIGINT（Humble の rclpy はどちらかで抜ける）
        pass
    node.write()


if __name__ == '__main__':
    main()
