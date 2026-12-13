# 数据库 SQL 规范与使用指南（PostgreSQL）

本目录统一维护 PostgreSQL（`adsb` / `adsb_test`）的核心 DDL、质量检查与导出查询模板，供 DataGrip / `psql` 直接执行。

## 目录结构

| 路径 | 用途 |
|---|---|
| `schema/create_core_tables.sql` | 核心业务表显式 DDL（单一事实来源：`flights`、`adsb_observations`、`ingest_batches`、`route_library`、`flight_match_results`、`match_issues`、`airports_od`）。 |
| `schema/create_recovery_database.sql` | `adsb backup restore` 创建隔离恢复库时使用的可信 DDL 模板。 |
| `schema/migrate_od_completion.sql` | 历史 OD 补全视图迁移脚本（幂等，将旧视图已采纳值回填至 `flights` 并移除旧视图）。 |
| `analysis/analyze_surface_thresholds.sql` | 只读查询地速、高度分布和各阈值的保留率。 |
| `maintenance/prune_surface_observations.sql` | 全库删除超阈值观测，再删除有效点少于 6 个的航班及其观测，默认提交。 |
| `export/list_distinct_stands.sql` | 查询去重机位清单，结果可导出为 CSV。 |

初始化新库时，从仓库根目录执行以下命令，创建核心业务表和索引。

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f sql/schema/create_core_tables.sql
```

## OD 补全迁移

已有数据库升级时，在停止旧版工作台后执行一次：

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f sql/schema/migrate_od_completion.sql
```

迁移会先将旧视图中仍有效的已采纳值写入 `flights.stand` 及本场跑道字段
（离港 `org_runway`、进港 `dst_runway`），保留撤销所需的审校记录，然后删除
`flight_od_candidates` 视图。脚本可重复执行；不采纳待复核或已驳回的候选。

运行时的候选由仓储查询生成。采纳直接填充空字段；筛选、导出和匹配读取同一航班字段，
不再用审校记录替代字段值。`od_review` 只保存审校决定和撤销信息；显式修改机位会清除
该机位的旧补全决定。已写入的值不会因之后路径被拒绝而自动消失。

## 核心表与约定

- **`public.flights`**：航班主表（主键 `flight_pk`，业务唯一键 `(movement, flight_id)`），保存航班静态元数据、机位（`stand`）、起止时间/点数摘要及多值冲突记录（`conflict_fields`）。
- **`public.adsb_observations`**：进/离港合并的场面轨迹窄表，配 `(flight_pk, ts)` 复合索引与 `source_month` 索引。
- **`public.ingest_batches`**：按月入库台账表，记录源文件、导入时间及进/离港行数与航班数。
- **`public.route_library`**：滑行路径库表，配 OD 复合索引 `idx_route_library_od (graph_id, movement, stand_ref, runway_ref)`。
- **`public.match_issues`**：工作台归档的匹配异常航班表。
- **时区与单位约定**：
  - 所有时间列统一存 `TIMESTAMPTZ`（原始北京时间按 `Asia/Shanghai` 解析入库）。
  - `groundspeed` 单位为节（`kt`），在入库清洗阶段完成 `km/h -> kt` 换算。

## 常见操作流程

### 1. 直接从原始 CSV 导入一个月份（支持远程服务器单文件独立运行）

[scripts/ingest_csv_to_postgres.py](../scripts/ingest_csv_to_postgres.py) 是零项目依赖的 PEP 723 单文件脚本（内部采用 **DuckDB `spatial` + `psycopg`**），**不负责建表**（运行前需已对目标库执行 `sql/schema/create_core_tables.sql`）。在存放原始 CSV 和 PostgreSQL 的远程服务器上，只需拷贝该脚本与 `data/Geojson/airport_boundary.geojson` 到同一目录即可执行（完整说明见 [数据源搭建与航班导入](../docs/quickstart_data_source.md)）：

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
