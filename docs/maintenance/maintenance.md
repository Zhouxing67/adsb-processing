# 长期维护与 AI 接手指南

本文面向未来协助维护本项目的 AI 编程助手，以及具备基础 Python 能力的项目所有者，用于在短时间内理清架构、定位代码入口并安全完成修改与验收。

## 1. 项目定位与维护原则

- 运行定位：单用户、单机（Windows 为主）、专业机场地面轨迹分析与科研工作台。
- 维护目标：优先保持简单、稳定与可恢复；以最小改动修复实际问题，避免为假想需求引入新框架、新服务或新抽象层。
- 依赖克制：优先复用现有依赖（`pyproject.toml` 与 `frontend/workbench/package.json`）与单机基础设施（PostgreSQL + 本地 JSON 图），不引入额外守护进程或云依赖。
- 尊重契约：保持现有业务语义、CLI 参数、OpenAPI 契约与四层单向依赖边界。

## 2. 架构概览

项目执行严格的单向分层架构，由 `tests/test_architecture.py` 自动守护：

```mermaid
flowchart TB
    CLI["CLI 装配与入口 (src/adsb_cli/)<br/>WorkflowGroup 延迟加载: surface / match / graph / workbench / backup / doctor"]
    L3["L3 前端工作台 (frontend/workbench/src/)<br/>React 18 + TypeScript + deck.gl + TanStack Query + Zustand<br/>构建产物 -> src/airport_workbench/web_dist/"]
    L2["L2 应用服务层 (src/airport_workbench/)<br/>shared <- graph | shared <- routes <- flights<br/>FastAPI + Uvicorn (静态托管 web_dist + /api/*)"]
    L1["L1 核心领域与算法层<br/>airport_surface / path_map (纯算法，零 Web/DB 依赖)<br/>flight / route_library (仅依赖 db) | match_pipeline"]
    L0["L0 基础设施层<br/>config (通用 TOML/DB 校验) | db (PG 连接池) | utils"]
    PG[("PostgreSQL 16+<br/>DDL 唯一事实来源: sql/schema/")]
    JSON[("机场图 JSON<br/>Schema v2 + graph_id 内容哈希")]

    CLI --> L2
    CLI --> L1
    L3 -- "HTTP /api/* (OpenAPI 生成类型)" --> L2
    L2 --> L1
    L1 --> L0
    L0 --> PG
    L1 --> JSON
```

## 3. 常见维护需求定位

| 需要修改的内容 | 优先查看的目录或模块 |
|---|---|
| 机场图构建（OSM） | `projects/adsb-processing/src/adsb_processing/airport_surface/traffic_builder.py`、`src/adsb_cli/graph.py` |
| 机场图编辑 | `src/airport_workbench/graph/`、`frontend/workbench/src/features/graph-editor/` |
| 匹配算法 | `projects/adsb-processing/src/adsb_processing/path_map/`（`matcher.py`、`path.py`、`engine/edge_dtw.py`、`engine/router.py`、`engine/candidates.py`） |
| 匹配参数与配置 | `projects/adsb-processing/src/adsb_processing/path_map/models.py`（`MatchConfig`）、`src/adsb_cli/settings.py`、`config.example.toml` |
| 航班查询与分页 | `projects/adsb-processing/src/adsb_processing/flight/`（`database.py`、`catalogue.py`）、`src/airport_workbench/flights/`、`frontend/workbench/src/features/flights/` |
| 标签编辑与轨迹回填 | `projects/adsb-processing/src/adsb_processing/flight/od_backfill.py`、`src/airport_workbench/flights/`、`frontend/workbench/src/features/flights/ODBackfill.tsx`、`flightFieldUpdates.ts` |
| 路径库 | `projects/adsb-processing/src/adsb_processing/route_library/`、`src/airport_workbench/routes/`、`frontend/workbench/src/features/routes/` |
| 数据库结构 | `sql/schema/create_core_tables.sql`（唯一 DDL 来源；Python 仓储层禁止建表） |
| 地图渲染 | `frontend/workbench/src/features/map/`（`MapView.tsx`、`graphLayers.ts`、`trafficLayerData.ts`、`useDeckTrafficLayer.ts`） |
| 表格巡检与快捷键 | `frontend/workbench/src/app/useWorkspaceMapProjection.ts`、`features/flights/useFlightInspection.ts`、`features/routes/useRouteTableInspection.ts`、`domain/shortcuts.ts` |
| 地图导出（SVG/PNG） | `frontend/workbench/src/features/map/mapExport.ts`、`features/layout/MapToolbar.tsx` |
| 工作台布局与分屏 | `frontend/workbench/src/app/useWorkspaceLayout.ts`、`features/layout/WorkspaceFooter.tsx` |
| 启动与环境自检 | `start-workbench.bat`、`src/adsb_cli/doctor.py`、`src/adsb_cli/match.py`、`src/airport_workbench/server.py`、`frontend.py` |
| 备份与恢复 | `backup-workbench.bat`、`src/adsb_cli/backup.py`、`sql/schema/create_recovery_database.sql` |

## 4. 测试与验收命令

测试数据库隔离红线（必读）：
涉及数据库的自动化测试（`tests/flight_database_fixture.py` 中的 `reset_test_database()`）会执行 `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` 清空全部 7 张业务表。
默认连接 `DEFAULT_TEST_DATABASE_DSN`（`127.0.0.1:5432/adsb_test`），可通过环境变量 `ADSB_TEST_DATABASE_DSN` 覆盖。
仓库根目录存在 `config.local.toml` 时，测试夹具会在写入前核对工作台配置。同名库需要通过 PostgreSQL 的 `pg_control_system()` 确认属于不同集群。无法确认时停止，请改用独立异名测试库。该保护不覆盖配置之外的其他业务库。
运行任何数据库测试前，必须同时核对主机、端口与库名，确保它与 `config.local.toml` 中的真实业务库不是同一个实例——**切勿仅凭数据库名称（例如都叫 `adsb_test` 但端口不同，或反之）判断两者是否隔离**。

Windows 环境下直接调用 `.venv\Scripts\` 入口（避免 `uv run pytest` 触发同步或网络检查）：

备份恢复集成测试默认跳过。完整验收时另设 `ADSB_BACKUP_TEST_DSN` 指向具备建库权限的测试服务器。测试会新建随机命名的演练库，结束时清理。

| 检查项 | 命令 | 适用改动范围 |
|---|---|---|
| Python 局部/全量测试 | `.venv\Scripts\python.exe -m pytest -q tests/<目标测试>.py` 或 `-q` | 所有 Python 改动 |
| 架构边界测试 | `.venv\Scripts\python.exe -m pytest -q tests/test_architecture.py` | 任何前后端模块/导入/样式改动 |
| Python 代码风格 | `.venv\Scripts\ruff.exe check src projects/adsb-processing/src tests scripts` | 所有 Python 改动 |
| 完整 Python 类型检查 | `uv run --isolated --group graph-build --group dev ty check src projects/adsb-processing/src` | 所有 Python 改动（需在含 `graph-build` 依赖的隔离环境中执行，勿放宽规则或忽略 `traffic.data`） |
| OpenAPI 契约同步与校验 | `pnpm --dir frontend/workbench contracts:generate` / `contracts:check` | 任何后端 FastAPI 路由或 Pydantic DTO 改动 |
| 前端 Lint | `pnpm --dir frontend/workbench lint` | 所有前端改动 |
| 前端单元测试 | `pnpm --dir frontend/workbench test:unit` | 所有前端改动 |
| 前端设计契约检查 | `pnpm --dir frontend/workbench design:check` | 任何前端 UI/样式/组件改动 |
| 前端生产构建 | `pnpm --dir frontend/workbench build` | 所有前端改动（同步刷新 `web_dist/`） |
| 前端状态与设计浏览器门禁 | `pnpm --dir frontend/workbench test:state` / `test:design` | 交互状态或 UI 样式改动 |
| 端到端浏览器回归 | `pnpm --dir frontend/workbench test:browser` | 跨前后端完整流程改动（需先构建前端） |

*注：Windows PowerShell 下若 `pytest` 运行完毕却疑似挂起等待 EOF，改用 `cmd /c .venv\Scripts\python.exe -m pytest -q ...`。*

## 5. 核心维护约束

为避免多份文档产生规则分歧，具体开发约束以以下权威文件为准，修改代码前请直接阅读对应文件：

- 仓库总规范与分层约束：[AGENTS.md](../../AGENTS.md)
- 前端编码与组件约束：[frontend/workbench/AGENTS.md](../../frontend/workbench/AGENTS.md)
- 视觉与设计系统规范：[docs/workbench-design-system.md](../workbench/workbench-design-system.md)
- 自动化架构门禁实现：[tests/test_architecture.py](../../tests/test_architecture.py)
- 前端架构与契约细节：[frontend/workbench/README.md](../../frontend/workbench/README.md)
- 交互状态与字段更新契约：[docs/flight_inspection.md](../workbench/flight_inspection.md)、[docs/flight_field_updates.md](../workbench/flight_field_updates.md)、[docs/keyboard_shortcuts.md](../workbench/keyboard_shortcuts.md)
