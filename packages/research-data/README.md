# research-data

机场场面研究数据契约与本地快照读写。Python 3.13+，依赖 PyArrow 25，Windows 自动安装 tzdata 供 UTC 时间转换。包版本 0.1.0，数据契约版本 1.0.0。

在仓库根目录，通过现有虚拟环境运行 `.venv\Scripts\python.exe -m pytest -q packages/research-data/tests`。独立项目可用 `uv pip install ./packages/research-data` 安装。

```python
from research_data import FLIGHTS_SCHEMA, TIMING_EVENTS_SCHEMA, flight_key

key = flight_key("ZBAA", "arrival", "001:07")
assert key == "ZBAA:arrival:001%3A07"
print(FLIGHTS_SCHEMA.field("taxi_in_s"))
print(TIMING_EVENTS_SCHEMA.field("event_at"))
```

## 读取与发布

```python
from research_data import open_dataset

dataset = open_dataset("snapshots/ZBAA/v1")
print(dataset.metadata["dataset_id"])
dataset.validate()
flights = dataset.flights(columns=["flight_key", "movement", "taxi_in_s"])
events = dataset.evidence().timing_events(columns=["flight_key", "event", "source"])
```

打开时只解析 Manifest，接受兼容的 1.x.y 版本。表按需读取为 Arrow Table，省略 columns 返回全部列，缺列或重复请求会报错。metadata 返回副本。完整校验会扫描两张表，核对文件大小、SHA-256、行数、类型、非空约束、航班键、方向、每班三个事件和宽表摘要。事件与航班按键对齐，无需相同顺序。

发布方按 [DatasetInfo](src/research_data/manifest.py) 提供数据集描述，按两份 Schema 构造 Arrow 表。调用示例中的 info、flight_table、event_table 由发布方传入。完整的模拟输入见[往返测试](tests/test_dataset.py)。

```python
from research_data import write_dataset

dataset = write_dataset(
    "snapshots/ZBAA/v1", info=info, flights=flight_table, timing_events=event_table
)
```

目标目录必须尚未创建。写入器在同级临时目录生成 Zstandard 压缩的 Parquet 和 UTF-8 Manifest，自动填入契约版本及文件清单。落盘回读校验通过后才重命名发布。契约错误抛出 `DatasetError`，目标已存在抛出 `FileExistsError`。文件系统错误与底层 Arrow 解析错误可直接传递给调用者。

当前写入与完整校验使用内存表。校验只核对快照内部的一致性，无法判断相对业务库是否漏班，也不会根据业务质量筛选数据。源快照核对、时长公式复核及质量统计由发布方负责。

## 通用规则

- 打开时验证 IANA 时区。完整校验时，按发布图和航班源时间分别重算两个一致性标记。版本不同应为 false，无法判断应为 null。只拒绝标记与事实矛盾的记录。
- [标准统计项](src/research_data/quality.py)由发布方和校验器共用。逐项核对 Manifest 已声明的标准计数，包括方向、事件来源和缺失证据。兼容未声明的可选统计及自定义扩展项。

- 每个数据集对应一个机场的一次不可变发布。保留该机场全部航班，包括无有效轨迹、共轨、缺时刻和模型补全。质量信息不决定训练准入。
- `flight_key` 以冒号连接四位大写 ICAO 码、方向和原始业务 ID。仅最后一段按 UTF-8 逐字节百分号编码，保留字母数字和 `-._~`，不裁空格、不转大小写。键不含数据库代理键、图或数据版本。跨版本比对依赖来源 ID 稳定。定位一条发布记录使用 `dataset_id + flight_key`。
- 两表均按 Schema 提供全部列。下表的 ! 表示非空，其余允许 null。绝对时间为微秒精度 UTC，时长为 float64 秒，计数为 int64，标记为 bool，原因列表为有序的非空字符串元素列表，其他值为字符串。null 表示没有值，空列表表示已记录且无原因。
- 小版本可增加可空列。读取旧版本时，未提供的列和已提供但值为空的列需区分。删除必需字段、改变含义、键规则、类型或单位须升级主版本。正式实验应固定输入版本和列清单。
- 事件时间、计算时间和修订时间都不能直接证明信息在预测时点已可用。不得由标签非空推断其为独立观测真值。

## flights.parquet

每架次一行，以 `flight_key` 唯一。花括号表示按候选名展开。

| 字段 | 含义 |
|---|---|
| `flight_key` !、`airport` !、`movement` !、`flight_id` ! | 公共键、ICAO、arrival 或 departure、原始业务 ID |
| `source_month`、`flight_number`、`registration`、`aircraft_type` | 来源月份、航班号、注册号、机型。来源月份不代替事件日期 |
| `origin_name`、`destination_name` | 始发和目的机场名称 |
| `scheduled_{arrival,departure}_at` | 计划到达和起飞时间 |
| `reported_{arrival,departure}_at` | 报送到达和起飞时间，不能当作轮挡观测 |
| `observation_count` !、`effective_observation_count` ! | 原始和有效观测点数，不推断点的删除原因 |
| `track_start_at`、`track_end_at` | 源航班记录中的轨迹起止时间 |
| `track_role` | 预筛角色 single、primary、secondary、unresolved |
| `screening_graph_id`、`screening_source_updated_at`、`screening_computed_at` | 预筛所用图、源版本时间和计算时间 |
| `source_updated_at` ! | 航班源记录更新时间 |
| `timing_graph_id`、`timing_source_updated_at`、`timing_computed_at` | 时刻计算所用图、源版本时间和计算时间 |
| `timing_graph_matches`、`timing_source_matches` | 所用图与发布图、所用源版本与当前源版本是否相同。无法判断为 null |
| `timing_stand`、`timing_runway` | 时刻计算实际使用的机位和跑道 |
| `timing_reasons`、`includes_deleted_fast` | 航班级时刻原因列表、是否包含已软删高速点证据 |
| `uses_post_hoc_track`、`uses_paired_turnaround` | 上游记录的事后信息及过站配对标记，保留原值 |
| `sample_tier`、`block_source_tier` | 上游样本等级和轮挡来源等级。显式 missing 与未计算的 null 分开 |

### 跑道和机位

旧版建议被拒绝或明确标为未写入时，初始值沿用当前值和冲突状态。已写入记录从 previous_value 恢复，保留明确的空值。未能判明是否写入且没有初始值的记录保留未知。

下表 X 分别为 `runway` 和 `stand`。保留前导零。

| 字段 | 含义 |
|---|---|
| X、`X_conflict` ! | 当前值及当前冲突标记 |
| `original_X`、`original_X_known` ! | 初始值及能否确认。已知初始为空时为 null、true，无法恢复时为 null、false。无修订且基线可确认时沿用当前值 |
| `original_X_conflict` | 初始冲突标记，无法判断为 null |
| `X_revision_source`、`X_revised_at` | 最近一次可追溯的修订来源（如 manual、backfill）和时间 |

### 事件及持续时间

进港事件依次为 `aldt` 落地、`runway_exit` 脱离跑道、`aibt` 上轮挡。离港事件依次为 `aobt` 撤轮挡、`runway_entry` 进入跑道、`atot` 起飞。每个事件 E 含时间列 E 和摘要列 `E_source`、`E_confidence`，分别与证据表的 event_at、source、confidence 一致。不适用方向的列为 null。

| 时长 | 进港 | 离港 |
|---|---|---|
| `taxi_in_s` | aibt − aldt | 不适用 |
| `taxi_out_s` | 不适用 | atot − aobt |
| `surface_taxi_s` | aibt − runway_exit | runway_entry − aobt |
| `runway_occupancy_s` | runway_exit − aldt | atot − runway_entry |

保留上游时长，公式用于核对。缺失不填零。

## timing_events.parquet

每架次按方向保留三个事件，包含时间缺失和未计算的事件。主键为 `(flight_key, event)`。

| 字段 | 含义 |
|---|---|
| `flight_key` !、`event` ! | 关联航班与上述事件名 |
| `event_at` | 最终事件时间 |
| `evidence_present` ! | 是否存在该事件的证据对象。显式记录 missing 时为 true，即使时间为空 |
| `source`、`method` | 来源和具体方法原值，如 model_estimated 和 duration_model |
| `confidence` | 上游置信等级 high、medium、low，不能直接解释为概率 |
| `lower_at`、`upper_at` | 已记录的事件时间下界和上界，不假定为统计置信区间 |
| `reasons` | 事件级原因列表。不存在证据对象时，来源、方法、等级、界限和原因均为 null |

## manifest.json

[Manifest 类型](src/research_data/manifest.py)定义 JSON 键和可空性，所有键必需。时间字符串用 ISO 8601 UTC，文件路径相对于版本目录。

| 字段 | 含义 |
|---|---|
| `contract`、`schema_version`、`dataset_id`、`created_at` | airport-surface、契约版本、唯一发布标识、生成时间 |
| `airport` | ICAO、名称、IANA 时区、发布图 ID |
| `producer` | 导出器名称、版本、提交与工作区状态，历史算法版本不能由导出器版本推断 |
| `source` | 快照时间、全机场范围、导入批次（月、源文件名、导入时间），批次不可追溯时为 null |
| `surface_build` | 发布图对应的参考和推断算法、过期状态及原因、推断发布状态。没有构建记录时为 null |
| `tables` | flights 和 timing_events 各自的文件名、行数、字节数、文件 SHA-256 小写十六进制摘要 |
| `quality_summary`、`warnings` | 质量计数字典和警告列表，不承载训练决策 |

## 实验结果离线回读

结果契约 1.0.0 的入口为实验目录，独立于数据集契约版本。只需安装本包及其依赖，读取过程不会导入模型或训练项目。

```python
from research_data import open_experiment

experiment = open_experiment(path)
experiment.validate()  # 完整回读，可在验收或复跑前显式执行
print(experiment.metadata["snapshot"]["dataset_id"])
print(experiment.runs(), experiment.summary())
run = experiment.run("R001")
print(run.metadata["status"], run.config())
if run.metadata["status"] == "completed":
    samples = run.samples()
    predictions = run.predictions()
    print(run.metrics())
```

打开时核对版本、Run 身份、状态及成功汇总。按需读取配置与 Parquet 文件时核对 SHA-256，表返回 Arrow Table。失败 Run 的原因见 metadata，汇总中仅含成功 Run。samples 保留全部航班归属，selected 和 weight 对非候选行可以为空。predictions 每个请求键一行，error_s 为预测秒数减参考秒数。以快照 ID 和 flight_key 回查航班。文件一致性校验不代替对原始标签和实验规则的独立复算。

`validate()` 重新读取清单，核对每个 Run 与实验的配置、评价阶段、请求键、参考值、有符号误差、请求数、配对数、回退数及覆盖率。成功 Run 必须使用相同的评价总体。失败 Run 校验配置并保留失败原因，无需提供预测文件。校验仅依赖实验目录，源快照内容及模型指标的独立复算由调用方负责。
