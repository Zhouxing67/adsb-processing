# 数据仓库重构与业务变更说明（2026-12-16）

## 1. 背景与目标

本次重构旨在消除 `public.flights`、`public.adsb_observations`、`public.flight_match_results` 与异常表之间的历史设计不对称与冗余列，明确“原始元数据留痕”与“本场权威 OD”的边界，将观测点剪枝与编辑统一为软删除机制，并增强入库冲突告警与两阶段匹配可观测性。

本次升级采用**清库重建并重新导入**的方式，不保留旧迁移脚本（已移除历史 `sql/schema/migrate_od_completion.sql`）。

---

## 2. 数据库表结构变更

所有 DDL 均维护在 [create_core_tables.sql](file:///d:/code/adsb-processing/sql/schema/create_core_tables.sql)。

### 2.1 `public.flights`
- **新增列**：
  - `org_stand TEXT`、`dst_stand TEXT`：保留原始起降两端机位（对应原始 CSV 的 `dep_stand_position` / `arr_stand_position`），与 `org_runway` / `dst_runway` 完全对称。
  - `runway TEXT`：本场权威跑道（离港初始化自 `org_runway`，进港初始化自 `dst_runway`），与 `stand` 完全对称；同步新增索引 `idx_flights_runway`。
- **移除列**：
  - `stand_updated_at`（字段级变更时间统一由 `od_review` 承载）、`stand_count`、`number_count`（去重计数冗余列）。
- **约束强化**：
  - `conflict_fields` 增加 `CHECK` 约束，严格限定只允许记录 `"stand"` 和/或 `"runway"` 两个 key，不再记录 `number` 或旧列名（`dep_stand_position`/`arr_stand_position`/`org_runway`/`dst_runway`）。

### 2.2 `public.adsb_observations`
- **新增列**：
  - `deleted BOOLEAN NOT NULL DEFAULT FALSE`：软删除标记。
- **索引调整**：
  - `idx_adsb_observations_flight_ts` 调整为部分索引 `ON public.adsb_observations (flight_pk, ts) WHERE NOT deleted`。

### 2.3 `public.match_issues` → `public.issues`
- 表名统一更名为 `public.issues`，作为航班级异常统一归档表，同时承接**入库阶段元数据冲突**（`graph_id = NULL`）与**工作台人工归档的问题航班**。

### 2.4 `public.flight_match_results`
- **移除列**：
  - `source`（触发入口标记）、`match_source`（历史空壳列）。
- **新增列**：
  - `phase1_succeeded BOOLEAN`、`phase2_succeeded BOOLEAN`：采用三态布尔值记录两阶段匹配结果：
    - `TRUE`：该阶段执行并成功
    - `FALSE`：该阶段执行但失败
    - `NULL`：该阶段未执行（例如一阶段直接成功返回时 `phase2_succeeded = NULL`；或进入二阶段前因无候选边 / 源标签冲突失败时 `phase2_succeeded = NULL`）

---

## 3. 核心业务逻辑变更

### 3.1 业务层严格隔离 `org_*` / `dst_*`
- 除最底层建表 DDL、入库脚本（`scripts/ingest_csv_to_postgres.py`）和 ORM 表定义（`src/flight/tables.py`）外，**所有业务代码均无法感知 `org_runway`、`dst_runway`、`org_stand`、`dst_stand` 的存在**，统一只读写本场 `stand` 与 `runway`。
- 手工修改或轨迹回填 OD 时，只更新 `flights.stand` / `flights.runway` 及 `od_review` / `conflict_fields`，不再改动原始 `org_*` / `dst_*` 元数据。
- 该边界已纳入架构测试守护（`tests/test_architecture.py::test_business_code_only_uses_local_stand_and_runway`）。

### 3.2 CSV 入库与冲突处理（`scripts/ingest_csv_to_postgres.py`）
- **边界粗滤保持硬丢弃**：机场地理边界之外的点位仍在入库前直接过滤丢弃，不写入数据库。
- **全字段元数据冲突写入 `public.issues`**：同一 `(movement, flight_id)` 在聚合（含跨月合并）时，只要**任意元数据字段**（`number`、`a_num`、`r_type`、`org_name`、`dst_name`、`org_runway`、`dst_runway`、`org_stand`、`dst_stand`、`sche_dep`、`sche_arr`、`actual_dep`、`actual_arr` 等）出现多值冲突，主表对应列置 `NULL`，并自动写入/更新 `public.issues`，在 `reason` 中列出具体冲突字段（如 `元数据冲突: a_num, r_type`）。
- **`flights.conflict_fields` 专注本场 OD**：仅记录本场 `stand` 与 `runway` 的冲突候选值，供匹配器拦截（`INVALID_OD`）和人工/回填消解。
- **前置表校验**：`REQUIRED_TABLES` 已纳入 `public.issues`，缺表时前置 fail-fast。

### 3.3 观测点软删除与表面剪枝
- **工作台观测点删除**：`FlightObservationRepository.edit(..., anchor_id=None)` 改为软删（`UPDATE public.adsb_observations SET deleted = TRUE`），同步按 `NOT deleted` 重算 `flights` 汇总并失效该航班的 `flight_match_results`。
- **轨迹读取与统计过滤**：所有轨迹加载、批处理匹配、航班详情、`ingest_csv_to_postgres.py` 跨月汇总重算及 `sql/analysis/analyze_surface_thresholds.sql` 均统一过滤 `NOT deleted`。
- **表面阈值剪枝（`sql/maintenance/prune_surface_observations.sql`）**：改为全软删方案：
  1. 超地速/高度阈值的观测点置 `deleted = TRUE`，并按 `NOT deleted` 重算受影响航班汇总；
  2. 对剩余有效点 `< 6` 的航班，将其残留观测全部置 `deleted = TRUE`，并将航班汇总清零（`point_count = 0`, `effective_point_count = 0`, `start_time = NULL`, `end_time = NULL`）；
  3. 失效受影响航班在各图下的旧 `flight_match_results`，不再物理删除 `flights`、`adsb_observations` 或 `issues`。

### 3.4 运维与体检同步
- `adsb doctor`（`src/cli/doctor.py`）更新必备表与字段检查清单（`flights.runway`、`adsb_observations.deleted`、`issues`、`flight_match_results.phase1_succeeded` / `phase2_succeeded`）。
- `adsb backup`（`src/cli/backup.py`）同步将快照表清单中的 `match_issues` 更新为 `issues`，并在 `restore` 命令中新增 `--force-cover` 选项支持同库原子覆盖（先在临时库恢复校验，再踢连接并重命名切换，图文件哈希一致时静默跳过）。

---

## 4. 升级与重导操作步骤

1. 清空或重建目标 PostgreSQL 数据库。
2. 执行核心建表脚本初始化新表结构：
   ```bash
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f sql/schema/create_core_tables.sql
   ```
3. 使用更新后的导入脚本重新导入月度 CSV 数据：
   ```bash
   uv run scripts/ingest_csv_to_postgres.py --config ingest.toml
   ```
4. 如需执行地速/高度阈值剪枝，运行软删版剪枝脚本：
   ```bash
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f sql/maintenance/prune_surface_observations.sql
   ```
5. 运行环境体检确认表结构完整：
   ```bash
   adsb doctor
   ```
