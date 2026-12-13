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

批处理结果直接持久化写入 PostgreSQL `public.flight_match_results` 表，同时按北京时间在 `outputs/path_map/<YYYYMMDD_HHMMSS>/` 输出本地汇总报告 `summary.json`（包含进港、离港的成功率、失败分类、耗时等统计）。

#### 续跑与重算

- 中断后用 `adsb match batch --resume` 续跑。当前图下已有结果的航班都会跳过，包括失败记录和旧配置的结果。
- 工作台普通提交只跳过正在匹配的航班，以及当前图下配置相同且匹配成功的航班。强制重算仍会跳过正在匹配的航班。
- 算法升级不会自动使历史结果失效。要应用新版算法，可在工作台强制重算选定航班，或运行不带 `--resume` 的批处理。
- 重算会清除对应航班与路径库的旧关联。完成后再导入路径库以重新关联，已审核路径的状态和备注会保留。请避免同时执行导入和重算。

### 2.2 将批处理结果导入路径库（PostgreSQL 持久化）

批处理完成后，从 `public.flight_match_results` 将当前图版本下匹配成功的去重路径导入 `public.route_library`（按 `(graph_id, movement, stand_ref, runway_ref)` 索引）：

```powershell
# 默认模式：替换当前 graph_id 下旧的 candidate 路径，保留已审校/手动路径
uv run adsb routes import

# 指定机场图文件或增量追加模式（保留已有 candidate，仅追加新路径）
uv run adsb routes import --graph data/output/airport_graph.json --append
```

导入器按机场图的 `graph_id` 读取已持久化匹配结果，校验有向边序列并建立关联。导入完成后，命令会输出新增路径数和已有路径数。

清空指定图的全部路径（含已审校和手动路径），保留航班匹配结果和其他图数据：

```powershell
uv run adsb routes clear --graph data/output/airport_graph.json
# 脚本中跳过确认
uv run adsb routes clear --graph data/output/airport_graph.json --yes
```

`--graph` 必填。命令显示图 ID 和路径数量，默认需确认；删除不可撤销。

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
5. **机位人工编辑**：机位列支持行内编辑，保存时在同一事务内更新 `public.flights.stand` 并清理当前图上的旧匹配结果，地图与缓存同步刷新。
6. **路径库审校与异常归档**：在路径库审校候选路径，在航班面板的「更多筛选」中通过「异常路径」查看匹配成功且已关联驳回路径的航班。异常归档由手工管理。工作台始终增量入库，已有候选路径会保留。CLI 的 `adsb routes import` 默认替换旧候选，传 `--append` 可增量入库。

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
