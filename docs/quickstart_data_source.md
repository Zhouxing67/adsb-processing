# 主线二：数据源搭建与航班导入（PostgreSQL）

本主线负责搭建 PostgreSQL 数据仓库（`sql/schema/`）并将原始按月 ADS-B CSV 清洗入库。

针对**原始数据体量庞大、存放在远程服务器，而日常开发在本地进行**的场景，数据导入脚本设计为**零项目依赖的单文件工具**，直接在存放原始 CSV 和 PostgreSQL 的远程服务器上运行，无需在服务器部署整个仓库，也无需把原始 CSV 拉取到本地。

> 核心表 DDL、分析与导出 SQL 模板见 [数据库 SQL 规范](../sql/README.md)；总览入口见 [快速上手总览](quickstart.md)。

```mermaid
flowchart LR
    subgraph Init["1. 首次建库（一次性）"]
        DDL["sql/schema/create_core_tables.sql"]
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
psql postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb -f sql/schema/create_core_tables.sql
psql postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb_test -f sql/schema/create_core_tables.sql
```

已有数据库升级观测点编辑功能时，也需重新执行此脚本，为观测点补充稳定 ID。该升级会更新存量观测表，请在工作台停止写入时执行。

执行后会创建核心业务表与索引：`public.flights`、`public.adsb_observations`、`public.ingest_batches`、`public.route_library`、`public.flight_match_results`、`public.match_issues` 与 `public.airports_od`。

---

## 2. 远程服务器导入原始按月 CSV

[scripts/ingest_csv_to_postgres.py](../scripts/ingest_csv_to_postgres.py) 是带 PEP 723 内联依赖声明（仅 `duckdb` + `psycopg[binary]`）的独立单文件脚本，**不依赖项目代码，不执行建表 DDL**。

### 2.1 部署方式

只需将以下两个文件拷贝到远程服务器同一目录（前提：服务器已安装 `uv` 且首次运行可联网缓存依赖与 DuckDB `spatial` 扩展）：

1. `scripts/ingest_csv_to_postgres.py`
2. `data/Geojson/airport_boundary.geojson`

### 2.2 执行导入

```bash
# 首次运行会在当前目录生成默认 ingest.toml，按需修改 [database]、[airport] 和 [[batches]] 后再次运行
uv run ingest_csv_to_postgres.py --config ingest.toml
```

命令行参数说明：

| 参数 / 环境变量 | 默认值 | 说明 |
|---|---|---|
| `--config` | `ingest.toml` | TOML 配置文件路径（包含数据库连接、机场边界、过滤阈值及批次列表）。 |
| `--dry-run` | 关闭 | 仅用 DuckDB 扫描验证 CSV 并打印统计，不写入 PostgreSQL。 |
| `ADSB_PG_DSN` / `DATABASE_URL` | 可选 | 环境变量形式的 PostgreSQL 连接串，可替代配置文件中的明文密码。 |

### 2.3 内部执行机制与幂等性

1. **前置校验（fail-fast）**：先连接 PG 检查核心表是否已就绪（未建表立刻报错退出）。
2. **DuckDB 内存流式清洗**：通过 DuckDB `spatial` 扩展多线程读取原始 CSV，完成 bbox 预筛、`ST_Contains` 空间裁剪、低速过滤、北京时间转 UTC、轨迹点去重与按航班聚合（不产生本地中间文件）。
3. **单事务原子入库**：在单事务内替换当月观测点（`DELETE` + `COPY FROM STDIN`）、upsert `public.flights` 并更新 `public.ingest_batches`。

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
