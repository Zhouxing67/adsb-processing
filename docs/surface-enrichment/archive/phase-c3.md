# C3 首都机场库内路径推断

> 历史档案。下文记录当时的流程、证据和限制。现行规则见[领域架构](../domain-architecture.md)，操作方式见[地面业务指南](../../guides/quickstart_surface.md)。

本阶段已接入库内推断（I1–I3）及留出评估入口（E1）。业务库未重算，未执行正式留出评估或发布。P1 提交为 `544e036`。本次沿用后续 `38a8850` 提供的路网机坪映射。

## 已确认的业务范围

- 原包 [七月运行入口](../../../src/PEK_202407_12_portable/source/july/run.sh#L25) 先建库再补未成参考的航班。原包后续月份使用独立的七月库。本项目各月一起建库，经用户确认，首都机场各月统一使用 C2 全部准入航班和正式分解，不套用后续月份流程。其他机场保留原流程。
- [生产入口](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/inference/batch.py)读取有效的 `pek-july-route15` 快照。所有 C2 未准入质量行均产生推断或未补记录，包括物理匹配成功但未准入者。没有匹配任务的航班单列在 `unmatched_jobs`，不写推断。只替换当前图的离线结果，物理匹配、路径审核、OD 和六时刻均不变。
- 原版 `combine.py:93–124`、`finish.py:82–96` 有多个机位来源。经确认，机位缺失时可在 C3 内存中使用过站候选。需有当前图和有效过站证据，本站为 `paired_turnaround`、`target_supported`、`near_transition`，对侧机位一致且来源未过期。记录过站推断机位，按原规则参与降级。已准入供体仍按正式路径归组。
- 原包的历史专项复核表、跨月专用观测、人工个案和部分来源标签不可得。仅映射可核实的 C1、C2、OD、过站和匹配诊断信息，批次报告列明资料缺口。未提供的历史标记不推定为风险。使用项目机位端点及 PEK 三条跑道轴线，保留有向平行边键和正式路径 ID。原表行号用航班主键追溯，同组供体按报送时间、航班号、主键排列。原表编号和本地 ID 不同，编号有关的并列结果仍可能不同。

## 对应原版调用链

下表原文件均位于 [source/july](../../../src/PEK_202407_12_portable/source/july/)。项目读库、路网转换和事务在 [pek.py](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/inference/pek.py)、[适配器](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/inference/adapter.py)及仓储，算法在 [pek_legacy/inference](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/inference/)。

| 环节 | 原版依据 | 实现及检查点 |
|---|---|---|
| 上游复核 | `finish.py:54–78,130–152`、`towrun.py:72–92`、`flight15.py:86–102`、`make_trunk.py:54–74` | 优先复用 C2 窗口和复核原因。失败匹配等未进入 C2 评估的记录在内存复用分月补时。端点冲突与仅参考路线分别处理。 |
| 轨迹 | `towrawcheck.get`、`getwin2.py:6–57`、`newcompare.py:10–36` | 含软删原始观测，速度换算为 km/h。滑行窗内按原条件选择连续点，供体再限匹配窗，目标保留恒定非零高度回退。离港反向，25 米抽稀并处理末点。 |
| 风险 | `agent_tow.profile`、`agent_tow_gate.py:2–31`、`agent_tow_finish.py:3–15`、`decide.status` | 保留过站对侧、停稳证据、时窗外移动、机坪局部、共轨、时差与端点冲突的原判定顺序。模型来源本身不触发降级。 |
| 比较与投票 | `route_dist.c:4–40`、`newfit.fit` | 原动态库依赖本机编译和文件数组。用 NumPy 按相同顺序交错比较点和线段投影，复现双向距离、覆盖、跨度和回退距离。主段加权投票后再选完整路径和供体，保留原次优差。 |
| 回退 | `splice_ext.py:15–21,35–72`、`nearap.py:5–41`、`poolfit.py:2–45`、`decide.py:5–110` | 依次处理同机跑、接点拼接、邻位、去机位端约 335 米后的主段复核、频次及未补原因。沿用原等级、分歧否决及完整路径条件。 |
| 结果 | `newout.py:23–55`、[数据库形状约束](../../../sql/schema/create_core_tables.sql#L540) | 主段复核新增独立 `stem_recheck`，只允许低置信度且无完整路径和连接段。明细记录原方法、供体、分数、标记和原因。离线版本为 `pek-july-c3`，不继承旧版本发布授权。 |

## 回归与限制

一次性只读核对使用原包 `july/sheetAll.json`、`flight_evidence.json` 和原始候选 CSV，还原 C2 次轮、原编号、分解与拼接。以冻结的 `windows.json`、`agent_tow.json`、`rscore.json`、`near_ap.json`、`poolfit.json` 为决策输入，按原顺序输出全部 9,136 行。包含供体、主段、完整路径、连接段、等级、原因及提示的 `newresults.json` 与 [原包校验表](../../../src/PEK_202407_12_portable/july_sha256.json) 一致。

```text
196ac07e3356f12c23314fc2bd1b103ddf744d2881d1c96a703bfc63f2a3961a
```

同机跑 2,327，拼接 75，邻位 108，主段复核 32，频次 51，共补 2,593，未补 6,543。原包缺完整原始观测，哈希核对未覆盖从原始观测到窗口、风险、距离及投票的生成，也不能据此推算业务库补全率。[固定回归](../../../tests/test_pek_c3.py)单独覆盖距离边界、并列、供体切换、风险及回退，临时 PostgreSQL 覆盖 C2 建库到 C3 预览和写入、仅使用软删观测、跨月供体、过站候选和未匹配计数。正式代码和常规测试不读取原包。

## E1 和后续验证

评估入口（原 `scripts/evaluate_route_inferences.py`，现已迁入 [evaluation.py](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/inference/evaluation.py) / `adsb surface evaluate`）按用户确认保留项目过站分组随机切分和抽稀、中段缺口、机位端缺失、跑道端缺失四种场景。原版 `newcompare.py` 的 7 月 25 日切分不适用于本次评估。沿用评估样本选择，覆盖率不足或未知不能作为高覆盖留出真值，此条件不影响生产目标。C2 准入集本身只含独立轨迹。

训练侧单独构建主段、连接段、实测供体、频次、分月中位数和时刻先验。留出时按时间戳遮蔽原始点，调用 C1 观测、短时外推和先验阶段，再用训练侧补时。查询不传入原物理路径、完整时刻或 C2 复核结果。实验仍以 C2 入选和已有训练航班时刻为前提，没有在折内重训全部 C1 模型。隔离测试只验证流程和分区，正式覆盖率及准确率待 C4 前评估。

部署前需应用新版 SQL 约束并按依赖重建 C1、C2。C3 正式留出评估、全量耗时与内存、候选展示和发布均需另行验收。本轮没有执行这些操作。
