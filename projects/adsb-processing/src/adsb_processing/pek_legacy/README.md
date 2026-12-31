# PEK 历史算法隔离包

这里仅维护实际采用的历史实现。便携包是离线参考材料，运行时不导入其模块，不读取其缓存或结果。项目自行实现的通用算法继续留在领域包。

## 六时刻

[批处理](../surface_enrichment/timing/batch.py)负责读取航班、投影、时刻决策和保存。[适配入口](../surface_enrichment/timing/prediction.py)接收项目的 [TimeFlight、GroundPoint、Proxy](../flight/timing/models.py) 和 [Estimates](../flight/timing/resolution.py)。模型以 `flight_pk` 关联，`predict_batch` 与 `review_blocks` 返回候选，由项目侧应用。批次间不复用训练状态。

| 模块 | 职责 |
|---|---|
| timing/proxies.py | 端点停稳判断、分桶与短时外推 |
| timing/batch.py | 构造临时特征、组织训练、合并预测 |
| timing/roll.py | 按有向跑道轴线提取滑跑段起止证据 |
| timing/edge.py | 校准跑道边界时刻 |
| timing/models.py | 时长、剩余滑行与跑道占用模型 |
| timing/validation.py | 预测筛选和单点修正 |
| timing/merge.py | 基础时长、端点下界与过站冲突回退 |
| turnaround.py | 单侧缺机位的过站间隔及可靠停点否决，见[适配器](../surface_enrichment/turnaround/adapter.py) |

保留算法内部的数据列名和特征计算。数据库访问、原始文件读取、工作台依赖及对外暴露 DataFrame 均不进入此包。默认流程只使用轻量的停稳和外推算法。

## 机位变更

[stand_change.py](stand_change.py) 移植 PEK 地面端点、V3 入选和 V4 置信度。仅[过站适配器](../surface_enrichment/turnaround/adapter.py)接收本地机位和轨迹，六时刻批处理在轮挡复核后调用。[O2 记录](../../../../../docs/surface-enrichment/archive/phase-c1.md#o2-机位变更与置信度)列出输入与历史个案差异。

## 参考路径库

[reference](reference/) 保留七月常规轨迹筛选、分组补时、次轮拒因和主段分组。仅由[参考库适配器](../surface_enrichment/reference/adapter.py)连接项目输入和 Path 切片。参见 [C2 记录与冻结数据验证](../../../../../docs/surface-enrichment/archive/phase-c2.md)。

## 路径推断

[inference/rules.py](inference/rules.py) 移植 PEK 的滑行窗口抽稀、距离代价与分级条件。[适配入口](../surface_enrichment/inference/adapter.py) 只传递内存中的时间、坐标和数值指标。PEK 历史供体投票已按项目路网候选改为不同主段间的代价差，参数仍待独立留出评估。参考库查询和结果写入均由项目侧负责。

## 替换实现

优先替换单个算法并通过适配入口复测。整体迁出时切换适配入口，保留事件来源、置信度、时间上下界、缺测原因和原地更新语义。检查 [模型回归](../../../../../tests/test_pek_models.py)、[批处理集成](../../../../../tests/test_surface_batch.py) 和 [架构边界](../../../../../tests/test_architecture.py)。最后一个调用方迁出后再清理对应模块和依赖。
