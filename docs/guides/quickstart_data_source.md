# 主线二：数据源搭建与航班导入（PostgreSQL）

本主线负责初始化 PostgreSQL 数据仓库（`sql/schema/`）并将原始按月 ADS-B CSV 清洗入库。

针对原始数据体量庞大、存放在远程服务器，而日常分析在本地进行的场景，数据导入脚本设计为零项目依赖的单文件工具，可直接拷贝到存放原始 CSV 和 PostgreSQL 的服务器上运行。

核心表 DDL、分析与回滚 SQL 模板见 [数据库 SQL 规范](../../sql/README.md)；总览入口见 [快速上手总览](quickstart.md)。

```mermaid
flowchart LR
    subgraph Init["1. 首次建表（一次性）"]
        DDL["sql/schema/create_core_tables.sql"]
    end

    subgraph Server["2. 原位导入月度 CSV"]
        CSV["原始按月 .csv"]
        Ingest["ingest_csv_to_postgres.py<br/>+ airport_boundary.geojson<br/>(DuckDB spatial + psycopg)"]
        PG[("PostgreSQL 业务库")]
    end

    subgraph Local["3. 本地工作台访问"]
        Tunnel["直连 / SSH 端口转发"]
        Clients["主线三：Batch / Workbench<br/>DataGrip"]
    end

    DDL --> PG
    CSV --> Ingest --> PG
    PG --> Tunnel --> Clients
```

## 1. 初始化 PostgreSQL 数据库与核心表

在目标 PostgreSQL 16+（无需安装 PostGIS）中创建业务库（如 `adsb`），并执行核心建表脚本（建表 DDL 的唯一事实来源）：

```bash
psql "postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb" -v ON_ERROR_STOP=1 -1 -f sql/schema/create_core_tables.sql
```

执行后会创建 7 张核心业务表与索引：`public.flights`、`public.adsb_observations`、`public.ingest_batches`、`public.route_library`、`public.flight_match_results`、`public.match_issues` 与 `public.airports_od`。

## 2. 准备并导入原始按月 CSV

[scripts/ingest_csv_to_postgres.py](../../scripts/ingest_csv_to_postgres.py) 是带 PEP 723 内联依赖（仅 `duckdb` + `psycopg[binary]`）的独立单文件脚本，不依赖项目代码，也不执行建表 DDL。

### 2.1 部署与执行

只需将以下两个文件拷贝到同一目录（机器已安装 `uv`，首次运行可联网缓存依赖与 DuckDB `spatial` 扩展）：

1. `scripts/ingest_csv_to_postgres.py`
2. `data/Geojson/airport_boundary.geojson`

```bash
# 首次运行会在当前目录生成默认 ingest.toml，按需填写 [database]、[airport] 和 [[batches]] 后再次运行
uv run scripts/ingest_csv_to_postgres.py --config ingest.toml
```

| 参数 / 环境变量 | 默认值 | 说明 |
|---|---|---|
| `--config` | `ingest.toml` | TOML 配置文件路径（数据库连接、机场边界、速度阈值、`skip_existing` 与批次列表）。 |
| `--dry-run` | 关闭 | 仅用 DuckDB 扫描校验 CSV 并输出进/离港航班数与观测点数统计，不写入 PostgreSQL。 |
| `ADSB_PG_DSN` / `DATABASE_URL` | 可选 | 环境变量形式的 PostgreSQL 连接串；`ingest.toml` 留空时自动回退读取，避免明文密码。 |

### 2.2 检查导入结果

1. 先用 `--dry-run` 核对进/离港航班数、轨迹点数和主月份校验是否正常。
2. 正式导入完成后，可在 DataGrip / `psql` 中查询 `public.ingest_batches` 核对每月的 `arr_flights`、`dep_flights`、`arr_rows`、`dep_rows`；也可运行 `sql/analysis/analyze_surface_thresholds.sql` 检查地速与高度分布。

## 3. 初始化期间的重复导入与增量导入

先完成各月 CSV 导入，再按需执行 [观测精细过滤](../../sql/maintenance/prune_surface_observations.sql)，最后开始[物理匹配](quickstart_matching.md)。导入和过滤仅维护原始数据与航班摘要，不会清除旧匹配、调整路径引用或标记地面增强结果待重算。

| 场景 | 配置条件 | 实际写入与覆盖行为 | 是否可撤销 / 建议 |
|---|---|---|---|
| 增量导入新月份 | 新 `month` 不在 `public.ingest_batches` | 单事务写入当月 `adsb_observations`，按 `(movement, flight_id)` upsert `public.flights`，重算跨月航班起止时间与点数摘要，并在 `ingest_batches` 登记该月份。 | 可按 [sql/README.md](../../sql/README.md#2-回滚删除某个月份) 按 `source_month` 回滚。 |
| 重复运行同一月份（默认） | `ingest.toml` 中 `skip_existing = true`（默认） | 检测到该 `month` 已存在于 `public.ingest_batches` 时直接跳过，不修改任何表。 | 无写入风险。 |
| 强制重新导入已有月份 | 手动设置 `skip_existing = false` | 单事务内删除并重建该 `source_month` 的 `adsb_observations`；upsert `public.flights` 时会将新旧 `stand` / `org_runway` / `dst_runway` 合并去重（**若人工改过的机位与 CSV 原值不同，合并后会出现多值冲突，`stand` 会变为 `NULL` 并写入 `conflict_fields`**）；`od_review` 保留，已有的 `flight_match_results` 不会自动清除。 | **不可自动撤销。对已做过人工机位编辑的库强制重导前，务必先执行 [`backup-workbench.bat`](../../backup-workbench.bat)。** |

如果匹配后需要重新导入或跨月补充观测，请先备份原始数据和审校结果，清除旧匹配、路径及地面增强数据，再重新初始化并完整构建。不要依赖 `--resume`，它可能跳过已有记录。

## 4. 本地连接配置

在仓库根目录配置 `config.local.toml`（详见 [部署与运维指南](operations.md#12-从零部署步骤windows)）：

```toml
[database]
dsn = 'postgresql+psycopg://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb'
```

- 连接远程服务器 PostgreSQL 时，先建立 SSH 端口转发，本地 `dsn` 仍指向 `127.0.0.1:5432`：
```powershell
  ssh -L 5432:127.0.0.1:5432 user@your-server
```
- 使用 DataGrip 查看或执行分析脚本时，直接连接同一 PostgreSQL 实例即可（远程时启用 SSH Tunnel）。
