# Gemini 任务　阶段 2B 六时刻纯算法

请直接编码并完成合成测试。先读根目录 AGENTS.md、[2B 源码核对与契约](phase-2b.md)、[路线图](roadmap.md) 第 2B 节，以及 `src/flight/turnaround/stops.py`。对照本地 `src/PEK_202407_12_portable/source/upstream/work/` 中的 `wheel.py`、`edge_b.py`、`boundary.py`、`align.py`、`resolve.py` 和 `export_times.py`。只阅读源码，不运行历史脚本。独立实现，不引入旧包、数据、固定机场坐标或特定航班规则。

## 交付范围

只新增 `src/flight/timing/surface.py`、`src/flight/timing/runway.py`、`tests/test_surface_times.py`、`tests/test_runway_times.py`。使用标准库及同包 StopCluster，不导入 airport_surface、path_map、数据库或 Web。不要改已有文件、共享导出、配置、文档，不连接数据库，不提交 Git。

### 1. 跑道事件纯函数

在 runway_times.py 实现不可变 slots 数据类和以下接口，参数及返回值完整标注类型。

- `RunwayTimePoint(timestamp, along_m, lateral_m, altitude_m, speed_kt)`。时间带时区，沿实际运行方向从门槛起算，进近可负、爬升可超跑道长度，横向有符号。高度、地速可缺，单位为米、节。上游提供经过来源筛选的连续时序，不在本模块读图。
- `EventEstimate(time, method, source, confidence, lower, upper, reasons)`。时间、区间端点可空，原因码用有序去重元组。统一返回 UTC。注明区间是相邻观测夹逼还是拟合不确定度，不能混用。缺失带原因，不填零时间。
- `estimate_wheel(points, *, movement, event_hint, runway_length_m, field_elevation_m, config=...)` 与 `estimate_edge(points, *, movement, event_hint, runway_length_m, half_width_m, config=...)`。输入 Sequence，输出 EventEstimate。event_hint 和场面基准可空。上游已确定跑道方向。hint 仅定位搜索窗口，禁止直接当事件或用输出反推输入。缺 hint 时使用上游已截取的单次轨迹，存在多段歧义保留待核。
- 配置集中定义可标定阈值。所有历史 km/h 阈值与输入 kt 在比较前转为同一单位。无效配置、无时区、负速或非有限数拒绝。时间按 UTC 稳定排序，不改输入，同刻完全相同只计一次，冲突时刻断开，不跨缺测和冲突拟合。

**ALDT**　对照 wheel.py 的 touchdown。沿轴线分段，校验连续进近速度，用近期速度和纵向位移速率中位数估算速度与过门槛时刻 t0。接地点先验 450 m，有下降段时用切线修正，有制动证据时按速度损失估计减速起点并校验减速度，再以 t0 加接地点距离除以速度求 ALDT。保留 arrival_braking_fit、arrival_level_roll、arrival_approach。无高度基准时禁用依赖高度的项，不能将无支撑的单点作为接地。

**ATOT**　对照 wheel.py 的 liftoff。用可靠滑跑高度及外部场面基准估计地面高度，计算早期爬升斜率中位数，回推高度差除以斜率再加 1.5 秒的时间差，检查滑跑支撑及离地位置。区分 departure_roll_climb、departure_climb、departure_single_climb。单点先验 13 m/s 仅限有邻近滑跑支持的低空场景，标低置信度。不通过裁剪时刻消除冲突。

**runway_exit / runway_entry**　对照 edge_b.py 的 run 与 interp。进港正向，离港反向扫描且同步翻转纵坐标，最终还原实际时刻。要求内外相邻点、滑跑或连续轴线支持、离开确认，排除快速回穿、横穿、多次歧义与过长间隔。侧边与端部同时越界时选先交边界。先求几何交点，速度可信时按原算法混合线性与匀加速时间比例。夹逼最长 120 秒。满足 ≤30 秒、内点速度和位移条件才标 crossing，其余有效区间标 wide_bracket。无支撑留空，不用时长模型替补。

### 2. 轮挡与时长

在 surface_times.py 复用上述 EventEstimate，提供：

- `estimate_block(cluster, *, movement, adjacent_move_time, near_stand, zero_time=None, config=...)`。cluster 为上游选定的终端 StopCluster 或 None。adjacent_move_time 是跑道侧真实相邻移动点时刻。仅可信近机位、至少两点、簇长 ≥5 秒、切换间隔 1–90 秒且与 2A transition 相符时接受。进港优先取簇内首个近零速时刻，否则取簇首并明确标为低速代理。离港取簇后首个移动点。进港区间从前一移动点至所选停稳点，离港从簇末到移动点。仅有 zero_count 不能推造 zero_time。缺证据或冲突注明原因。
- `assemble_times(*, movement, wheel, edge, block)`。返回不可变结果，含六个具名可空事件字段 `aldt/runway_exit/aibt/aobt/runway_entry/atot`，只填对应方向三个 EventEstimate，另含 `runway_occupancy_s/taxi_in_s/taxi_out_s/surface_taxi_s/reasons`。按契约计算两种滑行时长。比较所有已知事件，包括中间缺失的情形。相等标记，倒挂保留原证据、时长全空，禁止取绝对值、排序事件或强制裁剪。

### 3. 验收与交接

合成测试至少覆盖两个方向、制动与爬升有无支撑、缺高度、速度换算、侧边及端部、30/120 秒边界、离港反向时间还原、穿越后回返、重复与冲突点、间隔断开、轮挡不对称、低速先于零速、跨日与混合时区、倒挂与部分缺失、非法输入、输入不变性。用手算预期值验证每类事件，不能仅断言非空。不要把测试期待值从被测函数反算。

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_runway_times.py tests/test_surface_times.py tests/test_stand_stops.py
.venv\Scripts\ruff.exe check src/flight/timing/runway.py src/flight/timing/surface.py tests/test_runway_times.py tests/test_surface_times.py
.venv\Scripts\ty.exe check src/flight/timing/runway.py src/flight/timing/surface.py tests/test_runway_times.py tests/test_surface_times.py
```

返回文件、接口、阈值及单位、与 PEK 的差异、测试结果和未决假设。软删来源、图投影与门槛校准、机位归属、报送时间语义、过站裁决、模型估计、实库验证和写回由集成方负责。
