cmake_minimum_required(VERSION 3.8)
project(octomap_bringup)

find_package(ament_cmake REQUIRED)

# launch・設定（共通 config/octomap.yaml と場所ごとの config/sites/<場所>.yaml）・RViz の設定を share に入れる
install(DIRECTORY launch config rviz
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
