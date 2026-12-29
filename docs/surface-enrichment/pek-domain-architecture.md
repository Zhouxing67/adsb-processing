# 机场地面运行领域架构与 PEK 业务沉淀

**当前任务是第 0 层第二批，统一时间序观测 `TimedFix`。** 第一批 Matcher 逻辑序拆分已通过审查。Gemini 直接按[第二批实施说明](#timed-fix)执行，业务读取口径见 2.4。第 8 节用于判断影响范围，第 9 节记录暂缓事项。

### PEK 的定位

PEK 提供历史业务经验和验证样本。项目按具体流程或规则逐步形成自己的领域契约。遵循 [AGENTS.md](../../AGENTS.md)，业务层 0–5 描述计算依赖，代码层 L0–L3 约束包依赖。本次工作主要涉及 L1 与调用方，不能把航班或机场规则放入 L0 基础设施。

| 状态 | 开发依据 | 何时查原包 |
|---|---|---|
| 移植中 | 按适用历史流程追踪输入、决策和输出，保留来源及边界用例 | 新移植、历史口径未决时 |
| 验收中 | 复用专项记录和回归证据，核对业务合理性、适用范围、已知差异和缺口 | 仅补查影响结论的疑点 |
| 已验收，可自主演进 | 以项目契约、测试和实际数据为准。改进时单独说明受影响群体、预期收益和验证结果 | 仅在需要历史复现或解释历史行为时 |

[六时刻与过站](phase-c1.md)、[参考库](phase-c2.md)、[推断](phase-c3.md) 是已有证据。沿用其中已确认的决定，未核实部分按具体规则保留，不能笼统宣称全部业务已验收。无需为基础重构重做全量移植审计。直接移植实现仍受适配器隔离约束，已有明确项目契约和回归证据后可逐项迁入合适的领域包，不以清空 `pek_legacy` 为目标。

**重构与业务改进分开交付。** 重构对照当前项目行为，遇到可疑规则先记录，继续独立工作。新业务决定依据实际效果评估，例如时刻误差、路径准确率、覆盖率和置信度校准。工程方案标为“待验证”时，先通过对应差分再替换旧实现。已确认方向不代表已经上线。

历史资料见 [业务考据](pek-business-rules.md)、[数据快照](data-baseline.md) 和 [移植记录](pek-fidelity-plan.md)。本文基于静态核对，未重新跑库或测性能。

---

## 一、PEK 业务全景与自底向上依赖关系

整套 PEK 地面滑行业务由 **6 个自底向上的层级** 组成。每一层向上一层提供可信边界、物理证据或风控开关：

```text
第 5 层：离线路径推断与分级（给未入库/稀疏轨迹航班补路径）
          ▲ 依赖：参考路径库(4) + 滑行时间窗(3) + 拖拽/风险标签(2,3) + 稀疏轨迹(0)
第 4 层：参考航班两轮挑选 & 主路径分解（建 Stem / Exact / Link 参考库）
          ▲ 依赖：物理匹配结果(0) + 六时刻滑行窗(3) + 过站/共轨排除(1,2)
第 3 层：六时刻计算（ALDT/exit/AIBT/AOBT/entry/ATOT） & 疑似拖拽终判
          ▲ 依赖：共轨隔离(1) + 过站对与 OD(2) + 跑道高速段/机位停稳簇(1)
第 2 层：过站配对（Turnaround） & 多源 OD（机位/跑道）校验与补全
          ▲ 依赖：物理去重与共轨隔离(1) + 近机位停稳点/跑道轴线证据(1)
第 1 层：物理去重、共轨隔离 & 轻量轨迹运动学提取
          ▲ 依赖：原始航班表 + 原始 ADS-B + 机场路网几何(0)
第 0 层：基础事实与底层能力（flights、adsb_observations、AirportGraph、Matcher、shared）
```

### 各层职责与代码落点速览

| 层级 | 核心业务 | 代码落点 |
|---|---|---|
| **第 0 层** | 航班与观测基础事实、路网几何、物理匹配、通用共享底座 | `sql/schema/create_core_tables.sql`、`src/flight/`、`src/airport_surface/`、`src/match_pipeline/`、`src/surface_enrichment/shared/` |
| **第 1 层** | 同机同方向同秒物理去重、跨架次共轨隔离、跑道高速段与近机位停稳簇提取 | `src/flight/turnaround/`、`src/surface_enrichment/recovery/evidence.py`、`src/surface_enrichment/turnaround/evidence.py` |
| **第 2 层** | 同注册号严格时序过站配对（双向互指）、多源机位/跑道校验补全与冲突扣留 | `src/surface_enrichment/turnaround/`、`src/surface_enrichment/recovery/`、`src/pek_legacy/turnaround.py` |
| **第 3 层** | 六时刻计算（起降 / 跑道边界 / 轮挡）、滑行时长、过站机位变更与疑似拖拽四态终判 | `src/surface_enrichment/timing/`、`src/flight/timing/`、`src/pek_legacy/timing/`、`src/pek_legacy/stand_change.py` |
| **第 4 层** | 参考航班两轮质检挑选、`Exact → Stem + Link` 无损拓扑分解 | `src/surface_enrichment/reference/`、`src/pek_legacy/reference/`、`src/path_map/decomposition.py` |
| **第 5 层** | 稀疏轨迹清洗（LIS 去跳点 + 25 m 抽稀）、风险拦截、多级回退路径推断与置信度分级 | `src/surface_enrichment/inference/`、`src/pek_legacy/inference/` |

### 原版循环依赖与本项目无环拆解

原版 PEK 历史脚本存在两处实质性闭环（详见 [pek-business-rules.md](pek-business-rules.md)）：
1. **机位 ↔ 轮挡时刻 ↔ 过站配对三角耦合**：原版在 V1–V5 间多轮互相回写；
2. **共轨 ↔ 六时刻双向覆盖**：原版先算时刻再判共轨，随后回头覆盖时刻。

当前项目按以下顺序组织计算。结果可以回填已存在的过站记录，重跑依赖见第 8 节。
- 共轨成员在配对前隔离，六时刻保留标记为空的记录，禁止成为供体或补推成功。原包另有共轨处理，项目暂缓精细恢复的决定见 [C1 时序核验](phase-c1.md#L36)。
- 过站先用事件间隔与轻量停稳证据做初筛，**等第 3 层轮挡复核完成后，在批处理尾部完成最终的机位变更 / 疑似拖拽分级**。

---

## 二、第 0 层：基础事实、底层能力与架构决策

### 2.1 底层数据事实与核心口径（PEK 2024-06 ~ 2024-12）

- **数据规模**：`public.flights` 共 241,500 架次；`public.adsb_observations` 共 6,453,379 点，其中未软删（`NOT deleted`）5,230,121 点（覆盖 188,778 架次），软删（`deleted = TRUE`）1,223,258 点。
- **地速单位**：数据库 `groundspeed` 单位为 **节（kt）**；PEK 历史算法与 `GroundPoint` 内部统一按 **km/h** 计算（`× 1.852`）。
- **软删语义与覆盖断崖**：
  - 入库清洗按 `max_gs_kt = 30.0` 及去重点 `< 6` 软删了跑道高速段与极稀疏轨迹，导致 **52,722 班无有效低速轨迹**（例如 `2024-12` 离港 85.7% 原始即无 `≤ 30 kt` 点，有效覆盖仅 7.0%）。
  - 软删点中仍有大量高速起降证据。Matcher 仅读未删点。跑道诊断、跑道拟合与高程校准分别有同秒优先级、速度阈值及运行开关，详见 2.4。
- **排序契约**：Matcher 使用逻辑顺序 `rk`；但按 `rk` 排序存在大量负时间差，凡涉及**时间间隔、速度、跳变、动静切换**的运动学计算，一律按 `(ts, observation_id)` 排序。
- **字段语义与不对称缺失**：
  - `actual_arr` / `actual_dep` 实证为**起降时刻口径（≈ ALDT / ATOT）**，**绝非轮挡时刻（AIBT / AOBT）**；
  - `a_num`（注册号）0% 缺失；**进港 `stand` 缺失 36.51%** 而离港仅 0.16%；**离港 `runway` 缺失 10.53%** 而进港仅 1.15%。

### 2.2 现有代码痛点审计

1. **轨迹契约尚未完全分离**：批量匹配已改用无时间字段的 `MatchTrack`。单航班 `flight()` 仍按 `rk` 排列，`chronological_flights_batch()` 按真实时间排列，两者都返回 `Flight`。仅凭 `Flight` 类型无法判断顺序。第二批先统一地面增强的时间序点流，保留这两个接口的行为。
2. **多套航班 Read Model 分散**：`FlightRow`（ORM）、`Flight`、`FlightSummary` 与批处理专用投影 `TimeFlight`、`EventRow`、`RunwayRow`、`Evidence` 各自书写 `stand`/`runway` 清洗与 `conflict_fields` 过滤。
3. **`adsb_observations.deleted` 语义过载**：同一布尔列混装了“高速点裁剪”、“有效点 `< 6` 裁剪”和“工作台人工删除”三种含义。

### 2.3 已确认的目标架构（尚未全部实施）

> **核心结论**：采用 **“统一航班基础实体 + 独立强类型轨迹契约 + 保留有独立语义的跨表 Read Model + 纯空间能力下沉 `airport_surface`”**，不强行将所有业务收拢到一个支持懒加载轨迹的单一 `Flight` 对象。

1. **四条模型与职责边界**：
   - **航班基础实体（`Flight` / `FlightHeader`）**：脱离 ORM 表达航班身份（`flight_pk` / `(movement, flight_id)`）与基础业务属性，**允许无观测点独立存在**；统一基础字段规范化（保留原始/规范化值与 `stand_conflict` / `od_review` 标记分离，不在全局提前把冲突值抹为 `None`）。
   - **独立轨迹契约**：基础读取集中在 `flight.observations`。Matcher 使用 `FlightObservationRepository`，时间序流式读取复用调用方的 `Session`。专用 Reader 保留跨表、窗口和分母语义。
     - `MatchTrack` 保持非空，按 `(rk, ts, observation_id)` 排列。排序键可以只用于查询，`MatchPoint` 不暴露假时间。
     - `TimedFix`（真实时间序 `ts, observation_id`，显式区分有效点流与含软删全量点流，字段名显式带单位如 `speed_kt`、`altitude_m`）。
   - **专用跨表 Read Model**：保留 `TimeFlight`、`EventRow`、`RunwayRow`、`Evidence` 等承载跨表/特定阶段语义的轻量投影，保持现有 `REPEATABLE READ` + 分批 `yield_per` 流式架构，避免懒加载破坏事务快照或导致内存膨胀。
   - **`surface_enrichment/shared/` 归属拆分**：
     - **下沉至 `airport_surface`**：跑道定向几何（`DirectedAxis` 纯几何部分）、机位锚点（`stand_anchors`）、通用批量坐标投影、机位-机坪静态映射；
     - **留在 `pek_legacy` / 适配层**：`ground_points()` 中的 PEK 专用地面点筛选规则（不固化为全局 `Flight` 方法）；
     - **留在 `surface_enrichment/shared/`**：跨领域的 `RunwayTimePoint` 组装与跨全机场离线统计 `HeightBaseline`（含居中未来窗口）。
2. **52,722 班无有效低速轨迹航班的分层治理**：
   - **基础航班表永久保留**，防止 10–12 月全机场运行统计出现严重样本选择偏差；
   - **按业务流独立管理准入资格**：实测轨迹流（工作台/Matcher）按有效轨迹准入；运行事件流（过站/跑道/六时刻）按各自证据可观测性参与，证据不足返回缺失与原因；离线路径推断暂不扩至无匹配任务航班。
3. **`adsb_observations.delete_type` 数据治理方向（暂缓）**：
   - 保留 `deleted BOOLEAN`，新增 `delete_type`。约束同时检查状态与取值域：未删时只能为空，已删时必须非空且属于 `speed_filter`、`insufficient_points`、`manual`、`legacy_unknown`。
   - 先评估历史可追溯性和写入来源。无法从可靠证据确认原因的记录保留未知，不凭当前速度或点数反推人工操作。多原因的记录方式见 B2。字段迁移不改变任何查询的候选集，过滤另见 B1。

### 2.4 第 0 层重构必须保留的轨迹契约

| 消费方 | 读取与后续使用 | 证据 |
|---|---|---|
| Matcher | 未删点，逻辑序。批量匹配使用 `MatchTrack`，不含占位时间 | [match_tracks_batch](../../src/flight/observations.py#L204) |
| 通用停稳簇、轮挡地面点 | 停稳簇看有效点。轮挡先过滤未删、速度及高度，再对同一时刻的有效值去重并排除冲突 | [screen_snapshot](../../src/surface_enrichment/turnaround/screening.py#L123)、[ground_points](../../src/surface_enrichment/shared/ground.py#L37) |
| 跑道诊断 | 同一时刻有有效点则排除该时刻的软删点。有效点还决定连续段边界，左连接保留无点航班 | [deleted_runway_rows](../../src/flight/recovery/runway_reader.py#L66) |
| 六时刻跑道证据、高程 | 跑道证据仅在 `include_fast` 开启时额外使用速度严格大于 30 kt 的软删点。校准先取 ≥ 60 kt，关闭开关时去掉软删点 | [extract](../../src/surface_enrichment/timing/batch.py#L73)、[校准入口](../../src/surface_enrichment/timing/batch.py#L197) |
| PEK 参考评估、供体、目标 | 三者都读含软删点的时间序列，再按各自窗口和算法过滤。通用参考评估及目标读取只取未删点 | [time_tracks](../../src/flight/timing/reader.py#L65)、[参考](../../src/surface_enrichment/reference/build.py#L248)、[供体](../../src/surface_enrichment/inference/pek.py#L78)、[目标](../../src/surface_enrichment/inference/batch.py#L223) |

- **身份与相等性**：`observation_id` 用于定位和稳定排序。重构前的 `RawFix` 和目标 `TimedFix` 都不含该字段。[高程样本](../../src/surface_enrichment/shared/elevation.py#L43) 与地面点都依赖值去重，但过滤顺序不同。新字段不得隐式改变哈希或比较结果。原版 [boundary.endpoints](../../src/PEK_202407_12_portable/source/upstream/work/boundary.py#L5) 对过滤后的值去重再数时间冲突，不可套用到所有消费者。
- **时间与单位**：时间序按 `(ts, observation_id)`，保留 UTC 和原精度。保留各算法原有取整时机、空值及 kt → km/h 转换位置，不能用零替代缺测。真实时间相同与截到整秒后相同须分别测试。
- **空集与事务**：区分无观测、全软删及算法过滤后为空。`time_tracks` 仅产生有查询结果的组，调用方负责保留应处理的空组及原因。分批后不得遗漏、跨批重复或改变事务快照。恢复流程只有在同一快照、同一点集且两种顺序都可复原时才考虑合并读取。

---

## 三、第 1 层：物理去重、共轨隔离与轻量运动学证据

### 3.1 核心业务与实现口径

1. **同机同秒歧义与跨架次共轨隔离**（`src/flight/turnaround/reader.py`、`shared.py`）
   - **共轨检测原理（先聚合再展开共点对）**：在 PostgreSQL 侧对本场未软删观测点按 `(ts, longitude, latitude)` 做倒排聚合，用 `HAVING min(flight_pk) <> max(flight_pk)` 滤除单航班点，仅对极少数共点观测展开成 `(left_pk, right_pk)` 对统计共享点数 `n`，筛选 `n >= 5` 且 `n >= 0.6 * min(point_count_a, point_count_b)`。
   - **连通分量与隔离策略**：Python 侧将共轨对合并为连通分量（处理 3 架次以上连环共轨），虽计算暂定主从（`primary / secondary / unresolved`）供诊断统计，但生产策略实行**整组硬隔离**——共轨组全部成员（PEK 全量 241,500 班中仅 34 班）不参与配对、OD 写回和正常时刻估计，不作参考供体或补推成功。隔离行和未补原因仍须保留。
   - **同机同秒歧义**：在配对时间线上标为 `ambiguous_time` 并清空待配进港。它与共轨共享配对屏障，但 [六时刻候选集](../../src/surface_enrichment/timing/batch.py#L181) 只显式减去共轨集合。禁止从配对规则推导全链路排除。
2. **轻量运动学证据提取（供第 2 层与第 3 层复用）**
   - **近机位末端停稳簇**（`src/flight/turnaround/stops.py`、`src/surface_enrichment/turnaround/evidence.py`）：纯算法不偷看报送机位，按低速上限 `2 kt`、相邻间隔 `≤ 75 s`、中位中心半径 `≤ 20 m`、至少 2 个不同时间戳且无跳变提取停稳簇；仅接受包含**进港末点或离港首点**的末端簇，不向轨迹中间搜索替代停车点；核验时要求距候选机位锚点 `≤ 20 m` 且比次近机位至少近 `10 m`，并识别动静切换（`near_transition`）。
   - **跑道高速方向与连续段**（`src/flight/recovery/runway_reader.py`、`src/surface_enrichment/recovery/evidence.py`、`src/airport_surface/runway/`）：只读读取软删高速点（同秒存在未删点时排除该秒软删点），以地速 `≥ 30 kt`、横偏 `≤ 60 m`、航迹角差 `≤ 20°`（扣子午线收敛角）、轴线外延 `≤ 300 m` 判定唯一方向；同时要求恰有一个 `≥ 2` 点的连续高速段（间隔 `≤ 30 s`、段长 `≤ 75 s`、距报送事件 `≤ 10 min`、进港净减速 / 离港净加速 `≥ 10 kt`），两者一致才放行。

### 3.2 现有代码痛点审计与第 0 层重构联动

| 现有痛点 | 代码位置 | 处置状态 | 说明 |
|---|---|---|---|
| 删除来源不可辨 | `flight/recovery/runway_reader.py` | 暂缓 / B1 | 保留同秒优先和分段语义。直取 `speed_filter` 还会排除其他原因和未知记录，影响须单独量化 |
| **多处 SQL 重复清洗字段与 `protected`** | `turnaround/reader.py`、`recovery/runway_reader.py` | 字段规范化 | 复用字段规范化。逐个核对 `protected` 的输入和适用范围，保留不同的保护规则 |
| **几何锚点与投影绕道 `shared/`** | `turnaround/screening.py`、`recovery/evidence.py` | 纯几何下沉 | 纯空间能力下沉 `airport_surface` 后直接复用 |
| **停稳点提取三轨并跑** | `stops.py` / `pek_legacy/timing/proxies.py` / `pek_legacy/stand_change.py` | **依然存在（刻意保留）** | 各自的证据窗口、阈值和输出用途不同，本轮分开保留 |
| 共轨 SQL 无时间分片 | `flight/turnaround/reader.py:_OVERLAP` | 待验证 | 先测查询耗时和共点展开规模。若分片，须跨片合并计数、分母和连通分量 |

### 3.3 第 1 层已确认方向与实施条件

1. **共轨维持“整组硬隔离”**：不投入复杂的共轨主从精细恢复，暂定主从仅用于诊断观察，确保下游零污染。
2. **停稳提取保持“通用 vs PEK 保真”隔离**：不强行合并 `stops.py`、`proxies.py` 与 `stand_change.py`，在模块注释与文档中明确各自服务范围，避免误改 PEK 历史阈值与距离系数。
3. **删除来源可追溯**：保留只读诊断。本轮不改变点集，来源明确后按 B1 分流程验证。
4. **共轨倒排聚合暂不做过早优化**：保留当前单次 SQL 倒排聚合，后续数据量跨量级增长时再引入按天/按月滑动时间窗分片。

---

## 四、第 2 层：过站配对与多源 OD 校验补全

### 4.1 核心业务与实现口径

1. **跨月单遍过站配对（Turnaround）**（`src/flight/turnaround/pairing.py`）
   - 按航空器注册号分组，**跨所有月份合并**后按 UTC 事件时间升序排成时间线（防止跨月过夜航班断链），用单遍状态机（$O(N \log N)$）将紧邻的 `arrival → departure` 严格一对一配对，天然保证双向互指唯一。
   - **异常屏障（Barrier）机制**：时间线上遇到共轨（`shared_track`）或同机同秒歧义（`ambiguous_time`）时，除排除自身外**立即清空 `pending`**，防止跨过脏数据把前序进港错配给更晚的离港。
   - **间隔分离**：预筛保存报送事件间隔 `event_gap_min`。刷新时对有效互指且 `AIBT ≤ AOBT` 的过站计算 `dwell_min`。原版 [v3_eval.py:35–40](../../src/PEK_202407_12_portable/source/upstream/work/v3_eval.py#L35) 的 5–1440 分钟适用于拖拽入选，不能作为配对或存储的全局门槛。时序发布另有严格检查。
2. **短过站机位候选与风控规则**（`src/pek_legacy/turnaround.py:stand_rule`、`pairing.py:_evaluate`）
   - 仅当过站中一侧缺机位、另一侧有机位且双方均无人工修订/冲突（`protected == False`）时评估机位传播：
     - 报送事件间隔 `< 12 min`（`short_interval_risk`）或双端轮挡间隔 `< 5 min`（`short_dwell`）拦截；
     - 优先用轮挡间隔、缺轮挡回退事件间隔，须满足 `(0, 180]` 分钟（`block_3h` / `event_3h`）；
     - 双端低速端点（`≤ 3.71 km/h`）相距 `> 150 m`（`separated_stops`）拦截；
     - 缺位端自身若存在可靠停稳点且距对侧机位中心 `> 95 m`（`position_conflict`），一票否决。
3. **多源 OD 恢复与安全写回护栏**（`src/surface_enrichment/recovery/apply.py`、`rehearsal.py`、`runway.py`）
   - **只读诊断优先**：`preview_turnarounds.py` 与 `audit_runways.py` 仅输出候选列表与质检分层，**候选本身不授权改写 `flights`**。
   - **单笔复核演练写回**：仅允许无人工修订、无来源冲突、非共轨、且当前图匹配失败原因为 `missing_od` 的单轨航班；机位要求过站配对 + 近位切换证据，跑道要求唯一连续高速段与全局方向一致；在数据库保存点内临时填值 → 重跑 Matcher → 通过 `assess_recovery` 质检后才提交，同时记录 `backfill` 修订并失效受影响的旧匹配与过站派生记录。

### 4.2 现有代码痛点审计与第 0 层重构联动

| 现有痛点 | 代码位置 | 处置状态 | 说明 |
|---|---|---|---|
| 恢复重匹配与质检双查轨迹 | `recovery/apply.py`、`recovery/runway.py` | 待验证 | 先分离逻辑序与时间序。按 2.4 对照单次读取的内存和结果，再决定是否消除双查 |
| 预筛与终判复用状态字段 | [pairing.py](../../src/flight/turnaround/pairing.py#L153) | 现状 | 内存可产生简易 `suspected_tow`。PEK 预筛写入和六时刻写入都触发刷新，不能据内存状态判断已发布结果 |

**现状**：[预筛写库](../../src/flight/turnaround/store.py#L142) 对北京首都调用 [refresh_turnarounds](../../src/flight/turnaround/refresh.py#L25)，[时刻写库](../../src/flight/timing/store.py#L154) 也调用它。刷新核验双方互指、机场、图、源记录更新时间、单轨与样本层级。有效终判有置信度才发布疑似拖拽，有决定但无置信度则为异位待核。PEK 旧疑似状态缺有效决定时降回待核并清空置信度。非 PEK 存在保留原状态的分支。

### 4.3 第 2 层已确认方向与实施条件

1. **`suspected_tow`（疑似拖拽）统一收口至第 3 层终判产出**：
   - **PEK 目标**：在保留人工保护、短间隔等前置分支的前提下，两端异机位进入证据评估时先记 `mismatch_unconfirmed`，保留端点证据。预筛重跑仍须恢复当前有效终判。
   - 正式 `suspected_tow` 及置信度由轮挡复核后的 V3/V4 决定。非 PEK 当前仍消费预判，禁止直接删除共享分支，范围见 B3。原版下游 [decide.status](../../src/PEK_202407_12_portable/source/july/decide.py#L6) 对疑似拖拽与异位待核的处理不同。
2. **坚持 OD 恢复的“诊断与写回分离”红线**：批处理不自动覆盖原始 `flights` 表，维持单笔保存点演练 + 质检门控 + `backfill` 审计写回。
3. **保留专表流式投影**：共享字段规范化须保留各阶段的冲突、保护和新鲜度判断。

## 五、第 3 层：六时刻计算与机位变更 / 疑似拖拽终判

### 5.1 核心业务与实现口径

1. **三层隔离与声明式阶段管道**（`src/flight/timing/pipeline.py`、`rules.py`、`src/surface_enrichment/timing/batch.py`、`prediction.py`）
   - **三层边界**：L1 `flight/timing` 负责纯领域契约、声明式规则引擎与物理拟合算法（不碰 `AirportGraph`、`pek_legacy`、`pandas`/LightGBM）；`surface_enrichment/timing/batch.py` 掌控 `REPEATABLE READ` 事务快照与跨航班阶段同步屏障，`prediction.py` 作为唯一薄适配器对接 `pek_legacy/timing`；所有 PEK 历史启发式规则与 LightGBM 均隔离在 `pek_legacy/timing/` 内。
   - **三维正交管道（`Phase × EventPipeline × Rule`）**：将六时刻折叠为三条对称事件轨——`wheel`（进港 `ALDT` / 离港 `ATOT`）、`edge`（`runway_exit` / `runway_entry`）、`block`（`AIBT` / `AOBT`），按 **5 个全局阶段 + 收尾核验**单向推进，并内置 `RuleTrace` 记录逐规则裁决轨迹：
     - **`OBSERVE`（纯物理观测）**：`wheel.py`（进港 3° 下滑道切线 + 匀减速制动两级收缩；离港平跑基准 + 爬升率回推与滑跑末点钳位）、`runway_edge.py`（离港时空镜像统一为跑道脱离检测 + 前后双确认 + 空间/匀变速 50/50 混合插值）、`proxies.py:terminal_observation`（机位端停稳簇动静切换，进港 `AIBT` 取 `zero.time`、离港 `AOBT` 取 `move.time`）。
     - **`EXTRAPOLATE`（短程分桶外推，仅 `block`）**：`proxies.py:ShortTimes` 用同批次高质量 `transition` 航班按 `(方向, 距离分箱, 速度分箱)` 建剩余时长经验表，经按日 5 折验证门控（样本 ≥ 70、测试航班 ≥ 18、中位误差 ≤ 28 s、P90 ≤ 80 s）后，为距机位 ≤ 140/150 m 的断轨航班外推并给出 P10/P90 区间；随后对过站对执行 `overlapping_blocks` 撤回交叠轮挡。
     - **`CALIBRATE`（宽间隔观测校准，仅 `edge`，`models=True`）**：`pek_legacy/timing/edge.py` 对第 1 阶段高密穿越（`dt ≤ 12 s`）人工抽稀伪造 `13–120 s` 样本，训练 LightGBM 残差模型微调真实宽间隔穿越点（严格钳位在观测区间 `[lower, upper]` 内）。
     - **`MODEL`（批内自监督多模型回退，`models=True`）**：全部规则均为 `fallback` 模式（不覆盖前序已解出的轨道），共轨与缺报送时间航班跳过，无轨迹航班照常进入。按北京时间自然日 `day % 4` 做批内 4 折交叉训练与预测，**全部训练标签均来自第 1 阶段高质量物理观测**（第 2 阶段外推结果仅在拥堵背景特征中客串，不做训练标签）：
       - `WHEEL`：`sparse_wheel`（残存跑道高速单点回归，P90 胜出基线才启用）→ `model_backcast`（中位跑道占用反推，受 `prefer_provider` 非整分报送让位门控）→ `model_provider`（CV 改善 ≥ 3 s 才加时钟校正，否则沿用原报送）；
       - `EDGE`：`runway_quantile`（须先有 `wheel`；P10/P50/P90 分位数预测 + 第 1 阶段未成对 `inside/outside` 物理上下界 `Limits` 截断）；
       - `BLOCK`：基础滑行时长打底（`duration` + 轨迹末点 `censored_by_track` 下界与过站上限保护）→ 离港时刻表/延误模型（`sparse`）与剩余滑行模型（`remaining` + `cKDTree` 160 m 密度与三指标全胜门控）升级 → `merge_blocks` 最多 3 轮冲突自动退回打底 → 阶段尾声 `review_blocks` 捞回因报送偏大被拦的 `time_inconsistent` 航班。
     - **`PRIOR`（本地中位数兜底）**：`resolution.py:Priors` 仅从第 1 阶段高可信直采样本学习，为仍缺失的 `wheel` / `edge` 提供本地统计兜底（`models=False` 时跳过 3、4 阶段直达此步）。
2. **强时序终审与机位变更 / 疑似拖拽终判**
   - **发布前硬阻断**（`src/pek_legacy/timing/chronology.py:validate_times`）：不用 `assert`（`python -O` 下仍生效）；核验本次输出集，排除全空隔离共轨。`wheel` 与 `edge` 必须非空，轮挡允许缺失。已知事件须单架次严格递增（进港 `ALDT < exit < AIBT`，离港 `AOBT < entry < ATOT`），双端轮挡齐全时过站严格递增（`AIBT < AOBT`），违者抛 `ValueError` 阻断写库；`assembly.py` 发现倒挂时不裁剪不排序，原样保留并清空时长。
   - **疑似拖拽终判**（`src/surface_enrichment/turnaround/adapter.py:StandChanges`、`src/pek_legacy/stand_change.py`）：承接第 2 层 ADR，在轮挡复核具备有效 `dwell`（`5–1440 min`）后，结合两端近机位低速/零速停稳点与机位中心距输出正式 `suspected_tow` 及 `high / medium / low` 置信度，写库后由 `refresh_turnarounds` 同步刷新 `flight_turnarounds` 并标记下游地表构建失效。

### 5.2 现有代码痛点审计与第 0 层重构联动

以下是静态检查发现的候选成本，具体瓶颈和优化收益待测。

| 现有痛点 | 代码位置 | 处置状态 | 说明 |
|---|---|---|---|
| 软删高速点参与跑道拟合 | `timing/batch.py:extract` | 现状 | 保留 2.4 中的开关和严格阈值。删除原因不能替代速度判断 |
| **`time_flights` 重复 SQL 字段清洗** | `flight/timing/reader.py` | 字段规范化 | 随统一基础字段规范化收口 |
| **几何能力绕道 `surface_enrichment/shared/`** | `timing/batch.py`、`shared/elevation.py` | 纯几何下沉 | `DirectedAxis`、`stand_anchors`、批量投影下沉 `airport_surface` |
| 模型训练 | `pek_legacy/timing/edge.py`、`models.py`、`validation.py` | 待验证 | 按方向、折、模型和实际训练次数计时，区分训练任务数与树数 |
| 高程采样与中位数 | `shared/elevation.py` | 待验证 | 分别测投影次数、窗口大小和中位数计算成本 |
| OBSERVE | `timing/batch.py` | 待验证 | 测查询、特征提取及并行序列化开销 |
| 分批写库 | `flight/timing/store.py:save_times` | 待验证 | 分开测锁等待、序列化、更新和刷新 |

### 5.3 第 3 层已确认方向与实施条件

1. **保持现有三层架构与声明式管道基座不变**：继续维持 `flight/timing`（纯规则引擎与物理算法）← `surface_enrichment/timing/prediction.py`（薄适配）← `pek_legacy/timing`（历史算法与 LightGBM）的隔离边界；暂不做架构大改或跨批次模型复用，保持当前批内 4 折自训练与“通用诊断 `block.py` vs PEK 保真 `proxies.py`”的清晰隔离。
2. **已确认的约束**：工程优化保持逐航班输入、时刻、来源、等级、原因和发布行为。先通过 `StageTimer` 采集同一快照的阶段耗时。尚无全量逐位一致性结论。
3. **待验证方案**：批量投影、OBSERVE 分块、模型外层并发及扩大写入批次分别试验。固定训练集、折、样本顺序、随机种子和结果合并顺序，实测 Windows 子进程内存与线程竞争。写库保留锁、版本检查和整批回滚。
4. **高程窗口**：[HeightBaseline.at](../../src/surface_enrichment/shared/elevation.py#L24) 以精确事件时间依次取闭区间 ±3600、±7200 秒，至少 5 票才取中位数。同一分钟可能跨过第 5 票。仅验证同一基线内按精确窗口边界缓存或等价滑窗，禁止直接复用分钟桶结果。

## 六、第 4 层：参考航班挑选与主路径分解

### 6.1 核心业务与实现口径

本层是整条链路中结构最清晰、边界最纯粹的一层，目标是从已有物理匹配结果的航班中筛选高可信参考样本（`Exact`），并将去重后的 `Exact` 无损拆解为共享主路径（`Stem`）与机位连接段（`Link`），供第 5 层路径推断消费。

1. **前置：月度分组滑行窗口补齐**（PEK 专属，`src/pek_legacy/reference/windows.py`、`src/surface_enrichment/reference/adapter.py`）
   - 按北京时间自然月对高质量样本学习跑道占用与滑行时长中位数，沿 `(方向, 跑道, 机位 → 机坪 → 跑道 → 全场)` 逐级回退补齐缺失的跑道边界或轮挡时刻；
   - 校验单架次严格时序与配对过站顺序（冲突时撤回补填轮挡），同时标出同机位正常过站（`same`，`300 s ≤ AOBT - AIBT ≤ 86400 s`）供首轮分级使用。
2. **参考航班两轮挑选**（`src/surface_enrichment/reference/build.py`、`catalog.py`、`src/pek_legacy/reference/admission.py`、`review.py`）
   - **第一轮定性拦截（`towrun`）**：先经 `early_rejection` 过滤匹配失败、证据过期与非单轨/共轨航班；再对滑行窗内地面轨迹（`h == 0, 0 ≤ v ≤ 110 km/h`）拦掉 5 类异常——机坪局部低速活动（机位 `≤ 350 m`、位移 `≥ 100 m`、峰速 `≤ 25 km/h` 且距所有跑道 `≥ 180 m`）、时窗不相交、轮挡外 60 s 大幅移动或异位 30 m 内静止停稳 ≥ 60 s、来源/轴线/共轨分歧、以及窗内有效点 `< 5`（去重坐标 `< 4`）；其余按样本质量贴分级标签进入次轮。
   - **第二轮物理硬阈值放行（`route15`）**：逐条核验 6 项硬指标——无上游高风险标记（起降偏移、时长异常、多次越界、近远属性冲突）、机位端偏离 `≤ 80 + 10·dt_stand` m、跑道端偏离 `≤ 150 + 20·dt_rwy` m、相邻跳变 `dist - 40·dt ≤ 45` m、相对首点移动范围 `≥ 100` m、匹配路径总长 `≤ 40·|滑行窗时长| + 45` m。零拒因者记为 `pek_admitted = True`。
   - **算法准入 vs 发布门控双口径**：`flight_surface_routes.quality_metrics->>'pek_admitted'` 记录 PEK 纯算法准入；最终落库的 `admitted` 列额外叠加路网发布门控（`unknown_stage`、`route_unbound`、`route_not_passed`），保护未通过人工/异常审核的路径不进入正式参考库。
3. **无损主路径分解与失效机制**（`src/path_map/decomposition.py`、`src/route_library/reference.py`）
   - **最长优先贪心前缀聚类**：按 `(movement, runway_ref, apron_group)` 分组，统一对齐为“跑道端 → 机位端”有向边序列（含平行边键），按边数降序选未分配种子（边数 $L$），聚拢共享至少 $\lceil 0.80 \cdot L \rceil$ 条前缀边的未分配路径；
   - **多机位约束与强不变量**：仅覆盖 1 个机位时不聚簇，仅保留种子为独立 `Stem`（无 `Link`）；覆盖 `≥ 2` 个机位时取整簇最长公共前缀为 `Stem`（末节点为 `junction_node`），剩余分支还原实际方向为 `Link`。落库前强校验 `Stem + Link == Exact`（进港）或 `Link + Stem == Exact`（离港），100% 无损还原；
   - **跨跑道共享连接段与失效**：PEK 启用 `share_links=True`，不同跑道共享同一机位末梢（`route_links.runway_ref = '*'`）；整图构建状态与上游变更失效由 `surface_builds.stale` 统一管控。

### 6.2 现有代码痛点审计与第 0 层重构联动

| 现有痛点 | 代码位置 | 处置状态 | 说明 |
|---|---|---|---|
| 全量观测与单位转换 | `reference/build.py`、`reference/adapter.py` | 轨迹拆分 / B1 | 保留全量读取和现有转换精度，删除来源治理单独实施 |
| **SQL 重复字段清洗与 `fresh` 校验** | `flight/reference_quality.py` | 字段规范化 | `_MATCH_INPUT_SQL` 与 `_TIMING_POOL_WHERE` 再次手写 `stand`/`runway` 清洗、`airport` 分支与 `fresh` 判定，字段规范化时核对后复用相同规则 |
| **机位锚点与机坪映射绕道 `shared/`** | `reference/build.py`、`reference/catalog.py` | 纯几何下沉 | `stand_anchors` 与机坪映射下沉 `airport_surface` 后直接复用 |
| 两套路径分解实现 | `branch.py`、`decomposition.py` | 待验证 | 统一方向已确认，等价性、运行时间与峰值内存见 6.3 |
| **PEK 筛选规则与通用路径双轨分叉** | `build.py` / `catalog.py` vs `pek_legacy/reference/` | **依然存在（刻意保留）** | PEK 专属的月度补时、硬编码 3 条跑道轴线/包围盒与两轮筛选服务特定业务流程，本轮继续隔离在 `pek_legacy/reference/` |
| 串行评估与分批写库 | `reference/build.py`、`reference_quality.py` | 待验证 | 暂维持当前实现，分别记录早退比例、评估和写库耗时 |

### 6.3 第 4 层已确认方向与实施条件

1. **已确认目标**：由 `path_map/decomposition.py` 复用通用前缀聚类，PEK 机坪兜底与编号适配留在 PEK 边界。替换前保留原实现和业务回归预期。
   - **现状**：原版 [run.sh](../../src/PEK_202407_12_portable/source/july/run.sh#L28) 调用 [make_trunk.py:10–19](../../src/PEK_202407_12_portable/source/july/make_trunk.py#L10)，由 [branch.group](../../src/PEK_202407_12_portable/source/july/branch.py#L22) 对节点序列按长度及原编号选种，再按组键和组内最小编号排序。项目两套实现均使用带键边，[PEK 适配器](../../src/surface_enrichment/reference/adapter.py#L110) 传入目录顺序，[Trie](../../src/path_map/decomposition.py#L177) 用 `route_id` 并在返回前再次排序。
   - **待验证**：给通用入口提供可选平局键，缺省保留原行为。对同长竞争、80% 取整、尾长上限、单机位、缺机坪、平行边、进离港反向逐组比较成员、顺序、公共前缀、Stem/Link、标识及下游候选。无损还原只验证拓扑。另列原版节点序与项目边序的输入差异，不以两套项目实现一致推导历史等价。
2. **保留筛选侧的“通用 vs PEK 保真”双轨隔离**：PEK 专属的月度分组补时（`windows.py`）、两轮筛选与硬编码跑道/包围盒（`admission.py`、`review.py`）继续隔离在 `pek_legacy/reference/` + `Catalog` 内，不强行并入通用 `path_map`。
3. **输入迁移**：保持月度统计池独立于匹配成功集，包含符合条件的匹配失败及无匹配记录航班，见 [C2](phase-c2.md#L16)。不因 Reader 合并缩小统计池。
4. **明确“算法准入 vs 发布门控”双口径与 `share_links` 语义**：保持 `quality_metrics->>'pek_admitted'` 与 `admitted` 列分层语义，以及 PEK 跨跑道共享连接段（`route_links.runway_ref = '*'`）契约不变。
5. **暂不做第 4 层专项性能优化**：维持当前单线程流式评估与分批入库即可。

## 七、第 5 层：离线路径推断与分级

### 7.1 核心业务与实现口径

当前北京首都按 [C3 已确认范围](phase-c3.md#L7) 对各月统一使用七月流程和 C2 全部正式准入供体。所有 C2 未准入质量行都产生推断或未补结果，包括匹配成功但未准入的航班。没有匹配任务者仅计入 `unmatched_jobs`。

> **核心范式区分**：PEK 路径采用**待补稀疏轨迹 vs 参考航班实测轨迹（供体 Donor）的双向轨迹对轨迹（track-to-track）比对 + 频次阻尼软投票**（`src/pek_legacy/inference/`）；非 PEK 通用分支采用**稀疏轨迹直接匹配路网 `Stem / Exact` 几何折线**（`src/surface_enrichment/inference/batch.py:evaluate`、`fallback.py`、`src/path_map/inference/`）。

1. **建供体库与 4 套内存索引**（`src/surface_enrichment/inference/pek.py`、`adapter.py`、`src/pek_legacy/inference/engine.py`、`splice.py`）
   - 将第 4 层全部准入参考航班的滑行窗地面轨迹按“跑道端 → 机位端”统一朝向、做 **25 m 空间抽稀**（末点 5 m 吸附机位端）并预计算线段向量（`PreparedTrack`），建成 4 套只读索引：
     - **`od`（同 OD 供体池）**：按 `(方向, 机位, 跑道)` 索引，服务 Level 1 与 Level 5；
     - **`main` + `_cut_prep`（主干供体池）**：切掉距机位 `335 m` 以内末端后的主干轨迹，按 `stem_id` 索引，服务 Level 4 与 Level 2；
     - **`near`（邻位供体池）**：按 `(方向, 跑道, 机坪)` 索引共享主段供体，服务 Level 3；
     - **`splices`（接点拼接候选表）**：在 `finish()` 阶段离线为无同 OD 样本的组合，将同机位既有子臂与同 `junction_node` 的共享主段拼接，硬约束为**无环、接点转向三元组历史可见、主段边占比 ≥ 80%**，服务 Level 2。
2. **待补轨迹清洗与前置风险硬拦截**（`src/pek_legacy/inference/windows.py`、`guards.py`、`decisions.py:status`）
   - 对待补航班提取滑行窗地面点（主地面流不足时走非零恒定气压高度兜底）、执行 **LIS 最长无跳变子序列**去跳点与 **25 m 抽稀**；
   - 比对前拦截共轨/缺时间、跑道或轴线分歧、端点距离与时差超限（`80 + 10·dt_stand` / `150 + 20·dt_rwy`）、跳变丢点过多（`> max(2, 15%)`）、机坪局部低速活动，以及 **`疑似拖拽` / `异位待核`** 且两端滑行证据不足的样本。
3. **双向距离核与频次阻尼软投票**（`src/pek_legacy/inference/comparison.py`）
   - 双向计算前向（`query → donor`）与反向（`donor → query`）的 **320 m 截断均值距离**（`md / rev`）、**100 m 命中率**（`hit / rhit`）、覆盖跨度（`span`）与回退量（`back / rback`），合成综合代价 `s1`；
   - 以温度 $T = 15$ 指数加权投票，对主路径票权施加样本量阻尼（$n^{0.2475}$）防止高频路径仅靠数量碾压更贴合轨迹的低频路径，输出最优主路径、得票占比 `ratio` 与次优代价差 `gap`。
4. **五级回退推断链、分级与完整路径升级**（`src/pek_legacy/inference/decisions.py:july`）
   - **Level 1 同机跑轨迹推断（`same_od_track`）**：按 `grade()` 评 `high / medium / low`（含原匹配路径一致救援/冲突否决，以及拖拽/非零高度/轮挡差超 5 分风险强制降一级）；当某条 `Exact` 票权 `pr ≥ 0.70` 且反向命中 `rhit ≥ 0.60`（且唯一或机位端 `≤ 110 m`）时升级为**完整路径**，否则仅推主段；
   - **Level 2 接点与轨迹推断（`junction_splice`）**：无同 OD 供体但命中合法 `splices` 候选时以主段轨迹验证，判 `low`（唯一连接段可附带推测 `Link`）；
   - **Level 3 邻位轨迹推断（`adjacent_stand_track`）**：无同 OD 供体时借同机坪末点 `≤ 360 m` 邻位共享主段供体比对，判 `low` 仅推主段；
   - **Level 4 主段复核推断（`stem_recheck` / `poolfit`）**：切掉距机位 `335 m` 内点只在主干道重评，与 Level 1 主段一致时判 `low` 仅推主段；
   - **Level 5 频次先验推断（`frequency_prior`）**：无有效长滑行轨迹未命中、同 OD 样本 `≥ 5`、首位主路径占比 `≥ 80%` 且必须 `未见换位` 无风险标时兜底，判 `low` 仅推主段。
   - 5 级均未命中则归类记录未补原因。
5. **总控与发布门控**（`public.surface_builds`、`src/flight/inference_store.py`）
   - `surface_builds` 以 `graph_id` 为单图生命周期父根（级联清理、上游变更 `stale` 强拦截、构建算法版本记录、`inference_released` 发布闸门）。

### 7.2 现有代码痛点审计与第 0 层重构联动

| 现有痛点 | 代码位置 | 处置状态 | 说明 |
|---|---|---|---|
| 质量与推断共用宽表 | `flight_surface_routes`、`flight/inference_store.py` | 现状 | 目标查询和证据依赖已有匹配及质量行，结果按行更新。拆表只提供扩展能力，扩围另见 B4 |
| 供体与目标的读取方式 | [prepare_bank](../../src/surface_enrichment/inference/pek.py#L78)、[batch](../../src/surface_enrichment/inference/batch.py#L223) | 口径一致 | PEK 供体和目标均读全量。第二批将供体对默认值的依赖改为显式传 `active_only=False` |
| **SQL 重复清洗字段 & 双重查库** | `flight/inference_store.py:targets(), evidence()` | 字段规范化 | `targets()` 复制 `_MATCH_INPUT_SQL`；`evidence()` 先调 `inputs()` 再做 6 表 JOIN；字段规范化时核对后复用相同规则 |
| **几何锚点与机坪映射绕道 `shared/`** | `inference/pek.py`、`inference/batch.py` | 纯几何下沉 | 纯空间能力下沉 `airport_surface` 后直接复用 |
| 重算滑行窗 | `inference/pek.py:prepare_bank` | 待验证 | 任一行缺 `boundary_epoch` 键时重建窗口。复用须核对全月训练池、候选机位、跑道、配对、映射版本及缺键与空值区别 |
| 双向轨迹比对 | `Bank.predict`、`inference/batch.py` | 待验证 | 先测供体分布、建库及预测耗时，再验证 Windows 进程复制成本和并列候选顺序 |
| **PEK（轨迹对轨迹）vs 通用（轨迹对路网）双轨并存** | `pek_legacy/inference/` vs `batch.py` / `fallback.py` | **依然存在（刻意保留）** | 算法范式不同（供体软投票 vs 路网折线匹配），本轮分别保留 |

### 7.3 第 5 层设计方向（暂缓实施）

1. **保留实测与推断分库方案，待下游需求明确后再实施**：
   - **拆分原宽表 `flight_surface_routes`**：拆分为 **`flight_match_quality`**（第 4 层参考准入）与 **`flight_infer_results`**（第 5 层离线推断），彻底解除“第 5 层只能 `UPDATE` 已有匹配行”的耦合，为未来扩展覆盖无匹配任务航班留出空间；
   - **新增 `infer_route_library`**（挂 `public.surface_builds(graph_id) ON DELETE CASCADE` 下）：以 `(graph_id, infer_route_id)` 存储推断路径资产，候选字段待 7.4 验证（`kind IN ('exact', 'stem', 'spliced')`、`movement`、`stand_ref`、`runway_ref`、`edges_json`、`edge_count`、`total_length_m`、`inferred_flight_count` 及指向 `stem_id / link_id / physical_route_id` 的溯源键）；`flight_infer_results` 像 `flight_match_results` 一样在有推断资产时通过单个 `infer_route_id` 外键关联；
   - **实测库改名**：保留 `public.match_route_library` 的目标命名与 `src/route_library/` 包名。建议单独迁移，盘点 DDL、SQL、脚本、工作台和外部读者。保持实测支持数归零清理规则，推断永不增加实测支持数。
   - **写分离、读统一**：下游分析与工作台通过只读统一视图/读模型按 `graph_id` 聚合实测（`flight_match_results ↔ match_route_library`）与推断（`flight_infer_results ↔ infer_route_library`）双世界，并受 `surface_builds` 管控过期与发布状态。
2. **轨迹契约**：显式保留现行全量读取。人工删除点是否排除见 B1。
3. **保持 PEK 供体软投票与通用路网匹配双轨隔离**：不强行合并 `pek_legacy/inference/` 与 `path_map/inference/`。
4. **待验证**：按 7.2 实测并行和复用收益，保留候选顺序、投票平局及未补原因。

### 7.4 双库实施前的设计与验收

- **资产身份**：明确去重键及图作用域。用两机位共享同一 Stem、同几何不同推断方法、唯一或多个 Link 的样例验证。目标机位、供体、方法、等级、票权和未补原因须能按航班追溯。仅有主段时不得将已知长度当完整滑行距离。业务展示见 B5。
- **结果形状**：逐条映射[现有 DDL](../../sql/schema/create_core_tables.sql#L354) 的主外键、方法、置信度和路径组合约束。覆盖未运行、已运行未补、仅主段、主段加推测连接段、完整路径。禁止跨图引用，跨表约束须有可执行的完整性检查。
- **生命周期**：验证 C2 重建、C3 重跑、旧资产清理、计数重算、发布撤销、图删除及失败回滚。新推断不得继承旧发布授权。统一读模型保留实测与推断来源，防止同航班重复计数。迁移前后按图、航班和路径对账，验证旧读者兼容及回退，再切换写入。

## 八、跨层依赖与待验证假设

### 8.1 现状中的准入边界

| 情形 | 配对与时刻 | 参考与推断 |
|---|---|---|
| 共轨 | 配对屏障。保留隔离空时刻行，仅全空隔离行有时序豁免 | 不作供体、不补推。保留适用的拒因或未补记录 |
| 同机同秒歧义 | 清空待配状态。无其他排除时仍可进入时刻候选集 | 按各自证据核验，不新增共轨标签或全局否决 |
| 无有效点 | 仍可有事件、软删高速证据或模型输入 | 按匹配任务和质量行决定资格，不能从点数推断任务状态 |
| 无匹配任务 | 时刻及月度统计按各自条件参与 | 当前不写 C3 结果，按图计数 |
| 匹配失败或成功但未准入 | 保留实际证据 | 有 C2 未准入质量行即进入 C3 结果范围，不保证补推成功 |

[数据基线](data-baseline.md#L198) 中主图 `6b917e` 无匹配任务的 52,722 班恰好均无有效轨迹。旧图另有 18 班有有效轨迹却未匹配。每次按 [unprocessed](../../src/flight/inference_store.py#L271) 的图和机场范围核算，不能把快照数字写成业务常量。

### 8.2 重算影响范围（待验证，不能直接作为增量更新规则）

| 输入变化 | 至少要追踪的依赖 | 验证方式 |
|---|---|---|
| 点删除、恢复、顺序变化 | 单班匹配、共享点计数、连通分量、同注册号相邻配对 | 比较变更前后成员与双向配对，覆盖跨月断链和新邻居 |
| 事件、机位、跑道或有效点变化 | 高程窗口、短程统计、模型训练集、对侧轮挡与拖拽 | 分开记录计算池和写入集，比较未直接编辑的航班 |
| 时刻或映射变化 | 月度补时、两轮准入、参考频次、跑道与机坪分组 | 比较回退层级、成员及跨跑道共享 Link |
| 参考、审核或图变化 | 供体全集、拼接候选、推断结果和发布资格 | 核对旧结果不可被误用、重建后需重新发布 |

当前有 `surface_builds.stale` 与 `inference_released`，未证明它们覆盖所有上游依赖。缓存或增量方案必须记录图、机场、输入版本、运行参数、算法版本及训练池范围。以同一变更后的全量重算作对照，逐班核验受影响和未直接编辑的记录。依赖范围未证明前保留现有计算路径。

## 九、后续方向与本轮取舍

第 0 层完成后，优先评估 PEK 拖拽职责收口和路径分解复用，两项独立交付。性能工作按实测瓶颈安排。双库、表改名和推断扩围暂不排期。以下选择已足够指导当前重构，无需额外决策。

| 事项 | 本轮处理 | 后续方向 |
|---|---|---|
| B1 人工删点 | 保留 2.4 的读取口径 | 来源确证后原则上排除人工删点，实施前分流程核对影响 |
| B2 删除原因 | 不改表 | 只记录一个直接原因，历史无法确认时用 `legacy_unknown`，暂不建操作历史系统 |
| B3 非 PEK 拖拽 | 保留现有预判 | 长期向轮挡后终判收口，先验证缺轮挡和重跑情形 |
| B4 无匹配任务 | 仅按图统计，不进入推断 | 有明确需求再评估扩围，不以拆表自动改变准入范围 |
| B5 路径统计 | 保留现有结果形状 | 完整路径、仅主段、推测拼接分列，已知主段长度不当作完整滑行距离 |

<a id="layer-zero"></a>

## 十、第 0 层实施与审查

**Gemini 负责实现和自测，Codex 负责架构边界与独立审查。** 每批围绕一个可验证的行为交付。沿用现有测试，先补受影响而尚未覆盖的边界，再迁移调用方并比较结果。无需先建设基线平台、全量复跑 PEK 或统一所有 Reader。

### 第一批已通过审查

[批量匹配](../../src/flight/observations.py#L204) 使用非空 `MatchTrack`，逻辑序、航迹角、OD 以及恢复质检的真实时间序保持分离。第二批保留 [Matcher 回归](../../tests/test_match_track.py)，不再改动该链路。

<a id="timed-fix"></a>

### 第二批：统一时间序观测 TimedFix

**给 Gemini 的任务**：用一个基础点类型替换 `RawFix`，把已有的 `time_tracks` 查询从时刻模块移到观测模块，按原口径迁移调用方。只做这三件事。无需新增轨迹容器、策略类、仓储实例或兼容别名。

#### 1. 目标接口

在 [flight/models.py](../../src/flight/models.py) 定义以下值对象，调用方统一从 `flight.models` 导入。字段顺序与原查询投影一致。

```python
@dataclass(frozen=True, slots=True)
class TimedFix:
    timestamp: datetime
    longitude: float
    latitude: float
    speed_kt: float | None
    altitude_m: float | None
    deleted: bool
```

- `speed` 改名为 `speed_kt`，`altitude` 改名为 `altitude_m`，数值原样传递。保留时间的时区、瞬时和精度，保留空值与零的区别。沿用现有适配层的单位转换、取整与筛选顺序。
- 六个字段全部参与相等性与哈希。`flight_pk` 属于外层分组，`observation_id` 只用于排序。查询保留重复行，业务去重仍由地面点、高程等消费者各自执行。

在 [flight/observations.py](../../src/flight/observations.py) 提供一个模块级生成器，迁移 [原查询](../../src/flight/timing/reader.py#L65)。`time_flights` 和 `TimeFlight` 仍归时刻模块。

```python
def time_tracks(
    session: Session,
    airport: str,
    keys: set[int],
    *,
    active_only: bool,
    min_speed_kt: float | None = None,
) -> Iterator[tuple[int, list[TimedFix]]]: ...
```

- `active_only` 必填。为真时只读未删点，为假时包含软删点。`min_speed_kt=None` 不加速度条件，保留空速度；给定下限时在 SQL 按 `groundspeed >= 下限` 过滤。原 `calibration=True` 由校准调用方传 `min_speed_kt=60` 替代。
- 沿用传入的 `Session` 和机场过滤，进港看目的地、离港看始发地。空键集不查库。保留按主键排序、每批 4,000 班、`yield_per=8192`、按 `(flight_pk, ts, observation_id)` 排序和逐班产出。无匹配点的键不产出空组，调用方保留现有缺失处理。不得另开事务或逐班查询。

#### 2. 迁移范围

| 入口（相对 `src/surface_enrichment/`） | `active_only` | 额外要求 |
|---|---|---|
| `timing/batch.py`、`timing/audit.py` 的高程采样 | `False` | 仅此处传 `min_speed_kt=60`。生产保留读取后的 `include_fast` 分支，诊断保持自己的口径 |
| 上述两个入口的常规轨迹、`turnaround/screening.py` | `False` | 不在 SQL 提前截点。生产跑道拟合的软删点仍要求开关开启且速度严格大于 30 kt。地面点、停稳簇及机位变更各自过滤 |
| `reference/build.py`、`inference/batch.py` | PEK 为 `False`，通用为 `True` | 保留各自的窗口、候选集合、无点处理与拒因 |
| `inference/pek.py` 供体 | `False` | 与 PEK 目标同读全量，保留缺供体轨迹时的报错 |

同步迁移 `shared/{ground,elevation,geometry}.py`、过站证据、参考目录及各适配器的类型和字段访问。仅修改原 `RawFix` 的使用处，不全局替换其他模型的 `speed` 或 `altitude`。检查原评估脚本 `scripts/evaluate_route_inferences.py`（现已迁入 [evaluation.py](../../src/surface_enrichment/inference/evaluation.py)）和测试中的构造及导入，包括从 `flight.timing.reader` 导入的旧类型。评估脚本按指定 ID 读点，没有机场过滤，只换类型，保留原查询。

**不在本批范围内**：不改变 `flight()` 的逻辑序、`chronological_flights_batch()` 的时间序或恢复质检接口。可修正 `Flight` 的顺序注释，不重构实体。不合并 [跑道诊断专用查询](../../src/flight/recovery/runway_reader.py#L66)，不迁移几何、不改 PEK 算法、数据库或工作台 API。

#### 3. 验收标准

先用旧接口跑已有用例并补缺失的边界，再用同一组输入核对新接口。保留原业务预期，不要求常驻两套实现。

| 场景 | 通过条件 |
|---|---|
| 顺序、重复与空值 | 构造 `rk` 与时间逆序、同时间不同 ID、同值重复、同时间异值、速度或高度为空。同班逐点值和顺序一致。同值重复行在读取时保留，在值集合中合并，冲突点按原消费者规则处理 |
| 读点范围 | 覆盖未删、全软删、无点、其他机场、空键集和跨批。比较输出键、点数与顺序。全量无速度下限时保留空速度。校准对 60 kt 取等号，跑道软删点对 30 kt 不取等号，开关两态都测 |
| 下游结果 | 对代表样本核对高程票、停稳点、轮挡或缺失原因、机位变更。核对 PEK 与通用参考及目标点集，确认 PEK 供体保留符合原条件的软删点，准入、推断路径或未补原因一致 |
| 接口清理 | `src/`、`scripts/`、`tests/` 无旧 `RawFix` 导入、构造或重复定义。生产时间序查询只有一个实现。架构及相关测试通过，说明未验证项 |

优先复用 `test_time_audit.py`、`test_surface_batch.py`、`test_turnaround.py`、`test_pek_o2.py`、`test_pek_c1.py`、`test_pek_timing_chain.py`、`test_pek_c2.py`、`test_pek_c3.py`、`test_route_inference.py`。按下方交接要求报告结果，附一组含软删点的逐点对照。无需全量生产重算。

### 其余第 0 层任务

| 顺序 | 实施范围 | 验收重点 |
|---|---|---|
| 第三批 | 抽离可独立存在的航班基础实体，复用相同的字段规范化 | 无轨迹也能表达航班。保留原始值、规范值、冲突、人工保护、新鲜度及专用投影的分母 |
| 第四批 | 将定向轴线、锚点、通用投影和静态机坪映射中的纯空间部分下沉至 `airport_surface` | 验证坐标、方向、距离及边界判定。保留跨域组装、高程统计和各自筛选条件，无反向依赖 |

**本轮不做**：不调整算法、阈值、候选池、发布范围或删除策略，不迁表，不合并有不同语义的查询，不批量搬迁 `pek_legacy`，不捆绑并行优化。

### 每批交接与验收

- **Gemini** 提供改动范围、关键接口前后对照、对应测试命令与结果、未验证项。遵守根目录测试规则，使用 `.venv\Scripts\python.exe -m pytest -q` 运行相关测试及 `tests/test_architecture.py`，执行 `ty check src` 和变更模块的 `ruff check`。
- **Codex** 对照实际 diff 和 2.4 独立检查包依赖、读取语义、调用方遗漏及逐例结果，按风险复跑相关测试。审查结论列出阻塞问题、建议和证据缺口。已有工作区改动与本批改动分开说明。
- **通过条件**为本批目标完成、相关检查通过、受影响的业务行为无新增差异。汇总数量不能替代逐例结果。缺少数据库或样本时写明未验证范围。发现原有业务疑点单列处理，不借重构改变规则。
