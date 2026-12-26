# 地面滑行数据补全与路径库增强路线图

**第二批参考库已完成首次构建。** [2B 部署记录](phase-2b.md)覆盖 241,500 班。[1B 质检与参考库](phase-1b.md)按事件来源和滑行窗口筛选，当前路网准入 13,622 班。未执行[2A 单班 OD 写回](phase-2a-recovery.md)。

## 1. 目标与实施顺序

本项目用自己的航班、ADS-B 观测、机场路网和 Matcher 维护地面运行数据。PEK 基线覆盖 2024 年 6—12 月，6—9 月用于开发及独立留出，10—12 月另报稀疏压力测试结果。各月优先做物理匹配，仅对证据不足且风险可控的航班尝试路径推断。

历史便携包曾用 7 月匹配结果建库，推断后续月份。**只吸收业务规则和异常案例。** 正式代码、数据库、批处理、常规测试均须在没有 `src/PEK_202407_12_portable` 的环境下工作。无需导入历史计算结果、维护编号映射、兼容旧缓存或复刻手工特判。发现独有的外部实测或人工核实记录时，单独评估来源与使用价值。文末提供可选的规则出处索引。

| 阶段 | 前置条件 | 交付与放行条件 | 状态 / 成果链接 |
|---|---|---|---|
| 0 数据盘点 | 可读取本项目数据 | 明确数据范围、字段口径、匹配基线与验证样本 | [基线](data-baseline.md)与[规则研究](pek-business-rules.md)已复核，数值门槛待标定 |
| 1A 基础质检与路径分解 | 合成图可先行，实测需 0 | 可重复分解，逐条无损还原 Exact | [运动学已实测](phase-1a-motion.md)，[分解已实测](phase-1a-decomposition.md)，全库门禁待处理 |
| 2A 过站、共轨与 OD | 0，可与 1A 并行 | 配对唯一，OD 纠正及重匹配流程通过验证 | 已完成[配对](phase-2a-preview.md)、[停稳簇](phase-2a-clusters.md)、[共轨隔离与存储](phase-2a-storage.md)、[跑道方向](phase-2a-runways.md)、[高速段](phase-2a-segments.md)和[恢复路径统一质检](phase-2a-recovery.md)。待独立抽检与持久写回验收 |
| 2B 六时刻 | 2A | 产出可用滑行窗口、来源与样本分层 | [批处理、分层和结果表](phase-2b.md)已在业务库启用 LightGBM 全量写入，219,156 班归为 estimated，独立精度评估后置 |
| 1B 增强质检与正式参考库 | 1A、2A、2B | 准入口径统一，重建与失效测试通过 | [首次构建](phase-1b.md)产出 2,645 条 Exact，人工误判率待评估 |
| 3A 离线推断 | 1B | 独立留出评估通过，明确允许发布的等级 | [集中验收与部署](phase-3a.md)已完成，29b8af 仅放行原匹配成功的高置信同 OD 候选，其余离线保留 |
| 3B 工作台 | 3A，按需实施 | 展示结果来源、置信度与未补原因 | [两轮接入](phase-3b.md)已覆盖航班地面摘要、参考样本筛选、共享主段及连接段地图、候选对照，首次展开已优化 |

沿用原阶段编号便于追踪。1A 验证拓扑算法，1B 使用 2B 产出的轮挡和跑道边界时刻完成正式质检。**实际依赖以表格为准。**

## 2. 跨阶段数据契约

### 2.1 基础事实、人工判断与派生结果

保护原始报送、轨迹、人工修正及路径审核记录。算法输出允许覆盖重算。下表为建议模型，各阶段仅实现当期需要的表，DDL 统一放在 [sql/schema](../../sql/schema/create_core_tables.sql)。

| 表 | 粒度 / 关联键 | 职责 |
|---|---|---|
| `flights`、`adsb_observations`（已有） | 航班及其观测 | 保持现有职责，增强字段独立存储 |
| `flight_enrichments` | 每个 `flight_pk` 一条 | OD 候选与依据、共轨主从、质量标记 |
| `flight_turnarounds` | 进港与离港 `flight_pk` 各自唯一 | 过站、换位与拖拽证据 |
| `flight_surface_timings` | 每个 `flight_pk` 一条 | 六时刻、时长、方法、置信度与样本分层 |
| `flight_match_results`（已有）、`flight_match_quality` | `(graph_id, movement, flight_id)` | 分别存物理匹配与该次匹配的质检 |
| `route_library`（已有） | `route_id` | Exact 几何、拓扑异常、人工审核 |
| `route_stems`、`route_links`、`route_decompositions` | 路网内的主段、连接段及每条 Exact 的当前映射 | 保存当前分解，允许无 Link |
| `flight_route_inferences` | `(graph_id, movement, flight_id)` | 存当前推断或未补原因，允许物理匹配失败 |

- 内部航班关联优先用 `flight_pk`。既有业务键为 `(movement, flight_id)`，禁止单用 `flight_id` 或航班号关联。匹配相关表沿用现有复合键，通过业务键解析 `flight_pk`。
- 常用筛选、关联和统计字段使用明确列，低频诊断证据用 JSONB。分析宽表按需通过视图生成，涉及多路网时明确选定路网，避免重复计数。
- 航班级增强与时刻仅保存当前采用的结果。依赖几何的结果记录 `graph_id`，其他路网不得复用。时刻统一用 `TIMESTAMPTZ`，间隔用秒，距离用米，观测地速由节显式换算后参与计算。

### 2.2 单一有效结果与失效规则

每个 `graph_id` 维护一套当前有效的路径分解与推断。参考样本通过统一查询筛选，按需聚合。暂不引入 `build_id`、历史构建表、参考样本快照表或版本切换界面。当前结果或批处理日志记录算法标识、配置、计算时间与范围。需要复现的研究单独导出输入快照、数据划分、路网、代码提交及参数。

| 变更 | 必须处理的下游结果 |
|---|---|
| 轨迹编辑、OD 修正 | 复核相关增强、配对及时刻，按匹配保留规则决定是否重匹配，重新质检 |
| 重匹配、共轨或时刻变化 | 使受影响的匹配质检和推断失效，重评准入 |
| 审核、候选路径替换、准入集合或聚类配置变化 | 使受影响路网的频次、分解和依赖它们的推断失效，按路网重建 |
| 切换路网 | 按新 `graph_id` 重新计算依赖几何的结果，隔离其他路网 |

上游写入时同步清除或标记失效，查询排除过期结果。初期允许整图重建，先计算并校验，再在事务内替换同一组关联结果。失败时不得发布半套数据或重新启用已失效结果。特别覆盖 [候选路径替换](../../src/route_library/repository.py) 删除旧候选的情形，避免遗留悬空映射。重算不得覆盖人工审核或修改原始观测。

### 2.3 模块边界

直接移植的历史算法集中在 [pek_legacy](../../src/pek_legacy/README.md)。项目负责输入输出契约和持久化，按业务域通过单一适配入口调用。六时刻使用 [timing.prediction](../../src/surface_enrichment/timing/prediction.py)，路径推断使用 [inference.adapter](../../src/surface_enrichment/inference/adapter.py)。自主实现的通用规则保留在现有领域包。

以 [架构测试](../../tests/test_architecture.py) 为准。

- `airport_surface` 提供跑道轴线、机位几何和投影查询。`path_map` 负责纯算法，路径固有逻辑复用 `Path`。两者均不得引入数据库驱动、Web 框架或工作台。
- `flight` 仅依赖 `db`、`utils`，接收普通数据和已计算的几何特征，不导入 `AirportGraph` 或 `route_library`。`route_library` 负责路径资产与分解存取，不导入 `flight`。
- [match_pipeline](../../src/match_pipeline/route_import.py) 负责物理匹配与路径导入。[surface_enrichment](../../src/surface_enrichment/) 编排过站、OD 恢复、六时刻与参考库构建，可调用物理匹配流程。工作台沿用 `shared ← graph`、`shared ← routes ← flights` 边界。
- 阈值通过不可变配置显式注入。下文源自历史包的数值用于初始试验，按实测校准，禁止写死机场、月份、机位格式或单架次例外。

## 3. 分阶段实施与验收

R1、R2 已完成模块整理。过站正式写入和预览共用[过站筛选](../../src/surface_enrichment/turnaround/screening.py)，跑道恢复和审计共用[方向与连续段证据](../../src/surface_enrichment/recovery/evidence.py)。几何与高度基准统一放在 [shared](../../src/surface_enrichment/shared/)。[六时刻模块说明](phase-2b.md)列出正式与诊断实现。下一阶段为 3A 离线推断。

### 阶段 0　数据盘点与验证设计

1. 按月、进离港和路网统计航班数、有效观测、注册号与 OD 缺失、匹配成功和失败、未运行匹配、匹配阶段、审核状态及路径异常。区分未计算、计算失败和历史诊断缺失。
2. 核实 `actual_arr`、`actual_dep`、轨迹首末时刻的业务含义、精度、时区及原始轨迹裁剪范围。确认高速段、机位静止段和跨月相邻航班是否可用。未核实的报送时间不能直接充当起降或轮挡标签。
3. 交付基线报告，列明样本分母、可验证标签、抽检方法和缺口。约定各阶段误判、误差与覆盖率目标后再评估，缺少独立标签时注明验证边界。缺失月份单列，不外推为全量结论。

### 阶段 1A　基础质检与拓扑分解

见[阶段 1A 开发接口与验收样例](phase-1a.md)。合成样例可独立开展，运动学使用未软删全点，按 `(ts, observation_id)` 排序。保持 Matcher 的 `rk` 逻辑顺序不变。

复用现有 [匹配诊断](../../src/path_map/matcher.py) 与 [路径异常检测](../../src/route_library/anomalies.py)，不改 Matcher 核心解码。对原始观测统计点数、去重位置、移动范围与跳变，记录所用时间范围。此处只能做基础诊断，不能用轨迹首末点代替滑行窗口或据此发布正式参考频次。

在 `path_map/decomposition.py` 实现纯内存分解，输入为去重后的 Exact 和分组信息。

- **分组键**：`(graph_id, movement, runway_ref, apron_group)`（`apron_group` 应抽象为可选机坪分组，缺省时可按 `(graph_id, movement, runway_ref)` 或从 `AirportGraph` 机位属性推导，不写死 PEK 命名）；
- **统一方向对齐**：从跑道端向机位端展开边/节点序列（进港正向、离港反转），按边数降序、同长按 `route_id` 升序选择未分配种子，比较完整有向边（含平行边键）；
- **前缀聚类准则**：种子路径边数为 $L$ 时，从跑道端起共享至少 $\lceil L \times \text{ratio} \rceil$ 条边（默认 `ratio = 0.80`，可选最大尾差 `K`）的同组路径聚为一簇；每次只取未分配成员，单机位簇仅保留当前种子为独立 Stem（无连接段），其余继续参与后续聚类，若涉及 $\ge 2$ 个机位则取整簇最长公共前缀作为**主路径 `Stem`**，最后一个公共节点作为**分合流节点（`junction_node`）**，各路径剩余靠近机位的分支还原实际方向后作为**机位连接段 `Link`**；
- **强拓扑不变量**：
  - 进港：`stem.nodes[-1] == link.nodes[0]` 且 `stem.edges + link.edges == exact.edges`；
  - 离港：`link.nodes[-1] == stem.nodes[0]` 且 `link.edges + stem.edges == exact.edges`；
  - 无连接段时：`stem.edges == exact.edges`。

分解标识沿用 [make_route_id](../../src/route_library/models.py) 的确定性思路，纳入路网、方向、分组及有向边序列。相同输入和配置下，打乱输入顺序不改变映射。

**验收**　覆盖进离港、单机位、多机位、同长种子、平行边、阈值边界和空输入。每条 Exact 恰好映射一次，拼接还原率 100%。报告各组 Exact、Stem、Link 数量和多机位共享率，注明试算样本范围。

### 阶段 2A　过站配对、疑似拖拽、共轨与 OD

提取可供 2B 复用的近机位停稳簇和跑道高速候选点。共轨整组隔离，暂定主记录也不参与配对，主从恢复不阻塞后续开发。缺少可靠注册号、时间冲突或配对歧义时保留原因，禁止强行配对。用报送事件差 `event_gap_min` 初筛，严格要求后续事件更晚。`dwell_min` 只表示 2B 得到的轮挡间隔 `AOBT − AIBT`（分钟），缺失时留空。短过站须记录采用哪种间隔；对侧机位仅作候选，禁止以补全后的同位关系自证。

1. **同机过站配对（Turnaround）**：
   - 按航空器注册号 `a_num` 将同一机场的 `arrival` 与后续最近的 `departure` 严格按时间顺序配对，双向互指校验（`arrival.paired_departure == dep` 且 `dep.paired_arrival == arr`），防止跨月边界遗漏或一对多冲突；
   - 先按 `0 < event_gap_min <= 180` 标记短间隔候选。2B 另报轮挡间隔分布，两种统计不可混算。
2. **机位变更 / 疑似拖拽四态判定**：
   - 对配对的进离港两端，结合机位标签与两端近机位低速/零速轨迹点，统一输出四态语义标签（进离港两端同步一致）：
     - `same_stand`（未见换位）：两端机位一致；
     - `suspected_tow`（疑似拖拽）：两端机位不同（且机位中心间距显著），并有两端近位低速/零速观测或时序证据支持，附带置信度（`high / medium / low`）；
     - `mismatch_unconfirmed`（异位待核）：两端机位不同，但缺少足够近位低速/时序证据；
     - `insufficient`（信息不足）：至少一端机位缺失或无法配对。
   - **重要业务约束**：缺少拖车作业单，疑似拖拽只作为风险/样本分层标记，**严禁将机位间拖行拼接为滑行路径**。
3. **共轨 / 重复架次识别**：
   - 识别同注册号或相邻时段中点集高度重合（共享同一段原始轨迹）的重复记录，标记主记录与共轨从记录，避免在后续时刻提取和路径统计中重复计入或错借轨迹。
4. **多源 OD 校验与补全（复用 `AirportGraph`）**：
   - **机位锚点与停稳簇**：优先使用 `AirportGraph` 的机位边几何（辅以历史停稳点聚类校验半径与纯度），基于进港末段/离港首段零速或低速近位点评估机位候选；短过站（≤3h）且无冲突时可用对侧已核定机位作为强候选；
   - **跑道轴线校验**：利用 `AirportGraph` 跑道边轴线，计算高速/进近/爬升段的横向偏移（`lateral_err_m`）、航向偏差（`heading_diff_deg`）及同向/反向支持点数，区分跑道两端方向（如 `36L` vs `18R`）；
   - **与现有机制衔接**：所有补全/冲突证据写入结构化字段（保留 `stand_source` / `runway_source` / `confidence`），可复用现有 [od_backfill.py](../../src/flight/od_backfill.py) 的安全写回与匹配保留判定逻辑。

`flight_turnarounds` 每对只存一次，未配对航班查询时返回 `insufficient`。`flight_enrichments` 保留候选、来源、置信度、`shared_with_flight_pk` 和证据。候选与已采用 OD 分开，写回后按第 2.2 节 处理失效，若仍冲突则转人工复核，避免循环修正。

**验收**　双向互指一致率 100%，一对多冲突为零。测试跨月、过夜换位、短过站缺失、共轨、未配对和人工审核保护。按场景抽检配对与共轨误判，报告样本量和未决比例，不能只用互指一致性证明配对正确。

### 阶段 2B　六时刻与滑行时长

起降拟合需独立只读访问包含软删点的时序观测。速度裁剪和人工删除共用 `deleted`，须区分可追溯的裁剪点与来源不明的点。后者仅供诊断，未经复核不得自动采用。按跑道位置、方向和时序验证高速点，不更改原有删除状态。

1. **六时刻定义与物理时序不变量**：
   - 进港：`ALDT`（实际落地）$\le$ `runway_exit`（脱离跑道）$\le$ `AIBT`（上轮挡）；
     - 跑道占用时长 = `runway_exit - ALDT`；滑行时长 `taxi_in_s = AIBT - ALDT`（同步保留 `AIBT - runway_exit` 以便不同预测口径使用）；
   - 离港：`AOBT`（撤轮挡）$\le$ `runway_entry`（进入跑道）$\le$ `ATOT`（实际起飞）；
     - 跑道占用时长 = `ATOT - runway_entry`；滑行时长 `taxi_out_s = ATOT - AOBT`（同步保留 `runway_entry - AOBT`）；
   - 过站衔接约束：同一过站对满足 `arrival.AIBT <= departure.AOBT`。
2. **三类时刻的分层估计策略（优先物理轨迹，逐级降级）**：
   - **起降时刻（`wheel`）**：基于跑道轴线减速制动拟合（进港 `arrival_braking_fit`）与起飞滑跑爬升拟合（离港 `departure_roll_climb`），缺轨迹且业务语义已核实时回退至报送 `actual_arr`/`actual_dep`；
   - **跑道边界时刻（`edge`）**：基于轨迹穿越 `AirportGraph` 跑道侧缓冲/接口边界的区间夹逼（`crossing` 短间隔越界 / `wide_bracket` 宽间隔越界），缺穿越观测时降级为时长先验；
   - **轮挡时刻（`block`）**：
     - 优先：原始报送轮挡（若数据源提供）；
     - 其次：近机位进港取停稳簇首点，离港取最后停稳簇之后首个移动点，记录夹逼区间，短程外推另标方法和来源；
     - 兜底：剩余滑行模型 / 同机位同跑道统计时长模型（显式标记为 `model_estimated`，绝不伪装成真实观测）。
3. **样本分层与防泄露元数据**：
   - 为每架次输出标准化的 `block_source_tier`（`reported` / `track_observed` / `track_extrapolated` / `model_estimated` / `missing`）与 `sample_tier`（如 `priority` 优先样本 / `estimated` 估计时刻 / `turnaround_check` 过站待核 / `block_check` 轮挡待核 / `missing_duration` 时长缺失）；
   - 分别记录各事件的方法、来源、置信度及 `uses_post_hoc_track`、`uses_paired_turnaround`。每架次只填适用方向的三个时刻。冲突保留证据并标记待核，无法确定则留空，禁止靠截断或调换时间强行满足顺序。
   - 预测任务明确预测截止时间，按当时可获得的信息筛选输入。优先样本和同机位仅用于样本分层，不能据此认定事后路径、对侧过站或实际跑道可用于预测。

**验收**　可用样本无负时长及过站倒挂，同时报告缺失、待核和被排除的比例。按方向和方法统计覆盖率，有独立标签时报告绝对误差均值与 P90。无独立标签时只报告一致性和抽检结果。历史 V5 含模型估计，最多用于相同口径的分布对照，不作为真实标签或验收依赖。

### 阶段 1B　滑行窗口增强质检与正式参考库

进港取 `[runway_exit, AIBT]`，离港取 `[AOBT, runway_entry]`。先核实时序和来源，再截取窗口内有效观测。时刻缺失、倒挂或仅靠模型兜底时默认不自动准入，单独记录原因。以下偏差按米、时间差按秒计算。

- 窗内至少 5 个有效点、4 个去重位置，移动范围至少 100 m。按完全相同的坐标去重计数，移动范围取窗内各点到窗内首点的最大距离。
- 相邻点计算 `距离 − 40 × 时间差`，最大值超过 45 m 时标记跳变。重复时间戳和时间逆序单独诊断。
- 机位端偏离超过 `80 + 10 × dt_stand` 或跑道端超过 `150 + 20 × dt_runway` 时标记异常。`dt` 取对应端观测与事件时刻的绝对秒差。缺少端点几何时标记证据不足。
- 路径长度超过 `40 × 窗口秒数 + 45` 时标记时长与路程不符。这里使用轮挡与跑道边界之间的时长，排除跑道占用时间。

**参考样本须同时通过以下检查。** 所有入口复用同一筛选逻辑，记录准入决定和原因码。

| 检查对象 | 自动准入规则 |
|---|---|
| 路径 | 同一 `graph_id` 下拓扑已通过，状态为 `verified` 或 `candidate`。驳回、异常、未检查均排除。人工创建的几何本身不贡献历史频次 |
| 航班匹配 | `status = success`，当前匹配已通过基础及窗口质检。`trajectory` 与 `od_bounded` 分开统计，后者还需独立于约束输入的端点证据。缺失阶段或未评估时暂缓 |
| 航班证据 | 已完成共轨判断，排除共轨从记录、未解决 OD 冲突和未决高风险样本。推断结果一律排除 |

保留工作台原有匹配计数 `flight_count`。`reference_count` 只统计通过筛选的不同航班。仅用有准入样本的 Exact 构建正式分解，主路径频次按同路网、方向、机位和跑道汇总准入航班，不能按 Exact 条数计票。人工确认路径不能豁免航班级检查。

**验收**　按月、方向、匹配阶段报告原始数、准入数、各原因拦截数及抽检误判。验证同一路径中部分航班被排除后频次正确，推断回流为零。测试重跑幂等、空准入集、OD 修正、候选替换、审核驳回及重建失败，确保过期结果不被读取。

### 阶段 3A　离线路径回退推断

仅处理物理匹配失败或质检未通过且允许回退的航班。先检查硬性风险，再决定是否尝试下一等级。不覆盖物理匹配或人工审核。所有候选均限定在同一 `graph_id`。

1. **前置风险拦截**：
   - 共轨从记录或必要时间缺失、跑道或轴线严重分歧、多次越界、机位/跑道端偏离超限、轨迹跳变过多、仅见局部低速活动（非滑行）等情况直接中止推断并输出结构化未补原因码。
2. **四级回退推断链（本项目综合设计）**。采用查询轨迹对候选路网折线的几何评分。候选代价、次优差及置信度在验证集重新标定，禁止套用历史供体轨迹投票阈值。：
   - **Level 1：同机位同跑道轨迹推断（`same_od_track`）**
     - 在同 `(movement, stand_ref, runway_ref)` 历史准入参考路径中，对当前滑行窗内稀疏化轨迹点计算双向几何拟合指标（逐点误差上限为 320 m 的截断均值 `md`、百米内命中率 `hit`、反向覆盖 `rev`/`rhit`、回退比例 `back`、跨度 `span`、相对次优候选的区分度 `ratio`/`gap`），按阈值评为 `high` / `medium` / `low`；
     - 若存在风险标记（如 `suspected_tow`、`mismatch_unconfirmed`、轮挡差超 5 分钟等），置信度强制降一级（`high → medium`，`medium → low`）；
     - 满足完整路径区分度条件时同时产出 `exact_route_id + link_id`，否则保守仅推 `stem_id`。
   - **Level 2：接点与轨迹拼接推断（`junction_splice`）**
     - 当同机位同跑道无直接完整样本、但同机位既有连接段可与候选主路径在 `junction_node` 相容、拼接无环、转向合法且有准入历史转向证据、轨迹支持达标时，推断主路径（必要时附带推测连接段，置信度 `low`）。
   - **Level 3：邻位共享主段推断（`adjacent_stand_track`）**
     - 无同机位同跑道样本且无风险标记（非拖拽/非异位待核）时，比对同 `(movement, runway_ref, apron)` 邻近机位的参考路径，轨迹高度吻合则仅推共用主路径 `stem_id`（置信度 `low`）。
   - **Level 4：高频主路径统计推断（`frequency_prior`）**
     - 仅在满足以下条件时触发：`tow_status == 'same_stand'`、无风险/冲突标记、同机位同跑道历史参考样本 $\ge 5$ 且首位主路径占比 $\ge 80\%$、当前轨迹未表现出与首位主路径矛盾的显著滑行运动、滑行时长在合理区间（如 `60s ~ 3600s`），仅推 `stem_id`（置信度 `low`）。
3. **可解释的未补原因枚举**：
   - 明确区分：滑行窗内无地面点 / 有效位置或移动范围不足 / 无同机位同跑道样本且邻位不足 / 轨迹与参考路径偏差较大 / 候选主路径难以区分 / 风险拦截待核。

- **L1 `path_map.inference`** 定义几何评分及 `RouteInferenceResult`。风险与回退顺序由 `surface_enrichment.inference` 统一编排。
- **L1 `flight` / `sql/schema/`**：使用 `public.flight_route_inferences` 表（与 `public.flight_match_results` 解耦，按 `(graph_id, movement, flight_id)` 主键存储 `stem_id`, `route_id`, `link_id`, `inference_method`, `confidence_grade`, `reason_code`, `metrics_json`）；

**验收**　先划分参考集、验证集和独立测试集，再仅用参考集完成路径筛选、分解、先验拟合和频次统计。共轨及关联过站样本不能跨集合泄漏。离线评估与当前正式库隔离，不覆盖正式结果。

- 用完整高可信轨迹作为对照，模拟随机抽稀、连续缺段及端点缺失。推断输入所依赖的时刻、OD 与风险标记也须用当次可见信息重新计算。完整轨迹结果只用于评分。
- 按方法与置信度分别报告样本数、覆盖率、拒绝率、Stem 和 Exact 命中率。单列库外路径和仅推主段的样本，不能只统计成功返回 Exact 的航班。另抽检真实失败样本，说明模拟稀疏与真实长尾的差异。
- 对照阶段 0 约定的指标，未达标的等级保留离线分析。验证物理匹配、路径审核及参考频次在推断前后不变。

### 阶段 3B　工作台接入

按[两轮接入计划](phase-3b.md)推进，先接航班详情，再接路径支撑统计和地图对照。

- **L2 `airport_workbench`（及按需 L3 前端）**：在航班详情/路由视图中展示“物理匹配 / 路径库推断 / 未匹配”来源徽标、置信度、主段/连接段拆解与六时刻摘要（严格遵守 `frontend/workbench/AGENTS.md` 设计规范与 OpenAPI 生成约束）。
- 明确区分全部匹配数与参考样本数，失效结果不展示为当前结论。若改动 API/DTO，同步生成 `frontend/workbench/openapi/*.json` 和 `frontend/workbench/src/api/generated/*.ts`。
- 按 [前端规则](../../frontend/workbench/AGENTS.md) 和 [设计规范](../workbench/workbench-design-system.md) 验收，执行前端 lint、设计契约及浏览器测试。

## 4. 每阶段交付

开工前对照 [项目规则](../../AGENTS.md)、现有 DDL 和前序成果，确认输入、输出、失效条件和测试范围。Python 改动执行 `ty check src`、`ruff check`、`.venv\Scripts\python.exe -m pytest -q tests/test_architecture.py` 及相关测试。验收后更新文首进度表，链接代码、DDL、测试和数据报告，注明未验证范围。

## 附录　历史规则出处（可选）

以下均为便携包内相对路径，供本地研究时查阅。实现和验收以本文约定及本项目数据为准。

| 规则 | 历史文件 |
|---|---|
| 窗口裁剪、跳变与端点质检 | `extras/freeze_july.py`、`july/route15.py` |
| 前缀聚类、分解及拼接校验 | `july/branch.py`、`july/make_trunk.py`、`paths.py` |
| 过站、拖拽、共轨与 OD | `source/upstream/work/` 下的 `turn.py`、`pair_extension.py`、`tow_*.py`、`check_duptrack.py`、`sites.py`、`rwy.py`、`v4rwy_rules.py` |
| 六时刻与时序校验 | 同目录的 `wheel.py`、`sparse_wheel.py`、`edge.py`、`prior_exit.py`、`block_*.py`、`resolve.py`、`final_cal.py` |
| 回退推断与分级 | `july/decide.py`、`aug_dec/produce.py`、`aug_dec/grade.py` |
