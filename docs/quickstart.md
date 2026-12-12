# 快速上手总览

本项目由**三条相对独立的工作主线**组成：主线一（机场图）与主线二（数据源）各自独立维护产物，主线三（路径匹配）加载两者输出执行核心计算与可视化。

```mermaid
flowchart LR
    M1["主线一：AirportSurface<br/>自动建图 → 人工修订<br/>产出：zbaa_final.json"] --> M3["主线三：路径匹配<br/>Batch 批处理 / Workbench 工作台"]
    M2["主线二：数据源管理<br/>SQL 建库 → 远程单文件导入 CSV<br/>产出：PostgreSQL (adsb)"] --> M3
```

---

## 三条主线操作指南

按你当前要做的任务，直接进入对应指南：

| 主线 | 指南文档 | 核心职责与产出 |
|---|---|---|
| **1. AirportSurface 处理** | **[机场图构建与人工修订](quickstart_airport_surface.md)** | 从 OSM 自动建图、浏览器人工修复拓扑与属性，产出已确认的 `_final.json`（不依赖 PostgreSQL）。 |
| **2. 数据源管理** | **[数据源搭建与航班导入](quickstart_data_source.md)** | 初始化 PostgreSQL 建表 DDL，在远程服务器用单文件 DuckDB `spatial` 脚本导入原始按月 CSV，配置本地/DataGrip 连接。 |
| **3. 路径匹配（核心任务）** | **[路径匹配运行指南](quickstart_matching.md)** | 加载机场图与数据源，通过 **Batch** 快速离线出结果并沉淀路径库，通过 **Workbench** 进行可视化对比、机位编辑与结果汇总。 |

---

## 本地开发环境公共准备

新电脑首次 `git clone` 仓库后，在仓库根目录执行以下公共初始化步骤：

### 1. 前置工具
- **Python 3.13**（`>=3.13,<3.14`）与 **[uv](https://docs.astral.sh/uv/)**
- **PostgreSQL 16+**（本地安装或通过 SSH 隧道连接远程服务器，无需安装 PostGIS）
- **Node.js** 与 **pnpm**（使用机场图编辑器或航班工作台时需要；仅运行 Batch 可跳过）

### 2. 安装 Python 依赖与本地配置

```powershell
uv sync
if (-not (Test-Path config.local.toml)) { Copy-Item config.example.toml config.local.toml }
```

`cli.settings.load_settings()` 为机场图 OD 导出、路径匹配和路径库命令装配业务配置。`config` 只提供通用 TOML 读取和数据库配置校验。

编辑 `config.local.toml`，配置机场图路径与数据库连接串：

```toml
graph_path = 'data/graphs/zbaa_final.json'

[database]
dsn = 'postgresql+psycopg://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb'
```

### 3. 构建浏览器前端（机场图编辑器与航班工作台共用）

```powershell
pnpm --dir frontend/workbench install --frozen-lockfile
pnpm --dir frontend/workbench build
```

构建产物写入 `src/airport_workbench/web_dist/`（Git 忽略）；首次部署或拉取前端更新后执行一次即可。

---

## 常见问题

- **数据库连接失败**：确认 PostgreSQL 已启动（连远程时 SSH 隧道已开启）、`config.local.toml` 中 `database.dsn` 正确，且已按 [主线二](quickstart_data_source.md) 执行 `sql/schema/create_core_tables.sql`。
- **提示 `No module named src.__main__`**：确认当前终端位于仓库根目录（而非 `frontend/workbench` 目录）。
- **页面提示前端尚未构建（HTTP 503）**：在仓库根目录执行上方前端 `pnpm build` 命令后重启后端服务。
- **机场图加载失败**：检查 `config.local.toml` 中的 `graph_path` 路径与图文件校验报错。
