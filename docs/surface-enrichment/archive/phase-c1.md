# C1 六时刻与上游证据纠偏记录

> 历史档案。下文记录当时的流程、证据和限制。现行规则见[领域架构](../domain-architecture.md)，操作方式见[地面业务指南](../../guides/quickstart_surface.md)。

纠偏前的影响统计见[历史快照](../data-baseline.md#pre-correction)。本轮修改代码、固定样本测试和说明，未运行业务库批处理、OD 写回、参考库重建或推断。原工作台统计仍对应旧结果。下面的原版文件名相对便携包 `source/upstream/work/`。

## 机位索引的作用范围

原版 `boundary.py:5–28` 提取停点，`align.py:45–68` 对本次读取的机位坐标建树，按最近距离、指定机位距离与停点证据选取轮挡时刻。`turn.py:5–7` 再复核距离。项目沿用机场图的平面投影，预筛和六时刻各自持有本次任务的机位快照。六时刻观测提取和训练共享同一棵树。不同任务不再通过字典地址复用索引。

[边界回归](../../../tests/test_surface_batch.py)在机位数量和首项不变时交替查询两个任务，确认无指定机位的单点停稳在最近距离 38 米时成立，39 米时证据不足。

## 已确认的业务口径

- **D1 报送回退**。依据[数据盘点](../data-baseline.md)和用户确认，进港读取 `actual_arr`，离港读取 `actual_dep`。批处理与 CLI 默认启用报送起降回退，`--no-provider` 显式关闭。开关不改变搜索锚点和模型特征。时间统一按 UTC 比较，分折沿用北京时间自然日。报送不能充当轮挡观测。
- **过站预筛**。用户确认仅在具备原版可靠停点证据时应用 95 米否决，证据缺失单独记录。保留人工修订、冲突和正式写回保护。候选不直接写入航班 OD。
- **历史个案**。用户确认仅移植通用分支。`resolve.py:85–99` 的 `08-23892` 人工改动静转换区间和 `12-26005` 按特定跑道机位计算中位数，不按旧编号套用。未将这两条个案扩展为通用回退。

## P0 补充纠偏

本次只调整六时刻通用分支，未重算业务库。便携包按表顺序执行，项目在内存中按相同顺序判断。原版私有规则放在 [proxies.py](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/proxies.py) 和 [batch.py](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/batch.py)，由[时刻适配器](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/prediction.py)传递给项目流程。

| 项目 | PEK 原版依据 | 项目处理与影响 |
|---|---|---|
| F1 停稳和复核 | `boundary.py:5–28`、`align.py:54–77`、`turn.py:5–7`、`proxies.py:20–21,39`、`resolve.py:75–82` | 先区分完整转换、单点和低速端点。完整转换排除指定机位距离 >130 米且最近机位距离 >55 米的情况。先撤销时间异常，随后仅对仍有轮挡的记录检查指定机位 >65 米或最近机位 >70 米。保留时间异常供离港复核，恢复结果仍须满足计划、对侧轮挡、跑道和端点条件。共用停稳提取的过站预筛同步使用该顺序。缺少原始归档轮挡，不模拟归档分支。 |
| F2 机位复核 | `block_remaining.py:9–15`、`resolve.py:114–131` | 原版要求实际预测端点无机位复核标记且速度在 1–70 km/h。历史复核表缺失，经用户确认，仅将 `conflict_fields` 中明确的机位冲突映射为 `stand_review`。普通缺失、无冲突的修订或回填不推定为待复核。独立传递标记，排除相应剩余滑行预测并记录时刻检查原因，保留基础时长模型。此限制不用于训练切片。 |
| F3 校正秒数 | `final_cal.py:45–50,61–62` | 保留模型预测与裁剪，在应用时将从跑道内侧起算的偏移取整至秒，恰半秒取偶。进港加，离港减，原始区间和校正标记保留。 |
| F4 优先等级 | `proxies.py:44–48`、`resolve.py:114–143` | PEK 区分跑道优先和完整轨迹优先。项目只有一个优先等级，经用户确认将 `priority` 映射到 `track_preferred`。要求无时刻检查项、轨迹起降且中等置信度、滑跑证实的 crossing 且区间 ≤20 秒、动静转换、有机位、最近距离 ≤50 米、指定距离缺失或 ≤55 米。包含有区间的单点停稳和复核恢复的进港转换。校正越界仍按原区间判定。取消软删快点单独否决，保留原开关、删除状态和使用记录。 |

[调用链回归](../../../tests/test_pek_timing_chain.py)从合成原始点提取停稳、进跑道和对侧轮挡，使用跨日模型预测并完成离港复核。另从测试库读取机位冲突，检查实际送入剩余时长模型的航班，并验证校正后的分级和入库字段。测试使用合成平面坐标，不代表业务库的实际变化量。

## P1-1 最终时序检查

用户确认所有机场采用方案 A。[模型合并](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/merge.py)继续执行 `block_merge.py:9–20,35–41,77–97` 的更新冲突回退。仅对更新模型与跑道运动、可信端点或过站关系的冲突恢复基础估计。保留建模前 `proxies.py:49–55` 的双向交叠撤销和 `resolve.py:72–84` 的专门复核。

[最终检查](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/chronology.py)依据 `resolve.py:110–113,150–157`，在所有模型、复核和起降及越界回退完成后、写入前执行。进港严格满足落地 < 脱离跑道 < 上轮挡，离港严格满足撤轮挡 < 进入跑道 < 起飞。仅轮挡允许缺失。成对轮挡都有值时，上轮挡必须严格早于下一次撤轮挡。取消模型应用时的 `event_order` 提前丢弃和最终过站冲突撤销，不将 `resolve.py:92–99` 的单一历史个案扩展为通用机位滑行中位数补救。C2 内存分组补时独立保留。

原版用全表断言。项目按用户确认的本次输出集检查，包含当前及写入时联动的旧过站航班，不含仅参与训练的记录。预览和写入均执行检查。缺跑道、关闭模型或报送回退均不豁免。C4 首次全量运行中 34 班因共轨隔离而三个事件全空，原版 `resolve.py:102–110,154–157` 有专门的共轨处理并断言全表。用户确认在精细恢复暂缓期间，仅将明确隔离且三个事件全空的共轨航班排除在时序检查之外。保留 `shared_track` 空时刻行，禁止作为参考供体或补推。部分事件有值时照常检查。任一失败则整批抛出异常，列出主键、航班、时刻来源和方法、可用的基础预测及对侧轮挡。显式异常不会被 Python 优化模式关闭。见[批处理回归](../../../tests/test_surface_batch.py)。

## 已实施与验收依据

| 编号 | 原版分支 | 项目实现与核对点 |
|---|---|---|
| T1 | `final_model.py:16–36`、`resolve.py:13,33–49` | [模型](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/models.py)按月、方向、报送是否整分钟验证时钟校正。[决策](../../../projects/adsb-processing/src/adsb_processing/flight/timing/rules.py)保护已有轨迹解，优先采用合格稀疏修正。未命中时，用原报送判断整分钟，用校正后时刻计算边界间隔。进港 23–97 秒、离港 40–215 秒均含端点。整分钟或超界才优先反推，否则保留校正报送。无轨迹航班也进入模型输入，共轨隔离不变。 |
| T2 | `resolve.py:50–66`、`edge_train.py:25–36` | [边界约束](../../../projects/adsb-processing/src/adsb_processing/flight/timing/resolution.py)冲突时去掉两端约束，保留未裁剪时长。多次越界允许时长候选。两个风险均保留记录。真实观测区间经过校正仍保留上下界和 `edge_calibrated`，下游准入由 C2 处理。 |
| T3 | `proxies.py:49–55`、`time_model.py:20–55`、`block_remaining.py:9–15`、`block_merge.py:9–97` | [批处理](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/batch.py)在训练前双向检查过站交叠。[合并逻辑](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/merge.py)对三分位排序取中值，仅以可信端点修正下界。位置跳变停用端点约束，基础时长仍可用。先检查基础估计与对侧冲突，再应用离港计划或剩余时长更新，更新冲突时恢复先前估计。 |
| T3 复核 | `resolve.py:72–84` | [模型后复核](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/batch.py)在跑道边界可用后，分别检查进港的可靠动静转换和离港的独立过站、时长与计划证据。适用时恢复 `rechecked_transition` 或 `duration_after_review`。 |
| T4 | `block_durations.py`、`block_sparse.py`、`block_remaining.py`、`edge_train.py`、`sparse_wheel.py`、`final_model.py` 的训练循环 | 移除额外的 70、90、100、110 班逐折训练门槛和时钟校正 15 班门槛。空训练集、空预测集或无法进行跨折时钟验证时跳过对应计算。保留原有模型参数，以及 `proxies.py:23–35` 的短程外推分桶和 `block_merge.py` 的独立航班验证门槛。 |
| O1 | `boundary.py:5–28`、`align.py`、`turn.py:16–51` | [预筛适配](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/turnaround/adapter.py)和六时刻共享[地面观测过滤](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/shared/ground.py)与停稳提取。[单侧缺机位判定](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/turnaround.py)优先使用独立轮挡间隔，任一侧缺失才使用事件间隔。保留事件间隔不足 12 分钟、轮挡不足 5 分钟、两端低速且相距超过 150 米等风险。95 米否决仅作用于缺位端的可靠停点。候选证据记录 `block_3h` 或 `event_3h`、轮挡来源和锚点可用性。 |

## 仍需区分的范围

- **输入适配**。项目使用本地路网投影、机位锚点及项目的轨迹删除状态。没有原包的全部归档越界、人工复核和外部停点证据。[跑道证据](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/roll.py)按 `rwy.py:24–60` 在本图有向轴线上提取进港段首与离港段尾，供轮挡冲突判断和稀疏修正使用。原版扩展流程的 `delayed_centerline`、`review=excessive_provider_diff` 及额外轴线资料尚无完整映射。未推测缺失标签。
- **运行模式**。`--models` 启用 PEK 模型链，非模型模式保留项目统计先验。高速软删点仍由 `--include-fast` 控制，仅用于跑道和高度。未启用历史别名复制或共轨精细恢复。没有对历史全量训练特征、逐架次时刻或独立精度作等价声明。
- **O2 适用范围**。沿用当前已配对的非共轨航班。同一注册号同一时刻的事件仍按项目规则隔离，未恢复原包跨批次补入的六月航班、同事件别名或共轨轨迹。正式 OD 写回继续独立复核。

## O2 机位变更与置信度

首都机场的[六时刻批处理](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/batch.py)在读取原始点时采集独立证据，轮挡冲突复核后再判定。算法见 [stand_change.py](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/stand_change.py)，项目输入见[过站适配器](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/turnaround/adapter.py)。原包按文件和 DataFrame 整批运行，项目直接移植端点、停点聚类和分级函数，将表连接及向量化筛选改成按已配对航班取值和逐对判断，避免重复读取轨迹。

| 原版依据 | 实现 |
|---|---|
| `boundary.py:3–28`、`sites.py:6–7`、`v3_eval.py:18–41` | 端点使用实际进港末点和离港首点。保留原版地理范围、时间窗、同秒冲突剔除、连通和跳点判断。双端均须连通、无跳点、速度 ≤ 3.704 km/h、距对应机位 ≤ 20 米，离港端点严格晚于进港端点。 |
| `align.py:30–40`、`turn.py:13–18`、`resolve.py:100–110`、`export_times.py:10–18,58–67`、`tow_export.py:130–141` | 原版要求双端主记录且无 shared_track。当前配对池排除共轨与同刻歧义，不能据此认定已还原原包全部主记录。AIBT、AOBT 按秒取值，过站分钟保留两位小数。无需额外要求六个时刻齐全或项目优先样本。 |
| `v3raw.py:7–41`、`v3export.py:18–22,62–65` | 分别检索近位低速簇，保留最大单簇零速点数。异机位且停留 5–1440 分钟，间距 ≥ 100 米按双原与否区分类别。间距不足 100 米需双原且两侧均有零速点。 |
| `pek_confidence_v4.py:14–25,46–75`、`v5turn_verify.py` | 入选后将中心间距舍入至一位小数、端距至两位小数再调用原版 assign。报送初停、间距 ≥ 100 米、双端有零速且最大端距 ≤ 15 米为高。其余最大端距 ≤ 20 米、有一端零速且初停来自报送或进港有零速为中。其余为低。 |

### 用户确认的输入与例外

- 使用项目路网唯一机位端点的经纬度替换原包实测锚点，沿用原版距离系数。缺少锚点记录为 `missing_anchor`。坐标差异可能改变入选和等级。
- O2 独立使用含软删点的原始观测，节转 km/h 后按两套原版窗口分别过滤。六时刻的删点开关和库内删除状态不变。
- 双原按两侧修订前的机位是否非空判断，读取 `od_review.stand.original_value`，兼容旧版 written 记录。人工修订和回填不算 reported，未修订的已有机位按原报处理。
- `v3export.py:21` 原批次断言无另一机位长停。按确认改为记录 `alternate_stop` 及机位，继续按公式判定，不否决或降级。
- 仅接通用分支。未按旧编号应用 `07-26705` 人工跳点复核，以及 `08-18379`、`12-16627`、`12-24394` 三个排除项。未补造 `tow_export.py` 依赖外部复核表的 V2 机位及轮挡修订。

### 持久化与下游

进港 `flight_surface_timings.evidence_json.stand_change` 保留异机位判断，入选时含变更机位和等级。离港不复制变更机位。[过站表刷新](../../../projects/adsb-processing/src/adsb_processing/flight/turnaround/refresh.py)校验配对、版本、路网和共轨状态，按现有接口向关系表提供 `suspected_tow` 和等级。未入选的异机位为 `mismatch_unconfirmed`，预筛推测没有最终等级。重建预筛会复用仍有效的时刻证据。C2、C3 尚未纠偏，旧调用方仍可能同时过滤这两类，不能将其视为原版准入规则。

离线逐条核对原包 `inputs/project/outputs/PEK_completed_v5/机位变更明细.csv`，625 条已入选记录的 V4 等级全部一致（高 227、中 316、低 82）。此项只验证使用导出证据的分级，未验证本地路网及轨迹重新筛选后的入选集合。便携包不参与运行或自动化测试。

## 测试范围

[固定分支样本](../../../tests/test_pek_c1.py)覆盖整分与精确报送、两方向时长边界、稀疏零修正、可信端点、跳点、模型更新冲突恢复、两端同时撤销、轮挡复核、跨折小样本、地面点去重、过站候选和机位遮蔽。预览模拟缺机位时，先遮蔽进港机位再重新提取轮挡证据，避免引入已知机位信息。结合 [模型测试](../../../tests/test_pek_models.py)、[管道测试](../../../tests/test_timing_pipeline.py)、[过站测试](../../../tests/test_turnaround.py)、[事务测试](../../../tests/test_surface_batch.py)及架构和恢复测试，在独立临时 PostgreSQL 实例验证。C1 首轮 12 个文件共 161 项通过。接入 [O2 回归](../../../tests/test_pek_o2.py) 后，13 个文件共 185 项通过，另补测含软删点、回填和另停告警的组合场景 1 项通过。测试不依赖便携包或业务库。变更的 Python 文件通过 Ruff 检查。当前虚拟环境缺少可选的 `traffic.data`，`ty check src` 通过 `--extra-search-path` 使用本机已有缓存后通过。
