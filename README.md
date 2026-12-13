# ADS-B 航班路径匹配

项目使用 ADS-B 地面观测和机场路网，估计航班经过的有向边序列。当前工作流以首都机场（ZBAA）为例。Python 依赖由 `uv` 管理，浏览器工作台由独立的 Vite + `pnpm` 项目构建，数据持久化与并发访问由 **PostgreSQL** 提供支持。

## 日常使用（Windows）

1. **首次运行前准备**：在仓库根目录执行 `uv sync` 安装 Python 依赖；复制 `config.example.toml` 为 `config.local.toml` 并填写 `[database].dsn` 与 `graph_path`；确认 PostgreSQL 已执行 `sql/schema/create_core_tables.sql` 建表；如首次部署或前端更新后，执行 `pnpm --dir frontend/workbench build` 构建静态资源。
2. **日常启动**：直接双击根目录的 `启动工作台.bat`（无需 Node.js、pnpm 或手动打开终端，服务就绪后自动打开浏览器）。
3. **环境自检**：在仓库根目录执行 `.venv\Scripts\adsb.exe doctor`，一次检查 Python 环境、配置、机场图、PostgreSQL 连接与核心表、前端构建产物及端口可用性。
4. **正常退出**：在启动终端窗口按 `Ctrl+C`，等待服务优雅关闭后窗口自动退出；异常退出时窗口会暂停保留错误信息。
5. **重新构建前端**（仅前端代码变动时需要）：执行 `pnpm --dir frontend/workbench build`。
6. **常见启动失败处理**：
   - 缺少配置或字段错误：对照 `config.example.toml` 检查 `config.local.toml`。
   - 机场图缺失或损坏：核对 `config.local.toml` 中的 `graph_path`。
   - PostgreSQL 无法连接或缺少核心表：确认数据库服务已启动，并执行 `sql/schema/create_core_tables.sql`。
   - 缺少前端构建产物：执行 `pnpm --dir frontend/workbench build`。
   - 端口被占用：关闭占用端口的进程，或在 `config.local.toml` 中调整 `[workbench].port`。

## 备份与恢复（Windows）

完成一轮审校或准备升级前，保存机场图，等批量任务结束，双击 **`备份工作台.bat`**。看到“备份已校验”后，将 `outputs/backups/` 下新生成的 ZIP 复制一份到另一块磁盘。文件名中的时间为 UTC。备份不会自动删除，含未加密的航班数据，请妥善保管。

备份包含当前 `graph_path` 的机场图和同一数据库快照中的 7 张业务表，覆盖航班、轨迹点、导入记录、异常、路径库、匹配结果及 OD 字典。机位、OD 审核、路径状态和备注随表保存。未保存的编辑、其他图、导出文件、数据库角色和 `config.local.toml` 不包含在内。请另外安全保管配置和对应版本的项目代码。

在仓库根目录用 PowerShell 操作。以下示例先备份，再离线校验选定的文件。已有备份时可跳过第一行，并将文件名换成实际路径。

```powershell
.venv\Scripts\adsb.exe backup create
$zip = 'outputs/backups/adsb-20261213-061851-780832Z.zip'
.venv\Scripts\adsb.exe backup verify $zip
```

**恢复到新库**。仅使用自己保存的可信备份。准备同版本代码和有效的 `config.local.toml`，确认连接指向预期的 PostgreSQL 服务器。账号需要能连接维护库 `postgres` 并有建库权限。原业务库或图文件丢失时仍可恢复。

```powershell
.venv\Scripts\adsb.exe backup restore $zip --new-db adsb_recovered
```

1. 命令会先校验，再新建 `adsb_recovered`，按项目内的 `sql/schema/create_core_tables.sql` 建表并导入。机场图单独写入 `data/recovered/adsb_recovered.json`。已有同名库或图时拒绝覆盖。导入中断会回滚表和数据，可能留下空库。若提示失败，保持原配置，检查原因后换新库名重试。
2. 成功后先退出工作台，保留原配置副本。在 `config.local.toml` 顶部、所有分组之前设置或替换 `graph_path = 'data/recovered/adsb_recovered.json'`，再将 `[database].dsn` 中的库名改为 `adsb_recovered`。主机、端口和凭据保持不变。
3. 运行 `.venv\Scripts\adsb.exe doctor`，确认目标库、图和核心表正确，再启动工作台检查近期审校成果。需要切回时，退出工作台并还原原配置即可。两个数据库的后续编辑相互独立。

## 快速开始

项目分为 **机场图处理**、**数据源管理**、**路径匹配（Batch / Workbench）** 三条相对独立的主线。新电脑首次部署请先阅读 **[快速上手总览](docs/quickstart.md)**，再按需进入对应主线指南：

- **主线一（AirportSurface）**：[机场图构建与人工修订](docs/quickstart_airport_surface.md) —— OSM 自动建图与人工修复。
- **主线二（数据源管理）**：[数据源搭建与航班导入](docs/quickstart_data_source.md) —— PostgreSQL 建库与远程单文件 DuckDB `spatial` 导数。
- **主线三（路径匹配）**：[路径匹配运行指南](docs/quickstart_matching.md) —— Batch 离线批处理、路径库入库与 Workbench 可视化汇总。

完成初始化后，从仓库根目录使用统一命令行 `adsb` 运行常用任务（`uv run adsb --help` 查看全部子命令）：

| 任务 | 命令 | 说明 |
|---|---|---|
| 环境自检 | `.venv\Scripts\adsb.exe doctor` | 只读检查 Python、配置、机场图、PostgreSQL、前端构建产物与端口。 |
| 导入原始 CSV | `uv run scripts/ingest_csv_to_postgres.py --config ingest.toml` | 独立单文件脚本（DuckDB `spatial` + `psycopg`，首次运行自动生成默认 `ingest.toml`；支持 `--dry-run`）。 |
| 构建前端 | `pnpm --dir frontend/workbench build` | 编译浏览器工作台静态资源（首次或前端更新后执行）。 |
| 航班工作台 | `uv run adsb match workbench` | 筛选航班、编辑机位、提交匹配、轨迹对比与路径库审校（机场图只读）。 |
| 批量匹配 | `uv run adsb match batch` | 按进港、离港分别匹配并持久化到 PostgreSQL `public.flight_match_results`，本地输出 `summary.json`。用 `--workers 1` 可串行运行。 |
| 路径库入库 | `uv run adsb routes import` | 从 PostgreSQL `public.flight_match_results` 去重导入 `public.route_library`（支持 `--graph`、`--append`）。 |
| 路径库清空 | `uv run adsb routes clear --graph <图文件>` | 显示图 ID 和路径数量后确认清空，保留航班匹配结果；`--yes` 跳过确认。 |
| 机场图编辑 | `uv run adsb surface edit` | 检查和修复机场路网 JSON（传 `--output` 可另存修订版）。 |

## 文档导航

- **操作指南**：[快速上手总览](docs/quickstart.md) —— 公共环境准备及三条主线分册（[机场图](docs/quickstart_airport_surface.md) / [数据源](docs/quickstart_data_source.md) / [路径匹配](docs/quickstart_matching.md)）。
- **架构与算法**：
  - [机场图数据设计](docs/airport_surface.md) —— 拓扑、几何、来源区间、业务索引与版本控制。
  - [匹配算法](docs/path_map.md) —— 候选生成、有向对偶图转角约束、OD 约束与两阶段 Viterbi 解码。
- **开发指南与排查记录**：
  - [数据库 SQL 规范](sql/README.md) —— PostgreSQL 核心 DDL、质量检查与导出查询模板。
  - [机场图模块指南](src/airport_surface/README.md) —— `airport_surface` 文件职责与图字段约定。
  - [匹配模块开发指南](src/path_map/README.md) —— `path_map` 编程接口与模块职责。
  - [路径库模块指南](src/route_library/README.md) —— `route_library` 表结构、OD 索引查询与独立入库规则。
  - [Workbench 前端指南](frontend/workbench/README.md) —— 前端架构、OpenAPI 契约生成与回归测试。
  - [Windows Access Violation 排查记录](docs/windows_access_violation.md) —— 间歇性运行时内存损坏的纯 Python 复现样例与排查方法。
