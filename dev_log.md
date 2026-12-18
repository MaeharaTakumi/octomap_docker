# 開発ログ（octomap）

## 2026-11-17

### 1. 土台を作る

- 目的：Gazebo（`20261002`）と自己位置推定（`test`）の点群・TF から、走りながら OctoMap を作って RViz2 で表示するコンテナを用意する。
- やったこと：
  - `Dockerfile`（`ubuntu:22.04` + ROS 2 Humble の `ros-base`・`rviz2`・`octomap-server`・`octomap-rviz-plugins`・`topic-tools`・`mesa-utils`）、
    `docker-compose.yml`（localization と同じ設定。volumes は X11 と `./config`）、`config/`（launch・`param/gazebo/params.yaml`・RViz）、
    `src/aliases.txt`、`src/fastdds_localhost.xml`（localization から複製）を作った。
  - 入ったパッケージの版：octomap_server 2.3.1、octomap_rviz_plugins 2.1.1、octomap_msgs 2.0.1、liboctomap 1.9.7。
  - `octomap_server_node` を単体で起動し、`ros2 param list`・`describe`・`get` でパラメータ 43 項目（`qos_overrides` を除く）の名前・型・既定値を確かめ、
    `params.yaml` に全項目を書いた。初期値から変えたのは `use_sim_time: true`、`resolution: 0.1`（既定 0.05）、`sensor_model.max_range: 20.0`（既定 -1）、
    `latch: false`（既定 true）。
- 結果（Gazebo と `test` の推定（`env:=gazebo rviz:=false map_path:=.../SC10_4_0.05.pcd`）を起動した状態で）：
  - `octomap` から `/velodyne_points`（frame `velodyne`）・`/tf`（`map` →）・`/tf_static`（`base_footprint` → `base_link` → `velodyne_base_link` → `velodyne`）・
    `/clock` が見え、どれも受信できた（`/tf_static` は transient_local で受ける）。
  - **DDS は 127.0.0.1 の UDP だけ**：`octomap_server`・`rviz2` のソケット（`/proc/<pid>/fd` の inode を `/proc/net/{udp,udp6,tcp,tcp6}` と突き合わせた）は
    各 3 つ（10174・10175 と送信用 1 つ、rviz2 は 10176・10177 と 1 つ）で全部 `127.0.0.1`、TCP なし。ホストの `/proc/net/igmp` で
    239.255.0.1 にはどのインタフェース（lo・enp129s0・docker0）も参加していない。
  - `glxinfo -B`：renderer は `NVIDIA GeForce RTX 5080/PCIe/SSE2`（OpenGL 4.6.0 NVIDIA 595.99.02、direct rendering）。ソフトウェア描画（llvmpipe）ではない。
  - **OpenMP**：`liboctomap.so.1.9.7`（Ubuntu の liboctomap1.9）は libgomp につながっていない（NEEDED は liboctomath・libstdc++・libm・libgcc_s・libc）。
    つまり OctoMap の光線の計算（`computeUpdate`）は 1 スレッドで動く。`octomap_server_node` のプロセスに libgomp が入るのは PCL（`libpcl_common` など）から。
  - 起動時に `Could not open file` の WARN が出るのは、`octomap_path: ""`（読む地図なし）のため。動作には関係ない。

### 2. 走りながら地図を作る（Gazebo、slalom）

- 目的：Gazebo の車椅子を走らせ、OctoMap が積み上がっていくことと、TF を待てずに捨てる点群がほぼ無いことを確かめる。
- やったこと：
  - **QoS**：`ros2 topic info -v /velodyne_points` で、配信（`/velodyne/gazebo_ros_laser_controller`）は RELIABLE・VOLATILE、
    octomap_server の購読は BEST_EFFORT・VOLATILE。RELIABLE の配信を BEST_EFFORT で受けるのは互換なので、中継ノードは要らない。
  - 起動の順：Gazebo（`connection_wheelchair.launch.py`）→ `test` の推定（`env:=gazebo rviz:=false map_path:=.../SC10_4_0.05.pcd`）→ octomap（`rviz:=true`）。
  - 走らせ方：はじめ案 A（`test` の中から `drive gazebo slalom check/octomap_slalom_<日時>`）にしたが、`run_test.sh` は推定を自分で起動・停止する作りで、
    推定が既に動いていると「localization processes are still running」で止まる（走行・録画はしていない）。ユーザーの確認のうえ、
    `test` の中から `drive/drive_test.py gazebo slalom --yes` を直接実行した（推定は上で起動したもの。**録画はしていない**）。
    slalom：1.00 m 前進 → スラローム 12.47 s・7.52 m（sim time 49.6〜63.2 s）。
  - RViz の設定を直した：octomap_rviz_plugins 2.1.1 の `OccupancyGrid` は rviz_common の RosTopicDisplay で、トピックのプロパティ名は `Topic`
    （`Octomap Topic` では「Error subscribing: Empty topic name」で購読しない）。視点は車体（`base_link`）を追う見下ろし（Orbit、距離 25 m、Pitch 0.9、Yaw 0）にした。
- 結果：
  - 走行に沿って地図が積み上がる（下図。左から走る前・走行中・走行後。色は高さ、白は今の点群）。床・壁・天井が 0.1 m のボクセルで埋まる。
  - **MessageFilter**（`Message Filter dropping message`、2.5 s に 1 回までの INFO）：octomap_server は走行中 0 件。起動直後（走る前、sim 41.7 s）に
    「queue is full」が 1 件だけ。rviz2 は「the timestamp on the message is earlier than all the data in the transform cache」が起動直後に 1 件。
    （1 回目の試行では、止まっている間に rviz2 の点群の表示だけ「queue is full」が数件出た。octomap_server は 0 件）

![slalom で積み上がる OctoMap](dev_log_images/stage2_slalom.png)

RViz の画面全体（走行後）：

![RViz の画面（走行後）](dev_log_images/stage2_rviz_window.png)

### 3. 解像度・最大距離・点群の間引きを試す（Gazebo、slalom）

- 目的：解像度（0.1 → 0.05 m）、最大距離、点群の間引きで、CPU と、`/octomap_full` の更新が点群（10 Hz）に間に合うかを見る。
- やったこと：
  - 1 回の試行：Gazebo → `test` の推定 → octomap（RViz あり、`log_level:=debug`）を起動し直し（空の地図から）、`drive_test.py gazebo slalom --yes` で走る間の 30 s（壁時計）を測った。
    - 周期・遅れ：octomap コンテナで rclpy のノード（sim time）が `/velodyne_points`・`/octomap_full` を受け、sim time での周期と、遅れ＝受けたときの sim time − 地図の stamp（点群の stamp）を出す。
    - CPU：ホストで `/proc/<pid>/stat` の utime + stime を 1 s ごとに読む（1 コア = 100 %）。
    - 処理時間：octomap_server の DEBUG ログ「Pointcloud insertion ... done」「Map publishing ... took」。
    - 測るための scratch のスクリプトはこのリポジトリに入れていない（構成の外）。
  - launch に引数を 2 つ足した：`log_level`（octomap_server のロガーだけ。既定 info）、`throttle`（既定 false。true なら topic_tools の throttle で
    `/velodyne_points` → `/velodyne_points_throttle` に間引いて octomap_server に渡す。レートは `params.yaml` の `cloud_throttle.msgs_per_sec`）。
    throttle の実行ファイルは種類（`messages`）を最初の位置引数で受け取らないと「Throttle type is missing.」で終わるので、launch が `arguments` で渡す。
- 結果（Gazebo の実時間比はどれも 0.99。点群は 10.5〜11.2 Hz で届く。Gazebo の 1〜3 ms 違いの組のため 10 を少し超える。1 点群 7,040 点）：

| 解像度・最大距離・間引き | 地図の更新 [Hz]（/点群） | 遅れ 平均・p95 [s] | CPU（octomap_server） | 挿入 + 配信 [s/回] | `/octomap_full` 1 通 | CPU（rviz2） |
|---|---|---|---|---|---|---|
| **0.10 m・20 m・なし** | **10.61（1.00）** | **0.08・0.13** | **63 %**（最大 82） | 0.050 + 0.012 | 1.1 MB | 41 % |
| 0.05 m・20 m・なし | 2.10（0.20） | 0.92・1.20 | 102 % | 0.247 + 0.225 | 20.0 MB | 64 % |
| 0.05 m・10 m・なし | 2.29（0.21） | 0.88・1.06 | 101 % | 0.227 + 0.201 | 14.0 MB | 59 % |
| 0.05 m・20 m・2 Hz | 1.61（0.15） | 1.68・3.16 | 93 % | 0.283 + 0.286 | 20.2 MB | 62 % |
| 0.05 m・20 m・1 Hz | 0.98（0.09） | 0.59・0.72 | 56 % | 0.306 + 0.267 | 20.6 MB | 43 % |

  - **0.1 m は点群ごとに地図を更新できる**（1 回 62 ms で 100 ms に収まる）。
  - **0.05 m は 1 コアを使い切り、点群の 8 割を捨てる**。1 回の処理は挿入 約 0.25 s（OpenMP なしの liboctomap で 1 スレッド、項目 1）と
    `/octomap_full` の配信 約 0.23 s（空きも含む地図全体を毎回送る。0.1 m の 18 倍の 20 MB）で、配信の分は地図が広がるほど伸びる。
    MessageFilter の「queue is full」が 2.5 s ごとに出続けた（DEBUG で起動しなかった 1 回目の 0.05 m の試行では、同じく 2.1 Hz なのに 1 件も出なかった。
    捨てた量は MessageFilter のログより、地図の更新数／点群の数で見る）。
  - 最大距離 20 → 10 m はほとんど効かない（挿入 0.247 → 0.227 s）。廊下では、ほとんどの点が 10 m より近い。
  - 間引き 2 Hz は 1 回の処理（0.57 s）が 0.5 s に収まらず、待ちが溜まって遅れがかえって増えた。**1 Hz なら間に合う**（遅れ 0.59 s、CPU 56 %）。
    ただし 1 s に 1 回しか積まないので、0.05 m では床に走査線の輪の模様が残る（下の図の右）。
  - params.yaml は指示の初期値（0.1 m・20 m）のまま。`cloud_throttle.msgs_per_sec` は 0.05 m で間に合う 1.0 にした（`throttle` の既定は false）。

![解像度・最大距離・間引きと、更新の周期・遅れ・CPU・処理時間](dev_log_images/stage3_tuning.png)

![走行後の地図（左 0.1 m、右 0.05 m。どちらも間引きなし）](dev_log_images/stage3_resolution.png)

- 歩行者（gazebo_sfm_plugin）の跡：**実測は見送った**（ユーザー指示）。今の Gazebo の起動コマンドは `SC_10_4.world`（歩行者なし）で固定で、
  歩行者のいる `school3F`（20 人）・`jireiken`（7 人）は launch でコメントアウトされている（既存側は編集しない。NDT の地図も SC10_4 のものだけ）。
  見積もり（今の `sensor_model`）：ボクセルの対数オッズは hit +0.85（0.7）、miss −0.41（0.4）、上限 3.48（0.97）、占有の閾値は 0（0.5）。
  - 歩行者の当たったボクセルは 5 回の hit（0.1 m なら 0.5 s）で上限に達し、占有でなくなるには miss が 9 回要る（1 回だけ当たったボクセルなら 3 回）。
  - miss は光線がそのボクセルを通り抜けて奥（`max_range` 20 m 以内）の壁・床に当たったときだけ数える。奥が見えない向き・死角に残った跡は消えない。
  - 0.1 m（10 Hz で毎回積む）なら、見通せる場所の跡は 1 s 程度で消える見込み。0.05 m・1 Hz の間引きでは約 9 s かかる。

### 4. 文書を整える

- 目的：CLAUDE.md（厳守事項・構成・コンテナ・コマンド・注意）と README.md（使い方）を、localization と同じ書き方で書く。
- やったこと：
  - README：入っているもの・RTX 50xx の `MESA_LOADER_DRIVER_OVERRIDE=zink`・ホストの `xhost +local:`・作り方（compose と docker run）・起動の順・
    コマンドと launch 引数の一覧・トピック・主なパラメータ・実機で使う場合・通信。項目 1 で README に入れ忘れていた zink の注意を足した。
  - CLAUDE.md：厳守事項・コードの書き方・構成・コンテナ・よく使うコマンド（docker exec の注意）・OctoMap の性質と注意（項目 1〜3 の結果）。
  - README がイメージに写るので、イメージを作り直してコンテナを入れ替えた（`docker compose build` → `up -d --force-recreate`）。
- 結果：コンテナの `/root/octomap/README.md` がホストと一致。作り直した後も、octomap_server・rviz2 のソケットは全部 127.0.0.1 の UDP（TCP なし）、
  239.255.0.1 にはどのインタフェースも参加していない。`glxinfo -B` の renderer は NVIDIA GeForce RTX 5080。

## 2026-12-17

### 5. 起動用のパッケージ `octomap_bringup` を `ros2_ws/src` の下に作る（ユーザー指示）

- 目的：nvblox で決めた方針（パッケージ直下に launch/・config/・rviz/、yaml は共通と場所ごとの差分に分ける）に合わせる。
  はじめ `/root/ros2_ws/` の直下に launch/・config/・rviz/ を置いたが、ROS 2 の普通の形（ワークスペースの直下は src/・build/・install/・log/）に合わせて
  `src/` の下のパッケージにするよう指示があり、直した。nvblox の今の main（2b69ae5）は `config/` の下に launch と yaml を置く形で、合わせたのは yaml の分け方
  （共通 + `sites/<場所>.yaml` を重ねる）。
- やったこと：
  - `git mv` で launch・RViz・yaml を `src/octomap_bringup/{launch,config,rviz}` に移し、`package.xml`・`CMakeLists.txt`（ament_cmake。3 つを share に入れる）を足した。
    `config/param/gazebo/params.yaml` → `config/octomap.yaml`（共通。3 つのノードの全項目、場所で変わる 2 項目は既定の値）と
    `config/sites/gazebo.yaml`（差分：3 つのノードの `use_sim_time: true`、`base_frame_id: base_footprint`）。launch は共通 → 場所の順に yaml を渡す（後の値が上書きする）。
  - launch は share から設定を読む（`get_package_share_directory`）。引数 `env` を `site` に変えた（nvblox と同じ名前）。
    起動は `ros2 launch octomap_bringup octomap.launch.py site:=gazebo`、コマンドは `octomap [場所] [rviz]`・`octomap_params [場所]`。
  - Dockerfile：パッケージを `/root/ros2_ws/src/octomap_bringup` に入れて `colcon build --symlink-install`、`.bashrc` で `install/setup.bash` を読む。
    colcon（`python3-colcon-common-extensions`）は ROS のパッケージとは別の層で入れた（その層は変えず、ROS のパッケージは `:apt` と同じ版のまま。octomap_server 2.3.1-1jammy.20261110）。
  - compose：ホストの `src/octomap_bringup` を同じ場所に割り当てる。share のファイルは src へのファイルごとのシンボリックリンクなので、直せば起動し直すだけで反映される。
    ファイルを足したときは `colcon build --symlink-install` が要る（`octomap <場所>` は share で場所を確かめ、無ければそう表示する）。
  - 作り直す前のイメージを `octomap_maehara:apt` のタグで残した（2026-11-17 のもの。2 の案 1 と比べるため）。
- 結果：
  - 変更前（`octomap_maehara:apt`、古い構成、`env:=gazebo throttle:=true`）と変更後（`site:=gazebo throttle:=true`）で、`ros2 param dump` した
    octomap_server・cloud_throttle の全項目が同じ（`diff` で差なし）。確かめは ROS_DOMAIN_ID 13 で行った。
  - `octomap gazebo true` で octomap_server・rviz2 が起動し、rviz2 の `use_sim_time` は true、`base_frame_id` は base_footprint。
  - 使い捨てのコンテナで `sites/` に yaml を足すと、`colcon build` の前は「no site」、後は使える。

### 6. 案 1（liboctomap を OpenMP 付きでビルド）が効くかを調べる（ユーザー指示。作る前に止めた）

- 目的：liboctomap 1.9.x を `OCTOMAP_OMP=ON` でソースからビルドし、octomap_server もそれに合わせてビルドし直せば、点群の挿入が速くなるかを確かめる。
- やったこと：イメージの中の octomap_server と、同じ版のソース（octomap_server 2.3.1：ros2-gbp/octomap_mapping-release の `release/humble/octomap_server/2.3.1-1`、
  octomap 1.9.7：OctoMap/octomap の `v1.9.7`）を読んだ。
- 結果：**このままでは速くならない**。
  - liboctomap の OpenMP は `OccupancyOcTreeBase.hxx` の `computeUpdate`（`#pragma omp parallel for`、点ごとに光線を並列に計算）と `insertPointCloudRays` の中だけにある。
    `computeRayKeys`・`updateNode` には無い。
  - octomap_server 2.3.1 の `insertScan`（`src/octomap_server.cpp` の 498〜581 行）は `computeUpdate`・`insertPointCloud` を呼ばず、自分のループで点ごとに
    `computeRayKeys` → `KeySet` に入れ、最後に `updateNode` する（ROS 1 版と同じ作り）。1 スレッドで、OpenMP の入った関数を通らない。
  - 木の処理はテンプレート（`.hxx`）なので octomap_server の中にコンパイルされる：`liboctomap_server.so` が liboctomap から使う関数は 11 個だけで
    （`OcTree::OcTree`・`OcTreeNode::addValue`・`Pointcloud` など）、光線の計算は入っていない。
  - 速くするには octomap_server の `insertScan` を変える（OpenMP で点のループを分ける、または `computeUpdate` を呼ぶ形にする）必要がある。
  - 0.05 m で間に合わない分には地図の配信（約 0.23 s/回、項目 3）もあり、挿入をいくら速くしてもこれだけで 10 Hz（0.1 s）を超える。

### 7. 案 A（octomap_server の `insertScan` を OpenMP で並列にする）を bag で apt 版と比べる（ユーザー指示。ブランチ `omp-insertscan` に残した）

- 目的：6 の結果から、octomap_server の `insertScan` の点のループを OpenMP で分ければ挿入が速くなるかを、nvblox と同じ実機の bag で、
  3 と同じ指標（地図の更新／点群、遅れ、CPU、大きさ、処理時間）で apt 版と比べる。
- やったこと：
  - パッチ `patches/octomap_server_omp.patch`（OctoMap/octomap_mapping のタグ 2.3.1 に当てる）：点ごとの光線の計算（`computeRayKeys`）を `#pragma omp for` で分け、
    スレッドごとの `KeySet` と更新範囲を最後にまとめる。`updateNode` と prune は 1 スレッドのまま。Dockerfile で取ってきて当て、`/root/ros2_ws` で
    `RelWithDebInfo` でビルドした（`liboctomap_server.so` が libgomp につながることを確かめた）。apt 版は `/opt/ros/humble` に残る。
  - bag：`実験データ/10号館通路1周/rosbag2_2026_12_01-14_50_53` を `/root/data` に読み取り専用で割り当て、先頭から 150 s を 1 倍速で流した
    （`/velodyne_points` 約 20 Hz・1 通 約 1.2 万点、`/tf`・`/tf_static`、`/initial_map`。`--clock 100`）。場所の設定 `sites/bldg10_bag.yaml`
    （`use_sim_time: true`、`base_frame_id: base_link`）。通信は共有メモリも使う設定（nvblox の `fastdds_localhost_shm.xml` を複製）で、
    nvblox が同じ bag を domain 10 で流していたので domain 12 にした。
  - 測る道具を `tools/` に入れた：`octomap_bench.sh`（launch・測るノード・bag を起動して止める。1 回ごとに `results/<日時>_<条件>/`）と
    `octomap_measure.py`（点群・地図を直列化したまま受けて header.stamp と大きさを読み、CPU を `/proc` から 1 s ごとに読み、DEBUG ログの挿入・配信の時間を集める）。
    数えるのは最初の点群から 30 s 以降（bag の最初の約 19 s は TF が遅れて記録されている。nvblox の dev_log 15）。launch に `resolution:=` を足した。
  - どちらの octomap_server が動いたかは、プロセスの `/proc/<pid>/maps` の `liboctomap_server.so` のパスで確かめた。
    はじめ apt 版を選んでも、`.bashrc` で読んだ `install/setup.bash` の環境が残って改造版が動いていた（測る前に気づいて直した）。
- 結果（RViz あり、`/octomap_full`。PC は Core Ultra 9 285K、24 コア）：

| 解像度 | server | 地図の更新 [Hz]（/点群） | 遅れ 平均・p95 [s] | CPU（octomap_server） | 挿入 + 配信 [s/回] | `/octomap_full` 最後の 1 通 |
|---|---|---|---|---|---|---|
| 0.1 m | **apt** | 2.31（0.12） | 0.66・0.96 | 101 % | 0.117 + 0.317 | 29.9 MB |
| 0.1 m | OMP 1 スレッド | 2.25（0.11） | 0.67・0.99 | 101 % | 0.123 + 0.323 | 29.8 MB |
| 0.1 m | OMP 8 | 2.31（0.12） | 0.66・0.97 | 116 % | 0.114 + 0.319 | 29.9 MB |
| 0.1 m | OMP 24 | 2.26（0.11） | 0.67・0.97 | 156 % | 0.120 + 0.323 | 29.8 MB |
| 0.05 m | **apt** | 0.50（0.03） | 2.23・3.33 | 101 % | 0.572 + 1.429 | 155 MB |
| 0.05 m | OMP 1 | 0.48（0.02） | 2.33・3.35 | 101 % | 0.621 + 1.411 | 153 MB |
| 0.05 m | OMP 8 | 0.49（0.02） | 2.26・3.44 | 107 % | 0.547 + 1.409 | 154 MB |
| 0.05 m | OMP 24 | 0.50（0.03） | 2.23・3.37 | 117 % | 0.557 + 1.432 | 156 MB |

  - **OpenMP にしても挿入は速くならない**（0.1 m で 0.11〜0.12 s、0.05 m で 0.55〜0.62 s。apt 版と差がない）。スレッドを増やすと CPU だけ増える。
    並列にした光線の計算は重さの元ではなく、1 スレッドのまま残した `KeySet` のまとめ・`updateNode` が効いていると見ている（内訳は測っていない）。
  - この bag では、**1 回の処理は配信が挿入の約 2.5 倍**。地図が広い（通路 1 周、20 m まで積む）ので `/octomap_full` は 0.1 m でも 30 MB
    （Gazebo の 3 では 1.1 MB）、0.05 m で 155 MB になり、配信は地図が広がるほど伸びる。0.1 m でも点群の 1 割しか地図に入らない。
  - 止めるときに octomap_server と rviz2 が SIGSEGV で終わることがある（apt 版でも起きた。改造とは関係ない）。
  - 効かないので、main からは外して apt 版に戻した。改造版（パッチ・ソースからのビルド・`octomap_bench.sh` の `apt|omp` の切り替え）はブランチ `omp-insertscan` に残した。

![apt 版と OpenMP 版の比較（bag、RViz あり）](dev_log_images/stage7_server.png)

### 8. 地図の配信を範囲だけ・2D にできるか（ユーザー指示）

- 目的：配信が重い（7）ので、配信を指定した範囲だけ、または 2D にできるかを、今の機能でできることと、コードを変える必要があることに分け、配信の時間の減り方を測る。
- やったこと：octomap_server 2.3.1 の `publishAll`（`src/octomap_server.cpp` 626〜877 行）を読み、7 と同じ bag で、測るノードが購読するトピックだけを変えて測った
  （OpenMP 24 スレッド・RViz なし。挿入は apt 版と同じなので、配信の時間の比較には効かない）。`bldg10_bag.yaml` で 2D・占有セルの高さを
  床（map の z ≈ 12.24 m）+ 0.2〜1.0 m（`occupancy_min_z: 12.44`、`occupancy_max_z: 13.24`。nvblox の 2D の ESDF と同じ帯）にした。
- 今の機能でできること：
  - **2D**：`/projected_map`（`nav_msgs/OccupancyGrid`）を購読すれば、`occupancy_min_z`〜`occupancy_max_z` の占有セルを床に投影した 2D の地図が出る。
    `incremental_2D_projection: true` なら更新した範囲だけを投影し直す。
  - **高さの範囲**：`occupancy_min_z`・`occupancy_max_z` は、2D・占有セルの点群 `/octomap_point_cloud_centers`・マーカーの高さだけを絞る。
    `/octomap_full`・`/octomap_binary` は絞れない（いつも地図全体）。
  - `/octomap_binary` は空きを省いた 2 値の地図で、`/octomap_full` より小さい。
- コードを変える必要があること：
  - **x・y（ロボットの周りなど）の範囲で絞る**パラメータは無い。範囲の外の葉を飛ばして送るには `publishAll` を変える。
  - `publishAll` は購読されたトピックに関係なく、毎回地図の葉を全部たどる。配信の時間を大きく減らすには、たどる範囲を絞る（`begin_leafs_bbx` など）変更が要る。
- 結果：

| 購読するトピック | 配信 [s/回] 0.1 m・0.05 m | 最後の 1 通 0.1 m・0.05 m | 地図の更新／点群 0.1 m・0.05 m | 遅れ 平均 [s] 0.1 m・0.05 m |
|---|---|---|---|---|
| `/octomap_full` | 0.313・1.409 | 29.8 MB・157 MB | 0.12・0.03 | 0.66・2.20 |
| `/octomap_binary` | 0.206・1.011 | 2.05 MB・12.8 MB | 0.16・0.03 | 0.54・1.80 |
| `/projected_map`（2D） | 0.214・0.993 | 0.70 MB・2.60 MB | 0.16・0.03 | 0.55・1.78 |
| `/octomap_point_cloud_centers`（高さで絞る） | 0.121・0.607 | 1.22 MB・2.00 MB | 0.22・0.04 | 0.46・1.41 |

  - 2D にすると送る量は 1/40 以下になるが、**配信の時間は 3 割しか減らない**（葉を全部たどる分が残る）。
  - 高さで絞った占有セルの点群が一番軽い（配信 0.12 s）が、それでも 0.1 m で点群の 2 割しか地図に入らない。

![購読するトピックごとの配信の時間・大きさ（bag、RViz なし）](dev_log_images/stage8_topics.png)
