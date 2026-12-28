# 数据库 SQL 规范与使用指南（PostgreSQL）

本目录统一维护 PostgreSQL（`adsb` / `adsb_test`）的核心 DDL、质量检查与导出查询模板，供 DataGrip / `psql` 直接执行。

## 目录结构

| 路径 | 用途 |
|---|---|
| `schema/create_core_tables.sql` | 核心业务表显式 DDL（单一事实来源：`flights`、`adsb_observations`、`ingest_batches`、`route_library`、`flight_match_results`、`issues`、`airports_od`）。 |
| `schema/create_recovery_database.sql` | `adsb backup restore` 创建隔离恢复库时使用的可信 DDL 模板。 |
| `analysis/analyze_surface_thresholds.sql` | 只读查询地速、高度分布和各阈值的保留率（仅统计未软删观测）。 |
| `maintenance/add_observation_rk.sql` | 在线迁移：为现有 `adsb_observations` 增加逻辑点排序列 `rk`、按同坐标首次出现次序回填未删除点并替换排序索引。 |
| `maintenance/prune_surface_observations.sql` | 仅在 CSV 导入后、首次匹配前执行。软删除超阈值观测，剩余有效点少于 6 个时软删除残留点并清零摘要。默认提交，不处理匹配、路径或地面增强结果。 |
| `export/list_distinct_stands.sql` | 查询去重机位清单，结果可导出为 CSV。 |

初始化新库时，从仓库根目录执行以下命令，创建核心业务表和索引。

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f sql/schema/create_core_tables.sql
```

## 核心表与约定

- **`public.flights`**：航班主表（主键 `flight_pk`，业务唯一键 `(movement, flight_id)`），保存航班静态元数据（含原始 `org_runway`/`dst_runway`/`org_stand`/`dst_stand`）、本场权威 OD（`runway`、`stand`）、起止时间/点数摘要、OD 冲突记录（`conflict_fields`，仅记录 `stand`/`runway`）及修订审计（`od_review`）。
- **`public.adsb_observations`**：进/离港合并的场面轨迹窄表，带 `rk` 逻辑点排序列与 `deleted` 软删除标记，配 `(flight_pk, rk, observation_id) WHERE NOT deleted` 部分索引与 `source_month` 索引。
- **`public.ingest_batches`**：按月入库台账表，记录源文件、导入时间及进/离港行数与航班数。
- **`public.route_library`**：滑行路径库表，配 OD 复合索引 `idx_route_library_od (graph_id, movement, stand_ref, runway_ref)`。
- **`public.issues`**：异常航班表（含入库阶段检测到的元数据冲突与工作台人工归档的问题航班）。
- **`public.flight_match_results`**：航班匹配结果表，含两阶段匹配标记（`phase1_succeeded`、`phase2_succeeded`）与诊断信息（`diagnostics`）。
- **时区与单位约定**：
  - 所有时间列统一存 `TIMESTAMPTZ`（原始北京时间按 `Asia/Shanghai` 解析入库）。
  - `groundspeed` 单位为节（`kt`），在入库清洗阶段完成 `km/h -> kt` 换算。

## 常见操作流程

### 1. 直接从原始 CSV 导入一个月份（支持远程服务器单文件独立运行）

[scripts/ingest_csv_to_postgres.py](../scripts/ingest_csv_to_postgres.py) 是零项目依赖的 PEP 723 单文件脚本（内部采用 **DuckDB `spatial` + `psycopg`**），**不负责建表**（运行前需已对目标库执行 `sql/schema/create_core_tables.sql`）。在存放原始 CSV 和 PostgreSQL 的远程服务器上，只需拷贝该脚本与 `data/Geojson/airport_boundary.geojson` 到同一目录即可执行（完整说明见 [数据源搭建与航班导入](../docs/guides/quickstart_data_source.md)）：

```bash
# 首次运行若缺少配置文件会自动生成 ingest.toml，按需填写 [database]、[airport]、[[batches]] 后再次执行
uv run scripts/ingest_csv_to_postgres.py --config ingest.toml
```

- 支持 `--config <path>`（默认 `ingest.toml`）与 `--dry-run`（仅用 DuckDB 扫描验证不写库）；连接串也可通过环境变量 `ADSB_PG_DSN` / `DATABASE_URL` 提供。

### 2. 回滚删除某个月份

```sql
BEGIN;
DELETE FROM public.adsb_observations WHERE source_month = '2024-07';
DELETE FROM public.flights f
WHERE f.source_month = '2024-07'
  AND NOT EXISTS (SELECT 1 FROM public.adsb_observations o WHERE o.flight_pk = f.flight_pk);
DELETE FROM public.ingest_batches WHERE source_month = '2024-07';
COMMIT;
```
