# 快速上手总览

本项目由机场图与数据源两条可独立维护的前置主线，汇入路径匹配与工作台分析核心主线：

```mermaid
flowchart LR
    M1["主线一：AirportSurface<br/>自动建图 / 人工修订<br/>产出：zbaa_final.json"] --> M3["主线三：路径匹配与审校<br/>Batch 批处理 / Workbench 工作台 / 科研导出"]
    M2["主线二：数据源管理<br/>SQL 建表 / 单文件导入 CSV<br/>产出：PostgreSQL 业务库"] --> M3
```

## 三条主线操作指南

按当前要完成的业务直接进入对应分册：

| 主线 | 指南文档 | 核心职责与产出 |
|---|---|---|
| 1. AirportSurface 机场图 | [机场图构建与人工修订](quickstart_airport_surface.md) | 从 OSM 自动建图或在浏览器人工修订拓扑与属性，产出 `_final.json`（不依赖 PostgreSQL），按需导出机场 OD 字典。 |
| 2. 数据源管理 | [数据源搭建与航班导入](quickstart_data_source.md) | 初始化 PostgreSQL 核心表 DDL，通过独立单文件 DuckDB `spatial` 脚本导入原始按月 CSV，理解重复与增量导入语义。 |
| 3. 路径匹配与科研导出 | [路径匹配、审校与科研导出指南](quickstart_matching.md) | 运行 Batch 离线批处理、路径库入库、Workbench 人工审校与轨迹比对，以及 SVG/PNG/OD 科研成果导出。 |
| 4. 地面增强与端到端运行 | [全流程运行指南](full_pipeline.md) · [地面业务命令](quickstart_surface.md) | 按标准顺序串联路径匹配、过站预筛与六时刻、参考库分解、离线推断与快照备份。 |

## 环境部署、备份与故障排查

首次部署、数据资产清单、备份恢复、换电脑迁移以及启动异常排查，已集中维护在：

- [环境重建、数据迁移与故障恢复](operations.md)
- 日常使用可直接双击根目录 [`start-workbench.bat`](../../start-workbench.bat) 与 [`backup-workbench.bat`](../../backup-workbench.bat)，并用 `.venv\Scripts\adsb.exe doctor` 做只读自检。
