# `path_map`：机场地面路径匹配算法与模块架构

`path_map` 使用已校验的 `Flight` 观测轨迹和 `AirportGraph` 机场路网，估计航班在机位与跑道接口之间经过的有向边序列。本文说明当前版本的模块架构、核心约束设计与边锚定对偶图 DTW（Edge-anchored Dual-Graph DTW）匹配算法原理。

- 机场图数据结构、机位/跑道业务索引与版本标识见 [机场图数据设计](airport_surface.md)
- 命令行启动、配置项与结果文件见 [路径匹配运行指南](../guides/quickstart_matching.md)
- 编程调用示例见 [匹配模块开发指南](../../projects/adsb-processing/src/adsb_processing/path_map/README.md)

## 1. 模块架构与职责边界

`path_map` 采用清晰的分层拆分，将“空间召回、有向对偶图路由、通用 DP 引擎、进/离港解码器、业务编排、流式/多进程批处理”解耦为职责单一的模块：

```mermaid
flowchart TD
    Input["输入数据: Flight + AirportGraph"]
    Batch["batch.py (match_batch / ParallelBatchMatcher / BatchStats)"]
    Matcher["matcher.py (Matcher / get_od): 两阶段编排与 OD 边界解析"]
    Cand["candidates.py (CandidateIndex): 共享米制几何与网格批量召回"]
    Router["airport_surface/routing.py (RoutingGraph): 有向对偶图、转角剪枝、CSR 最短路"]
    DTW["edge_dtw.py (decode_arrival_route / decode_departure_route): 打分与状态机"]
    Viterbi["viterbi.py (viterbi / StepScorer): 零业务依赖的通用分层 DP 引擎"]
    Recovery["recovery.py: 观测点投影与平面点契约"]
    PathMod["path.py (Path / PathRecord): 连续性校验与图版本持久化"]

    Input --> Matcher
    Batch -->|"逐航班或进程池驱动"| Matcher
    Matcher --> Cand
    Matcher --> Airport["AirportGraph.routing_graph()"]
    Airport --> Router
    Matcher --> DTW
    Matcher --> Recovery
    Matcher --> PathMod
    DTW --> Viterbi
    DTW --> Router
```

| 模块 | 核心职责 |
|---|---|
| `__init__.py` | 公共门面（`__all__`），统一导出对外接口，隔离内部实现演进。 |
| `models.py` | 不可变配置 `MatchConfig`、业务 OD `FlightOD`、失败枚举 `MapMatchingFailure` 与 `MapMatchingError`。 |
| `candidates.py` | `Candidate`（点到无向边 2D 距离）与 `CandidateIndex`（共享米制几何、网格批量召回、`iter_edges()`）。 |
| `airport_surface/routing.py` | `RoutingGraph`：按运行方向展开、局部切线转角剪枝、有向对偶线图、`scipy.sparse.csr_matrix` 懒加载单源 Dijkstra 缓存与无内存泄漏闭包 LRU 路径还原。 |
| `viterbi.py` | 泛型分层动态规划引擎 `StepScorer[S](Protocol)` 与 `viterbi[S]()`，不耦合任何地图或航空业务概念。 |
| `edge_dtw.py` | 边锚定对偶图 DTW 解码器：高斯发射打分、NumPy 广播矩阵转移打分、进港解码 `decode_arrival_route` 与离港单次推出折返解码 `decode_departure_route`。 |
| `matcher.py` | `Matcher` 与 `get_od()`：串联“Phase 1 纯轨迹优先 → Phase 2 OD 边界兜底”两阶段流水线与 OD 边界构造。 |
| `recovery.py` | `project_observations()` 与平面点契约；跑道号解析由 `airport_surface` 提供，裁剪由 `Path` 提供。 |
| `path.py` | `DirectedEdge`、`Path`（`Sequence` 协议、首尾连续性校验与定向几何拼接）及绑定 `graph_id` 的 `PathRecord`。 |
| `batch.py` | 单进程流式 `match_batch()`、多进程有界并发 `ParallelBatchMatcher` 与统一统计 `BatchStats`。 |

## 2. 为什么需要基于对偶图的全局匹配

直接把每个 ADS-B 观测点吸附到最近路段（贪心法）存在三个问题：

1. 局部最优不等于全局最优：平行滑行道间距较近，受定位噪声影响，单个点离旁边滑行道更近并不代表飞机走上了那条道。
2. 路径不连通或违背物理运动：逐点就近吸附容易选出断开的路段，或在交叉口产生原地 180° 掉头、逆向急转进出快速脱离道等非法走法。
3. 缺少起终点与推出阶段约束：需要结合机位、跑道以及离港推出折返等机场地面运行特征做全局最优求解。

## 3. 核心约束：两阶段 OD 策略与转角约束

### 3.1 两阶段工作流（纯轨迹优先 → OD 边界兜底）

标准匹配在第一阶段通过 `Path.endpoints()` 独立提取机位和跑道，并将结果保存到 `flight_match_results.diagnostics.decoded_od`。只识别出一端时保留该端，跑道方向不唯一时 `decoded_od.runway` 为空，回填跳过跑道字段。没有路径或进离港方向矛盾时不提供回填证据。原始 OD 存在多值冲突时，正式匹配仍报 `invalid_od`。此类航班及第二阶段失败的航班均可使用第一阶段证据回填。`decoded_od.runways` 保存物理跑道候选方向，`decoded_od.runway` 保存唯一识别的方向。回填只更新 `conflicts`，保留匹配时的上报值、第一阶段验收结果和最终匹配阶段。

每条合法的地面滑行路径都有明确的运行方向（离港 `departure` / 进港 `arrival`）与结构性起终点边界——离港从机位边（`stand_to_edges`）出发到达跑道接口滑行道边（`runway_to_edges`），进港反之。航班元数据中的 `stand_ref` / `runway_ref` 作为可信先验：

1. Phase 1（纯轨迹优先）：先不拼接虚拟 OD 边界层，直接执行转角约束解码（离港允许推出区内单次折返）。裁剪跑道本体边后由 `_assess_endpoints` 验收：首尾必须按方向命中合法机位边与跑道接口滑行道边，且若航班提供了 `stand_ref` / `runway_ref`，命中结果必须与标签一致。满足即直接返回，无标签高质量轨迹无需依赖 OD 元数据。
2. Phase 2（OD 边界层兜底）：当 Phase 1 无解、因遮挡未触达边界，或与已有标签冲突时，退回在观测层首尾拼接零发射得分（`0.0`）的虚拟 `start_edges` / `end_edges` 边界层重跑（离港为机位边 → 跑道边界边，进港反之）。跑道边界边同时包含跑道接口 `taxiway` 边与对应跑道 `runway` 本体边；若 `runway_ref` 缺失，则从轨迹跑道端候选命中跑道边反推，未命中则报 `missing_od`。
3. 跑道端头截断：第一阶段裁剪离港尾部或进港头部的连续跑道边，再验证机位和跑道接口。第二阶段只裁剪目标跑道边，并检查剩余路径非空。

#### 跑道方向推断

匹配前，缺少跑道标签时，`get_od()` 和第二阶段只用观测点定位物理跑道。匹配后，`Path.runway_direction()` 按进离港、接口节点和实际经过的滑行道边查询预计算方向。进港取首边出接口的方向，离港取末边进入接口的方向。轨迹位移和 ADS-B `track` 均不参与方向推断。

- 在投影坐标系中沿跑道轴线计算接口位置。两端各 10% 内的离港优先指向剩余距离较长的一端。
- 其他情况取接口侧 30 m 滑行道切线，短边取全边。与候选跑道方向夹角不超过 55° 时采用该方向。
- 与跑道近乎垂直（75°–105°）时，进港在两端各 20% 内推断为朝近端着陆，离港在两端各 25% 内推断为朝远端起飞。中段垂直接口不强判。
- `PathOD.runway_direction` 保存单向推断，无法区分时为空。`PathOD.runway_ref` 在方向不明时保留物理编号。第一阶段独立证据写入 `decoded_od`，即使缺失机位也可单独识别跑道。
- 航班上报跑道只接受单向编号。上报为空时，批量匹配结果采用最终路径的 `runway_ref`，可为路径库保留物理跑道编号（如 `01/19`）。匹配不会直接改写航班标签，第二阶段的最终路径也不会替代第一阶段的回填证据。

### 3.2 转角约束（及离港推出区单次折返）

航空器在地面滑行受最小转弯半径限制，不会在滑行道上原地 180° 掉头或以锐角逆向拐入快速脱离道；唯一的物理例外是离港推出（Pushback）——飞机由牵引车倒推出机位后停稳改为正向滑行，此时在机位附近会出现至多一次原地 180° 换向。

- 构图期硬剪枝（有向对偶线图）：`RoutingGraph` 将无向路网转为以有向边为顶点的有向对偶线图，按端头局部切线夹角过滤所有超过 `max_transition_turn_angle_deg`（默认 130°）的连接，从图拓扑层面杜绝非法急转与掉头。
- 解码期乘积状态（离港单次折返）：`decode_departure_route` 不修改通用 `viterbi`，而是将状态扩展为 `DepartureState(directed_edge, reversed_used: bool)`，仅允许在离机位圆心 `max_pushback_radius_m`（默认 250 m）以内发生至多一次 `False -> True` 的原地翻边跃迁，并附加 `40 m` 等效距离惩罚（`REVERSAL_PENALTY_M`）。进港航班使用 `decode_arrival_route`，全程禁止折返。

## 4. 完整单航班匹配流水线

`Matcher.map_flight(flight)` 按以下阶段串联执行：

```mermaid
flowchart TD
    A["输入 Flight 与 AirportGraph"] --> B["1. 方向校验与观测层准备\nWGS84 投影 -> STRtree 批量召回 Top-K -> 跳过空帧"]
    B --> C["2. Phase 1 纯轨迹解码\n不加 OD 边界层 -> 跑道截断 -> 端点与标签验收"]
    C -->|"验收通过"| H["输出连续有向路径 Path"]
    C -->|"无解或验收未通过"| D["3. Phase 2 OD 边界兜底\n解析机位/跑道边界层 + 锚定机位推出圆心"]
    D --> E["4. 边锚定对偶图 DTW 解码\n进港: 单状态 / 离港: 乘积状态单次折返"]
    E --> F["5. 路径懒还原与跑道端头截断\nrouter.route_tail 补全中间边 -> trim_runway_edges"]
    F --> H
```

### 4.1 坐标投影与批量空间索引召回（`recovery.py` + `candidates.py`）

1. `Matcher` 通过 `observation_xy()` 一次投影整条输入轨迹，保留原顺序的米制坐标数组。候选搜索使用 `as_projected_points()` 将数组转为 `ProjectedPoint` 列表。
2. `AirportGraph.projected_edges()` 按稳定顺序投影非自环、非零长物理边。每个 Matcher 将同一份几何快照传给 CandidateIndex 和按需构建的 RoutingGraph。编辑路网后需创建新 Matcher。
3. `candidates_batch()` 使用网格召回候选线段，用 NumPy 计算点到线段的最小距离，按距离和稳定边序排序，保留半径内前 `max_candidates` 条边。

```python
@dataclass(frozen=True, slots=True)
class Candidate:
    observation_index: int  # 观测点在轨迹中的下标
    edge_id: EdgeId         # AirportGraph 无向边标识 (u, v, key)
    distance: float         # 观测点到该边线段的 2D 欧氏距离（米）
```

没有任何候选的观测点直接跳过；其余所有观测点（含跑道滑跑段）均保留进入解码。

`Matcher.evaluate()` 在路径确定后，用完整坐标数组和已投影边缓存计算覆盖率。无候选点和机位边界裁剪掉的点仍参与覆盖率评估。覆盖率不参与解码，坐标数组也不写入批量结果。恢复质量评估按真实时间顺序单独投影一次，运动分析和覆盖率共用这份坐标。

### 4.2 有向对偶线图与稀疏矩阵最短路（`airport_surface/routing.py`）

直接调用 `airport_graph.routing_graph("arrival")` 或 `airport_graph.routing_graph("departure")` 即可取得对应运行图。Matcher 默认使用 dual 模式，两图共享投影和规则，各自缓存最短路。显式配置 `routing_mode="legacy"` 可复现旧双向图。旧入口 `path_map.engine.router.DirectedNetworkRouter` 仅负责适配旧参数。

普通路口图只记录“在哪个节点”，不记忆“从哪条边驶入”，无法在最短路搜索中约束转角。`RoutingGraph` 用有向对偶线图（Directed Dual / Line Graph）解决该问题：

1. 有向边顶点化：将每条物理边在本次进港或离港任务中允许的方向作为对偶图顶点，每条边可提供 0、1 或 2 个状态。
2. 局部切线采样：沿每条边起止端各采样 `min(turn_tangent_sample_m, length)`（默认 2 m）计算起终点切向量（存入 `_EdgeGeometry`），反向边由正向边互换取负派生。
3. 转角硬剪枝与双结构存储：对任意首尾相接的有向边 $e_1 = (a \to b)$ 与 $e_2 = (b \to c)$，计算局部转角：
   $$\theta = \arccos\left(\frac{\vec{v}_{\text{end}}(e_1) \cdot \vec{v}_{\text{start}}(e_2)}{\|\vec{v}_{\text{end}}(e_1)\|\,\|\vec{v}_{\text{start}}(e_2)\|}\right)$$
   仅当运行规则允许该转移且 $\theta \le \text{max\_transition\_turn\_angle\_deg}$（默认 130°）时连边，权重为目标边长度 $L(e_2)$。构图同时生成两份只读结构：
   - **`scipy.sparse.csr_matrix` + 懒加载 `csgraph.dijkstra`**：高频打分阶段按源边编号懒计算并缓存整行单源最短距离数组（`distance_array_from_index`），供 NumPy 向量化切片；
   - **冻结的 `nx.DiGraph` + 闭包 `@lru_cache(maxsize=50_000)`**：低频路径还原阶段仅对胜出边对惰性调用 `route_tail(source, target)` 还原完整中间边序列（闭包不捕获 `self`，避免实例销毁时内存泄漏）。

```mermaid
flowchart LR
    subgraph Original["原无向路网（节点=路口）"]
        A(("A")) ---|"边 AB"| B(("B"))
        B ---|"边 BC"| C(("C"))
    end
    subgraph Dual["有向对偶线图（节点=有向边，边=合法转弯）"]
        AB["(A -> B)"] -->|"转角≈0° ≤ 130°\n允许连边"| BC["(B -> C)"]
        CB["(C -> B)"] -->|"转角≈0° ≤ 130°\n允许连边"| BA["(B -> A)"]
        AB -.->|"转角=180° > 130°\n剪枝禁止掉头"| BA
    end
```

### 4.3 边锚定打分与向量化 Viterbi 解码（`viterbi.py` + `edge_dtw.py`）

与早期基于边内投影里程 `offset` 的版本不同，当前解码器直接以有向边作为离散状态（Edge-anchored Dual-Graph DTW）：

- 有向展开：`directed_edge_distances` 通过 `router.directions()` 展开本次运行允许的方向，共享该观测点到边的 2D 距离 $d$。
- 发射得分（高斯对数密度）：设误差标准差为 $\sigma$（`gps_sigma`，默认 10 m），Phase 2 虚拟首尾边界层发射得分为 `0.0`：
  $$E(d) = -\frac{d^2}{2\sigma^2} - \log(\sigma\sqrt{2\pi})$$
- 转移得分（沿网最短距离长度正则）：设从上一层有向边 $e_{k}$ 到当前层有向边 $e_{j}$ 在有向对偶图上的最短距离为 $D(e_k, e_j)$（同边为 $0$，不可达为 $+\infty$），尺度参数为 $L_{\text{scale}}$（`length_scale_m`，默认 50 m）：
  $$T(e_k, e_j) = -\frac{D(e_k, e_j)}{L_{\text{scale}}}$$
- 矩阵向量化前驱求解：`_best_predecessors_matrix` 从 `router` 缓存行中切出 `(num_sources, num_targets)` 距离矩阵 `dist_mat`，用一次 NumPy 广播减法 `scores_arr[:, None] - dist_mat * inv_scale` 与按列 `np.argmax(..., axis=0)` 算出所有目标状态的最佳前驱。
- **两类独立解码器复用同一通用 `viterbi[S]`**：
  1. **进港（`decode_arrival_route`）**：状态为 `DirectedEdgeId`，全程使用同一个 `ArrivalTransitionStep`，严格禁止原地掉头。
  2. **离港（`decode_departure_route`）**：第 0 层仅含 `reversed_used=False`，后续各层扩展为 `False` 与 `True` 两套状态。`DepartureTransitionStep` 仅允许三种跃迁：`False → False`、`True → True`，以及当该步参考点距机位圆心 `origin` 不超过 `max_pushback_radius_m` 时的唯一一次原地翻边跃迁 `flipped(False) → True`（扣减惩罚 $-40 / L_{\text{scale}}$）。Phase 2 中 `origin` 锚定在已知机位边几何中心 `router.edge_centroid(stand_edges)`，避免机位附近丢帧导致推出区偏移。

### 4.4 路径还原与跑道截断（`edge_dtw.py` + `path.py`）

1. `viterbi` 回溯出最优状态序列；离港中若相邻两步出现 `False -> True`，则在输出中插入翻面后的反向边 `(v, u, key)`。
2. 对相邻且不同的有向边，调用 `router.route_tail(start_edge, current_edge)` 惰性补全中间跳过的边序列。
3. `Path.trim_runway_edges()` 按进/离港方向截去首/尾连续的 `runway` 本体边，最终封装为 `Path(airport_graph, trimmed, validate=False)` 返回（持久化时可通过 `PathRecord.from_path(path)` 绑定 `graph_id`）。

## 5. 失败分类与已知限制

预期内的匹配失败统一抛出 `MapMatchingError`，附带稳定枚举码 `MapMatchingFailure`：

| 失败码 | 触发原因 |
|---|---|
| `invalid_od` | 同一航班记录中存在冲突的 OD 字段（`flight.od_error`），或 `get_od()` 传入的 `movetype` 非法/与已有方向冲突。 |
| `missing_od` | 缺失 `movement`（非 `departure`/`arrival`）；或在 Phase 2 / `get_od()` 中缺失 `stand_ref`，或缺失 `runway_ref` 且轨迹跑道端未命中任何跑道边。 |
| `unknown_od` | 机位编号不在路网 `stand_to_edges` 中，或指定跑道不存在可用跑道/接口边。 |
| `no_candidates` | 全部观测点在 `candidate_radius` 内均未找到非自环候选边。 |
| `no_legal_path` | 无法在起终点 OD 与转角约束下找到贯穿所有保留观测层的可达序列。 |
| `no_movement` | 截断跑道端头后路径为空，无法确定有效滑行路径。 |

未预期的程序异常在离线批处理中默认直接传播，在工作台任务中通过 `capture_system_errors=True` 按单航班捕获并标记为 `error_kind="system"`。

当前模型的已知边界：
- 跳过的无候选观测点不设覆盖率或连续缺口阈值；
- ADS-B 航向（`track`）、地速（`groundspeed`）、单向滑行道规则不参与评分；
- 每个观测点只做一次固定半径查询，不因下游不连通而动态扩圈；
- 两条候选路线得分接近时只输出最高分单解，不输出置信度或 Top-N 备选。

## 6. 参数配置与批量执行

算法参数由 [models.py](../../projects/adsb-processing/src/adsb_processing/path_map/models.py) 中的 `MatchConfig` 定义，离线批量模式和航班工作台统一从 `config.local.toml` 的 `[matching]` 节读取：

| 配置项 | 含义 | 默认值 |
|---|---|---:|
| `candidate_radius` | 单次空间索引 `dwithin` 查询半径 | 120.0 m |
| `max_candidates` | 每个观测点最多保留的无向候选边数 | 16 |
| `gps_sigma` | 发射得分高斯标准差 $\sigma$ | 10.0 m |
| `length_scale_m` | 转移得分沿网最短距离正则尺度 $L_{\text{scale}}$ | 50.0 m |
| `max_transition_turn_angle_deg` | 有向对偶图允许的最大局部转角 | 130.0° |
| `turn_tangent_sample_m` | 边端局部切线采样长度 | 2.0 m |
| `max_pushback_radius_m` | 允许推出折返时上一层观测点到参考原点的最大距离 | 250.0 m |

- 索引与缓存复用：同一图快照上的所有航班共享同一个 `Matcher`（含 `CandidateIndex`、惰性构建的 `RoutingGraph` 与跑道边界 `lru_cache`）。匹配期间应保持图快照只读。
- **流式与多进程批处理（`batch.py`）**：
  - 单进程流式执行调用 `match_batch()`，按需逐条产出 `MatchOutcome`，支持懒加载航班；
  - 多进程批量执行调用 `ParallelBatchMatcher`：每个子进程通过 `_init_match_worker` 仅初始化一次图与对偶图 CSR 矩阵，任务按 `chunk_size`（默认 32）分片并限制最大在途任务数为 `workers * 2`（背压控制），跨进程仅回传轻量的 `_RawMatchOutcome`（边 ID 元组）再于主进程还原为 `Path`；
  - 所有调用方共用 `BatchStats` 汇总总数、成功率、失败分类与耗时。
