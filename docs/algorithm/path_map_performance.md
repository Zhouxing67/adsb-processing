# 路径匹配模块（`path_map`）性能优化说明

本文基于当前 [projects/adsb-processing/src/adsb_processing/path_map/](../../projects/adsb-processing/src/adsb_processing/path_map/) 的实现，系统总结路径匹配算法与批量跑批链路的提速机制。所有优化均遵循语义等价与四层架构边界不变原则：不改变 Dual-Graph DTW / Viterbi 的数学模型、转角约束及两阶段匹配策略，仅针对真实 ZBAA 数据集剖析出的核心热点进行改造。

## 1. 优化总览

以北京首都机场图（`zbaa_final.json`，1,817 节点 / 2,565 无向边 → 5,130 有向对偶节点 / 7,578 对偶边）为基准，提速由以下四个层次共同贡献：

| 层次 | 模块 | 原实现瓶颈 | 现实现机制 | 主要收益 |
|---|---|---|---|---|
| 图路由层 | [router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py) | NetworkX 纯 Python 单源 Dijkstra + `maxsize=4096` LRU 淘汰抖动（占冷启动 93.4%） | 静态 CSR 稀疏矩阵 + `scipy.sparse.csgraph.dijkstra` + 按索引无淘汰懒缓存 | 单次最短路 ~8.2ms → ~0.21ms（~40×） |
| 转移评分层 | [edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py) | Viterbi 每层 `M × K` 双重 Python 循环与 `dict.get()` | `_SourceBucket`/`_TargetBucket` 分桶 + NumPy 矩阵广播与 `argmax` | 消除内层 Python 循环，热缓存吞吐 ~2× |
| 空间召回层 | [candidates.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/candidates.py), [matcher.py](../../projects/adsb-processing/src/adsb_processing/path_map/matcher.py) | 逐点 `STRtree.query` + 逐边 `point.distance(line)` | 整条轨迹一次批量 `STRtree.query` + C 层向量化 `shapely.distance` | 候选召回 ~5.4×，减少 Python/C 跨界 |
| 并行跑批层 | [batch.py](../../projects/adsb-processing/src/adsb_processing/path_map/batch.py) | 单进程串行受限于 Python GIL | `ParallelBatchMatcher` 多进程流式池 + 轻量 `spawn` 序列化 + 有界并发窗口 | 8 核稳态吞吐达 ~965 航班/秒 |

## 2. 核心加速机制详解

### 2.1 对偶图最短路：CSR 稀疏矩阵 + Cython Dijkstra + 按索引懒缓存

在 [router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py) 中，`DirectedNetworkRouter` 负责在转角剪枝后的有向对偶线图上提供任意两有向边之间的最短路距离与路径回溯。

原瓶颈：
- 每次缓存未命中均调用 `nx.single_source_dijkstra_path_length()`，纯 Python 字典嵌套与权重回调导致单次耗时 ~8.2ms。
- 原 `@lru_cache(maxsize=4_096)` 小于 ZBAA 对偶图节点数（5,130），大批量跑批时必然发生缓存淘汰与重复计算。

现实现：
1. 在 `_build_dual_graph()` 构建冻结的 `nx.DiGraph` 时，同步为每条有向边分配紧凑整数索引（`_edge_to_idx`），并构建对应的 `scipy.sparse.csr_matrix`（`self._csr`，仅耗时 ~3.4ms）。
2. 使用固定长度数组 `self._dist_rows: list[np.ndarray | None]` 按源边整数索引缓存单源最短路结果，首次访问时调用 Cython 实现的 `csgraph_dijkstra`，后续 O(1) 直接索引读取且永不淘汰。
3. 距离查询与路径重建解耦：Viterbi 热路径仅访问 `distance_array_from_index()` 数值数组；具体边序列仅在解码完成后通过 `_build_route_tail_cache()`（仅捕获局部引用、避免循环引用泄漏的 LRU 缓存）懒重建。

```python
# projects/adsb-processing/src/adsb_processing/path_map/router.py
class DirectedNetworkRouter:
    def _build_dual_graph(self) -> tuple[nx.DiGraph, csr_matrix]:
        graph = nx.DiGraph()
        graph.add_nodes_from(self._edge_list)

        csr_rows: list[int] = []
        csr_cols: list[int] = []
        csr_data: list[float] = []
        max_angle = self.max_turn_angle_deg + ANGLE_COMPARISON_TOLERANCE_DEG

        for src_idx, edge in enumerate(self._edge_list):
            for following in self.outgoing.get(edge[1], ()):
                angle = self.turn_angle(edge, following)
                if angle <= max_angle:
                    weight = self.lengths[following]
                    graph.add_edge(edge, following, length=weight, angle=angle)
                    csr_rows.append(src_idx)
                    csr_cols.append(self._edge_to_idx[following])
                    csr_data.append(weight)
        nx.freeze(graph)

        num_edges = len(self._edge_list)
        csr = csr_matrix(
            (csr_data, (csr_rows, csr_cols)),
            shape=(num_edges, num_edges),
            dtype=np.float64,
        )
        return graph, csr

    def distance_array_from_index(self, src_idx: int) -> np.ndarray:
        """Return cached single-source shortest distance array (inf = unreachable)."""
        row = self._dist_rows[src_idx]
        if row is None:
            row = np.asarray(
                csgraph_dijkstra(self._csr, directed=True, indices=src_idx),
                dtype=np.float64,
            )
            self._dist_rows[src_idx] = row
        return row
```

### 2.2 Viterbi 转移评分：分桶 + NumPy 矩阵向量化

在 [edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py) 中，每一观测层最多包含 32（进港）或 64（出港积状态）个候选状态。

原瓶颈：
- 对当前层每个目标状态逐一遍历上一层源状态并在 Python 字典中查表，60 条航班即产生近 12 万次转移函数调用。

现实现：
1. 通过 `_SourceBucket`（预先过滤 `-inf` 不可达状态）与 `_TargetBucket` 将状态整理为紧凑整数边索引序列。
2. `_best_predecessors_matrix()` 从缓存的 CSR 距离行按目标索引一次性切片拼出 `(num_sources, num_targets)` 距离矩阵，用 NumPy 广播计算转移总分并以 `np.argmax(axis=0)` 选出整层最优前驱。
3. 严格保持 tie-breaking 一致性：`np.argmax` 在分值相等时返回首个最大值索引，与原严格大于比较（`value > best_score`）完全等价；`DepartureTransitionStep` 合并转移组时按 `after_sources.merged_with(flipped_sources)` 保持原有优先级顺序。

```python
# projects/adsb-processing/src/adsb_processing/path_map/edge_dtw.py
def _best_predecessors_matrix(
    router: DirectedNetworkRouter,
    sources: _SourceBucket,
    target_edge_indices: Sequence[int],
    inv_scale: float,
) -> tuple[list[float], list[int]]:
    """Vectorized best-predecessor evaluation over cached CSR Dijkstra rows."""
    num_targets = len(target_edge_indices)
    if not sources.positions or num_targets == 0:
        return [-inf] * num_targets, [-1] * num_targets

    target_arr = np.asarray(target_edge_indices, dtype=np.intp)
    dist_rows = [
        router.distance_array_from_index(e_idx)[target_arr] for e_idx in sources.edge_indices
    ]
    dist_mat = np.vstack(dist_rows)

    scores_arr = np.asarray(sources.scores, dtype=np.float64)[:, None]
    total_scores = scores_arr - dist_mat * inv_scale

    best_rows = np.argmax(total_scores, axis=0)
    best_vals = total_scores[best_rows, np.arange(num_targets)]

    best_scores: list[float] = best_vals.tolist()
    best_indices = [
        sources.positions[int(row_idx)] if val > -inf else -1
        for row_idx, val in zip(best_rows.tolist(), best_scores)
    ]
    return best_scores, best_indices
```

出港解码器 `DepartureTransitionStep.best_predecessors()` 利用同一矩阵函数，每层仅执行两次批量评分（`False -> False` 与 `True -> True ∪ flipped(False) -> True`），同时保持 [viterbi.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/viterbi.py) 通用 `StepScorer[S]` 协议不变。

### 2.3 轨迹预处理与候选召回：批量向量化 + 图级状态复用

原瓶颈：
- 对每个轨迹点分别调用 `STRtree.query(point, ...)`，再在 Python 循环中对每条候选边逐一调用 `point.distance(line)`，产生大量 Python/GEOS 包装器开销。

现实现：
1. [recovery.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/recovery.py) 的 `observation_xy()` 批量投影整条轨迹。`Matcher.evaluate()` 让匹配与覆盖率共用原始坐标数组，只有候选搜索需要转换为 `ProjectedPoint`。恢复质量按时间顺序单独投影，运动分析和覆盖率共享该结果。
2. [candidates.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/candidates.py) 的 `CandidateIndex.candidates_batch()` 将全部观测点封装为数组，一次性完成批量 `STRtree.query(..., predicate="dwithin")` 与 C 层向量化 `shapely.distance()`，再按观测点分桶排序取 Top-K。单点 `candidates()` 保留供 `get_od()` 短路查找使用。
3. [matcher.py](../../projects/adsb-processing/src/adsb_processing/path_map/matcher.py) 在 `Matcher` 实例生命周期内复用 `CandidateIndex`、`@cached_property` 懒构建的 `_directed_router` 与 `lru_cache` 缓存的 `_runway_boundary`；解码路径直接构造 `Path(..., validate=False)`，跳过已由对偶图拓扑保证的重复校验。

```python
# projects/adsb-processing/src/adsb_processing/path_map/candidates.py
class CandidateIndex:
    def candidates_batch(
        self, points: Sequence[Point], radius: float, maximum: int
    ) -> list[list[Candidate]]:
        num_points = len(points)
        if num_points == 0:
            return []

        points_array = np.array(points, dtype=object)
        pairs = self.tree.query(points_array, predicate="dwithin", distance=radius)

        grouped: list[list[tuple[float, int]]] = [[] for _ in range(num_points)]
        if pairs.shape[1] > 0:
            obs_indices, line_indices = pairs[0], pairs[1]
            distances = shapely.distance(
                points_array[obs_indices], self._lines_array[line_indices]
            )
            for obs_idx, line_idx, dist in zip(
                obs_indices.tolist(), line_indices.tolist(), distances.tolist()
            ):
                if dist <= radius:
                    grouped[obs_idx].append((dist, line_idx))

        edge_ids = self.edge_ids
        result: list[list[Candidate]] = []
        for obs_idx, scored in enumerate(grouped):
            if not scored:
                result.append([])
                continue
            scored.sort()
            result.append(
                [
                    Candidate(obs_idx, edge_ids[line_idx], dist)
                    for dist, line_idx in scored[:maximum]
                ]
            )
        return result
```

### 2.4 批量多进程并行：面向 Windows `spawn` 优化的流式进程池

在 [batch.py](../../projects/adsb-processing/src/adsb_processing/path_map/batch.py) 中，`ParallelBatchMatcher` 为 CLI 离线跑批（[batch_matching.py](../../src/adsb_cli/batch_matching.py)）和工作台后台批量任务（[flight_match_tasks.py](../../src/airport_workbench/flights/match_tasks.py)）提供统一的并行执行引擎。

关键工程设计：
1. 轻量图初始化（规避不可 pickle 字段）：`AirportGraph` 的 OSM 溯源字段（`source_nodes` / `source_edges`）含只读 `MappingProxyType` 无法直接 pickle，且匹配阶段并不需要。主进程仅向 worker `initializer` 传递 `(airport_graph.graph, airport_graph.projection.srs)`（ZBAA 约 950KB，重建耗时 ~60ms），每个 worker 进程启动时构建一次 `Matcher` 并预热 `_directed_router`，后续跨 chunk 持续复用热 Dijkstra 缓存。
2. **轻量结果回传（避免 `Path` 携带整张图序列化）**：worker 仅返回 `_RawMatchOutcome`（携带 `edge_ids` 元组与标量元数据），主进程收到后调用 `raw.materialize(self.airport_graph)` 构造 `Path(airport_graph, edge_ids, validate=False)`。
3. Chunk 打包 + 有界并发流式窗口：按 `DEFAULT_CHUNK_SIZE = 32` 分批提交以摊薄 IPC 调度开销；通过 `max_in_flight = workers * 2` 限制在途任务数，避免将全量航班一次性载入内存；支持 `should_stop` 回调并在 `finally` 中取消未完成 future。

```python
# projects/adsb-processing/src/adsb_processing/path_map/batch.py
def _init_match_worker(graph_payload: tuple[Any, str], config: MatchConfig) -> None:
    global _WORKER_MATCHER
    raw_graph, projection_srs = graph_payload
    airport_graph = AirportGraph(raw_graph, Proj(projection_srs))
    matcher = Matcher(airport_graph, config)
    _ = matcher._directed_router  # Warm up dual-graph CSR once per worker process.
    _WORKER_MATCHER = matcher

class ParallelBatchMatcher:
    def _match_iter_parallel(
        self,
        flights: Iterable[tuple[str, Flight]],
        *,
        capture_system_errors: bool,
        should_stop: StopCheck | None,
    ) -> Iterator[MatchOutcome]:
        pool = self._ensure_pool()
        max_in_flight = self.workers * 2
        in_flight: set[_ChunkFuture] = set()
        chunk: list[_RawMatchInput] = []

        def _drain_completed() -> Iterator[MatchOutcome]:
            nonlocal in_flight
            done, pending = wait(in_flight, return_when=FIRST_COMPLETED)
            in_flight = pending
            for future in done:
                for raw in future.result():
                    yield raw.materialize(self.airport_graph)

        try:
            for key, flight in flights:
                if should_stop is not None and should_stop():
                    return
                chunk.append(_RawMatchInput.from_flight(key, flight))
                if len(chunk) >= self.chunk_size:
                    in_flight.add(pool.submit(_match_worker_chunk, chunk, capture_system_errors))
                    chunk = []
                    if len(in_flight) >= max_in_flight:
                        yield from _drain_completed()

            if should_stop is not None and should_stop():
                return
            if chunk:
                in_flight.add(pool.submit(_match_worker_chunk, chunk, capture_system_errors))

            while in_flight:
                if should_stop is not None and should_stop():
                    return
                yield from _drain_completed()
        finally:
            for future in in_flight:
                future.cancel()
```

## 3. 实测基准与等价性验证

所有基准均在 ZBAA 真实路网（`data/graphs/zbaa_final.json`）与真实 ADS-B 起降数据（`more_15_dep.csv`、`more_15_arr.csv`）上完成：

1. 单核算法优化前后对比（60 条真实航班：30 起飞 + 30 降落，1,749 观测点）：
   - 结果等价性：逐条比对路径边序列、状态、失败码与推断 OD，60/60 完全一致（0 差异）。
   - 冷启动耗时：`22.04s → 0.91s`（~24.1× 提速）。
   - 热缓存耗时：`0.54s → 0.28s`（单核稳态 ~212 航班/秒）。
2. 串行 vs 多进程等价性（400 条真实航班）：
   - 1 worker 与 8 workers 结果 400/400 完全一致（347 成功 / 53 预期失败）。
3. 大批量规模吞吐（3,000 条真实航班，500 条独立轨迹 × 6）：

| 模式 | 冷启动 3,000 条总耗时 | 冷启动吞吐 | 热池 1,000 条吞吐 |
|---|---:|---:|---:|
| 优化后单进程（1 worker） | 16.09s | 186.4 航班/秒 | ~210 航班/秒 |
| 多进程并行（4 workers） | 10.34s | 290.1 航班/秒 | 542.7 航班/秒 |
| 多进程并行（8 workers） | 12.37s | 242.6 航班/秒 | 965.0 航班/秒 |

## 4. 使用与调优建议

- 小批量 vs 大批量的冷启动权衡：Windows `spawn` 启动每个 worker 进程（含导入科学计算库、重建图与各自预热距离缓存）存在数秒固定开销。因此：
  - CLI 离线跑批（`adsb match batch`）：默认 `default_match_workers()` 取 `max(1, min(os.cpu_count() or 1, 12))`，跨 `arrival`/`departure` 共享同一进程池；小样本试跑（如 `--limit 20`）可传 `--workers 1` 避免进程启动开销，全量调参跑批可按需调高 `--workers`（如 `12` 或 `16`）或配置 `config.local.toml` 中的 `[batch].workers`。
  - 工作台后台跑批（`FlightMatchTasks`）：采用懒启动 + 跨任务常驻复用策略；进程池未启动时仅在单次提交 ≥ 64 条航班才启用多进程，池已热启动后 ≥ 16 条即复用热池，单条/少量点击匹配始终走主进程零延迟完成。可通过 `[workbench].match_workers` 覆盖并发数。
