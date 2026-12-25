# 阶段 1A 开发接口与验收样例

配合[路线图](roadmap.md)使用。以下为拟议接口，尚未实现。可以先用合成数据验证拓扑和运动学计算。实测范围及口径见[阶段 0 复核](phase-0-review.md)。两项任务互不依赖，各自只改新增模块和对应测试。

## 任务 A　Exact 路径分解

交付 `src/path_map/decomposition.py` 与 `tests/test_path_decomposition.py`。一次调用处理一个路网。输入按 Exact 去重，同一路径关联的航班数不影响聚类。

```python
@dataclass(frozen=True, slots=True)
class DecompositionInput:
    route_id: str
    movement: Literal["arrival", "departure"]
    runway_ref: str
    stand_ref: str
    path: Path
    apron_group: str | None = None

@dataclass(frozen=True, slots=True)
class DecompositionConfig:
    ratio: float = 0.80
    max_tail_edges: int | None = None

@dataclass(frozen=True, slots=True)
class RouteParts:
    route_id: str
    stem: Path
    link: Path | None
    junction_node: NodeId | None

def decompose_routes(
    routes: Sequence[DecompositionInput],
    config: DecompositionConfig = DecompositionConfig(),
) -> tuple[RouteParts, ...]: ...
```

### 适配与职责

- 编排层按路网读取 [RouteEntry](../../src/route_library/models.py)，使用 `entry.resolve(airport_graph, actual_graph_id=identity)`。identity 从实际图计算一次，不能从待验证记录回填。所有输入共用同一图实例，机位和跑道沿用库中规范值。
- [PathRecord.resolve 与 Path.base_validate](../../src/path_map/path.py) 校验图、边和连续性。独立调用也要拒绝空路径和未校验的非法边。直接使用 Exact 已保存的边，不再裁剪跑道，不要求局部片段能独立解析完整 OD。禁止从 `path_map` 导入 `route_library`。
- 结果按 `route_id` 排序。片段保留原图和实际行进方向，缺少连接段时用 `None`。独立路径的接点为 `None`，多机位簇保留公共接点，即使某个成员恰好等于 Stem。阶段 1B 由路径库统一生成持久化标识，1A 按分组和完整边序列比较片段。

### 确定性规则

1. 空输入返回空元组。重复 route_id、混用图实例、非法方向、空白标识、非有限或不在 (0, 1] 内的比例、负尾差均报 `ValueError`。缺省机坪独立成组，不能匹配任意已知机坪。
2. 在方向、跑道、机坪相同的组内按长度降序、route_id 升序选种子。使用 [DirectedEdge.id](../../src/airport_surface/routing_types.py) 比较完整三元组。离港只反转比较顺序，不交换边的起终点，不创建逆向边。
3. 种子长度 L，门槛为 `ceil(L × ratio)`，设置 K 时再取与 `L - K` 的最大值。按配置的十进制含义取整，避免浮点误差多取一条边。仅考虑未分配且达到门槛的同组成员。单机位时只移出种子；多机位时取整簇最长公共前缀长度 n。
4. 进港取 `path[:n]` 为 Stem，离港取 `path[-n:]` 为 Stem，剩余为 Link。用原始切片构造 Path。接点由 Stem 的机位侧节点确定。优先使用前缀索引，避免为每对路径重复构造片段。

### 独立验收样例

下表用节点序列表示路径，默认边键为 0、同组、不同机位。每例检查实际有向边、接点、每个 route_id 恰好出现一次及反序输入结果一致。

| 用例 | 输入 | 期望 |
|---|---|---|
| 进港临界值 | R-A-B-C-J-X 与 R-A-B-C-J-Y | 4/5，Stem 为 R-A-B-C-J，接点 J，Link 为 J-X 和 J-Y |
| 离港 | X-J-C-B-A-R 与 Y-J-C-B-A-R | Stem 为 J-C-B-A-R，Link 为 X-J 和 Y-J，逐条拼接后方向不变 |
| 取整 | R-A-B-C-J-P-X 与 R-A-B-C-J-Q-Y | 4/6 小于 5/6 门槛，各自独立 |
| 尾差 | 进港临界值样例，K=0 | 需共享全部 5 条边，各自独立 |
| 平行边 | 进港临界值样例，第二条 C-J 的键为 1 | 仅共享 3 条边，不能合并 |
| 最长公共段 | R-A-B-C-D-E-F-G-H-J-X 与 R-A-B-C-D-E-F-G-H-J-Y | 门槛 8 条，实际 Stem 9 条，接点 J |
| 完整前缀 | R-A-B-C-J 与 R-A-B-C-J-Y | 短路径无 Link，长路径 Link 为 J-Y，共用 J |
| 单机位再入 | 同机位 R-A-B-C-D-E-X、R-A-B-C-D-E，另一个机位 R-A-B-C-D-Y | 首次门槛 5，仅移出最长种子。后两条在门槛 4 时合并 |
| 分组隔离 | 临界值样例分别改变跑道或机坪 | 不合并 |

对每条结果断言进港 `stem.edges + link.edges == exact.edges`，离港交换拼接顺序。无 Link 时直接比较 Stem 与 Exact。不得用节点集、总长度或输出数量代替边序列断言。

## 任务 B　航班级基础诊断

交付 `src/path_map/quality/kinematic.py` 与 `tests/test_kinematic_quality.py`。纯函数仅汇总传入的有效观测，使用米制坐标。读取未软删的全部观测，按 `(ts, observation_id)` 排序，保留重复坐标与时间。不得直接使用按 `rk` 分组或位置去重后的匹配输入。阶段 1A 不推断滑行窗口，不产生正式准入布尔值。

```python
@dataclass(frozen=True, slots=True)
class TimedPoint:
    timestamp: datetime
    x_m: float
    y_m: float

@dataclass(frozen=True, slots=True)
class KinematicConfig:
    speed_limit_mps: float = 40.0

@dataclass(frozen=True, slots=True)
class KinematicSummary:
    observation_count: int
    unique_positions: int
    start_time: datetime | None
    end_time: datetime | None
    max_move_m: float | None
    max_jump_excess_m: float | None
    reason_codes: tuple[str, ...]

def summarize_motion(
    points: Sequence[TimedPoint],
    config: KinematicConfig = KinematicConfig(),
) -> KinematicSummary: ...
```

- 用 [project_observations](../../src/path_map/engine/recovery.py) 与同一批 Flight 观测的时间戳按序配对。拒绝无时区时间、非有限坐标及非正或非有限速度上限。保留原始顺序检查时间异常。起止为最早和最晚时刻。
- 仅 `unique_positions` 按完全相同的坐标去重。`max_move_m` 取各点到序列首点的最大直线距离，单点为 0。跳变取所有原序相邻且时间差为正的点对中最大的 `距离 − 速度上限 × 秒差`，保留负值。无可用点对时返回 `None`。同刻、逆序分别记录 `duplicate_timestamp`、`time_reversal`，按首次出现去重，不跨过异常对补算。
- 复用 [PathCoverage](../../src/path_map/quality/coverage.py) 的几何指标与 [MatchDiagnostics](../../src/path_map/models.py) 的阶段、冲突和首次解码证据。编排层按 `(graph_id, movement, flight_id)` 对齐这些信息与运动学摘要。阶段缺失保留未知，不由成功状态反推。此阶段不改 Matcher、数据库、路径审核或参考频次。

| 输入 (相对秒, x 米)，y 均为 0 | 预期 |
|---|---|
| 空 | 两个计数为 0，时间和距离指标为空 |
| (0, 5) | 唯一位置 1，范围 0，跳变为空 |
| (0, 0), (1, 85), (2, 0) | 唯一位置 2，范围 85，最大超额 45，未超过 45 |
| (0, 0), (2, 60), (6, −60) | 最大移动 60 m，点集直径 120 m，不能按直径通过 100 m 门槛 |
| (0, 0), (1, 86) | 最大超额 46 |
| (0, 0), (1, 0) | 范围 0，最大超额 −40 |
| (1, 0), (1, 100), (0, 200) | 同刻与逆序各一次，跳变为空 |

## 实测与交付

- 用 `6b917e` 路网的 `candidate + passed` 作为试算集合，复核时有 24,789 条。运行时记录完整图标识、实际输入与失败数，禁止硬编码数量。
- 分月、方向报告运动学指标。对照 SQL 使用的近似距离与项目米制投影时，单列阈值附近差异。观测顺序由读取层保证，纯函数仍须覆盖乱序输入。
- 完成实现后用虚拟环境运行新增测试、架构测试及项目静态检查。独立审查时核对拼接、分组、证据缺失和输入不变性，再回写路线图。
