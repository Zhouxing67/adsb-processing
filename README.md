# ADS-B 航班地面路径分析工作台

## 项目简介

个人单机运行的机场地面轨迹分析与科研工作台：基于机场地面路网 JSON 与 PostgreSQL 中的 ADS-B 观测数据，完成航班滑行路径匹配、机位与 OD 人工审校、路径库管理、轨迹比对以及科研级地图与数据导出。

## Python 项目结构

根项目 `adsb-lab` 提供 [命令行](src/adsb_cli/) 和 [机场工作台](src/airport_workbench/)。在仓库根目录执行 `uv sync` 会以可编辑模式安装本地依赖 [adsb-processing](projects/adsb-processing/)。原有 `adsb` 命令、工作台启动脚本、配置文件和数据目录保持不变。

数据准备核心使用 `adsb_processing` 命名空间。外部脚本需要将 `from flight ...` 等导入改为 `from adsb_processing.flight ...`，将 `from cli ...` 改为 `from adsb_cli ...`。从旧版升级后先执行一次 `uv sync`，再运行脚本。

## 日常使用

完成首次部署后，日常使用无需打开前端开发环境，也无需 Node.js 或 pnpm：

- **启动工作台**：直接双击根目录的 [`start-workbench.bat`](start-workbench.bat)。服务就绪后自动在浏览器打开 `http://127.0.0.1:8765/`。
- **正常关闭**：在启动终端窗口按 `Ctrl+C`，等待正在执行的单条匹配收尾并优雅关闭后，窗口自动退出；若异常退出，窗口会暂停以保留错误提示。
- **备份数据**：完成一轮审校或重大操作前，先保存机场图、等待批量任务结束，再双击 [`backup-workbench.bat`](backup-workbench.bat)。看到“备份已校验”后，将 `outputs/backups/` 下新生成的 ZIP 复制一份到异盘或外置存储。
- **环境自检**：在仓库根目录执行 `.venv\Scripts\adsb.exe doctor`，一次只读检查 Python 环境、配置文件、机场图、PostgreSQL 连接与核心表、前端构建产物及端口可用性。
- **启动失败首先检查**：
  1. 运行 `.venv\Scripts\adsb.exe doctor` 定位具体失败项。
  2. 确认 PostgreSQL 服务已启动、本机 `config.local.toml` 中的 `[database].dsn` 与 `graph_path` 正确。
  3. 确认端口 `8765` 未被已打开的工作台或其他进程占用。
  4. 详细排查与恢复步骤见 [环境部署、备份恢复与故障排查](docs/guides/operations.md)。

## 首次部署

全新 Windows 电脑的最短可行部署路径（完整步骤与环境分级见 [部署与运维指南](docs/guides/operations.md#1-全新电脑部署)）：

```powershell
# 1. 安装 Python 3.13 运行依赖（需先安装 uv）
uv sync

# 2. 复制本地配置并填写 [database].dsn 与 graph_path
Copy-Item config.example.toml config.local.toml

# 3. 在 PostgreSQL 16+ 目标库初始化核心表（使用 psql 或 DataGrip）
psql "postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb" -v ON_ERROR_STOP=1 -1 -f sql/schema/create_core_tables.sql

# 4. 构建浏览器前端静态产物（首次或前端更新后执行一次，需 Node.js + pnpm）
pnpm --dir frontend/workbench install --frozen-lockfile
pnpm --dir frontend/workbench build

# 5. 环境自检，通过后即可双击 start-workbench.bat
.venv\Scripts\adsb.exe doctor
```

## 核心工作流程

项目由**机场图**与**数据源**两条可独立维护的前置主线，汇入**路径匹配、人工审校与科研导出**核心主线；各环节可按需单独运行：

```mermaid
flowchart LR
    G["机场图构建与编辑<br/>(本地 JSON，不依赖 PG)"] --> M["路径匹配<br/>(Batch / Workbench)"]
    D["ADS-B 数据导入<br/>(PostgreSQL 核心表)"] --> M
    M --> R["机位与 OD 人工审校<br/>+ 路径库生成与审核"]
    R --> A["轨迹比对、研究分析<br/>与 SVG/PNG/OD 导出"]
```

- **机场图构建与编辑**：从 OSM 自动建图（可选 `graph-build` 依赖）或在浏览器编辑器中修订，产出 `zbaa_final.json`（不依赖 PostgreSQL）。详见 [机场图指南](docs/guides/quickstart_airport_surface.md)。
- **ADS-B 数据导入**：初始化 PostgreSQL 核心表，使用单文件脚本导入月度原始 CSV。详见 [数据源指南](docs/guides/quickstart_data_source.md)。
- **路径匹配**：离线批量匹配（`adsb match`）或在工作台按筛选提交任务，结果持久化至 `public.flight_match_results`。详见 [路径匹配与审校指南](docs/guides/quickstart_matching.md)。
- **人工审校与路径库**：在工作台完成航班筛选、机位和跑道编辑、第一阶段 OD 核对与回填、异常归档、路径库入库与状态审核。
- **比对分析与科研导出**：在工作台叠加支撑航班比对轨迹，导出带精确比例尺与图例的 SVG / 高分辨率 PNG，或通过 CLI / SQL 导出 OD 数据。

## 数据备份与恢复

日常备份直接双击 [`backup-workbench.bat`](backup-workbench.bat)，或在仓库根目录使用 CLI：

```powershell
# 创建并自校验快照（默认写入 outputs/backups/adsb-<UTC时间>.zip）
.venv\Scripts\adsb.exe backup create

# 离线校验指定备份包（无需连接数据库）
.venv\Scripts\adsb.exe backup verify outputs/backups/<文件名>.zip

# 恢复到全新数据库与独立机场图（默认不覆盖原库，不修改当前 config.local.toml）
.venv\Scripts\adsb.exe backup restore outputs/backups/<文件名>.zip --new-db adsb_recovered

# 覆盖恢复到已有数据库（先在临时库恢复校验，通过后再原子切换并断开旧连接）
.venv\Scripts\adsb.exe backup restore outputs/backups/<文件名>.zip --new-db adsb --force-cover
```

备份包含当前 `graph_path` 指向的机场图及 PostgreSQL 全部 14 张业务表（7 张核心基础表 + 7 张地面增强表，含机位、跑道、路径库状态与备注及推断发布状态），**不含** `config.local.toml`、原始 CSV 与导出文件，且文件未加密。完整恢复、配置切换、回退与换机迁移步骤见 [部署与运维指南](docs/guides/operations.md#3-日常备份与恢复)。

## 常用命令

以下均在仓库根目录执行（已安装 `.venv` 时推荐直接调用 `.venv\Scripts\adsb.exe`，避免触发 `uv` 同步）：

| 场景 | 命令 | 说明 |
|---|---|---|
| 研究数据发布 | `.venv\Scripts\adsb.exe dataset export` | 发布全机场航班及事件证据，详见[研究数据说明](docs/research/architecture.md#导出与离线校验) |
| 研究数据校验 | `.venv\Scripts\adsb.exe dataset verify <版本目录>` | 离线核对文件、行数和事件关联 |
| 环境自检 | `.venv\Scripts\adsb.exe doctor` | 只读检查运行环境、配置、机场图、数据库、前端产物与端口 |
| 启动航班工作台 | `.venv\Scripts\adsb.exe workbench` | 启动工作台（机场图只读；支持 `--host`、`--port`、`--no-browser`） |
| 机场图编辑 | `.venv\Scripts\adsb.exe workbench edit` | 启动离线浏览器机场图编辑器（`--output` 可另存为修订版） |
| 离线批量匹配 | `.venv\Scripts\adsb.exe match` | 批量匹配写入 PostgreSQL 并输出 `summary.json`（支持 `--limit`、`--resume`、`--workers`） |
| 路径库 | 匹配成功自动入库 | 最后一个支撑航班解绑时，路径及审校备注一并删除 |
| 导出机场 OD | `.venv\Scripts\adsb.exe graph export-od` | 将机场图机位与跑道编号同步至 `public.airports_od` |
| 导入原始 CSV | `uv run scripts/ingest_csv_to_postgres.py --config ingest.toml` | 独立单文件脚本（DuckDB `spatial` + `psycopg`；支持 `--dry-run`） |
| 创建/校验备份 | `.venv\Scripts\adsb.exe backup create` / `verify <zip>` | 打包并校验机场图与 14 张业务表 |
| 重新构建前端 | `pnpm --dir frontend/workbench build` | 仅前端源码更新后需要执行，输出至 `src/airport_workbench/web_dist/` |

## 文档索引

- **科研架构设计**：[研究数据与滑行时间预测实验架构](docs/research/architecture.md)
- **Phase 3**　[滑行时间预测框架、基准实验与开发计划](docs/research/phase-3-taxi-prediction.md)
- **部署、备份与故障排查**：[环境重建、数据迁移与故障恢复](docs/guides/operations.md)
- **业务操作指南**：[快速上手总览](docs/guides/quickstart.md)（分册：[机场图](docs/guides/quickstart_airport_surface.md) · [数据源](docs/guides/quickstart_data_source.md) · [路径匹配与科研导出](docs/guides/quickstart_matching.md)）
- **交互与快捷键**：[航班与路径表格巡检](docs/workbench/flight_inspection.md) · [工作台快捷键](docs/workbench/keyboard_shortcuts.md) · [航班字段修改流程](docs/workbench/flight_field_updates.md)
- **算法与数据设计**：[机场图数据设计](docs/algorithm/airport_surface.md) · [路径匹配算法](docs/algorithm/path_map.md) · [Edge-DTW 原理](docs/algorithm/edge_dtw.md) · [Max-Plus 形式化](docs/algorithm/edge_dtw_math.md) · [性能优化说明](docs/algorithm/path_map_performance.md) · [SQL 规范](sql/README.md)
- **维护与历史排查**：[长期维护与 AI 接手指南](docs/maintenance/maintenance.md) · [Windows Access Violation 排查记录](docs/maintenance/windows_access_violation.md)
- **文档总索引**：[docs/README.md](docs/README.md)

## 开发与维护

项目采用四层单向架构并由自动化架构测试守护。后续修改代码、运行测试或交由 AI 编程助手维护前，请先阅读：

- [长期维护与 AI 接手指南](docs/maintenance/maintenance.md)（架构总览、模块定位、按改动范围的测试验收命令与测试库隔离要求）
- [项目开发规范](AGENTS.md) · [前端规范](frontend/workbench/AGENTS.md) · [工作台设计规范](docs/workbench/workbench-design-system.md)
