# 全流程运行指南

本文汇总从基础数据就绪到完成路径匹配、地面增强与快照备份的标准端到端操作步骤。各环节详细参数与规则见文末分册。

## 流程总览

```mermaid
flowchart LR
    P0["0. 前置准备<br/>机场图 + DDL + 原始数据"] --> P1["1. 路径匹配<br/>adsb match"]
    P1 --> P2["2. 预筛与六时刻<br/>adsb surface timing"]
    P2 --> P3["3. 参考库与路径分解<br/>adsb surface reference"]
    P3 --> P4["4. 离线路径推断<br/>adsb surface infer"]
    P4 --> P5["5. 状态核验与备份<br/>status + backup create"]
```

## 0. 前置检查

在仓库根目录使用 PowerShell 执行：

1. 运行环境自检，确认 Python、配置、机场图、PostgreSQL 与核心表全部 `[通过]`：
   ```powershell
   .venv\Scripts\adsb.exe doctor
   ```
2. 确认基础数据已就位：
   - 机场图已就绪（`config.local.toml` 中的 `graph_path` 指向目标图；如需机坪映射，优先确认已写入图内或存在默认 CSV）。
   - 目标库已应用最新 [create_core_tables.sql](../../sql/schema/create_core_tables.sql)（14 张业务表），且已完成原始 ADS-B CSV 导入（`flights`、`adsb_observations`）。
3. **运行期间暂停工作台人工编辑**：在 `reference` / `infer` 期间修改航班 OD、轨迹或路径审核状态会触发 `stale=true`。

## 1. 标准全量执行步骤

按依赖顺序逐条运行，确认上一步退出码为 `0` 后再执行下一步（参考耗时基于 24 万班 / 645 万观测点、24 逻辑核本机实测）：

### 第 1 步：批量物理路径匹配（约 5 分钟）

```powershell
.venv\Scripts\adsb.exe match
```

- 读取 `flights` 与 `adsb_observations`，写入 `flight_match_results` 并自动维护 `route_library` 及引用计数 `support_count`。
- 完成后在 `outputs/path_map/<时间戳>/summary.json` 生成汇总报告。
- 如需人工审校（修 OD、软删异常轨迹点、审核路径 `verified` / `rejected`），可在这一步之后启动工作台（`start-workbench.bat`）处理，完成后再继续后续步骤。

### 第 2 步：过站预筛与六时刻计算（约 10–11 分钟）

```powershell
.venv\Scripts\adsb.exe surface timing --screen-first --models --include-fast --write --timings
```

- `--screen-first` 在同一事务内先执行全量共轨隔离与过站配对，再计算六时刻（`ALDT`、`runway_exit`、`AIBT`、`AOBT`、`runway_entry`、`ATOT`）并刷新 `flight_turnarounds` 终判。
- 写入 `flight_surface_profiles` 与 `flight_turnarounds`，任一步失败自动回滚。

### 第 3 步：参考库准入与路径分解（约 3–4 分钟）

```powershell
.venv\Scripts\adsb.exe surface reference --write --timings
```

- 基于最新匹配与六时刻结果完成两轮参考航班准入评估，并将正式路径分解为主段（`route_stems`）、连接段（`route_links`）和精确分解映射（`route_decompositions`）。
- 写入 `surface_builds`、`route_stems`、`route_links`、`route_decompositions` 与 `flight_surface_routes`（准入部分），同时清除旧的推断发布标记。

### 第 4 步：离线路径推断（约 20–22 分钟）

```powershell
.venv\Scripts\adsb.exe surface infer --write --timings
```

- 以正式准入航班为供体，对未准入或匹配失败的目标航班依次尝试同 OD 轨迹、接点拼接、邻位轨迹、主段复核与频次先验推断。
- 写回 `flight_surface_routes` 并更新 `surface_builds`。写入后 `inference_released` 默认保持 `false`。

### 第 5 步：状态核验与快照备份

```powershell
# 1. 核对当前图构建登记（确认 available=true、stale=false、match_count 与构建时间）
.venv\Scripts\adsb.exe surface status

# 2. 创建并自校验完整快照（包含当前机场图与全部 14 张业务表，写入 outputs/backups/）
.venv\Scripts\adsb.exe backup create
```

- 备份也可直接双击根目录 [`backup-workbench.bat`](../../backup-workbench.bat)。

## 局部变更时的重算起点

无需每次都从头跑完全部步骤，按上游变更范围选择起点即可：

| 上游变更 | 建议重算起点 |
|---|---|
| 切换机场图（`graph_id` 变化）或全量重导原始数据 | 第 1 步（`match` → `timing` → `reference` → `infer`） |
| 人工修改航班 OD、软删/调整轨迹点 | 对受影响航班重匹配，再从第 2 步起跑（`timing` → `reference` → `infer`） |
| 修改路径库审核状态（`verified` / `rejected`）或聚类参数 | 第 3 步（`reference` → `infer`） |
| 仅调整推断参数或机坪映射 | 第 4 步（`infer`） |

## 注意事项

- **推断发布边界**：`adsb surface infer --write` 不会自动开放工作台发布；`inference_released` 需在完成核验后另行授权开启。
- **留出评估**：如需验证推断效果，可执行 `.venv\Scripts\adsb.exe surface evaluate`（只读数据库，但会覆盖 `docs/surface-enrichment/phase-c3-holdout.json`）。
- **分册索引**：[机场图构建](quickstart_airport_surface.md) · [数据源导入](quickstart_data_source.md) · [路径匹配与审校](quickstart_matching.md) · [地面业务命令](quickstart_surface.md) · [部署与备份运维](operations.md)
