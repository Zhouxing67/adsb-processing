# C2 参考库准入、分解与验证

> 历史档案。下文记录当时的流程、证据和限制。现行规则见[领域架构](../domain-architecture.md)，操作方式见[地面业务指南](../../guides/quickstart_surface.md)。

基于[纠偏前快照](../data-baseline.md#pre-correction)和 [C1](phase-c1.md) 的本地提交 `8657166`。只验证了固定样本、临时测试库和 PEK 七月冻结输入，未更新业务库、发布或执行 C3 推断。现有工作台的 8.57% 仍为旧口径。

## 入口与执行范围

沿用原 `scripts/build_reference_library.py`（现已收口为 `adsb surface reference`）和 [build_references](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/reference/build.py)。北京首都走 `pek-july-route15`，其他机场保留原流程。默认只读，显式写入才替换参考结果。构建依赖[核心表](../../../sql/schema/create_core_tables.sql)中的路径绑定与构建状态。机坪默认读取项目 `data/airports/ZBAA/aip_2026_12/stand_apron.csv`，可通过 `--stand-aprons` 指定。默认 80% 且不限制尾段，修改原有 CLI 参数属于自定义实验。

原包以七月建库，后续月份推断。按用户确认，本地首都机场各月采用七月常规分支，补时按北京时间报送自然月分池，参考库按当前图合并。原版文件以下相对 `src/PEK_202407_12_portable/`。算法在 [pek_legacy/reference](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/)，[适配器](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/reference/adapter.py) 转换时刻、点和路径，[目录](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/reference/catalog.py) 负责匹配与项目发布条件。未引入便携包运行依赖。

## R1、R2 两轮筛选

| 源码 | 项目处理 |
|---|---|
| `source/july/combine.py:94–155`、`finish.py:131–138` | 同架次成功匹配，比较机位和跑道。高优先级标签缺失时可在内存采用匹配端点，已知标签不一致不能覆盖。使用当前有效的 C1、共轨和冲突证据。 |
| `source/july/finish.py:54–78,110–116` | [补时](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/windows.py)先从整月有效非共轨时刻建立固定分组，包括匹配失败和无匹配记录者。跑道区间 10–240 秒，方向跑道、方向两级，各至少 20 班。轮挡与边界间隔严格大于 50 且小于 4000 秒，依次按方向跑道机位、方向跑道机坪、方向跑道、方向取至少 15 班。中位数按原版取整。新估计不回流训练。过站倒挂或相等撤销新估轮挡。 |
| `source/july/towrawcheck.py:4–27`、`rawcheck.py:14`、`towbase.py:25–33` | 首都机场读取含软删的原始点，节转 km/h。原版经纬范围，高度为 0，速度 0–110，方向化报送偏移从 −30 秒至不足 36 小时。先按时间、坐标、速度去重排序，再截到匹配起止。 |
| `source/july/towrun.py:4–9,41–80`、`bound_funcs.py:4–8`、`towprepare.py:19–22` | [首轮](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/admission.py)用匹配时段检查机坪局部活动、轮挡外移动和异位长停。滑行窗口内至少 5 点、4 个位置。按原顺序检查分歧和端点。按同位、其他双端、覆盖或间隔未达标、端点观测不足、无机位坐标分出可复核五类。覆盖 80%、间断 500 米、点间隔 90 秒用于分层。 |
| `extras/freeze_july.py:29–36`、`july/route15.py:3–19` | [次轮](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/review.py)按原顺序记录起降偏移、时长异常、多次越界、近远冲突、机位和跑道端偏离、跳变、移动不足、时长与路程不符。跳变和移动范围只用裁剪后滑行点。机位距离缺失时跳过该项。 |

### 已确认的映射与限制

- `trajectory` 与 `od_bounded` 共用两轮规则。取消 OD 额外端点门槛，以及仅凭拖拽、六时刻等级、模型来源、低覆盖或大缺口作出的拒绝。覆盖或缺口缺失单列，继续复核。原版定时轴线、轨迹和其他来源分歧按现有字段映射，未假设缺失历史资料存在冲突。
- 使用项目机位端点及 PEK 原版三条轴线。当前没有原始轮挡表、完整近远属性及历史复核表。保留 C1 现有时刻，用可核实的实际越界区间和轨迹轮挡训练补时，校正越界保留区间即可参与。样本不足记录缺失。补时仅供本次参考筛选，不写回航班、配对或 C1 时刻。
- 原版 `tracks.py:21–24` 在 V5 已缺边界或轮挡时无专用轨迹点，不能套用普通原始点来抬高补时时长。缺少跨月特殊点集、历史时刻撤销后的专用点集和原表个案，未复现其移动点下界或人工修订。使用 C1 的同机配对，未扩大共轨恢复范围。
- `metrics.pek_admitted` 表示有效输入上的原版复核结果。项目发布另查阶段、同图路径绑定、候选或已通过及异常检查通过，原因写入 `publication_reasons`。早期无效输入如过期、共轨、无匹配不会作为已完成复核的样本。最终 `admitted` 用于参考频次。拒因允许并存，不能相加推算拒绝航班数。
- 补时供体不限于匹配表。[时刻池](../../../projects/adsb-processing/src/adsb_processing/flight/reference_quality.py)从有效的单航班记录取数。预筛和六时刻写入会将同机场各图的参考构建标记为待重算。

## R3、R4 路径分解

- `source/july/finish.py:27–30,158–164`、`july/flight15.py:86–104`。用户确认优先复用项目机坪表，其次保留 W、M、N 前缀规则，仍未知者逐机位独立。原版 `make_trunk.apr` 仅用于显示编号，分组用完整机坪名称。保留项目 ID，按报送时刻、航班号、主键确定成功路径首次出现顺序，未加入原包预先推断的行。
- `july/branch.py:9–47`、`make_trunk.py:7–46`。[分组函数](../../../projects/adsb-processing/src/adsb_processing/pek_legacy/reference/branch.py)按方向、跑道、机坪独立处理，离港反向对齐。最长优先，同长度按首次出现，取向上取整的 80% 前缀，至少两个机位才能共享，最终取最长公共前缀。项目保留平行边键，复用 Path 切片并还原检查。Link 按方向、机坪、机位和有向边跨跑道去重。多跑道共用时 Link 的跑道字段记为 `*`，各自真实跑道保留在主段和完整路径上。
- 成功匹配直接提供正式路径 ID，C2 读取同图绑定，不创建路径或改写匹配。历史归档中 280 条 Exact 共 292 班没有可用路径 ID，故项目发布数不能直接与旧包比较。

## 验证

独立读取 `july/sheetAll.json`、`july/flight_evidence.json` 与 `inputs/root/含路径.csv`，沿用原路径编号、原机坪和冻结首轮结果，对 25,708 个次轮输入运行移植实现。通过 25,372 班，拒绝 336 班。按原版顺序和字段还原导出，以下五项 SHA-256 均与 `july_sha256.json` 一致。

| 文件 | 核对范围 |
|---|---|
| routes15.json | 每班次轮拒因及顺序 |
| sortNode.json | 9,139 条路径的索引、频次、长度和节点 |
| trExact.json | 每条完整路径的 Stem、Link 和成员关系 |
| trStem.json | 4,246 条主段及其成员、频次 |
| trLink.json | 3,196 条连接段，合计 21,538 班 |

这项比对从冻结首轮之后开始。原包未提供同一批完整原始轨迹，首轮和补时使用[固定分支与事务测试](../../../tests/test_pek_c2.py)，不能推断本地实际准入率。

本轮在独立临时 PostgreSQL 和本地固定样本中运行 10 个文件，118 项通过。Ruff 检查通过。类型检查沿用 C1 的本机缓存补足可选依赖。

## 正式路径绑定与发布

原版 `source/july/finish.py:158–164` 按方向和节点序列编号，`source/july/flight15.py:86–102` 允许目录中的路径 ID 留空或由同一路径补充，出现不同绑定则断言失败。原项目曾在 C2 内按完整有向边序列查找唯一旧 ID，以兼容手动导入。

用户已确认由匹配自动入库，旧匹配可清除重算。[数据库约束](../../../sql/schema/create_core_tables.sql)要求成功匹配绑定路径，因此移除 C2 的历史补绑和待导入计数。旧库须先重建匹配与路径。保留按报送时刻、航班号、主键确定的首次出现顺序。

[目录适配](../../../projects/adsb-processing/src/adsb_processing/surface_enrichment/reference/catalog.py)单独记录 PEK 准入和项目发布条件。缺少同图路径或端点不符仍报 `route_unbound`。候选或已通过且异常检查通过才可发布，未通过的路径记为 `route_not_passed`。见[构建回归](../../../tests/test_pek_c2.py)。

## 停点检索

`source/july/towrawcheck.py:4–26` 按机位表为停点查找最近机位和距离差，`rawcheck.py:14` 给出经纬度换算系数。`towrun.py:51–53` 检查异位长停，`route15.py:3–19` 继续复核允许的样本层级。C3 的 `agent_tow.py:28–38` 使用同一机位检索规则，但短停时长和距离门槛独立保留。

每次 C2 建库和每个 C3 供体库各自保存机位坐标和索引。沿用原项目的 KDTree 计算顺序及两近邻查询，本轮未调整舍入、等距处理或准入阈值。固定样本交替检查两个机位表下的异位长停拒绝原因。
