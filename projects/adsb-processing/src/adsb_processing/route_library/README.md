# `route_library` 模块指南

`route_library` 负责将批量匹配产出的机场地面滑行路径持久化到 PostgreSQL（与原始航班表同库，表名 `public.route_library`），并提供按 OD 分组键 `(graph_id, movement, stand_ref, runway_ref)` 索引的查询、幂等入库与人工审校状态管理。

- 命令行运行步骤见 [路径匹配运行指南](../../../../../docs/guides/quickstart_matching.md#2-路径库生成与维护)
- 路径匹配算法与 `PathRecord` 说明见 [匹配算法](../../../../../docs/algorithm/path_map.md)

## Python 常用入口

通过 `PostgresConnection` 实例化 `RouteLibraryRepository`，即可按分组键查询、更新审校状态或还原为带几何的 `Path` 对象：

```python
from adsb_processing.airport_surface import graph_id, load_graph
from adsb_cli.settings import load_settings
from adsb_processing.db import PostgresConnection
from adsb_processing.route_library import RouteLibraryRepository, RouteStatus

settings = load_settings()
connection = PostgresConnection(settings.database.dsn)
routes_repo = RouteLibraryRepository(connection)
airport_graph = load_graph(settings.graph_path)

# 1. 按 OD 分组键索引查询
routes = routes_repo.find_by_od(
    graph_id=graph_id(airport_graph),
    movement="departure",
    stand_ref="009",
    runway_ref="01",
)

# 2. 还原为 AirportGraph 上的连续有向 Path
path = routes[0].resolve(airport_graph)

# 3. 更新人工审校状态
routes_repo.update_status(
    routes[0].route_id,
    RouteStatus.VERIFIED,
    note="标准滑行路径",
)
connection.close()
```

## 文件职责

| 文件 | 职责 |
|---|---|
| `models.py` | 定义 `RouteEntry`、`RouteStatus`、`RouteSource`，提供字段规范化、边序列 JSON 编解码、`make_route_id` 确定性哈希及 `RouteEntry.from_path()` / `resolve()`。 |
| `repository.py` | 新路径入库、支撑数量增加、查询和审校。 |
| [匹配写入](../match_pipeline/writer.py) | 生成路径并检测异常。 |
| [匹配仓库](../flight/match_results.py) | 比较新旧绑定，释放旧引用，回收零支撑路径。 |

## 数据表与语义约定

表名：`public.route_library`，复合索引：`idx_route_library_od (graph_id, movement, stand_ref, runway_ref)`。

| 字段 | 类型 | 说明 |
|---|---|---|
| `route_id` | `TEXT` (PK) | `r-` + `sha256(graph_id, movement, stand_ref, runway_ref, edges_json)[:20]`，同图同 OD 下天然幂等。 |
| `graph_id` | `TEXT` | 绑定的机场图内容标识（`airport_surface.graph_id`）。 |
| `movement` | `TEXT` | `departure` 或 `arrival`。 |
| `stand_ref` | `TEXT` | 机位编号（必填，非空）。 |
| `runway_ref` | `TEXT` | 跑道号（必填，非空、大写规范化；匹配阶段在原航班缺失时已从路径跑道接口自动反推，如 `01/19`）。 |
| `runway_interface_node` | `TEXT` | 路径靠跑道一端的接口节点 ID（离港取末边终点，进港取首边起点）。 |
| `edges_json` | `TEXT` | 与 `PathRecord` 一致的紧凑 JSON 边序列 `[[u, v, key], ...]`。 |
| `edge_count` | `INTEGER` | 路径包含的有向边数量。 |
| `total_length_m` | `DOUBLE PRECISION` | 路径总长度（米）。 |
| `status` | `TEXT` | `candidate`（默认）/ `verified` / `rejected` / `manual`。 |
| `source` | `TEXT` | `matched`（算法导入）/ `manual`（人工录入）。 |
| `note` | `TEXT` | 人工审校备注（可空）。 |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | 创建与最近更新时间（UTC）。 |

### 路径生命周期

成功匹配持有一个路径引用。`support_count` 统计物理匹配数量，与 C2 参考准入数分开。最后一个引用释放后删除路径、审校结论与备注。再次生成同一路径时重新检测并进入候选状态。

手动修改机位、跑道或编辑观测时，变更航班在所有图上的匹配与引用一并释放。自动回填仍按当前图判断是否保留匹配，不影响其他图的绑定。详见[匹配操作指南](../../../../../docs/guides/quickstart_matching.md)。

## 异常检测

批量匹配及工作台匹配按唯一路径检测闭合环路和异常折返，随新记录写入 `anomaly_status` 与 `anomaly_reasons`。
正常为 `passed`，异常为 `anomalous`。重新生成的候选路径重新检测，冲突跳过的记录保留原结果。

路径库可组合筛选检测状态与审校状态。手动检测支持已选路径、全部筛选结果及当前图全部未检测路径。
检测只更新检测字段，人工审校不触发重检。规则变更后可清除筛选再检测全部筛选结果。

## 测试入口

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_route_library.py
```
