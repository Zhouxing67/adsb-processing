# taxi-prediction

独立的机场滑行时间预测研究项目。Phase 3 提供进港任务、离线审计、样本划分、模型比较和实验复跑。后续计划见 [Phase 3 设计](../../docs/research/phase-3-taxi-prediction.md)。

## 独立运行

在本目录用 Python 3.13 和本项目锁文件创建环境。仅需仓库内的公共包与已发布的快照，不读取根应用配置或连接数据库。

```powershell
uv sync --locked
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check src tests
.venv\Scripts\ty.exe check
$id = 'ZBAA-20261231T220654Z-8fda92afcb25'
.venv\Scripts\taxi.exe audit "../../outputs/research/datasets/ZBAA/$id"
```

命令接受具体快照目录，先执行公共库完整校验，再向标准输出写入 JSON。正常返回 0，已发布的非空时长与端点差不一致时返回 1 并给出示例键。快照校验或参数错误返回 2。时长缺失单独计数，包括两端存在但上游撤销时长的情况。审计不会重建标签或修改快照。

## Python 接口

```python
from taxi_prediction import load_taxi_in
from taxi_prediction.audit import audit_taxi_in

task = load_taxi_in("../../outputs/research/datasets/ZBAA/ZBAA-20261231T220654Z-8fda92afcb25")
attributes = task.columns(["original_runway", "original_stand", "aircraft_type"])
targets = task.targets
events = task.evidence
report = audit_taxi_in(task)
```

- `task.dataset_id` 和 `task.metadata` 保留快照身份、校验值、机场时区和发布警告。
- `task.flights` 与 `task.targets` 以 `flight_key` 为唯一索引。初始 OD 与可恢复标记分别保留，不回填事后值。属性表尚未经过预测时点可用性判定。
- `prediction_at`、`target_end_at` 和 `target_s` 分别取 ALDT、AIBT 和已发布的滑入秒数。时间为 UTC。起止来源、置信度、质量和计算时间随目标保存。计算时间不能代替历史标签可用时间。
- `task.evidence` 以 `(flight_key, event)` 索引两端事件，保留证据存在标记、方法、区间和原因。公开表返回副本，原因列表转成不可变元组。
- 任务只限定进港方向。缺失、外推、模型补全和低置信度记录都保留。样本划分独立执行。

## 正式快照核对

上述版本共有 120,241 个进港键，240,482 条 ALDT/AIBT 事件。缺失 ALDT 21 条、AIBT 22 条、滑入标签 22 条。120,219 条已发布时长与端点差全部一致。按机场当地 ALDT 统计有 45 条落在 2025 年 1 月。这些是该版本的核对值，不作为其他数据集的准入条件。

## P3.3 时间划分与默认样本

在上述审计命令末尾增加 `--split zbaa-2024`，JSON 的 `populations` 部分会列出各时间段、排除原因、入选数量和总权重。省略该参数时仅审计任务。

```python
from taxi_prediction import ZBAA_2024, AllAvailableSampler, build_populations

populations = build_populations(task, ZBAA_2024)
assignments = populations.assignments
candidates = populations.training
decisions = AllAvailableSampler().select(candidates).table
validation = populations.evaluation("validation")
test = populations.evaluation("test")
```

上述各表按 `flight_key` 对齐。归属表覆盖全部进港航班，`eligible` 表示满足对应阶段的基本条件，选择器只接收训练候选。评价表含参考标签，仅供评价使用。自定义时间段可向 `TimeSplit` 传入训练起日、验证起日、测试起日和测试结束日四个严格递增的当地日期。

[默认规则和快照核对值](../../docs/research/phase-3-taxi-prediction.md)采用 AIBT 近似标签可用时间。首版保留模型补全标签，仅用于验证流程。

## P3.4 与 P3.5 静态实验框架

[端到端测试](tests/test_experiment.py)提供可运行的示例，覆盖替换选择器、零特征模型、按键对齐、失败隔离和结果复跑。运行时无需正式数据集。

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_experiment.py
```

### 调用约定

1. `ExperimentSpec.from_toml(path)` 或 `ExperimentSpec.from_dict(settings)` 读取相同的[配置结构](../../docs/research/phase-3-taxi-prediction.md)。Run 的方法配置整块替换默认值。共同任务、信息假设、评价规则和时间段不能在 Run 中覆盖。
2. 创建 `Registry`，用稳定名称注册工厂，如 `registry.models["my_model"] = MyModel`。工厂用显式具名参数声明配置，自行校验参数取值。声明 `seed` 时自动获得 Run 的种子。每个 Run 分别创建实例。
3. 调用 `ExperimentRunner(registry).run(spec, dataset_path, output_root)`，后两个参数为 Path 对象。返回新实验目录。配置和快照检查失败直接报错。运行中单个方法失败则记录异常并继续，调用方应检查 `experiment.json` 的 completed、partial 或 failed 状态。
4. 默认只评价验证集。方案冻结后显式传入 `include_test=True` 才额外评价测试集。静态策略只拟合一次。重新执行会生成新目录。

### 方法接口

- 选择器收到训练候选，按航班键返回选择决策。未选择行保留原因。
- 特征方法声明 `columns`，当前可请求 prediction_at、original_runway、original_stand 和 aircraft_type。静态策略在入选行调用 fit，再分阶段调用 transform。FeatureMatrix 的表以 flight_key 为索引，允许缺值但禁止丢行、重名列或更改预测阶段的列顺序和类型。
- 模型声明 `supports_weights` 和 `supports_missing`。fit 接收 TrainingInput，predict 接收不含目标与权重的 PredictionInput。返回 Predictions，包含 prediction_s、status、reason。状态为 predicted、fallback 或 unpredicted。未预测行需保留空预测值和原因。
- 每个评价指标接收成功配对的误差序列，单位为秒，方向为预测减参考值。内置 mae、rmse 和 bias。框架始终记录请求数、配对数、回退数和覆盖率。零配对时误差指标为 null。

单个 Run 的 config.json 可交给 from_dict 发起新实验。复现原实验请使用下文的 replay 入口。summary.json 只收录成功 Run。

## P3.6 运行 M0

在本目录执行以下命令。输出根目录下会创建一个独立的实验目录，命令返回其路径、状态及指标。配置错误返回 2，存在失败 Run 返回 1，全部完成返回 0。

```powershell
.venv\Scripts\taxi.exe experiment run configs/experiments/zbaa_taxi_in_m0.toml `
    --dataset ../../outputs/research/datasets/ZBAA/ZBAA-20261231T220654Z-8fda92afcb25 `
    --output ../../outputs/research/experiments/taxi-prediction
```

`global_median` 只接受等于 1 的权重，对全部入选训练标签取中位数，向每个请求返回同一秒数。配置没有特征列。默认只运行验证集，冻结最终对照方案后才考虑 `--include-test`。参见[首次验收](../../docs/research/acceptance-m0.md)与[公共结果读取](../../packages/research-data/README.md)。

## P3.7、P3.8 三模型对照

在本项目目录先执行 `uv sync --locked` 安装独立环境中的 LightGBM。使用同一数据集和 [三模型配置](configs/experiments/zbaa_taxi_in_baseline.toml)。

```powershell
$baseline = "configs/experiments/zbaa_taxi_in_baseline.toml"
$snapshot = "../../outputs/research/datasets/ZBAA/ZBAA-20261231T220654Z-8fda92afcb25"
$results = "../../outputs/research/experiments/taxi-prediction"
.venv\Scripts\taxi.exe experiment run $baseline --dataset $snapshot --output $results
.venv\Scripts\taxi.exe experiment run $baseline --dataset $snapshot --output $results --include-test
```

首条命令仅验证。第二条用于复跑已冻结的测试方案，每次执行产生独立目录。任务内时间仍为 UTC，静态策略传给特征方法的 prediction_at 已转换为快照机场当地时间。M1 区分 missing_od 和 unseen_od，均回退全局训练中位数。M2 用训练期类别字典处理跑道、机位和机型。见[实验报告](../../docs/research/acceptance-baselines.md)。

## 复跑已发布实验

在上节的环境与路径下，按原实验的完整定义执行。测试期必须再次显式开启。验证期实验不允许在复跑时扩大范围。

```powershell
$original = "$results/e52b7fa95a3341e78455af846b02aa7e"
.venv\Scripts\taxi.exe experiment replay $original --dataset $snapshot --output $results --include-test
```

Python 入口为 `ExperimentRunner(Registry()).replay(original, dataset, output, include_test=True)`，路径参数使用 Path。先核对原实验配置、结果和评价范围，再对比整个快照清单，包括两张表的校验值。复跑生成独立目录并记录 replay_of。代码和依赖来自当前环境，比较结果时应一并检查源码摘要和包版本。

## 运行前检查和策略边界

- run 和 replay 均在创建输出目录前核对全体进港非空 taxi_in_s 与 AIBT − ALDT。一处不符便中止整次实验，报告总数和前十个航班键。撤销或缺失的空标签继续保留。audit 仍返回明细统计。
- 模型通过 required_columns 或 requires_features 声明要求。固定特征声明 output_columns 时，注册表在读取快照前检查组合。动态列在拟合模型前复核。允许部分已选样本权重为零，至少一项必须为正。
- 策略的 execute 接收训练候选、获准属性、分阶段请求键和方法实例，返回 StrategyOutput。框架独立保管参考值，核对阶段与航班键并评分。未预测的请求必须返回 unpredicted 和原因。此接口限制框架提供的数据，运行自定义 Python 代码仍需信任其实现。
