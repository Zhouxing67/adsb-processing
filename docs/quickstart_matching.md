# 主线三：路径匹配运行指南（Batch 与 Workbench）

本主线是项目的核心任务：从磁盘加载 [主线一](quickstart_airport_surface.md) 产出的机场图（`graph_path`），连接 [主线二](quickstart_data_source.md) 搭建的 PostgreSQL 数据源（`database.dsn`），完成航班地面滑行路径匹配、结果汇总与路径库沉淀。

> 算法原理见 [匹配算法](path_map.md)；编程接口见 [匹配模块开发指南](../src/path_map/README.md) 与 [路径库模块指南](../src/route_library/README.md)；总览入口见 [快速上手总览](quickstart.md)。

| 子模块 | 入口命令 | 定位与适用场景 |
|---|---|---|
| **Batch（离线批处理）** | `uv run adsb match batch` | 离线匹配全部或限量航班，写出本地结果。随后可用 adsb routes import 导入路径库。 |
| **Workbench（航班工作台）** | `uv run adsb match workbench` | 交互可视化与管理：筛选航班、地图对比轨迹、人工编辑机位、路径库审校与异常归档汇总。 |

---

## 1. 前置检查

确认仓库根目录的 `config.local.toml` 已指向有效的机场图与数据库连接串：

```toml
graph_path = 'data/graphs/zbaa_final.json'

[database]
dsn = 'postgresql+psycopg://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb'
```

- 若连接远程服务器 PostgreSQL，请先开启 SSH 端口转发（`ssh -L 5432:127.0.0.1:5432 user@server`）。
- 仅运行 **Batch** 不需要构建前端；使用 **Workbench** 前需先构建浏览器前端：
  ```powershell
  pnpm --dir frontend/workbench install --frozen-lockfile
  pnpm --dir frontend/workbench build
  ```

---

## 2. Batch：离线批量匹配与路径库入库

### 2.1 运行批量匹配

```powershell
uv run adsb match batch
```

- 批处理以只读连接依次处理进港和离港，按 `flight_id` 顺序读取输入。默认按 CPU 数选择 1–12 个工作进程，多进程结果按完成批次写出。默认每处理 100 条刷新进度，传 `--progress-interval 0` 可关闭进度输出；正常匹配失败会记录原因并继续下一条。
- **小规模快速验证**：可直接传 `--limit 10`（或在 `config.local.toml` 的 `[batch]` 中设置 `limit = 10`；进、离港各最多 10 条；设为 `0` 生成零航班报告；省略则处理全量）。

每次运行按北京时间在 `outputs/path_map/<YYYYMMDD_HHMMSS>/` 生成四类结果文件：

| 文件 | 内容 |
|---|---|
| `graph.json` | 本次匹配使用的机场图快照。 |
| `paths.jsonl` | 按有向边序列去重的路径，关联图内容标识 `graph_id`。 |
| `matches.jsonl` | 每条航班的匹配结果（含 `stand_ref`、`runway_ref`）；成功记录引用 `path_id`，失败记录保存分类和原因。 |
| `summary.json` | 整次运行及进港、离港两个批次的统计汇总（成功率、失败分类、耗时、去重路径数）。 |

### 2.2 将批处理结果导入路径库（PostgreSQL 持久化）

批处理完成后，将本次运行的去重路径导入 `public.route_library`（按 `(graph_id, movement, stand_ref, runway_ref)` 索引）：

```powershell
# 默认模式：替换当前 graph_id 下旧的 candidate 路径，保留已审校/手动路径
uv run adsb routes import outputs/path_map/<YYYYMMDD_HHMMSS>

# 增量追加模式：保留已有 candidate，仅追加本次新出现的路径
uv run adsb routes import --append outputs/path_map/<YYYYMMDD_HHMMSS>
```

导入器按快照声明的 `graph_id` 解析路径，检查有向边是否存在、是否连续。导入完成后，命令会输出新增路径数和已有路径数。

---

## 3. Workbench：可视化、路径库管理与结果汇总

### 3.1 启动航班工作台

```powershell
uv run adsb match workbench
```

默认自动在浏览器打开 `http://127.0.0.1:8765/`（可通过 `--host` / `--port` / `--no-browser` 或 `config.local.toml` 的 `[workbench]` 调整）。此模式下机场图为**只读**。

### 3.2 核心操作

1. **筛选与汇总**：在「航班」页按航班号/ID、进出港、匹配状态、观测点数、机位、日期起止、验证航班或异常归档筛选（查询与分页直接下推 PostgreSQL 执行）。
2. **提交匹配任务**：勾选待匹配航班（支持跨页、本页或当前筛选全部结果），点击「匹配所选航班」提交，界面实时展示等待/运行中/成功/失败汇总。
3. **地图轨迹对比**：将航班加入地图，对比虚线原始 ADS-B 轨迹与实线匹配路径；点击「并排」可同时浏览列表与地图。
4. **观测详情**：点击「详情」查看按时间排序的观测点（默认每页 100 条），支持单点地图定位及展开全部字段。
5. **机位人工编辑**：机位列支持行内编辑，保存时写入 `public.flights.stand_override`（与原始 `raw_stand_position` 解耦，重导原始 CSV 不会覆盖人工修正）。
6. **路径库审校与异常归档**：在路径库与异常视图中审校候选路径、管理路径状态及归档匹配异常航班，所有变更均直接持久化到 PostgreSQL。在工作台内将当前匹配结果导入路径库时，底层与 `adsb routes import` 共用同一套入库核心，但**默认采用增量追加模式（`replace_candidates=False`）**，避免局部交互匹配覆盖掉之前全量跑批导入的候选路径（而 `adsb routes import` 默认替换旧候选，传 `--append` 才追加）。

> 匹配任务队列与临时路径缓存在服务端内存中，关闭浏览器标签页不会中断任务；按 `Ctrl+C` 停止服务时，正在处理的航班会完成、排队任务取消。重启后需重新提交内存匹配任务，但已提交的**机位编辑、路径库审校与异常归档**均已持久化在 PostgreSQL 中。

---

## 4. 相关配置项速查（`config.local.toml`）

| 配置项 | 默认值 | 用途 |
|---|---|---|
| `graph_path` | `data/graphs/zbaa_final.json` | 批处理与工作台共用的机场图路径。 |
| `database.dsn` | 必填 | PostgreSQL 连接串。 |
| `batch.output_dir` | `outputs/path_map` | 批量匹配报告输出父目录。 |
| `batch.limit` | 不限制 | 进港与离港各自的航班数上限。 |
| `workbench.host` / `port` | `127.0.0.1` / `8765` | 航班工作台监听地址与端口。 |
| `workbench.open_browser` | `true` | 启动时自动打开浏览器。 |
| `workbench.display_timezone` | `Asia/Shanghai` | 航班目录与日期筛选使用的时区。 |
| `matching.*` | `MatchConfig` 默认值 | 算法参数，详见 [匹配算法 §6](path_map.md#6-参数配置与批量执行)。 |
