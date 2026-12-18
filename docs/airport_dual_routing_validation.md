# 路由迁移验收记录 · 阶段 0 和 1

本次仅迁移现有双向图的构建和查询职责，保留原转角、边长、排序、进离港解码与推出规则。迁移前为干净的 b50be622946c152081543b876e35e32041a41f2b，迁移后为`b127cb1`，对应[实施方案](airport_dual_routing.md)的阶段 1。

## 回放输入

- 物理图 data/recovered/adsb_recovered_20261213.json，graph_id 为 sha256:d2d6f39cb3a7e2f29e8e36e45ee5592aec7da655ed62dbc010c62622e6280934。
- 固定样本 `ZBAA-SVG/sample.json` 为 2024-07-20 北京时间 16:00 至 20:00 的 ZBAA 历史成功样本，共 106 进港、123 离港、6,682 个观测点。用样本保存的经纬度、进离港、机位及跑道重建输入，按序号补时间与标识。当前评分不使用时间。没有以样本中的旧路径作为本次迁移前的结果。
- 附加两例独立的失败输入，分别替换机位和观测位置。原始两张异常截图无可对应的航班 ID，没有将其计作已复现实例。本次不判断真实路径正确性或总体成功率。
- 使用项目 Python 3.13.15、默认 MatchConfig 和 PYTHONHASHSEED=0。每次启动新进程，在同一 Matcher 上顺序执行两轮，检查冷、热输出一致。

## 结果

| 指标 | 迁移前 | 迁移后 |
|---|---:|---:|
| 有向状态 | 4,706 | 4,706 |
| 对偶图转移 | 7,182 | 7,182 |
| 使用过的距离行 | 3,950 | 3,950 |
| 纯轨迹匹配 | 84 | 84 |
| OD 约束匹配 | 145 | 145 |
| unknown_od / no_candidates | 1 / 1 | 1 / 1 |
| Matcher 初始化及首次构图 | 0.278 s | 0.268 s |
| 第一轮 231 例 | 1.960 s | 1.890 s |
| 第二轮 231 例 | 1.079 s | 1.064 s |

两份 JSON 字节完全一致。检查项含样本及配置、状态顺序、图转移与权重摘要、CSR 的 data/indices/indptr、已用距离行摘要、229 组候选序列摘要、逐航班有向边序列与诊断、失败码和报错。SHA-256 均为 `dc3b44ffaee2b89727e92c6e6f3284e65045aec1354286e669104a4891d1f967`。耗时单独记录，单次计时仅作参考。

回放脚本 `routing_replay.py`、样本与两份 JSON 输出保存在仓库外。复跑时将环境变量 `ROUTING_REPLAY_DIR` 指向包含脚本及 ZBAA-SVG 子目录的本地目录。

## 验证与复跑

在对应项目版本根目录下运行。用其他标签复跑以保护原始记录。

~~~powershell
$env:PYTHONHASHSEED = '0'
$dir = $env:ROUTING_REPLAY_DIR
.venv/Scripts/python.exe "$dir/routing_replay.py" verify
Get-FileHash "$dir/routing_before.json", "$dir/routing_verify.json"
.venv/Scripts/python.exe -m pytest -q tests/test_path_map.py tests/test_path_map_real.py tests/test_path_map_batch.py tests/test_architecture.py tests/test_edge_dtw.py tests/test_surface_routing.py tests/test_topology_collapse.py
~~~

迁移前核心基线 105 项通过。迁移后扩展回归集 121 项通过。全量 473 通过、1 跳过、1 失败。tests/test_ingest_csv_to_postgres.py 第 867 行执行 SQL 时在事务内调用 VACUUM，在迁移前的独立源码快照复现相同 ActiveSqlTransaction。本次没有修改数据库迁移。

ruff check src 通过。变更范围的 ty 检查通过。裸 ty check src 缺少可选依赖 traffic.data，通过 --extra-search-path 指向本机 uv 缓存中的 traffic 后全量通过，未改动虚拟环境。

## 下一阶段边界

AirportGraph.routing_graph() 已可独立构图。Matcher 持有一次投影并按需构建和复用路由实例。编辑图后须创建新 Matcher。旧 DirectedNetworkRouter 入口仅做参数兼容。尚未引入 role、方向裁剪、双图缓存和工作台标注。
