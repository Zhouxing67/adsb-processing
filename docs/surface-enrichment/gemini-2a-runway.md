# Gemini 任务　阶段 2A 跑道轴线与方向证据

请阅读根目录 AGENTS.md、[路线图](roadmap.md)、[阶段 0 复核](phase-0-review.md)、[历史规则研究](pek-business-rules.md) 第 2.6 节及 [RunwayAxis](../../src/airport_surface/runway/direction.py)。直接完成纯算法和测试，只新增以下文件。

- `src/airport_surface/runway/evidence.py`
- `tests/test_runway_evidence.py`

使用不可变 slots 数据类。实现 `assess_runways(axes: Sequence[RunwayAxis], points: Sequence[RunwayFix], config: RunwayEvidenceConfig = RunwayEvidenceConfig()) -> tuple[RunwayEvidence, ...]`。编排层负责读取及投影，传入 `build_runway_axes(graph).values()` 转成的序列。不得反推报送跑道或依赖航班模型、数据库、PEK 文件。

- `RunwayFix(timestamp, x_m, y_m, speed_kt, track_deg)` 包含带时区时间、机场投影坐标、可缺失地速与航迹角。航迹角约定为从投影北顺时针的度数，明确记录坐标转换前提。
- 每个方向一条 `RunwayEvidence`，至少含 `runway_ref, lateral_err_m, heading_diff_deg, forward_count, reverse_count`。报告有效点定义、分母、距离与角度统计口径。无证据不伪造零误差。按方向标识确定性排序，不替调用者选择或写入跑道。
- 复用轴线方向和 position，限制纵向范围，避免远处延长线和交叉穿越误判。阈值通过配置注入。低速、缺航迹角、同刻冲突、非有限值和样本不足的处理需明确。禁止把软删点自动视为可信。
- 测试对向、平行、交叉跑道、越过端点、359°/1° 环绕、缺测、乱序、阈值边界与输入不变性。使用合成轴线及真实接口，无需连接数据库。

执行虚拟环境的 pytest、ruff、ty，说明接口、默认阈值、假设、未决项和检查结果。不要改共享导出、过站流程、数据库、文档和检查配置，不提交 Git。
