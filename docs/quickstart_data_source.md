# 主线二：数据源搭建与航班导入（PostgreSQL）

本主线负责搭建 PostgreSQL 数据仓库（`sql/schema/`）并将原始按月 ADS-B CSV 清洗入库。

针对**原始数据体量庞大、存放在远程服务器，而日常开发在本地进行**的场景，数据导入脚本设计为**零项目依赖的单文件工具**，直接在存放原始 CSV 和 PostgreSQL 的远程服务器上运行，无需在服务器部署整个仓库，也无需把原始 CSV 拉取到本地。

> 核心表 DDL、分析与导出 SQL 模板见 [数据库 SQL 规范](../sql/README.md)；总览入口见 [快速上手总览](quickstart.md)。

```mermaid
flowchart LR
    subgraph Init["1. 首次建库（一次性）"]
        DDL["sql/schema/01_core_tables.sql"]
    end

    subgraph Server["2. 远程服务器原位导入"]
        CSV["原始按月 .csv（多 GB）"]
        Ingest["ingest_csv_to_postgres.py<br/>+ airport_boundary.geojson<br/>(DuckDB spatial + psycopg)"]
        PG[("PostgreSQL (adsb)")]
    end

    subgraph Local["3. 本地开发机访问"]
        Tunnel["SSH 端口转发 / 直连"]
        Clients["主线三：Batch / Workbench<br/>DataGrip"]
    end

    DDL --> PG
    CSV --> Ingest --> PG
    PG --> Tunnel --> Clients
```

---

## 1. 初始化 PostgreSQL 数据库

在目标 PostgreSQL 16+（无需安装 PostGIS）中创建业务库与测试库（推荐命名为 `adsb` 与 `adsb_test`），并执行核心建表脚本（**建表 DDL 的单一事实来源**）：

```bash
psql postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb -f sql/schema/01_core_tables.sql
psql postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb_test -f sql/schema/01_core_tables.sql
```

执行后会创建核心业务表与按月分区函数：`public.flights`、`public.adsb_observations`（按 `ts` 按月分区）、`public.ingest_batches`、`public.route_library`、`public.route_flight_matches`、`public.match_issues` 与 `public.ensure_observations_month_partition()`。

---

## 2. 远程服务器导入原始按月 CSV

[scripts/ingest_csv_to_postgres.py](../scripts/ingest_csv_to_postgres.py) 是带 PEP 723 内联依赖声明（仅 `duckdb` + `psycopg[binary]`）的独立单文件脚本，**不依赖项目代码，不执行建表 DDL**。

### 2.1 部署方式

只需将以下两个文件拷贝到远程服务器同一目录（前提：服务器已安装 `uv` 且首次运行可联网缓存依赖与 DuckDB `spatial` 扩展）：

1. `scripts/ingest_csv_to_postgres.py`
2. `data/Geojson/airport_boundary.geojson`

### 2.2 执行导入

```bash
export ADSB_PG_DSN='postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb'
uv run ingest_csv_to_postgres.py /path/to/M_adsb_data_2024-06-2.csv
```

常用参数说明：

| 参数 / 环境变量 | 默认值 | 说明 |
|---|---|---|
| `ADSB_PG_DSN` / `DATABASE_URL` / `--pg-dsn` | 必填（本地回退 `config.local.toml`） | PostgreSQL 连接串；推荐用环境变量避免密码留在命令行历史。 |
| `--source-month` | 自动从文件名推断 `YYYY-MM` | 批次月份标签，如 `2024-06`。 |
| `--boundary-path` | 自动查找当前目录/脚本目录的 `airport_boundary.geojson` | 机场边界 GeoJSON 路径。 |
| `--airport-name` / `--airport-iata` | `北京首都` / `PEK` | 目标机场中文名与 IATA 代码。 |
| `--max-groundspeed-kt` | `30.0` | 场面低速过滤阈值（节，内部已完成 `km/h -> kt` 换算）。 |
| `--skip-existing` | 关闭 | 若 `public.ingest_batches` 已有该月份记录，直接跳过不扫描 CSV。 |
| `--dry-run` | 关闭 | 仅用 DuckDB 扫描过滤并打印统计，不连接或写入 PostgreSQL。 |
| `--note` | 无 | 写入 `public.ingest_batches.note` 的备注。 |

### 2.3 内部执行机制与幂等性

1. **前置校验（fail-fast）**：先连接 PG 检查核心表与分区函数是否已就绪（未建表立刻报错退出），随后断开连接。
2. **DuckDB 内存流式清洗**：通过 DuckDB `spatial` 扩展多线程读取原始 CSV，完成 bbox 预筛、`ST_Contains` 空间裁剪、低速过滤、北京时间转 UTC、轨迹点去重与按航班聚合（不产生本地中间文件）。
3. **单事务原子入库**：确保对应 UTC 月分区存在后，在单事务内替换当月观测点（`DELETE` + `COPY FROM STDIN`）、upsert `public.flights` 并更新 `public.ingest_batches`。同一 `source_month` 可安全幂等重跑，**完整保留工作台人工修正的 `stand_override`**。

---

## 3. 本地开发机连接配置

### 3.1 配置 `config.local.toml`

在本地仓库根目录复制并编辑配置模板：

```powershell
if (-not (Test-Path config.local.toml)) { Copy-Item config.example.toml config.local.toml }
```

```toml
[database]
dsn = 'postgresql+psycopg://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb'
```

- 连接远程服务器上的 PostgreSQL 时，先建立 SSH 端口转发，本地 `dsn` 仍指向 `127.0.0.1:5432`：
  ```powershell
  ssh -L 5432:127.0.0.1:5432 user@your-server
  ```
- 运行本地测试默认连接 `adsb_test` 库，可通过环境变量 `ADSB_TEST_DATABASE_DSN` 覆盖。

### 3.2 连接 DataGrip（可选）

1. 在 DataGrip 中新建 **PostgreSQL** 数据源。
2. 填入主机 `127.0.0.1`、端口 `5432`、数据库 `adsb` 及账号密码（连接远程服务器可直接在 **SSH/SSL** 标签页启用 SSH Tunnel）。
3. 点击 **Test Connection** 即可与本地工作台、批处理脚本并发读写同一数据库。质量检查与回滚 SQL 模板见 [sql/README.md](../sql/README.md)。
