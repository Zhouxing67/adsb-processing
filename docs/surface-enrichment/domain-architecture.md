# 机场地面运行领域架构

本文记录项目的业务依赖、数据契约和架构决策。仅在规则、职责或数据口径变化时更新。PEK 是业务经验和验证样本的来源。已确认的项目行为以领域契约和回归测试为准，新移植或历史口径未决时按 [AGENTS.md](../../AGENTS.md) 追溯原流程。

## 业务依赖与模块职责

航班、观测和机场图提供基础事实。共轨隔离先于配对，过站预筛先于轮挡复核。时刻计算可以刷新已有过站结论。参考库使用有效的上游证据，推断使用正式准入的参考航班。

| 业务层 | 主要职责 | 代码入口（相对 `src/`） |
|---|---|---|
| 0 基础事实 | 航班、轨迹、机场几何、物理路径匹配 | `flight`、`airport_surface`、`path_map`、`match_pipeline` |
| 1 证据 | 共轨识别、停稳簇、跑道高速段 | `flight/turnaround`、`surface_enrichment/recovery/evidence.py` |
| 2 过站与 OD | 进离港配对、机位和跑道校验、受控补全 | `surface_enrichment/turnaround`、`surface_enrichment/recovery` |
| 3 六时刻 | 起降、跑道边界、轮挡、滑行时长及机位变更终判 | `flight/timing`、`surface_enrichment/timing` |
| 4 参考库 | 筛选参考航班、分解路径 | `surface_enrichment/reference`、`route_library/reference.py` |
| 5 路径推断 | 选择供体、推断路径、分级与发布 | `surface_enrichment/inference`、`flight/inference_store.py` |

业务层 0–5 表示计算依赖。代码层 L0–L3 约束包依赖，见[架构测试](../../tests/test_architecture.py)。机场几何和路径算法属于 L1。物理匹配与导入由 `match_pipeline` 负责，不反向依赖增强流程。历史算法经指定适配器接入 `pek_legacy`，数据库读写、事务与业务编排留在项目侧。

<a id="layer-zero"></a>

## 基础事实与读取契约

### 航班与 OD

[FlightHeader](../../projects/adsb-processing/src/adsb_processing/flight/header.py) 独立保存航班基础事实，以 `flight_pk` 关联，跨来源按 `(movement, flight_id)` 识别，保留方向、航班标识、报送值、冲突与修订信息。无观测点也保留航班。`Flight` 和 `MatchTrack` 仍要求非空轨迹。跨表查询保留各自的候选范围、空值回退和统计分母。

仅对原本需要相同处理的报送机位、跑道复用去空格、大写、空串转空值的 SQL 表达式。

| 消费方 | 必须保留的差异 |
|---|---|
| [匹配与详情](../../projects/adsb-processing/src/adsb_processing/flight/observations.py) | 传递报送原值。候选列表长度大于 1 才算活跃冲突。人工修订本身不产生匹配错误。详情中的嵌套候选与原记录隔离 |
| [工作台目录](../../projects/adsb-processing/src/adsb_processing/flight/catalogue.py) | 筛选去空格、空串转空值，不强制大写。冲突按键存在判断 |
| [过站](../../projects/adsb-processing/src/adsb_processing/flight/turnaround/reader.py)与[跑道恢复](../../projects/adsb-processing/src/adsb_processing/flight/recovery/runway_reader.py) | `od_review IS NOT NULL OR conflict_fields <> '{}'::jsonb` 即受保护，空修订对象也算 |
| [六时刻](../../projects/adsb-processing/src/adsb_processing/flight/timing/reader.py) | 有机位冲突键时屏蔽机位。跑道保留规范值，另传冲突标记。进港按目的机场和到达时刻，离港按起飞机场和出发时刻 |
| [参考](../../projects/adsb-processing/src/adsb_processing/flight/reference_quality.py)与[推断](../../projects/adsb-processing/src/adsb_processing/flight/inference_store.py) | 报送值、匹配端点、对侧机位和时刻证据各有用途，保留各查询的优先级及新鲜度判断 |

### 轨迹顺序与点集

[观测读取](../../projects/adsb-processing/src/adsb_processing/flight/observations.py)区分匹配逻辑序与真实时间序。单班 `flight()` 按 `rk` 排列，`chronological_flights_batch()` 按真实时间排列，两者均返回 `Flight`。运动学质检必须选择真实时间序。

| 消费方 | 读取与筛选 |
|---|---|
| Matcher | `match_tracks_batch()` 只读未删点，班内按 `(rk, ts, observation_id)` 排序。`MatchPoint` 保留经纬度和可空航迹角，不构造时间戳 |
| 通用停稳簇与轮挡 | 停稳簇看未删点。[轮挡地面点](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/shared/ground.py)先筛删除状态、速度和高度，再对同一时刻的值去重、排除冲突 |
| 跑道诊断 | 同一时刻有未删点时排除该时刻软删点。未删点也决定连续段边界。左连接保留无点航班 |
| [六时刻](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/batch.py)与[高程校准](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/shared/elevation.py) | 跑道证据仅在 `include_fast` 开启时额外使用速度严格大于 30 kt 的软删点。高程校准先取 ≥ 60 kt，关闭开关时排除软删点 |
| 参考与推断 | PEK 参考评估、供体、目标均读取含软删点的全量时间序，再按各自窗口筛选。通用参考评估和目标只读未删点 |

`time_tracks()` 复用调用方会话，显式指定 `active_only`，按 `(ts, observation_id)` 返回 `TimedFix`。保留 UTC 精度、空值和原单位，速度下限为 0 时排除空速度，不传下限时保留。观测 ID 用于定位和排序，不参与值去重。分批读取保持同一事务快照，只返回查到点的组。调用方区分无点、全软删和算法筛空。

### 空间与单位

- [机位锚点与投影](../../projects/adsb-processing/src/adsb_processing/airport_surface/geometry.py)按唯一度数为 1 的有效端点取锚点。投影输入为 WGS84 经度、纬度，输出为米制坐标，保留重复点和顺序。通用计算、时刻和过站筛选使用米制坐标。PEK 机位变更、参考目录和供体库显式使用 `geographic=True`。[留出评估](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/inference/evaluation.py)分别使用两套坐标。
- [DirectedAxis](../../projects/adsb-processing/src/adsb_processing/airport_surface/runway/direction.py) 按跑道号定向，反向从原终点起算。沿向、横向均为有符号米数，反向满足 `(L - along, -lateral)`，保留外延。`RunwayAxis.position()` 返回比例。地面筛选、高程取样、时刻点组装和航迹角修正留在增强层。
- PEK 生产入口优先用显式机坪映射，包括空字典。未传时用图内映射，图内为空才读 ZBAA 文件。通用入口不套用该回退。

## 共轨、过站与六时刻

### 证据和配对

- [共轨检测](../../projects/adsb-processing/src/adsb_processing/flight/turnaround/reader.py)按未删点的时间、经度、纬度统计跨航班共点。默认至少 5 点且达到较短轨迹点数的 60%。连通分量整组隔离，主从仅供诊断。保留隔离行和原因，不参与配对、OD 写回、正常时刻估计、供体或成功补推。
- [过站配对](../../projects/adsb-processing/src/adsb_processing/flight/turnaround/pairing.py)按注册号跨月合并，以 UTC 事件时间排序，紧邻进港与离港一对一配对。共轨或同机同秒歧义会清空待配进港。同秒歧义本身不排除六时刻计算。
- 通用停稳簇只取进港末点或离港首点所在的簇。[跑道恢复证据](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/recovery/evidence.py)要求唯一方向和连续高速段一致，使用 ≥ 30 kt 的诊断门槛。不要与六时刻的软删点门槛混用。
- [机位传播](../../projects/adsb-processing/src/adsb_processing/pek_legacy/turnaround.py)限单侧缺机位且双方均未受保护。轮挡间隔优先，缺失时回退报送事件间隔。保留短过站、停稳点分离和位置冲突检查。符合证据要求的过站候选可用于推断，候选本身不授权改写航班。[恢复写回](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/recovery/apply.py)还须满足当前图对应的 `missing_od`、单轨和证据要求，在保存点内重匹配并通过质检，记录 `backfill` 修订并使旧派生结果失效。

### 时刻、终判与重算

[六时刻管道](timing.md)依次执行观测、外推、校准、模型回退和本地先验。已知时刻严格递增，进港为 `ALDT < 跑道脱离 < AIBT`，离港为 `AOBT < 跑道进入 < ATOT`。轮挡可缺失，配对两端齐全时须满足 `AIBT < AOBT`。仅全空隔离共轨行豁免时序校验。历史规则见[时刻与过站档案](archive/phase-c1.md)。

| 操作 | 对已发布结果的影响 |
|---|---|
| [过站预筛](../../projects/adsb-processing/src/adsb_processing/flight/turnaround/store.py) | 重建本场配对，保存报送间隔 `event_gap_min`。北京首都重新核验已有终判。换配对时旧行消失，新行不继承旧结论 |
| [六时刻写入](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/batch.py) | 刷新已有过站行。局部重算沿旧、新对侧递归扩展，覆盖换配后的落单航班。预筛和时刻联合写入仅支持全量 |
| [过站刷新](../../projects/adsb-processing/src/adsb_processing/flight/turnaround/refresh.py) | 核对双方互指、机场、图、源记录版本、单轨及样本等级。有效且 `AIBT ≤ AOBT` 时计算 `dwell_min`。只缺轮挡时清空时长，保留仍有效的终判 |
| [事务提交](../../projects/adsb-processing/src/adsb_processing/flight/timing/store.py) | 时刻、过站刷新和构建过期标记在同一事务内更新。失败时一起回滚 |

北京首都生成疑似拖拽终判时，5–1440 分钟是[机位变更判定](../../projects/adsb-processing/src/adsb_processing/pek_legacy/stand_change.py)的停留条件，不用于限制配对或存储。有效决定带置信度才发布 `suspected_tow`。图版本失配使旧疑似结论降为 `mismatch_unconfirmed`，清空置信度和时长，原因改为 `awaiting_timing`。其他机场保留现有预判分支。相关回归见[过站终判](../../tests/test_pek_o2.py)和[批处理事务](../../tests/test_surface_batch.py)。

## 参考库与路径分解

[参考库](archive/phase-c2.md)先确定滑行窗口，再筛选供体。北京首都按北京时间自然月学习补时，依次按机位、机坪、跑道、全场回退。统计池独立于匹配成功集，符合条件的失败或无匹配任务航班也能参与。补时优先取规范报送跑道，缺失再用时刻证据。

[两轮筛选](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/reference/catalog.py)分别检查轨迹与窗口风险、端点与路径物理约束。`quality_metrics.pek_admitted` 记录算法准入。`admitted` 还要求匹配阶段有效、路径绑定一致且审核通过。诊断标记、样本等级、准入和发布各自独立。

[北京首都跑道距离](../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/admission.py)以固定顺序对三条跑道计算沿向越界量和横向偏移。Numba 编译投影，保留 CPython 的 `math.hypot` 合成距离，避免平台数学库的末位舍入差异。机坪局部观测看所有跑道的最近距离，端点检查取指定跑道。

### 保留两套前缀聚类，共享路径切片和存储

两套实现都按方向、跑道、机坪分组，从跑道端对齐带平行边键的序列，优先处理长路径。默认共享门槛为种子边数的 80% 向上取整。候选覆盖至少两个机位才共享最长公共前缀，否则种子独立保留。共用 `slice_route()` 和 [split_references()](../../projects/adsb-processing/src/adsb_processing/route_library/reference.py)，进港按 `Stem + Link`、离港按 `Link + Stem` 无损还原完整路径。

| 实现 | 同长路径顺序与阈值 | 连接段规则 |
|---|---|---|
| [PEK 前缀字典](../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/branch.py) | 按[适配器输入顺序](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/reference/adapter.py)，浮点百分比取整 | 启用 `share_links=True`，同一连接段可跨跑道复用，多跑道共用时记为 `*` |
| [通用前缀树](../../projects/adsb-processing/src/adsb_processing/path_map/decomposition.py) | 按 `route_id`，比例转精确分数取整，结果按 ID 排序 | 默认按跑道区分连接段 |

默认参数下，本地样本的主段、连接段和衔接点一致，未见稳定性能优势。返回顺序可能影响并列拼接候选。自定义比例也存在实质差异，例如 20 条边取 55% 时，PEK 浮点取整要求 12 条，通用实现要求 11 条。因此保留两个入口。跨跑道共享由存储调用方控制，独立于聚类算法。

## 路径推断与发布

[北京首都推断](archive/phase-c3.md)各月沿用七月流程，以正式准入航班的实测轨迹为供体。对滑行窗内轨迹去跳点、抽稀并检查风险，再按双向距离与频次加权投票。通用分支直接比较轨迹与路网折线。

[航班间双向测距](../../projects/adsb-processing/src/adsb_processing/path_map/inference/distance.py)由项目维护，沿用七月 `route_dist.c:4–40` 的项目实现。[适配器](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/inference/adapter.py)为生产和留出评估的供体库注入同一组预计算、测距函数。输入为非空、有序的秒和米制平面坐标，保留重复点和倒序时间。窗口、抽稀、机位端截断、候选次序、投票与决策仍由原流程负责。通用路网折线比较继续使用 `path_map.inference.geometry`。

- 单向计算按点、紧随其后的线段投影交错比较，同距时取最先出现者。有效线段长 5 至 480 米，绝对时间差不超过 135 秒，投影严格位于段内。平方距离附加 `0.008 × 段长² × h × (1 − h)`，h 为投影比例。
- 先目标到供体，再供体到目标。每个方向依次返回单点截断至 320 米的平均距离、100 米内覆盖率、覆盖跨度、回退量和未截断最大距离。跨度与回退只使用覆盖点在参照序列中的位置，按参照段数（至少 1）归一化。每次回退只计超出一个位置单位的部分。见[测距回归](../../tests/test_trajectory_distance.py)及[推断集成测试](../../tests/test_pek_c3.py)。
- [Numba 单线程扫描](../../projects/adsb-processing/src/adsb_processing/path_map/inference/_distance_numba.py)对有限坐标使用 float64，禁用 fastmath。完整与截断供体分别建索引，批量计算按传入的候选序列逐行输出，保留重复项。两条轨迹均不超过 128 点时，批内按 NumPy 连续 float64 数组的八路分组和尾项顺序求和。更长的轨迹对走原逐对实现，由 NumPy 归约。非有限坐标沿用 `directed_numpy` 保持 argmin 语义。首次使用可能编译，后续可复用磁盘缓存。编译错误直接抛出。见[性能与验收记录](performance.md)。

- 北京首都按同 OD 轨迹、接点拼接、邻位轨迹、主段复核、频次先验依次尝试。保留方法、等级和未补原因。区分完整路径、仅主段和推测拼接，不能把主段长度当作完整滑行距离。
- 有未准入质量行的航班进入推断或记录未补原因，包括匹配失败和成功但未准入者。无匹配任务者仅按图和机场计入 `unmatched_jobs`。无有效轨迹不等于无匹配任务。
- [构建状态](../../projects/adsb-processing/src/adsb_processing/flight/surface_builds.py)按图管理。`stale` 表示上游变更导致结果过期，`inference_released` 表示推断发布状态。重新写入推断须撤销旧发布授权。[工作台候选](../../projects/adsb-processing/src/adsb_processing/flight/inference_store.py)还要求同 OD 轨迹推断、高置信度、算法版本一致且原匹配成功。

## 派生数据与重算范围

按[核心表结构](../../sql/schema/create_core_tables.sql)区分航班事实、人工审核和计算结果。时刻与筛选证据存入 `flight_surface_profiles`，配对存入 `flight_turnarounds`。按图读取匹配质量、参考分解和推断，避免跨图重复计数。重算保留原始观测和人工审核。

| 上游变化 | 需要复核的下游结果 |
|---|---|
| 轨迹编辑、OD 修正 | 检查原匹配是否仍可用，复核共轨、配对、时刻与质检 |
| 重匹配、共轨或时刻变化 | 重新评估参考准入和依赖的推断，检查构建过期标记 |
| 路径审核、候选替换、准入集或聚类参数变化 | 核对参考频次、主段、连接段和推断，防止旧映射残留 |
| 切换机场图 | 按新 `graph_id` 核验几何与派生结果，不沿用旧图发布资格 |

## 已知限制

- `deleted` 混合高速裁剪、点数不足和人工删除。来源未确证前不反推删除原因，不统一改变各流程的点集。
- 局部时刻写入已覆盖新旧配对。月度训练池、参考频次和跨跑道连接段可能扩大重算范围，不能把配对扩展规则直接用于全链路增量更新。
- 实测和推断仍共用质量与结果表。拆表、扩大推断范围和改变发布条件属于独立决策。

历史规则见 [PEK 业务考据](archive/pek-business-rules.md)。操作与发布边界见[地面业务指南](../guides/quickstart_surface.md)。样本规模及图版本见[数据基线](data-baseline.md)。
