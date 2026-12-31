# 六时刻与计算规则

六时刻记录飞机从落地到停靠机位，再从机位出发到起飞的六个关键节点。进港和离港航班各对应三个时刻。同一架飞机在同一机场的进港与后续离港配对后，就能串起一次完整的过站过程。

| 方向 | 时刻 | 业务含义 |
|---|---|---|
| 进港 | 落地（ALDT） | 飞机接地 |
| 进港 | 脱离跑道 | 飞机驶出跑道，进入滑行道 |
| 进港 | 上轮挡（AIBT） | 飞机在机位停稳并上轮挡 |
| 离港 | 撤轮挡（AOBT） | 飞机撤除轮挡，准备离开机位 |
| 离港 | 进入跑道 | 飞机从滑行道驶入起飞跑道 |
| 离港 | 起飞（ATOT） | 飞机离地 |

进港滑行窗口从脱离跑道到上轮挡，离港从撤轮挡到进入跑道。分析跑道占用、滑行和过站时长时，区分直接观测、推算和缺失。ADS-B 只能通过机位附近的停稳与移动估计轮挡时刻，无法观测实际轮挡操作。

## 输入与证据

- [航班读取](../../projects/adsb-processing/src/adsb_processing/flight/timing/reader.py)以进港 `actual_arr`、离港 `actual_dep` 为报送起降时间。默认允许报送回退，`--no-provider` 只关闭该回退，报送时间仍用于定位窗口和计算特征。报送不能充当轮挡观测。
- 观测按 UTC 时间和观测 ID 排序。轮挡仅使用合格的未删地面点。跑道事件和高程校准分别使用自己的速度门槛，详见[点集与坐标契约](domain-architecture.md#layer-zero)。共轨成员隔离，无点但未隔离的航班仍可参与估算。
- [批处理](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/batch.py)在同一快照准备证据、协调配对和写入。[时刻适配器](../../projects/adsb-processing/src/adsb_processing/surface_enrichment/timing/prediction.py)按 `flight_pk` 传递候选。单班规则不查询数据库、不触发训练。

## 五阶段计算

按 [PHASE_PLAN](../../projects/adsb-processing/src/adsb_processing/flight/timing/rules.py) 的阶段顺序推进。每个阶段内从左到右执行，后续规则读取刚采用的值。只在启用 `--models` 时运行校准和模型阶段。

| 阶段 | Wheel 起降 | Edge 跑道进出 | Block 轮挡 |
|---|---|---|---|
| `OBSERVE` | [起降物理拟合](../../projects/adsb-processing/src/adsb_processing/flight/timing/wheel.py) | [几何越界](../../projects/adsb-processing/src/adsb_processing/flight/timing/runway_edge.py) | [端点停稳识别](../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/proxies.py) |
| `EXTRAPOLATE` | — | — | 短程外推 |
| `CALIBRATE` | — | 在原观测区间内校正越界时间 | — |
| `MODEL` | 稀疏点修正、边界反推或报送回退 | 占用时长分位数补全 | 采用已筛选的轮挡候选 |
| `PRIOR` | 统计占用时长反推或报送回退 | 历史占用时长中位数 | — |

外推后先检查双方轮挡交叠，再学习统计先验。启用模型时，先校正跑道边界，再做批量预测，随后复核轮挡。模型按方向训练，按北京时间自然日分折。短程外推使用独立的验证门槛。最终补全结果不回流到本批训练标签。

### 取值与回退

- **起降**。保护已有轨迹解，缺失时优先尝试合格的稀疏修正。允许报送时，用原报送判断整分钟，用校正时间计算与边界的间隔。非整分钟且进港间隔在 23–97 秒、离港在 40–215 秒内（含端点）时优先报送。否则有足够证据时可从边界反推。训练折基线和统计先验分别记录。
- **跑道边界**。起降可用时才按占用时长补边界。多次穿越或上下界冲突保留诊断，不一律否决时长候选。观测校正保留原区间。各阶段只向前执行一次，不反复用新边界推回起降。
- **轮挡**。区分直接停稳证据、外推和时长模型。位置跳变可停用端点下界，基础时长仍可能可用。模型合并与冲突恢复见[合并规则](../../projects/adsb-processing/src/adsb_processing/pek_legacy/timing/merge.py)。统计先验阶段不再补轮挡。

## 时序与过站

[组装](../../projects/adsb-processing/src/adsb_processing/flight/timing/assembly.py)保留原始事件，倒挂时不交换时间。过站复核可撤销冲突的模型轮挡值。写入前，除全空隔离共轨行外，起降与边界必须具备，轮挡允许缺失。已知事件严格满足进港 ALDT < 脱离 < AIBT、离港 AOBT < 进入 < ATOT。两端轮挡齐全时还要求 AIBT < AOBT，违反时阻断写入。

预筛重建配对，时刻写入刷新已有配对。仅重算一侧也会沿新旧配对扩展写入范围。拖拽终判、过期与回滚规则见[领域架构](domain-architecture.md)。历史来源和适用限制见 [C1 档案](archive/phase-c1.md)。

## 追踪与扩展

在项目根目录运行以下命令，将示例主键 12345 换成实际 `flight_pk`。可重复指定 `--flight-pk`。不加 `--write` 时只预览。

```powershell
.venv\Scripts\adsb.exe surface timing --include-fast --models --flight-pk 12345 --trace
```

`--trace` 必须与 `--flight-pk` 一起使用。输出 JSON 的 `traces` 按主键分组，仅记录显式指定的航班。每条记录包含阶段、事件、规则、结果、原因、采用前后 UTC 时间及执行后方法。`accept` 表示采用，`refine` 表示校正，`skip` 表示跳过，`miss` 表示未得到有效时间，`reject` 表示拒绝候选，`withdraw` 和 `flag` 分别表示过站撤销和风险标记。禁用模型时不会出现校正和模型阶段。追踪只解释项目层决策，不展开模型内部训练细节。

默认关闭追踪，不改变原 JSON 字段。Python 调用可向 `surface_batch` 传入 `traces={12345: []}`，函数向指定列表追加记录。即使联动写回过站对侧，也不会自动追踪对侧。追踪不入库，不缩小全机场训练样本范围。

[执行器](../../projects/adsb-processing/src/adsb_processing/flight/timing/pipeline.py)区分无候选、拒绝、采用及校正。新增单班规则时，在 [rules.py](../../projects/adsb-processing/src/adsb_processing/flight/timing/rules.py) 声明计算函数、准入条件和优先级。需要批量训练时，在外层生成候选，说明所用证据来自哪个阶段。验证取值、来源、原因、时序及追踪开关前后的一致性，参见[管道测试](../../tests/test_timing_pipeline.py)。
