# Gemini 任务　阶段 2A 近机位停稳簇

阅读根目录 AGENTS.md、[路线图](roadmap.md)、[只读试算](phase-2a-preview.md)和[规则研究](pek-business-rules.md)第 2.5 至 2.7 节。只新增 `src/flight/turnaround/stops.py` 和 `tests/test_stand_stops.py`。不要改过站配对、共享导出、数据库、文档或 Matcher。

现有编排仅检查单个端点。请实现独立纯函数，候选提取不读取报送或对侧机位。输入为按时间排序的米制轨迹，按阶段 1A 的约定保留重复位置。接口如下，类型使用不可变 slots 数据类。

- `StopPoint(timestamp: datetime, x_m: float, y_m: float, speed_kt: float | None)`。
- `StopCluster(start: datetime, end: datetime, x_m: float, y_m: float, point_count: int, zero_count: int, transition: datetime | None)`。
- `find_stop_clusters(points: Sequence[StopPoint], movement: Literal["arrival", "departure"], config: StopConfig = StopConfig()) -> tuple[StopCluster, ...]`。

明确分簇和动静切换规则。以低速 2 kt、最大相邻间隔 75 秒、最大簇半径 20 m、至少两个不同时间戳为试验起点，参数可配置。异常时间、缺速度、断档、跳点不得自动连成停稳簇。位置用稳健中心，输出所有簇供编排层结合机位几何排除等候停车。进港 transition 取确认动转静后的首个静止点，离港取静止簇后首个移动点。无足够切换证据时留空，不估算轮挡。

测试覆盖空输入、边界、重复位置、同刻、乱序、时区、多个停车点、长断档及进离港方向。禁止依赖 PEK 数据、数据库或机场图，不能从 flight 导入 path_map。用虚拟环境执行 pytest、ruff 和 ty，报告阈值、复杂度、未决场景和检查结果。不要提交 Git 变更。
