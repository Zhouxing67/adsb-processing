# P3.6　ZBAA 进港滑入时间 M0 验收

本次验收验证从配置到逐航班结果的完整流程。训练与评价均包含模型补全标签，指标只反映相对这批历史参考值的误差。未计算测试集指标。

| 项目 | 本次运行 |
|---|---|
| 数据集 | `ZBAA-20261231T220654Z-8fda92afcb25` |
| 实验 | `a02b82dc225a4ba693a276b4b7923150`，Run `R001` |
| 训练 | 上海时间 2024 年 6 至 10 月，86,379 条，权重均为 1 |
| 训练标签中位数 | 488.349806 秒 |
| 验证 | 2024 年 11 月，16,713 条，全部配对，无回退 |
| MAE | 153.543163 秒 |
| RMSE | 258.625083 秒 |
| Bias | −63.846277 秒，平均低估约 64 秒 |

按[运行说明](../../projects/taxi-prediction/README.md)复跑会生成新的实验 ID。结果位于本地 `outputs/research/experiments/taxi-prediction/<experiment_id>/`，复算摘要位于 `outputs/research/<experiment_id>-audit.json`。这些产物不纳入 Git。运行来自未提交的开发工作区，experiment.json 记录预测包 Python 源码摘要、环境版本及源快照清单。

## 复核范围

用临时 Python 3.13 环境仅安装 research-data、PyArrow 和 tzdata，确认无 Pandas、预测项目、业务数据项目及数据库驱动。通过 open_dataset 完整校验快照，通过 open_experiment 读取配置、样本、预测和指标。

1. 从原始宽表独立取全部进港键，与 120,241 行样本表逐键比对。
2. 按当地 ALDT 左闭右开划分，用有限的已发布滑入秒数作标签，训练记录要求 AIBT 不晚于 11 月 1 日零点。核对入选键和权重，用标准库 statistics.median 复算常数。
3. 核对预测键恰好覆盖 11 月可评价航班。逐行核对预测时间、参考值、预测值、状态和有符号误差。用 math.fsum 独立重算 MAE、RMSE 和 Bias。全部通过。

AIBT 是标签可用时间的近似值。验证覆盖率 100% 的分母为验证请求数，不代表全机场观测覆盖率。
