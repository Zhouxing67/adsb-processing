# 边级状态对偶图 DTW 的 Max-Plus 矩阵形式化表述

本文档从代数与矩阵视角给出当前机场地面路径匹配算法（[edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py)、[router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py)、[viterbi.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/viterbi.py)）的严格数学表述，作为 [算法原理文档](edge_dtw.md) 与 [模块架构文档](path_map.md) 的形式化补充。

## 1. 状态空间与有向对偶图

设机场无向路网图为 $G = (V, E)$（已剔除自环与零长边）。将每条无向边 $E_k = \{u_k, v_k\} \in E$ 拆分为正反两条有向边，构成状态空间（对偶图顶点集）：

$$
\mathcal{S} = \{ s_0, s_1, \dots, s_{M-1} \}, \qquad M = 2|E|
$$

其中 $s_{2k} = (u_k, v_k)$，$s_{2k+1} = (v_k, u_k)$，边长均为 $\ell(s) > 0$。

构造转角剪枝后的有向对偶线图 $G^* = (\mathcal{S}, A)$：对任意两条首尾相连的有向边 $s_i = (u, w)$ 与 $s_j = (w, v)$，若其局部切线转角满足 $\theta(s_i, s_j) \le \theta_{\max}$（默认 $130^\circ$），则在 $G^*$ 中连一条有向弧 $(s_i, s_j) \in A$，弧权定义为目标有向边的长度：

$$
w(s_i, s_j) = \ell(s_j)
$$

## 2. 静态转移分数矩阵与发射分数向量

### 2.1 静态转移分数矩阵 $T$

记 $d_{G^*}(i, j) \in [0, +\infty]$ 为有向对偶图 $G^*$ 中从 $s_i$ 到 $s_j$ 的最短路径权重，约定：
- $d_{G^*}(i, i) = 0$（允许在同一有向边上原地驻留或继续滑行，代价为 $0$）；
- 若 $s_i$ 无法到达 $s_j$，则 $d_{G^*}(i, j) = +\infty$。

给定长度正则尺度 $L > 0$（对应 `length_scale_m`，默认 $50.0\text{ m}$），定义 $M \times M$ 的静态转移分数矩阵 $T \in (\mathbb{R} \cup \{-\infty\})^{M \times M}$：

$$
T_{i,j} = -\frac{d_{G^*}(i, j)}{L}
$$

其中 $T_{i,j} \in (-\infty, 0] \cup \{-\infty\}$ 表示从有向边 $s_i$ 转移到有向边 $s_j$ 的对数转移分数。该矩阵仅由机场路网几何与转角阈值决定，与具体观测点无关。

### 2.2 观测序列与发射分数向量 $e_t$

给定经空间索引过滤后的有效观测点序列 $(P_1, P_2, \dots, P_N)$。对第 $t$ 个观测点 $P_t$，令 $\mathcal{C}_t \subseteq \mathcal{S}$ 为搜索半径 $R$ 内 Top-$K$ 候选无向边展开后的有向边集合，$d(P_t, s_j)$ 为 $P_t$ 到边 $s_j$ 几何线段的 2D 欧氏距离。

定义第 $t$ 步的 $M$ 维发射分数列向量 $e_t \in (\mathbb{R} \cup \{-\infty\})^M$：

$$
e_t[j] =
\begin{cases}
-\dfrac{d(P_t, s_j)^2}{2\sigma^2} - \ln\!\big(\sigma\sqrt{2\pi}\big), & s_j \in \mathcal{C}_t \\[8pt]
-\infty, & s_j \notin \mathcal{C}_t
\end{cases}
$$

Phase 2 OD 边界层的统一表示：当 Phase 1 纯轨迹匹配未通过验收而进入 Phase 2 时（见 [matcher.py](../../projects/adsb-processing/src/adsb_processing/path_map/matcher.py)），只需在观测序列首尾分别插入虚拟层 $t = 0$ 与 $t = N+1$，令 $e_0[j] = 0$（若 $s_j \in \mathcal{B}_{\text{start}}$，否则 $-\infty$），$e_{N+1}[j] = 0$（若 $s_j \in \mathcal{B}_{\text{end}}$，否则 $-\infty$），其余递推公式完全不变。

## 3. Max-Plus 半环（热带代数）基础

为了将 Viterbi 动态规划写成紧凑的矩阵-向量乘法形式，我们在 Max-Plus 半环 $(\mathbb{R} \cup \{-\infty\}, \oplus, \otimes)$ 上定义运算：

- 加法 $\oplus$：$a \oplus b = \max(a, b)$，加法零元为 $-\infty$（满足 $a \oplus (-\infty) = a$）；
- 乘法 $\otimes$：$a \otimes b = a + b$，乘法单位元为 $0$（满足 $a \otimes 0 = a$，且 $a \otimes (-\infty) = -\infty$）；
- 矩阵-向量乘：对 $A \in (\mathbb{R} \cup \{-\infty\})^{M \times M}$ 与 $\mathbf{v} \in (\mathbb{R} \cup \{-\infty\})^M$，定义：

$$
(A \otimes \mathbf{v})_j = \bigoplus_{i=0}^{M-1} \big(A_{j,i} \otimes v_i\big) = \max_{0 \le i < M} \big(A_{j,i} + v_i\big)
$$

### 常见直觉误区澄清

| 常见直觉写法 | 为什么不准确 | 严格修正 |
|---|---|---|
| 普通矩阵乘法 `T * C1 + score1` | 普通乘法是 $\sum_i T_{j,i} x_i$（求和），且把 `score1` 拆到了矩阵乘外部，未与对应前驱转移分先配对 | 使用 Max-Plus 乘法 $T^\top \otimes \mathbf{v}_{t-1}$，先配对相加 $v_{t-1}[i] + T_{i,j}$ 再对 $i$ 取 $\max$ |
| 用 `0/1` 候选向量 `C` 掩码 | 在对数空间（Max-Plus 代数）中，`0` 代表无惩罚（乘法单位元）而非屏蔽 | 非候选状态在发射向量中置为 $-\infty$（Max-Plus 零元），自然被 $\max$ 屏蔽 |
| `reverse(argmax(score2, score1))` | 独立对每层取 `argmax` 是局部贪心，全局最优路径在第 $t$ 步的状态未必是 $\arg\max \mathbf{v}_t$ | 每步记录回溯指针 $p_t[j] = \arg\max_i (v_{t-1}[i] + T_{i,j})$，从终点最优状态反向追踪 |

## 4. 进港航班的严格数学表述

进港航班全程不允许原地折返（[edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py) 中的 `decode_arrival_route`），其模型是定义在 $\mathcal{S}$ 上的一阶齐次隐马尔可夫解码问题。

### 4.1 全局优化目标

求解状态索引序列 $(i_1^*, i_2^*, \dots, i_N^*) \in \{0, \dots, M-1\}^N$，最大化发射对数似然与转移惩罚之和：

$$
(i_1^*, \dots, i_N^*) = \arg\max_{(i_1, \dots, i_N)} \left( \sum_{t=1}^{N} e_t[i_t] + \sum_{t=1}^{N-1} T_{i_t, i_{t+1}} \right)
$$

### 4.2 前向递推与回溯

1. 初始化（$t = 1$）：
   $$
   \mathbf{v}_1 = e_1
   $$

2. 前向递推（$t = 2, \dots, N$）：
   $$
   \mathbf{v}_t = e_t + \big(T^\top \otimes \mathbf{v}_{t-1}\big)
   $$
   按分量展开为：
   $$
   v_t[j] = e_t[j] + \max_{0 \le i < M} \big( v_{t-1}[i] + T_{i,j} \big)
   $$
   并同步记录回溯指针向量 $\mathbf{p}_t \in \{0, \dots, M-1\}^M$：
   $$
   p_t[j] = \arg\max_{0 \le i < M} \big( v_{t-1}[i] + T_{i,j} \big)
   $$

   关于马尔可夫性：由于一阶马尔可夫性，任意长度 $N$ 的序列都完全由上述相邻两步的递推式归纳刻画；当 $N = 2$ 时，即退化为 $\mathbf{v}_1 = e_1$、$\mathbf{v}_2 = e_2 + (T^\top \otimes \mathbf{v}_1)$、$i_2^* = \arg\max_j v_2[j]$、$i_1^* = p_2[i_2^*]$。

3. 终止与回溯：
   若 $\max_{0 \le j < M} v_N[j] = -\infty$，则无可行路径（抛出 `NetworkXNoPath`）；否则：
   $$
   i_N^* = \arg\max_{0 \le j < M} v_N[j], \qquad i_{t-1}^* = p_t[i_t^*] \quad (t = N, N-1, \dots, 2)
   $$
   反转后得到最优锚定有向边序列 $(s_{i_1^*}, s_{i_2^*}, \dots, s_{i_N^*})$。

### 4.3 连续路径重构（Stitching）

记 $\pi_{G^*}(s_a, s_b)$ 为 $G^*$ 中从 $s_a$ 到 $s_b$ 的最短路径去掉起点 $s_a$ 后的有向边序列（当 $s_a = s_b$ 时为空序列），最终输出的连续有向路径为序列拼接（$\Vert$）：

$$
\mathcal{P}^* = \big(s_{i_1^*}\big) \;\Vert\; \pi_{G^*}(s_{i_1^*}, s_{i_2^*}) \;\Vert\; \cdots \;\Vert\; \pi_{G^*}(s_{i_{N-1}^*}, s_{i_N^*})
$$

随后经 `Path.trim_runway_edges()` 裁剪头部（进港）或尾部（离港）连续跑道滑跑边，得到最终地面滑行路径。

## 5. 扩展：离港航班的分块矩阵表述

离港航班允许在机位推出区半径 $R_{\text{pushback}}$ 内执行至多一次原地 $180^\circ$ 推出折返（`decode_departure_route`）。这等价于将状态空间扩充为积状态空间 $\widetilde{\mathcal{S}} = \mathcal{S} \times \{0, 1\}$（维度 $2M = 4|E|$），其中 $r = 0$ 表示尚未折返，$r = 1$ 表示已使用唯一折返机会。

定义反向边置换矩阵 $P_{\text{rev}} \in \{0, -\infty\}^{M \times M}$（在 Max-Plus 意义下将每对互逆有向边 $s_{2k} \leftrightarrow s_{2k+1}$ 互换，置换位置为 $0$，其余为 $-\infty$），以及折返惩罚 $\delta = -P_{\text{rev\_m}} / L$（默认 $-40/50 = -0.8$）。

记第 $t$ 步的扩充状态得分向量为 $\tilde{\mathbf{v}}_t = \begin{bmatrix} \mathbf{v}_t^{(0)} \\ \mathbf{v}_t^{(1)} \end{bmatrix}$，发射向量为：

$$
\tilde{e}_1 = \begin{bmatrix} e_1 \\ -\boldsymbol{\infty} \end{bmatrix}, \qquad
\tilde{e}_t = \begin{bmatrix} e_t \\ e_t \end{bmatrix} \quad (t \ge 2)
$$

第 $t-1 \to t$ 步的 $2M \times 2M$ 分块转移矩阵 $\widetilde{T}^{(t)}$ 具有上三角块结构（保证 $r$ 只能由 $0 \to 1$ 不可逆跃迁一次）：

$$
\widetilde{T}^{(t)} =
\begin{cases}
\begin{bmatrix}
T & (\delta + P_{\text{rev}} \otimes T) \\
-\boldsymbol{\infty} & T
\end{bmatrix}, & \|P_{t-1} - p_{\text{origin}}\| \le R_{\text{pushback}} \quad \text{（推出区内允许折返）} \\[14pt]
\begin{bmatrix}
T & -\boldsymbol{\infty} \\
-\boldsymbol{\infty} & T
\end{bmatrix}, & \|P_{t-1} - p_{\text{origin}}\| > R_{\text{pushback}} \quad \text{（推出区外禁止折返）}
\end{cases}
$$

对应的前向递推形式与进港完全统一：

$$
\tilde{\mathbf{v}}_t = \tilde{e}_t + \Big(\big(\widetilde{T}^{(t)}\big)^\top \otimes \tilde{\mathbf{v}}_{t-1}\Big)
$$

回溯时，唯一的 $r: 0 \to 1$ 跃迁步即标识了推出折返发生的精确位置，重构路径时在该步插入翻向后的边 $\operatorname{rev}(s_{i_{t-1}^*})$ 再拼接 $\pi_{G^*}$。

## 6. 数学对象与代码实现的等价对照

实际代码并未显式分配 $2|E| \times 2|E|$ 稠密矩阵，而是通过稀疏切片 + 按需缓存实现与上述全维 Max-Plus 递推严格等价的计算：

| 数学对象 | 代码位置 | 工程等价实现 |
|---|---|---|
| 状态空间 $\mathcal{S}$（$M = 2|E|$） | [router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py) `DirectedNetworkRouter._edge_list` | 每条非零长无向边展开为 `(u, v, key)` 与 `(v, u, key)` 并分配紧凑下标 `0..M-1` |
| 有向对偶图 $G^*$ | [router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py) `_build_dual_graph()` | 同时构建 `nx.DiGraph` 与 `scipy.sparse.csr_matrix` |
| 转移矩阵 $T$ 的第 $i$ 行 | [router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py) `distance_array_from_index()` | 懒加载单源 `csgraph_dijkstra` 并缓存为长度 $M$ 的 `np.ndarray` |
| 发射向量 $e_t$（仅非 $-\infty$ 项） | [candidates.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/candidates.py) + [edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py) `_build_emission_layers()` | `STRtree` 批量召回 Top-$K$ 候选并计算 `observation_log_score` |
| Max-Plus 乘 $T^\top \otimes \mathbf{v}_{t-1}$ | [edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py) `_best_predecessors_matrix()` | 切片出 `(num_sources, num_targets)` 子矩阵，NumPy 广播 `scores_arr - dist_mat * inv_scale` 后沿 `axis=0` 取 `argmax` |
| 前向递推与回溯 | [viterbi.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/viterbi.py) `viterbi()` | 通用分层 DP 引擎，维护 `scores` 与 `backrefs` |
| 路径拼接 $\pi_{G^*}$ | [router.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/router.py) `route_tail()` + [edge_dtw.py](../../projects/adsb-processing/src/adsb_processing/path_map/engine/edge_dtw.py) | 带 50,000 项 LRU 缓存的 `nx.shortest_path` 懒还原 |
