# PEK 2024 年 7–12 月历史便携包业务规则研究报告

> **研究范围与性质声明**
> 本文基于 [AGENTS.md](../../AGENTS.md)、[roadmap.md](roadmap.md) 及 `src/PEK_202407_12_portable/` 源码开展纯业务规则研究，不涉及业务代码、数据库、路线图或测试修改。
> 全文严格区分三类陈述：
> - **【源码事实】**：直接从源码、常量、公式及断言中核实的行为，均附精确路径与行号（路径均相对于 `src/PEK_202407_12_portable/`，除非另有说明）。
> - **【经验假设】**：历史脚本中未作理论证明或仅凭 2024 年 7–12 月 PEK 样本经验设定的阈值、统计口径、模型代理标签或分布前提。
> - **【改进建议】**：面向本项目通用化、无泄漏、去特判落地时的重构与校准建议。

---

## 1. 原始脚本的数据血缘与执行依赖

### 1.1 三层运行模式与总数据流

**【源码事实】** 便携包包含三套不同粒度的历史执行链，核心区别在于是否从原始 ADS-B 逐点轨迹重算：

1. **无轨迹点便携复现链（默认入口）**：`reproduce.py:L105-L140`
   - `01_V4至V5`：`replay_v5.py:L17,L56-L59` → 依次执行 `source/upstream/work/v5ind_baseline.py` → `v5build.py` → `v5ind_check.py`，从 `PEK_stand_changes_v4.zip`、`PEK_v4_review.zip` 与 `v4sta_arrival_candidates.csv` 重建 11 份 V5 CSV。
   - `02_七月`（`reproduce.py:L117-L118`）：在 `july/` 下依次执行 `route15` → `flight15` → `make_trunk` → `sort_stems` → `splice_ext` → `decide` → `newout` → `r2alerts` → `r2datachk`。此链通过 `july/context07.py` 读取由 `extras/freeze_july.py:L20-L52` 预先冻结的无逐点 JSON（`flight_evidence.json`、`sheetAll.json`、`windows.json`、`rscore.json`、`near_ap.json`、`poolfit.json`、`agent_tow.json`）。
   - `03_八至十二月`（`reproduce.py:L121-L125`）：在 `aug_dec/` 下依次执行 `v_index` → `geo/topo` → `base/base_builder 08..12` → `track/check_supp` → `qa/cross_78` → `produce`（无参）→ `produce 08..12` → `qa/finalqa` → `qa/verify_counts`。此链直接消费预冻结的 `query08..12.json`、`match08..12.json`、`track/risk.json`、`track/supp.json`。
   - `04_半年合并与节点展开`（`reproduce.py:L127-L136`）：`source/pack/merge.py` → `paths.py:expand()` → `excel_portable.py:rebuild()`。
2. **原始轨迹重算链（7–12 月下游）**：`extras/from_raw.py:L30-L36` → `source/run.py:L124-L163`
   - `00_原始轨迹缓存`：`source/raw_cache.py` 从 `adsb_data_2024-07..12-2.csv` 重建 `july_tracks.pkl` 与 `tracks_08..12.pkl`（仍依赖 6 月边界文件 `adsb_data_2024-06-2.csv` 及已产出的 V4/V5 与辅助证据）。
   - `02_七月`（`source/july/run.sh:L18-L46`）：`prepare` → `tracks` → `bound_points` → `bound_eval` → `combine/probe/finish/data/compact` → `towraw4` → `towrun` → `towprepare` → `route15` → `flight15` → `make_trunk` → `sort_stems` → `splice_ext` → `agent_tow_finish` → `getwin2` → 编译 `route_dist.c` 为 `route_dist.dylib` → `newcompare` → `newfit` → `nearap` → `poolfit` → `decide` → `newout` → `r2alerts` → `r2datachk`。
   - `03_八至十二月`（`source/aug_dec/pipeline.sh:L33-L53`）：`v_index` → `geo/topo` → `base/base_builder` → `track/extract` → `track/risk` → `track/supp_prepare` → `track/supp_final` → `track/check_supp` → `qa/cross_78` → `produce`（无参生成 `paired_labels.json`）→ 逐月 `core.py <m>` + `produce.py <m>` → `qa/finalqa` → `qa/verify_counts`。
3. **上游研究工程（原始 ADS-B → V1/V2 → V3/V4 → V5）**：`source/upstream/README.md:L32-L44`
   - 缓存与边界：`extract_july.py`、`cache.py`、`boundary.py` → `ground07..12.csv`。
   - 既有外部资料归并：`existing_extract.py`、`complete_july.py`、`finalize_july.py`、`refine_july.py`。
   - OD 与过站初轮：`rwy.py`、`sites.py` → `align.py` → `rwy_supplement.py`、`rwy_join.py`、`endpoint_training.py` → `turn.py` → `proxies.py` → `pair_extension.py` → `conflicts.py` → `time_model.py` → `export_pek.py`。
   - 六时刻与冲突裁决：`wheel.py`、`prior_exit.py`、`edge_b.py`、`edge_train.py`、`block_train.py`、`block_durations.py`、`block_sparse.py`、`block_remaining.py`、`block_merge.py` → `late.py`、`edge_late.py`、`sparse_wheel.py`、`recheck.py`、`edge_review.py`、`final_cal.py`、`final_model.py` → `resolve.py`（与 `check_duptrack.py` 存在跨轮依赖）、`check_overlap.py`、`export_times.py`。
   - 进港深挖、换位 V3/V4 与 V4 复核：`zpair_*`、`zpeek_jump` → `za_*` → `tow_*` → `v3_*` → `pek_confidence_v4.py` → `v4sta_check.py`、`v4blk_audit.py`、`v4rwy_angles.cpp`、`v4rwy_*`、`v4_review.py` → `v5ind_baseline.py`、`v5build.py`、`v5ind_check.py`。

```mermaid
flowchart TD
    RAW["原始 ADS-B (06-12月) + 外部归档/汇总"] --> UP["上游研究工程 (work/*)"]
    UP --> V4["V4 底表与复核包 (209,647 行 / 104,441 对)"]
    V4 --> V5["V5 底表 (replay_v5 / v5build)"]
    CAND["7月既有候选匹配 (含路径.csv, 30,878 行)"] --> JQC["7月首轮与次轮质检 (towrun -> route15)"]
    V5 --> JQC
    JQC --> JLIB["7月参考路径库 (25,372 航班 / 4,246 Stem / 9,139 Exact / 3,196 Link)"]
    JLIB --> JINF["7月五级回退推断 (decide.py -> +2,593 架次)"]
    V5 --> AD_BASE["8-12月自然月归属/去重/过站 (base_builder)"]
    AD_BASE --> AD_RISK["轨迹提取/风险拦截/133条补充 (extract/risk/supp)"]
    AD_RISK --> AD_INF["8-12月三级回退推断 (core/grade/produce)"]
    JLIB --> AD_INF
    JINF --> MERGE["半年合并与节点展开 (merge.py + paths.py, 209,976 架次)"]
    AD_INF --> MERGE
```

### 1.2 关键数据口径变化

**【源码事实】**
- V4/V5 底表共 **209,647** 行（按早期工程归月口径）与 **104,441** 对过站（`input_audit.md:L10,L40-L41,L57-L58`）。
- 7–12 月最终合并表共 **209,976** 架次（按自然月 `PEK_event_local` 归属、补入跨月边界架次并做同机同方向同秒去重），其中原匹配 **25,372**（全部来自 7 月）、推断 **80,271**、有主路径 **105,643**、完整路径 **97,189**、仅主段 **8,443**、主段+连接段未定全程 **11**（全部来自 7 月接点拼接）、未匹配 **104,333**、疑似拖拽 **1,250** 架次（625 对）（`paths.py:L20-L21`、`source/pack/merge.py:L53-L55`）。

---

## 2. 核心业务规则、公式、参数与物理单位

### 2.0 基础坐标系与物理单位约定

**【源码事实】**
- 原始轨迹元组（`tracks_MM.pkl` / `july_tracks.pkl`）：`(p_time [Unix 秒 s], lon [deg], lat [deg], height [m, 气压/几何高度], speed [km/h])`（`source/upstream/work/wheel.py:L66-L68,L74`、`source/july/towrawcheck.py:L16`）。
  - 注意：`1 kt = 1.852 km/h`，源码中常见 `1.852 / 3.704 / 5.556 / 7.408 / 11.112 / 18.52 / 20.372 km/h` 分别对应 `1 / 2 / 3 / 4 / 6 / 10 / 11 kt`。
  - **重要对比**：本项目 `public.adsb_observations.groundspeed` 单位为 **节（kt）**（`sql/schema/create_core_tables.sql:L7`），落地时必须显式换算。
- 局部平面投影尺度在历史脚本中**并不统一**：
  - `N = 111195.0 m/deg`、`E = 111195.0 * cos(radians(40.08)) ≈ 85080.5 m/deg`（`source/upstream/work/rwy.py:L9`、`source/july/bound_funcs.py:L5`、`source/aug_dec/track/risk.py:L16`）。
  - `E = 85200 m/deg`、`N = 111200 m/deg`（`source/july/rawcheck.py:L14`、`source/aug_dec/track/extract.py:L13`）。
  - `E = 85000 m/deg`、`N = 111195 m/deg`（`source/upstream/work/boundary.py:L4`、`align.py:L47`、`turn.py:L20`、`proxies.py:L12`）。
- **【改进建议】** 本项目应统一通过 `AirportGraph.project_shape` / 局部投影坐标（单位：米）计算距离，废弃手写经纬度线性比例常数。

---

### 2.1 质检规则（轨迹清洗、窗口裁剪、跳变与端点校验）

#### A. 原始地面轨迹过滤与无跳变子序列（LIS）
**【源码事实】**
1. **地面点过滤**（`source/july/towrawcheck.py:L12-L16`、`source/aug_dec/track/extract.py:L75-L78`）：
   - 空间包围盒：`116.55 < lon < 116.65`、`40.033 < lat < 40.128`（PEK 硬编码）。
   - 运动学与高度：`height == 0`、`0 <= speed <= 110 km/h`（≈ 59.4 kt）。
   - 相对时间窗：`-30 <= (t - event_epoch) * sg <= 129600 s`（即事件前 30 s 至事件后 36 h；`sg = +1` 进港，`-1` 离港）。
2. **非零恒定气压高度兜底**（`source/july/getwin2.py:L27-L33`、`source/aug_dec/track/extract.py:L78,L95-L102`、`source/aug_dec/core.py:L49-L52`）：
   - 当主地面流（`height == 0`）在滑行窗 `[lo, hi]` 内点数 `< 3` 时，扫描 `0 < height <= 200 m` 且 `0 <= speed <= 95 km/h` 的点，取窗内众数高度 `h`。
   - 接受条件：同高度窗内点数 `>= 6`、时间跨度 `>= 90 s`、最小速度 `<= 12 km/h`，且机位端距机位锚点 `<= 165 m`（7 月）或 `<= 100 m`（8–12 月）。
3. **最长无跳变子序列 `lseq`**（`source/july/getwin2.py:L12-L18`、`source/aug_dec/track/extract.py:L14-L36`）：
   - 合法转移边：
     $$t_q > t_p \quad\land\quad \text{dist}(p, q) \le 40 \cdot (t_q - t_p) + 45 \quad [\text{m}]$$
   - 其中 `40 m/s`（144 km/h）为地面滑行/高速脱离速度上限，`45 m` 为单次定位误差容限。若存在任意相邻跳变，使用 $O(n^2)$ DP 提取最长合法子序列。
4. **空间抽稀 `slim`**（`source/july/newcompare.py:L18-L24`、`source/aug_dec/core.py:L26-L31`、`extras/freeze_july.py:L43-L45`）：
   - 轨迹先统一按 **跑道端 → 机位端** 定向（进港正序、离港反序，`getwin2.py:L40`、`core.py:L48`）。
   - 从首点起仅保留距上一保留点欧氏距离 `>= 25 m` 的点；若抽稀后末点距真实末点 `> 5 m`，用真实末点替换抽稀末点（保持抽稀点数不变，锁定机位端）。

#### B. 既有物理匹配的质检准入（7 月 `towrun.py` + `route15.py`）
**【源码事实】**
1. **首轮机坪局部观测拦截**（`source/july/towraw4.py:L7-L26`、`towrun.py:L54-L63`）：
   - 在 `[d.start, d.end]` 内同时满足：点数 `>= 5`、去重坐标 `>= 4`、距本机位最大距离 `<= 350 m`、相对首点最大位移 `>= 100 m`、最大速度 `<= 25 km/h`、距所有跑道轴线最小距离 `>= 180 m`、跨度 `>= 90 s` → 标记 `'机坪局部观测'`（拦截，不准入参考库）。
2. **首轮轮挡外移动与异位停点**（`source/july/towrun.py:L47-L53`）：
   - 滑行窗与轨迹区间无交集（`inwin <= 0`）→ `'时窗不相交'`。
   - 轮挡外 `> 60 s`（`sg*(t - bl) > 60`）存在 `>= 3` 个去重位置且相对首点位移 `>= 100 m` → `'轮挡外移动'`。
   - 存在静止簇（`speed <= 1.852 km/h`、半径 `<= 20 m`、间隔 `<= 90 s`、`>= 3` 点、持续 `>= 60 s`）靠近另一机位 `<= 30 m` 且距本机位 `> 100 m` → `'轮挡附近待核'`。
3. **次轮路径放行硬阈值**（`source/july/route15.py:L3-L18`、`july/route15.py:L3-L17`）：
   - 取轨迹与 `[d.start, d.end]` 及 `[min(bl, ed), max(bl, ed)]` 的交集 `ps`：
     - 基本规模：`len(ps) >= 5`、`unique_xy(ps) >= 4`、`max(dist(q, ps[0])) >= 100 m`。
     - 上游高风险标签：不得含 `('起降较原值偏移','时长异常','多次越界','近远属性冲突')`。
     - **机位端偏离**：$\text{standdist} > 80 + 10 \cdot |t_{\text{stand}} - t_{\text{block}}|$ [m] → 拒绝（`10 m/s` 容忍推进速度）。
     - **跑道端偏离**：$\text{rwygap} > 150 + 20 \cdot |t_{\text{rwy}} - t_{\text{edge}}|$ [m] → 拒绝（`20 m/s` 容忍推进速度）。
     - **相邻跳变**：$\max_i \big(\text{dist}(p_{i+1}, p_i) - 40 \cdot (t_{i+1} - t_i)\big) > 45\text{ m}$ → 拒绝。
     - **时长与路程不符**：$L_{\text{path}} > 40 \cdot |t_{\text{block}} - t_{\text{edge}}| + 45\text{ m}$ → 拒绝（使用轮挡与跑道边界间时长，不含跑道占用时间）。

**【经验假设】** 端点容限 `80 + 10*dt` 与 `150 + 20*dt`、跳变 `40*dt + 45`、移动范围 `100 m`（按距首点距离而非点集直径）均为 PEK 滑行道尺度下的经验阈值；非零高度兜底假设 ADS-B 地面偶发固定气压偏移在 `0..200 m` 内且恒定。

---

### 2.2 路径分解规则（Stem / Exact / Link 与接点拼接）

**【源码事实】**
1. **统一方向与分组**（`source/july/branch.py:L9-L26`、`july/branch.py:L9-L26`）：
   - 仅对通过 `route15` 质检的去重 `Exact` 路径（9,139 条，覆盖 25,372 架次）分解。
   - 节点序列统一按 **跑道端 → 机位端** 对齐（进港正向、离港反转），按 `(direction, runway, apron)` 分组（`restrict=True`）。
   - **重要细节**：历史脚本仅比较**节点编号序列**，未区分平行边键（`edge.key_`）。
2. **最长优先贪心前缀聚类**（`branch.py:L22-L48`、`make_trunk.py:L10-L22`）：
   - 组内按 `(-edge_count, path_id)` 降序选未分配种子 `i`，边数 $L = \text{len}(\text{seq}_i) - 1$。
   - 生产参数：`ratio = 80`（即 `0.80`），`K = None`（未启用最大尾差限制）。要求共享前 $m = \lceil 0.80 \cdot L \rceil$ 条边（即 $m+1$ 个节点）。
   - **多机位约束**（`branch.py:L45`）：若候选簇内所有未分配路径仅属于 **1 个机位**，则不聚簇，仅保留当前种子 `i` 为独立 `Stem`（`'单独保留'`，无 `Link`），其余成员继续参与后续选种；仅当涉及 `>= 2` 个不同机位时合并为 `'共享主段'`。
   - 主路径 `Stem` = 整簇最长公共前缀（`overlap(g)`，`branch.py:L19-L21`），末公共节点为 `junction_node`；各成员剩余靠近机位的分支还原真实行驶方向后为 `Link`（去重后按 `(dir, apron, stand, nodes)` 排序编号 `C0001..C3196`，`make_trunk.py:L26-L38`）。
3. **拓扑无损拼接不变量**（`make_trunk.py:L30`、`paths.py:L74-L81`、`aug_dec/qa/finalqa.py:L12-L21`）：
   - 进港：`stem[-1] == link[0]` 且 `stem + link[1:] == exact`；
   - 离港：`link[-1] == stem[0]` 且 `link + stem[1:] == exact`；
   - 单独保留：`link is None` 且 `stem == exact`；
   - 共享主段覆盖率：`(len(stem) - 1) >= 0.80 * (len(exact) - 1)`。
4. **接点拼接候选生成（仅 7 月）**（`source/july/splice_ext.py:L17-L74`）：
   - 针对无直接匹配样本的 `(dir, stand, runway, apron)`，从同 `(dir, stand, apron)` 既有 `Exact` 路径中向跑道方向截取至已知 `junction_node` 的机位侧子臂 `arm`，与同 `(dir, runway, apron, junction_node)` 的无环 `'共享主段'` 拼接。
   - 硬约束：拼接后无节点重复（`len(set(q)) == len(q)`）、接点处转向三元组 `(a[-2], a[-1], b[1])` 在历史全量 `Exact` 路径中实际出现过（`turns[dir] > 0`，`L60`）、主段边占比 `>= 0.80`（`L69`）。
   - 排序优先级：`exists_in_Link_table` → `-(main_n * link_n)` → `-turn_n` → `nedge` → `main_id`（`L74`）。

**【改进建议】** 正式实现（阶段 1A）按路线图改用完整有向边（含平行边键 `key_`）比较是必要改进；同时建议将 `splice_ext.py` 的无环检验、历史转向三元组检验与主段边占比 `>= 0.80` 约束显式纳入阶段 3A Level 2 规范。

---

### 2.3 过站配对规则（Turnaround）

**【源码事实】**
1. **严格时序配对**（`source/upstream/work/turn.py:L14-L23`）：
   - 仅使用 `physical_primary == True` 且注册号非空的记录（7 月初另从外部表补入 6 月末 6 h 内进港，`actual_arrtime > min_epoch - 21600 s`）。
   - 按 `(registration, event_epoch, operation)` 排序，仅配对紧邻的 `(arrival, departure)` 同注册号对。
   - 时长口径：`interval = (dep_event - arr_event) / 60 min`；`dwell = (dep_block - arr_block) / 60 min`。
2. **短过站（3 h）强先验与风控**（`turn.py:L21-L22,L42-L52`）：
   - 3 h 规则：`0 < dwell <= 180 min`（`block_3h`），若缺轮挡则回退 `0 < interval <= 180 min`（`event_3h`）。
   - 风险拦截（`check_pair`）：任一端存在 `same_aircraft_event`、或 `interval < 12 min`、或 `dwell < 5 min`、或两端均为低速（`<= 3.71 km/h`）有轮挡但端点间距 `sep > 150 m`。
   - 机位传递位置否决（`position_conflict`）：若待补端有可靠停点（`archive_transition / transition / stop_near_stand`）且距对侧机位中心 `> 95 m`，禁止传递机位（`L46-L48`）。
3. **长过站（3–24 h）空间护栏扩展**（`source/upstream/work/pair_extension.py:L15-L27`）：
   - 仅当 `event_gap_min <= 1440 min`（24 h）、`connected == 1`、`jump == 0`、`dwell >= 5 min`（或缺失）且对侧有原始机位时，按验证一致率 `>= 98%`（`n >= 100`）放行三类规则：
     - `ground_time_3h`：`dwell in [5, 180] min` 且 `dist <= 80 m`（或缺失）；
     - `near_same_stand`：`dist <= 30 m`、趋近量 `toward > dist + 8 m`、`end_kmh < 13 km/h`；
     - `approach_same_stand`：`30 < dist <= 65 m`、`toward > dist + 18 m`、`end_kmh < 17 km/h`、`event_gap_min <= 360 min`。
4. **最终过站硬约束与对称性**（`aug_dec/base/base_builder.py:L178-L182`、`aug_dec/qa/finalqa.py:L111-L124`、`source/upstream/work/v5turn_verify.py:L77-L88`）：
   - 双方均为 `both_primary` 且无 `shared_with`；双向互指唯一；同注册号异方向；**严格满足** `300 s <= AOBT - AIBT <= 86400 s`（5 min 至 24 h），且全六时刻严格递增 `ALDT < runway_exit < AIBT < AOBT < runway_entry < ATOT`。

---

### 2.4 共轨与重复架次识别（Duptrack & Physical Dedup）

**【源码事实】** 历史体系实际存在**三层**重复/共轨机制：
1. **同机同方向同秒物理去重**（`source/upstream/work/align.py:L10,L31-L40`、`aug_dec/base/base_builder.py:L88-L102`）：
   - 键：`(registration, operation, event_epoch)`。保留原始机位+跑道非空数最多的记录为 `physical_primary = True`；从记录剔除至 `Excluded.json`（原因 `'同机同方向同秒重复'`）；若别名间原始机位/跑道唯一则互通，冲突则标 `'alias_conflict'`。
2. **跨架次精确轨迹哈希共轨**（`source/upstream/work/check_duptrack.py:L2-L18`、`resolve.py:L101-L118`）：
   - 同月内对点数 `>= 5` 的架次计算 `hash(tuple(sorted(set(track_points))))`（5 元组完全一致）。
   - 若同哈希组并非 `same_aircraft_event`（不同航班/方向/时刻共享同一段轨迹），互记 `shared_with`；其中缺乏独立 `wheel_track` 的从记录（`shared & raw`）置 `withheld = True`、`usage_primary = False` 并清空全部时刻。
3. **高比例点集重合共轨**（`source/upstream/work/check_overlap.py:L18`）：
   - 补充识别点集重合度 `> 60%` 的跨架次共轨并进入 `withheld` 隔离。
4. **下游隔离**（`aug_dec/v_index.py:L21-L29`、`source/aug_dec/track/extract.py:L81-L84`、`risk.py:L68-L69`）：
   - 凡 `shared_with` 非空或非 `usage_primary`/`physical_primary` 者，在轨迹提取阶段即分流至 `XX_shared.json` 并在 `risk.json` 中硬拦截，禁止参与参考库与路径推断。

**【改进建议】** 废弃 `check_duptrack.py:L10` 中依赖进程随机种子的 Python `hash()`；统一采用确定性哈希（如 SHA-256 精确重合）+ 明确定义的点集包含/Jaccard 重合度（如 `>= 60%` 且共享点数 `>= 5`）两级共轨判定。

---

### 2.5 机位变更 / 疑似拖拽判定（Stand Change & Suspected Tow）

**【源码事实】**
1. **核心证据条件**（`source/upstream/work/tow_pair_ref.py:L36-L43`、`v3_eval.py:L27-L40`、`v3raw.py:L28-L41`）：
   - 过站两端均 `both_primary` 且无 `shared_track`；两端机位非空且 `arrival_stand != departure_stand`；`dep_end_epoch > arr_end_epoch`；`dwell_est_min in [5, 1440] min`。
   - 两端近机位低速端点（`进近位`/`离近位`）：`end_kmh <= 3.704 km/h`（2 kt）、距各自指定机位中心 `<= 20 m`、`connected == 1`、`jump == 0`。
   - 零速停稳核查（`v3raw.py:L28-L41`）：统计距本机位 `<= 20 m`、距次近机位余量 `d2 - d1 >= 10 m`、连续间隔 `<= 75 s` 的 `speed == 0` 点数（`进零速数`、`离零速数`），并检查是否存在持续 `>= 10 s` 且含零速点的其他机位停点（要求为 0）。
2. **四类采纳条件**（`source/upstream/work/v3export.py:L18-L22`）：
   - `原始机位和两端低速位置`：双原机位 + 双端近位 + 机位中心距 `sep >= 100 m`；
   - `推断初停机位和两端低速位置`：含推断机位 + 双端近位 + `sep >= 100 m`；
   - `相邻机位两端均有零速位置`：`sep < 100 m` + 双原机位 + 双端近位 + **两端均至少 1 个零速点**；
   - `跳点前停稳和后续离位位置`：单架次特判（`07-26705`，应舍弃）。
3. **V4 置信度三级划分**（`source/upstream/work/pek_confidence_v4.py:L14-L25`）：
   - **`高`**：进港为原始机位（`reported`）且 `sep >= 100 m` 且两端均有零速点（`a & d`）且 `max(rad_a, rad_d) <= 15 m`；
   - **`中`**：不满足高，但 `max(rad_a, rad_d) <= 20 m` 且至少一端有零速点（`a or d`）且（进港原始或进港有零速点）；
   - **`低`**：其余已标机位变更过站对。
4. **面向路径库的四态标签**（`aug_dec/base/base_builder.py:L184`、`aug_dec/produce.py:L13-L19`）：
   - `未见换位`（`same_stand`）：配对成功且两端机位一致；
   - `疑似拖拽`（`suspected_tow`）：配对成功、异机位且通过上述机位变更认定（全期 625 对 / 1,250 架次）；
   - `异位待核`（`mismatch_unconfirmed`）：配对成功、异机位但缺乏双端近位/零速证据；
   - `信息不足`（`insufficient`）：未配对或至少一端机位缺失。
   - **硬业务约束**：无拖车作业单，严禁拼接机位间拖行路径；`疑似拖拽` / `异位待核` 在下游路径推断中强制提高端点门槛、降级置信度并禁止邻位/频次推断（`source/july/decide.py:L17-L18,L78-L79`、`source/aug_dec/core.py:L65-L66`、`produce.py:L61-L65`）。

---

### 2.6 多源 OD 清洗与补全（机位与跑道）

#### A. 机位清洗与补全
**【源码事实】**
1. **机位锚点学习**（`source/upstream/work/sites.py:L40-L56`）：
   - 用已知机位且末速 `<= 3.704 km/h`（2 kt）、已连接滑行（`>= 25 m`）的样本，以 `r = 18 m` 球查询最密点取中位中心，要求样本数 `>= 8`、覆盖天数 `>= 4`、局部纯度 `n / all_in_18m >= 0.90`。
2. **近位锚点 + 路径 kNN 匹配**（`sites.py:L66-L100,L114-L126`）：
   - 锚点匹配：`end_speed <= 11.112 km/h`（6 kt）、最近距离 `d1 <= 23 m`、次近余量 `d2 - d1 >= 9 m`（紧阈值 `d1 <= 14 m, margin >= 14 m`）。
   - 路径特征 kNN：取端点 + 沿轨迹回溯 `[25, 65, 125] m` 插值点（最高 8 维），`end_speed <= 20.372 km/h`（11 kt），要求前 `n` 邻全票一致（`(8, 20m) / (5, 15m) / (3, 12m)`）且 `>= 3` 个不同日期；若空间锚点 `d1 <= 12 m & margin >= 15 m` 指向异位则否决。按月内日期划分验证，要求 `n >= 50` 且一致率 `>= 98.5%`。
3. **深度进港机位恢复与占用冲突否决**（`za_nn.py`、`za_clus.py`、`zpair_calc.py`、`za_select.py:L65-L89`、`source/aug_dec/track/supp_final.py:L13-L48`）：
   - 除 7D 路径 kNN（`za_nn.py`）、长过站对侧代理聚类（`za_clus.py`、`r=17m, n>=20, purity>=0.85`）和趋近方向校验（`zpair_calc.py`）外，**最关键的通用业务规则是机位占用互斥检验**：若另一架次在 `[AIBT_approx ± 10 min]` 或 `[arr_block + 60s, dep_block - 60s]` 内占用同一机位，则否决候选机位（`za_select.py:L65-L89`、`supp_final.py:L18`）。
   - 8–12 月 `supp_final.py:L13-L48` 另用跨月其他注册号零速离港锚点（`16 m` 内 `>= 2` 个他机注册号、`100%` 指向过站对侧离港机位、`>= 1` 跨月样本、存在 `20..250 m / <=120 s / >=3.704 km/h` 滑入前置点）补全 132 条缺失进港机位。
4. **冲突扣留与优先级**（`align.py:L19-L29`、`conflicts.py:L4-L11`）：
   - `reported > archive_reported > track/site_method > archive_track > july_track`；任意独立轨道来源互异或与短过站配对异位时，清空补全机位标为 `conflict` / `incompatible_candidates`，并同步清除依赖该机位的 `short_extrapolation` 轮挡时间。

#### B. 跑道清洗与补全
**【源码事实】**
1. **轴线几何双点段判定**（`source/upstream/work/rwy.py:L25-L58`）：
   - 窗口 `|t - t0| <= 275 s`、`-100 <= alt <= 1850 m`；单点横偏 `cross <= 95 m`、`|t| <= 240 s`、`alt <= 700 m`、沿轴 `[-9500, L + 9500] m`。
   - 相邻点对：`1 <= dt <= 75 s`、`14 <= |prog|/dt <= 145 m/s`、`|prog| >= 140 m`，并结合进港不爬升、离港不下降的方向防呆：
     - `centerline_roll`（最优）：落入跑道 `[0, L]`、`min(alt) <= 260 m`、`max(cross) <= 55 m`、`span >= 180 m`、`dt <= 50 s`；
     - `approach_extension` / `climb_extension`：`max(cross) <= 90 m`、`span >= 350 m`、`min(|t|) <= 170 s`、`max(alt) < 700 m`、`speed >= 32 m/s`；
     - `short_roll`：`max(cross) <= 65 m`、`span >= 140 m`、`min(|t|) <= 140 s`、`dt <= 40 s`、`min(alt) <= 220 m`（仅作辅助，须 3 点路径共识确认）。
   - 多跑道命中直接判 `ambiguous`（`opposing_or_multiple_axes`）。
2. **单点航向对齐 + 交通流同向共识（V4）**（`source/upstream/work/v4rwy_rules.py:L6-L34`、`v4rwy_pairrule.py:L12-L67`）：
   - `yaw <= 10°`，区分 `axis_fast`（跑道内 `err <= 23 m`、`v in [150, 415] km/h`、`h in [-190, 285] m`）、`climb`（离港 `ext <= 2100 m`、`err <= 65 m`、`v in [220, 475] km/h`、`vs >= 0`）、`approach`（进港 `ext <= 11500 m`、`err <= 60 m`、`v in [180, 390] km/h`、`vs <= 0`）。
   - **交通流方向共识**（`v4rwy_rules.py:L20-L33`）：统计前后 `±20 min`（`±1200 s`）内同向已知跑道架次数 `support` 与反向架次数 `against`，仅当 `against == 0 and support >= 2` 时采纳。

---

### 2.7 六时刻与滑行时长（ALDT / runway_exit / AIBT / AOBT / runway_entry / ATOT）

#### A. 物理时序不变量与时长口径
**【源码事实】**
- 单架次严格递增（`source/upstream/work/resolve.py:L154-L155`）：
  - 进港：$\text{ALDT} < \text{runway\_exit} < \text{AIBT}$，滑行时长 $\text{taxi\_in} = \text{AIBT} - \text{ALDT}$（注意：滑行窗口质检 `route15.py:L17` 使用 $|\text{AIBT} - \text{runway\_exit}|$）。
  - 离港：$\text{AOBT} < \text{runway\_entry} < \text{ATOT}$，滑行时长 $\text{taxi\_out} = \text{ATOT} - \text{AOBT}$（滑行窗口质检使用 $|\text{runway\_entry} - \text{AOBT}|$）。
- 过站严格衔接（`resolve.py:L157`、`v5turn_verify.py:L77-L88`）：$\text{arrival.AIBT} < \text{departure.AOBT}$，且过站停留合理范围 `[300, 86400] s`。

#### B. 起降时刻（`wheel`: ALDT / ATOT）五级降级链
**【源码事实】**（`source/upstream/work/wheel.py`、`late.py`、`sparse_wheel.py`、`final_model.py`、`resolve.py:L36-L49,L137`）
1. **气压高度基线 `h0`**：因气压高度随 QNH 漂移，`wheel.py:L33-L42` 取同机场进离港跑道滑跑段（`h != 0`）中位数做**双向居中滚动 120 min（兜底 240 min）中位数**作为场高基线 `h0`（**注：含未来信息泄漏**）。
2. **Level 1 物理轨迹拟合（`轨迹推断`）**：
   - **进港接地 `touchdown`**（`wheel.py:L49-L101`）：
     - 进近段（`-4500 <= along <= 625 m`, `167..370 km/h`）求地速 `speed` 与跑道入口过顶时刻 `t0 = median(p_t - p_x / speed)`。
     - 下滑道切线拟合（`0.052 ≈ tan(3°)`）：$\text{tangent} = \text{median}(\text{along} + (h - h_0)/0.052)$，与先验 `450 m` 收缩：$\text{land} = 0.55 \times 450 + 0.45 \times \text{clip}(\text{tangent} + 115, 190, 770)$。
     - 减速制动反推（`825 < y < 2200 m`, 速降 `loss > 13 m/s`, `9 < dt <= 50 s`）：等减速时长 $\text{brake} = 2(\text{speed}\cdot dt - y)/\text{loss}$（限 `3..36 s`、减速度 `0.8..4.5 m/s²`），起刹点 $\text{onset} = (dt - \text{brake})\cdot \text{speed}$，再次收缩 $\text{land} = 0.65\cdot\text{land} + 0.35\cdot\text{clip}(\text{median}(\text{onset}) - 110, 180, 840)$。
     - 最终 $\text{ALDT} = t_0 + \text{land}/\text{speed}$。
   - **离港离地 `liftoff`**（`wheel.py:L103-L146`）：
     - 取跑道平跑段中位场高 `ground`（兜底 `h0 + 8 m`），找离地点（`along >= 950 m, h - ground >= 23 m, speed >= 190 km/h`），计算爬升率 `dz/dt`（`mode=0/1` 实测 `4..26 m/s`，`mode=2` 固定先验 `13.0 m/s`）。
     - 回推 $\text{back} = (z - \text{ground})/\text{median}(\text{slopes}) + 1.5\text{ s}$（限 `<= 38 s`），$\text{ATOT} = t - \text{back}$，并用滑跑末点 `roll[-1]` 钳位 $\ge \text{prior}_t - 1\text{ s}$，检查离地位置在 `[710, L - 30] m`。
   - **扩窗救援（`late.py:L4-L44`）**：对原 `raw` 或 `|delta_s| > 78 s` 扩窗至 `±935 s` 重跑，降为 `'low'`。
3. **Level 2 稀疏单点 ML 模型（`稀疏点模型`）**：4 折 LightGBM L1 预测单点到接地/离地的偏移（`sparse_wheel.py:L1-L42`、`resolve.py:L38-L45`）。
4. **Level 3 跑道边界反推（`边界反推`）**：若已有 `edge` 且报送时刻整分取整或占用时长越界（进港 `[23,97] s` / 离港 `[40,215] s`），用跑道占用中位时长反推（`resolve.py:L47-L49`）。
5. **Level 4 报送时钟偏移校正（`原值校正`）**：按 `(month, op, event_epoch % 60 == 0)` 统计系统偏移中位数，CV 改善 `>= 3 s` 时校正（`final_model.py:L24-L36`）。
6. **Level 5 沿用原报送值（`沿用原值`）**。

#### C. 跑道边界时刻（`edge`: runway_exit / runway_entry）五级降级链
**【源码事实】**（`source/upstream/work/edge_b.py`、`edge_train.py`、`prior_exit.py`、`final_cal.py`、`final_model.py`、`resolve.py:L23-L32,L51-L66,L138`）
1. **Level 1 & 2 跑道边界穿越与匀变速插值（`短间隔越界` / `宽间隔越界`）**（`edge_b.py:L6-L81`）：
   - 进港正序、离港反序，以跑道矩形框（半宽 `h = 25 m` [`18R/36L`] 或 `30 m` [`01/19`, `18L/36R`]）界定 `inside` 与 `outside`（`speed <= 98 km/h`, `|q| <= 360 m`）。
   - 相邻 `(inside, outside)` 需满足 `0 < dt <= 120 s`、不跨反侧、上游关联高速滑跑（`roll`/`short_axis`）、下游 `90 s` 内远离至 `|q| >= h + 15 m` 且 `35 s` 内不重返；进港沿轴 `>= 660 m`、离港 `>= 0.36 L`；若出现多组跨度 `> 15 s` 的穿越则标 `multiple_crossings` 拒绝。
   - **空间-匀变速混合插值**（`edge_b.py:L19-L22`）：弦速在 `[0.25, 65] m/s` 且与端点均值速度比在 `(0.45, 1.85)` 时，
     $$\tau = 0.5 f + 0.5 \cdot \frac{\sqrt{\max(0, v_a^2 + f(v_b^2 - v_a^2))} - v_a}{v_b - v_a}$$
     否则线性取 $\tau = f$。`dt <= 30 s` 且速度/位移达标记 `'crossing'`，否则 `'wide_bracket'`。
   - **宽间隔 ML 校准**（`edge_train.py`、`final_cal.py:L40-L63`）：对 `gap_s >= 13 s` 的穿越用自监督抽稀训练的 LightGBM 修正线性偏差，严格钳位在 `[from_epoch, to_epoch]` 内。
2. **Level 3 外部档案区间（`档案区间`）**：读取外部 `ground_event_stand_supplement.csv.gz`（`prior_exit.py`、`resolve.py:L23-L32`）。
3. **Level 4 & 5 轨迹截断约束模型 / 时长模型（`轨迹约束模型` / `时长模型`）**：4 折 LightGBM 分位数模型预测跑道占用时长，并用未成对的 `inside_limit`/`outside_limit` 截断（`final_model.py:L38-L80`、`resolve.py:L52-L66`）。

#### D. 轮挡时刻（`block`: AIBT / AOBT）分层体系
**【源码事实】**（`boundary.py`、`align.py`、`proxies.py`、`time_model.py`、`block_*.py`、`v5build.py`）
1. **动静切换物理观测（`动静切换` / `低速端点`）**：
   - `boundary.py:L5-L31` 从机位端向跑道端聚类静止/低速簇（`speed <= 5.56 km/h` [3 kt]、距端点 `<= 24 m`、间隔 `<= 90 s`）。
   - **进离港定义不对称**（`align.py:L58-L59`）：**进港 AIBT 取 `zero_epoch`（首个静止点），离港 AOBT 取 `move_epoch`（静止簇后首个移动点）**。
   - 优先级：`archive_transition`（外部 6–10 月归档）> `transition`（`connected==1, jump==0, stop_n>=2, stop_span>=5s, 1<=delta<=90s`）> `stop_near_stand`（`assigned_dist<=70m, end_kmh<=5.56`）> `slow_near_stand`（`near_m<=32m`）。
   - 距离与时长否决：`assigned_dist > 65 m` 或 `near_m > 70 m` 清除（`turn.py:L5-L7`）；总滑行时长须在 `[90, 5400] s`（进港）或 `[90, 7200] s`（离港）（`align.py:L74`）。
2. **短程外推（`短程外推`）**（`endpoint_training.py`、`proxies.py:L24-L55`）：
   - 对距机位 `<= 140 m`（进港）/`150 m`（离港）、末速 `1..32 km/h` 且朝机位移动（`near_dist > end_dist + 8 m`）的截断轨迹，按 `(距离分箱, 速度分箱)` 经验中位剩余时间外推（5 折 CV 要求 `n>=70, n_flights>=18, mederr<=28s, p90<=80s`）。
3. **剩余滑行模型与时长兜底模型（`剩余滑行模型` / `时长模型`）**（`time_model.py`、`block_durations.py`、`block_sparse.py`、`block_remaining.py`、`block_merge.py`）：
   - 多套 4 折 LightGBM 模型按 CV 门控回填无轨迹轮挡架次，并做跑道序与过站序（`arrival.AIBT < departure.AOBT`）回退保护。
4. **7 月报送轮挡覆盖规则**（`aug_dec/base/base_builder.py:L146-L151`、`july/flight15.py:L103`）：
   - 7 月优先采用原始报送轮挡，若与 V5 轨迹轮挡相差 `> 300 s`（5 min）标 `'本站轮挡与V5相差超过5分钟'`（下游降级置信度）。

---

### 2.8 路径回退推断与分级规则（7 月 vs 8–12 月）

#### A. 双向轨迹距离核 `route_dist.c` 与综合代价
**【源码事实】**（`source/july/route_dist.c:L1-L42`、`source/july/newfit.py:L7-L34`、`source/aug_dec/core.py:L79-L92`）
- **关键架构事实**：历史推断并非“轨迹匹配路网几何”，而是**待补稀疏轨迹 `u` 与 7 月 25,372 条已匹配历史参考航班轨迹 `v` 之间的双向轨迹对轨迹（track-to-track）匹配**！
- **单向指标 `dist(a, n, b, m)`**（前向 `query→ref` 得 `md, hit, span, back, mx`；反向 `ref→query` 得 `rev, rhit, rsp, rback, rmx`）：
  - 对 `a[i]` 求到 `b` 顶点及合法折线段（段长 `5..480 m` 且 `|dt| <= 135 s`）的最小平方代价，段内投影附加抛物线中点惩罚：`cost = dx² + dy² + 0.008 * dd * h * (1 - h)`（`route_dist.c:L15-L17`）。
  - **`md` / `rev`（截断均值距离，非中位数！）**：$\frac{1}{n}\sum_{i=1}^n \min(e_i, 320)$ [m]（`L22,L31`）。
  - **`hit` / `rhit`**：$e_i \le 100\text{ m}$ 的点占比（`L23-L24`）。
  - **`span` / `rsp`**：命中点在 `b` 上投影索引极差归一化 $(\max\text{pos} - \min\text{pos}) / \max(1, m-1)$（命中 `< 2` 为 0，`L25-L26`）。
  - **`back` / `rback`**：命中序列相对前一点回退超 1 段的累计回退量归一化（`L27-L28`）。
- **综合代价与样本量阻尼软投票**（`newfit.py:L7,L19`、`core.py:L80-L92`）：
  $$s_1 = 0.82\,\text{md} + 0.18\,\text{rev} + 35\min(1,\text{back}) + 8\min(1,\text{rback}) + 32(1-\text{hit}) + 8(1-\text{rhit})$$
  - 温度 $T = 15$：$w_j = \exp((m - s_1(j))/15)$；主路径票权做频次阻尼（防止高频路径靠数量淹没更贴合的低频路径）：
    $$W_k = \frac{\sum_{j \in k} w_j}{n_k^{0.2475}} \quad (\text{由 } \text{decay}=0.55,\; 0.55\times(1-0.55)=0.2475 \text{ 推导})$$
  - `ratio = W_top / sum(W_k)`；`gap = min(s1_other_stem) - s1_best_donor`。

#### B. 前置硬性风险拦截
**【源码事实】**
- 7 月（`source/july/agent_tow_finish.py:L3-L14` 共拦 402 架次 + `decide.py:L6-L26`）与 8–12 月（`source/aug_dec/track/risk.py:L68-L117` 共拦 1,371 架次 + `core.py:L40-L68` + `produce.py:L55-L58`）共同拦截：
  - 共轨/缺轮挡或跑道边界/时序倒挂；
  - 跑道分歧、定时轴线分歧、多次越界、配对冲突；
  - 端点偏离超限：`pos > 80 + 10*o2` 或 `gap > 150 + 20*o1`；
  - 轨迹起降时刻冲突（8–12 月 `drift > 60 s`）或跳变过多（7 月 `raw > n_lseq + max(2, 0.15*n_lseq)`）；
  - 机坪局部低速活动/疑似推出（距跑道 `>= 180 m`、半径 `<= 350 m` 且峰速 `<= 25 km/h`，或半径 `<= 550 m` 且峰速 `<= 12 km/h`）；
  - 轮挡窗外移动（窗外 `> 60 s` 范围 `>= 100 m` 且无有效窗内滑行）；
  - 疑似拖拽/异位待核但双端证据不足（`疑似拖拽` 须 `n_slim >= 5, rad >= 400 m, gap <= 220 m, pos <= 100 m`；`异位待核` 须 `gap <= 350 m` 且 `pos <= 180 m` 或 `rad >= 700 m`）。

#### C. 7 月五级 vs 8–12 月三级回退链对比
**【源码事实】**

| 级别 | 规则名称 | 7 月（`july/decide.py`） | 8–12 月（`aug_dec/core.py, grade.py, produce.py`） |
|---|---|---|---|
| **1** | **同机跑轨迹推断**（`same_od_track`） | `grade()` 三档（见下表）+ 原路径一致救援/冲突否决（`L69-L77`）+ 风险降一级 + `fullok()` 升级完整路径 | 完全相同的 `grade()` 与 `fullok()` + 风险降一级；无原路径救援/冲突检查 |
| **2** | **接点与轨迹推断**（`junction_splice`） | 无同机跑样本且在 `agent_splice_ext` 时启用：`slim>=5, rad>=350, ratio>=0.5, hit>=0.76, md<=40, rev<=100, back<=0.18, rhit>=0.64, span>=0.35`，判`'低'`，可附 `Link`（产出全部 11 条“主段+连接段未定全程”，`L83-L89`） | **未实现！** `finalqa.py:L81` 明确禁止无 `Exact` 的 `Link` |
| **3** | **邻位轨迹推断**（`adjacent_stand_track`） | 独立代价 `0.6*md+0.4*rev+...`（`nearap.py:L29`），`slim>=6, rad>=500, r<=240, d<=95, score<=40, md<=30, hit>=0.80, back<=0.15, rev<=55, rhit>=0.76, span>=0.58`，判`'低'`仅主段（`L90-L97`） | 复用主代价 `s1`，增跑道端距离 `<=540 m` 滤网；强拒 `risk` 及拖拽/异位；`slim>=6, rad>=500, md<=30, rev<=65, rhit>=0.73, hit>=0.80, back<=0.15, span>=0.35, n>=2, ratio>=0.58, gap>=5, d<=95`，判`'低'`仅主段（`grade.py:L11-L12`） |
| **4** | **主段复核推断**（`poolfit`） | 切除距机位 `335 m` 内点后跨主段池重评分（`poolfit.py:L2-L56`），与 `z` 主段一致且 `p2.hit>=0.80, md<=20, rhit>=0.70, rev<=50, ratio>=0.80, support>=2, back<0.15`，判`'低'`仅主段（`L50-L52,L98-L100`） | **未实现！** |
| **5** | **频次推断**（`frequency_prior`） | `n>=5, mode>=4, share>=0.80, tow=='未见换位', not alt, start=='仅参考路线'`，排除有效滑行未命中者 `not (slim>=4 and rad>=300)`；不查 `60..3600 s` 时长（`L40-L48`） | `not risk, tow=='未见换位', n>=5, share>=0.80, not (slim>=4 and rad>=300), 60<=taxi_s<=3600`；若机位来自 `turn_*` 须窗内有点；判`'低'`仅主段（`produce.py:L65-L66`） |

- **Level 1 `grade()` 统一阈值表**（`july/decide.py:L27-L35`、`aug_dec/grade.py:L2-L10`，基线门限 `n_slim >= 3, rad >= 240 m, back <= 0.28, span >= 0.12`）：

| 等级 | `n_slim` | `rad` (m) | `md` (m) | `hit` | `rev` (m) | `rhit` | `ratio` | `back` | `nt` | `same` | `gap` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `较高` | $\ge 6$ | $\ge 500$ | $\le 15$ | $\ge 0.87$ | $\le 50$ | $\ge 0.80$ | $\ge 0.75$ | $< 0.12$ | $\ge 3$ | $\ge 2$ | `None` 或 $\ge 4$ |
| `中` | $\ge 4$ | $\ge 300$ | $\le 25$ | $\ge 0.80$ | $\le 85$ | $\ge 0.68$ | $\ge 0.55$ | $\le 0.20$ | $\ge 2$ 或 `md<=12` | — | `None` 或 $\ge -1$ |
| `低` (A) | $\ge 4$ | $\ge 280$ | $\le 36$ | $\ge 0.74$ | $\le 125$ | $\ge 0.55$ | $\ge 0.50$ | $\le 0.28$ | — | — | `None` 或 $\ge -2$ |
| `低` (B) | $\ge 4$ | $\ge 300$ | $\le 14$ | $\ge 0.87$ | $\le 55$ | $\ge 0.80$ | $\ge 0.36$ | $\le 0.28$ | — | — | 非空且 $\ge 4$ |
| `低` (C) | $\ge 3$ | $\ge 280$ | $\le 18$ | $\ge 0.85$ | $\le 155$ | — | $\ge 0.72$ | $\le 0.28$ | — | $\ge 2$ | `None` 或 $\ge 1$ |

- **完整路径升级条件 `fullok()`**（`decide.py:L80`、`grade.py:L13`）：`pr >= 0.70 and rhit >= 0.60 and (pc == 1 or (pr >= 0.82 and pos is not None and pos <= 110 m))`。

---

## 3. 隐含前置条件与循环依赖清单

**【源码事实】** 原始脚本存在 5 处实质性循环或两阶段自反馈依赖，导致上游工程无法在空目录单遍冷启动：

1. **共轨裁决 ↔ 时刻汇总闭环（`check_duptrack.py` ↔ `resolve.py` ↔ `recheck.py`）**：
   - `resolve.py:L158` 写出 `complete_times.pkl`；`check_duptrack.py:L2` 读 `complete_times.pkl` 写出 `duptrack.csv`；`recheck.py:L2` 读 `complete_times.pkl` 写出 `review_wheel.csv` / `review_edges_12.csv`；而 `resolve.py:L101` 与 `final_cal.py`/`final_model.py` 又反过来读取上述输出覆盖 `complete_times.pkl`（`source/upstream/README.md:L39` 亦明确承认此迭代依赖）。
2. **机位 ↔ 轮挡时刻 ↔ 过站配对三角耦合（`align.py` ↔ `turn.py` ↔ `proxies.py` ↔ `pair_extension.py` ↔ `conflicts.py` ↔ `v5build.py`）**：
   - `align.py:L48,L55` 依赖机位计算 `assigned_distance` 过滤轮挡；`turn.py:L5-L7` 清除距机位 `> 65 m` 的轮挡，再以 `dwell` 判定 3 h 过站并反填缺失机位；`pair_extension.py:L7` 依赖 `proxies.py` 的 `block_supported` 扩展长过站机位；`conflicts.py:L9-L11` 又因机位冲突回撤 `short_extrapolation` 轮挡；后期 `za_select.py` / `tow_check.py` 用 V2 轮挡做机位占用互斥，再在 `v5build.py` 中回写进港机位与 AIBT。
3. **7 月 `poolfit.py` ↔ `decide.py` 模块循环**：
   - `source/july/poolfit.py:L1` 执行 `from decide import *` 以复用 `status()`，而 `decide.py:L49` 在导入时即尝试读取 `poolfit.json`（不存在则置空字典），强制要求先以被导入方式跑完 `poolfit.py` 再作为主程序运行 `decide.py`。
4. **8–12 月 `produce.py` ↔ `core.py` 两遍依赖**：
   - `source/aug_dec/core.py:L36` 读取 `paired_labels.json`，而该文件必须先无参执行 `produce.py`（`pipeline.sh:L46`、`produce.py:L20`）生成，之后运行逐月 `core.py <m>`，再有参执行 `produce.py <m>`。
5. **强位置行号绑定与跨月单向锁死**：
   - 7 月几乎全部脚本按 35,983 行数组位置并行 `zip`，`july/context07.py:L23-L27` 按 `含路径.csv` 原始 1-based 行号索引；上游 `movement_id`（`MM-NNNNN`）亦绑定 `tracks_MM.pkl` 数组下标（`towdup*.py:L23`）。
   - 8 月跨月过站标签通过 `qa/cross_78.py` 被 7 月冻结结果单向覆盖（`produce.py:L17-L19`）。
6. **离线事后泄漏与自生成标签风险**：
   - `wheel.py:L40`（双向居中 120/240 min 气压基线）、`final_model.py:L45-L52`（`±900 s` 跑道流量与 `anext`/`dnext` 后车间隔）、`time_model.py:L16` / `block_durations.py:L32-L34`（未来 `[0,+45] min` 需求与 `±40 min` 同行滑行时间）、`turn.py` / `v4sta_check.py`（用未来离港反推前序进港）均使用**事后/未来信息**，仅适用于离线历史补全，严禁直接作为在线预测特征。
   - 7 套 LightGBM 均以自身启发式代理输出为训练标签，存在误差传递放大风险。

**【改进建议】** 在本项目重构时必须打破全部循环，形成严格无环 DAG：
`原始轨迹预提取（物理去重 + 精确/重叠共轨 + 跑道高速段 + 近机位静止簇）` → `基础 OD 校验与过站配对` → `因果/离线分层六时刻（明确标记 uses_post_hoc_track / uses_paired_turnaround）` → `滑行窗口质检与准入` → `路径分解` → `离线路径推断`。

---

## 4. 独立外部证据核查（本项目能否自行恢复）

对照本项目 `sql/schema/create_core_tables.sql`（`flights` 含 `a_num, org/dst_name, org/dst_runway, org/dst_stand, runway, stand, sche/actual_dep/arr`；`adsb_observations` 含 `ts, lon, lat, altitude, groundspeed, vertical_rate, track`），逐项核查历史脚本使用的外部输入：

| 外部文件 / 证据 | 历史源码出处 | 提供的关键信息 | 本项目能否自行恢复 | 评估与处理建议 |
|---|---|---|---|---|
| `eta_post50_external/2024-{11,12}/provider_metadata.csv` | `existing_extract.py:L46`、`align.py:L11-L28` | 多数据源（multi-provider）一致机位/跑道及 `provider_conflict` 冲突标记 | **不可恢复**（本项目 `flights` 仅单数据源） | 放弃跨供应商冲突标记；改用单表 `flights` + 轨迹几何冲突检测（已有 `conflict_fields` / `od_review`） |
| `pek_2024_jun_oct/flight_level_dataset.csv` | `existing_extract.py:L45`、`align.py:L64-L71` | 6–10 月外部归档的 `aibt/aobt_proxy_epoch`（`archive_transition`）、`stand_reported`/`completed` | **大部分可恢复**（ADS-B 轨迹可重算动静切换；但若该归档含原始未入库供应商字段则不可恢复） | 无需导入；直接以本项目原始 ADS-B 统一重算动静切换与机位 |
| `ground_event_stand_supplement.csv.gz` | `prior_exit.py:L6-L31`、`resolve.py:L23-L32` | 6–10 月外部跑道侧向脱离区间 `first_clear` / `last_centerline`（`archive_bracket`） | **基本可恢复**（本项目有原始 ADS-B + `AirportGraph` 跑道边，可直接算穿越区间） | 无需导入；以本项目跑道缓冲穿越逻辑替代 |
| `2024-07-flight_summary.xlsx` 与 `逐航班核验.csv` | `x_extract.py:L3`、`tow_export.py:L33`、`v4_review.py:L81`、`aug_dec/base/base_builder.py:L55-L81` | **外部报送轮挡时间** `actual_on_block`/`actual_off_block`、人工补充机位/跑道、`记录是否有误` 复核标签 | **人工审核与外部真实轮挡不可从 ADS-B 恢复！**（本项目 `flights` 表无 `actual_on_block`/`actual_off_block` 列） | **【关键发现】** 若需独立验证 7 月轮挡误差（阶段 2B 验收），该工作簿中的报送轮挡与人工复核标记是**唯一独立外部验证标签**，应按路线图“单独评估来源与使用价值”仅作离线评估对照，不混入生产流水线 |
| `pek_flight_level_summary_2024_06_12.csv` | `turn.py:L9-L12`、`input_audit.md:L18` | 2024 年 6 月末进港航班（用于 7 月 1 日跨月过站配对） | 若本项目未导入 6 月数据则**月界缺失** | 阶段 0 盘点确认是否含 6 月末边界；若不含，7 月 1 日首班离港按 `insufficient` 如实留空，不外推 |
| `含路径.csv`（30,878 行）与 `pek_runway_stand_supplement.csv` | `complete_july.py:L12`、`july/context07.py:L23` | 早期 7 月路网匹配结果与机跑补充 | **完全可恢复**（本项目自带 `AirportGraph` + `Matcher` 全月物理匹配） | 彻底舍弃，不导入 |

---

## 5. 应当舍弃的历史特判与工程实现

**【源码事实】** 以下历史实现均为特定批次补丁或一次性研究工程产物，正式落地必须全部舍弃：

1. **单架次硬编码补丁与断言**（不可移植，违背通用原则）：
   - `source/upstream/work/resolve.py:L87-L99,L110`：`08-23892`（硬编码 `left=-706, right=-670`）、`12-26005`（硬编码 `01` 跑道 `316` 机位中位滑行时间）、强行剔除 `usage_primary` 的 `['08-18379','12-16627','12-24394']`。
   - `source/upstream/work/v4sta_check.py:L58-L68`、`v5build.py:L72,L86,L168,L176`、`v4blk_audit.py:L34-L37`、`v5turn_verify.py:L54,L89`：`08-07505` 硬写机位 `'515'`、`07-17658` 硬写 AOBT `'2024-07-16 11:07:38'`、`08-03023` 硬断言唯一缺失主轮挡、`11-24940` 硬断言爬升对采纳（`v4_review.py:L100`）。
   - `source/upstream/work/tow_export.py:L64-L95`、`v3export.py:L20,L52-L53`、`pek_confidence_v4.py:L34`：`07-26705`（`501→332`）与 `09-22741`（`509→952`）单架次换位特判。
   - `july/flight15.py:L103-L105`、`r2alerts.py:L21,L33`：`HU730`、`07-20862`、`07-31859`（硬断言 `drift==301`）。
   - `aug_dec/base/base_builder.py:L117,L165-L173,L178`、`source/aug_dec/track/supp_final.py:L66`、`produce.py:L98-L101`：`08-03023` 硬塞 `'配对冲突'`、`X34971`/`08-00345` 硬注入跨月记录并配对、`10-22178` 硬断言唯一跑道补充、`11-16564` 硬写人工说明。
2. **PEK 专属地理、机位命名与时间窗口硬编码**：
   - 三条跑道坐标与半宽（`rwy.py:L8`、`bound_funcs.py:L4`、`risk.py:L15`）、PEK 经纬度包围盒、中文机场名 `'北京首都'` 与 14 个机场中文别名表（`base_builder.py:L82`、`flight15.py:L32`）、机坪正则 `Apron Nr.X` 与 `Nr.` 剥离（`make_trunk.py:L8`、`base_builder.py:L43-L45`）。
   - 机位黑/白名单：`['A106','A113','106','113','953','953R','953L']`（`za_select.py:L19`、`towGenBase.py:L50`）、`['W302'..'W308']`（`towWscan.py:L4`、`supp_final.py:L34`）、`recheck.py:L5` 仅扫描 12 月、`towdup1.py:L32` 硬编码凌晨 `04:13–04:20`、`newcompare.py:L28` 硬编码 Excel 序列日期 `45498`（2024-07-25）。
   - 全量精确行数/计数断言（`209976, 35983, 25372, 4246, 9139, 3196, 625, 402, 133` 等）。
3. **过时或有缺陷的工程实现**：
   - **仅以 7 月建库推断 8–12 月**：导致冬季运行方向/机位变化无法覆盖（8 月主路径 19,332 降至 12 月 10,010，疑似拖拽由 9 月 343 对骤降至 12 月 6 对，`aug_dec/qa/verify_counts.py:L5-L11`）。
   - **跨平台不可移植组件**：macOS 绝对路径 `/Users/krystal/...`、`route_dist.dylib`（ctypes 调 C 动态库）、POSIX `getline` 的 `v4rwy_angles.cpp`、原始 CSV 字节偏移二分查找（`towdup3.py:L23-L37`）、Node `@oai/artifact-tool` Excel 导出、Python 非确定性 `hash()` 去重（`check_duptrack.py:L10`）。
   - **代码克隆与脆弱状态**：`edge_b.py`/`edge_late.py`/`edge_review.py` 三份拷贝；`edge_train.py`/`final_cal.py` 重复；部分脚本 `import` 即执行副作用并覆写其他源码（`source/upstream/README.md:L30`）；7 套含未来信息泄漏的 LightGBM 模型。

---

## 6. 对照 `docs/surface-enrichment/roadmap.md` 的审查意见

逐项核对 [roadmap.md](roadmap.md)，指出其**事实错误、关键遗漏与不合理/高风险设计**：

### 6.1 事实错误（与历史源码不符）

1. **`md` 指标名称错误**（`roadmap.md:L168`）：
   - **现状**：写为“中位距离 `md`”。
   - **【源码事实】**：`source/july/route_dist.c:L22,L31` 中 `md`（及反向 `rev`）为**320 m 截断均值距离** $\frac{1}{n}\sum \min(e_i, 320)$，并非中位数。
   - **【改进建议】** 修正术语为“截断均值距离”或明确决定在新算法中改用真实中位距离（若改用中位距离，则历史阈值 `md <= 15/25/36 m` 不可直接沿用）。
2. **四级回退链与历史实际不一致**（`roadmap.md:L166-L176`）：
   - **现状**：概括为 4 级（`same_od_track` / `junction_splice` / `adjacent_stand_track` / `frequency_prior`）。
   - **【源码事实】**：7 月实际为 **5 级**（多出 `主段复核推断 poolfit.py`，切除距机位 335 m 内轨迹重评主段，且 Level 1 含原路径一致救援/冲突否决）；而 8–12 月实际仅 **3 级**（完全未实现 `junction_splice` 与 `poolfit`）。
   - **【改进建议】** 明确说明路线图采用的 4 级链是**整合裁剪后的新设计**，并评估是否需要吸收 `poolfit`（切除机位端杂乱轨迹仅核主段，对机位端信号遮挡场景价值较高）。
3. **过站与六时刻不等式过于宽松**（`roadmap.md:L120-L124`）：
   - **现状**：写成非严格不等式 `ALDT <= runway_exit <= AIBT` 与 `arrival.AIBT <= departure.AOBT`。
   - **【源码事实】**：历史系统强制**严格递增**（`<`，`resolve.py:L154-L157`、`v5turn_verify.py:L77-L88`），且合法过站停留硬性要求 **`300 s <= AOBT - AIBT <= 86400 s`**（5 min–24 h，`turn.py:L22`、`base_builder.py:L182`）。
   - **【改进建议】** 改为严格 `<` 并在过站约束中补充最小过站时长门槛（如 `5 min`）与最大配对跨度（如 `24 h`），防止 0 秒/极短间隔误配。

### 6.2 关键业务规则遗漏

1. **轨道-轨迹匹配 vs 轨道-路网几何匹配的范式跃迁未点明**（`roadmap.md:L168,L180`）：
   - **【源码事实】**：历史 `route_dist.c` + `newfit.py`/`core.py` 是**查询轨迹匹配历史已匹配航班轨迹**（再对供体航班做 `T=15`、频次阻尼 `n^0.2475` 的软投票得到 `ratio`、`gap`、`nt`、`same`）。
   - **问题**：路线图 `L180` 设计 `route_inference.py` 输入为“稀疏化轨迹 + 候选 `Stem`/`Exact`/`Link` 几何与频次分布”（直接匹配路网折线），这在工程上更干净，但**直接匹配路网折线不存在多供体软投票意义上的 `nt`/`same`/`ratio`/`gap`**！
   - **【改进建议】** 在阶段 3A 设计前，明确 `route_inference.py` 的打分模型（单条折线几何代价 + 次优折线间隔 `gap` + 可选频次先验），**禁止直接照搬历史 `decide.py`/`grade.py` 的投票阈值**，全部阈值须在留出集上重新标定。
2. **遗漏气压高度漂移基线 `h0` 与非零恒定地面高度兜底**（`roadmap.md:L126,L141`）：
   - **【源码事实】**：`wheel.py:L33-L42` 依赖滚动场高基线 `h0` 消除 QNH 气压漂移；`getwin2.py:L27-L33` 与 `extract.py:L95-L102` 对地面报出恒定非零高度（`0 < alt <= 200 m`）的应答机做兜底恢复。
   - **【改进建议】** 阶段 2B 必须设计**因果版**（仅用历史窗口，如 `[t - 120min, t]`）场高基线 `h0`；阶段 1B/3A 明确地面点高度过滤是否支持恒定非零高度兜底及降级标记。
3. **遗漏 `AIBT` / `AOBT` 物理定义不对称**（`roadmap.md:L128-L130`）：
   - **【源码事实】**：进港 `AIBT` 取静止簇**首点**（`zero_epoch`），离港 `AOBT` 取静止簇后**首个移动点**（`move_epoch`）（`align.py:L58-L59`）。路线图未明确该定义，易造成实现口径偏差（动静切换差可达 10–60 s）。
4. **遗漏多航班交叉校验规则（机位占用互斥 + 跑道交通流共识）**（`roadmap.md:L108-L111`）：
   - **【源码事实】**：历史系统在机位补全中引入他机机位占用时段互斥（`za_select.py:L65-L89`、`supp_final.py:L18`），在跑道校验中引入 `±20 min` 交通流方向共识（`against == 0 and support >= 2`，`v4rwy_rules.py:L20-L33`）。这两项均为高价值、通用、无机场硬编码的物理约束，路线图未提及。
5. **遗漏轨迹跳变清洗（LIS）与 `25 m` 空间抽稀及机坪局部低速/推出判定**（`roadmap.md:L144,L165,L168`）：
   - 路线图阶段 1B 仅用 `dist - 40*dt > 45` 做整架次拒判，未说明阶段 3A 推断前需通过 LIS 提取无跳变子序列、检查丢点比例（`raw > n_lseq + max(2, 0.15*n_lseq)`）并执行 `25 m` 抽稀 + `5 m` 机位端吸附。
   - 阶段 3A 提及“仅见局部低速活动”但未给出 `180 m` 跑道隔离、`350 m / 25 km/h` 与 `550 m / 12 km/h` 推出/机坪局部移动判据。
6. **遗漏接点拼接的拓扑合法性约束**（`roadmap.md:L171-L172`）：
   - 历史 `splice_ext.py:L60,L69` 要求拼接结果无环、接点转向三元组 `(u, v, w)` 历史可见且主段边占比 `>= 80%`，路线图仅写“在 `junction_node` 相容”。

### 6.3 不合理或高风险安排

1. **阶段 2A 与 2B 的依赖切分低估了“近机位停点”对过站与拖拽的前置作用**（`roadmap.md:L15-L16,L94-L105`）：
   - **问题**：路线图要求 2A 先完成过站配对、四态疑似拖拽和 OD 清洗，2B 再算六时刻。但 `actual_arr`/`actual_dep` 往往存在整分取整或数分钟时钟偏差，且疑似拖拽与长过站机位传播高度依赖**近机位低速/零速停稳簇的时间与坐标**（验证 `dep_end_epoch > arr_end_epoch`、机位距离 `<= 20 m`、停留 `5..180 min`）。若 2A 缺乏轨迹停点提取，会出现大量误判后在 2B 返工。
   - **【改进建议】** 在阶段 2A 内部明确前置一步轻量级**原始轨迹运动学特征提取**（近机位零速/低速簇首末点与坐标、跑道高速段），供 2A 过站/拖拽/OD 与 2B 轮挡/起降时刻共享，彻底消除 2A↔2B 隐式循环。
2. **阶段 2B 对兜底模型的复杂度与泄漏风险低估**（`roadmap.md:L127,L131,L135`）：
   - **问题**：历史 V5 能达到极低缺失率，实际依靠 **7 套含未来信息泄漏的 LightGBM 模型**。路线图一方面禁止事后特征泄漏、要求“简单统计时长模型兜底”，另一方面未提示由此带来的**缺失率/误差基线与历史 V5 不可直接比肩**。
   - **【改进建议】** 明确阶段 2B 第一版仅做**纯物理 + 严格因果分层统计先验**，不引入多套自监督 LightGBM；接受无法观测时的合理留空，绝不为追求覆盖率牺牲因果性与可解释性。
3. **阶段 2A 共轨判定定义过于模糊**（`roadmap.md:L107`）：
   - 仅写“点集高度重合”，未明确同机同秒物理去重与跨架次共轨（精确重合 / `>60%` 重叠）的边界及主从择优规则（有独立跑道高速轨迹者优先为主记录）。
4. **阶段 0 需重点核实 11–12 月原始覆盖率与 `2024-07-flight_summary.xlsx` 标签口径**（`roadmap.md:L70-L72`）：
   - 历史 12 月推断数与拖拽数大幅下跌，既有 7 月单月建库偏差，也可能叠加冬季原始 ADS-B 地面覆盖下降；且本项目 `flights` 表无原始报送轮挡列，阶段 0 须明确 2B 验收是否将 `2024-07-flight_summary.xlsx` 作为只读外部对照集，避免到 2B 时陷入无独立标签可评的窘境。

---

## 7. 核心参数与阈值速查表（供配置化参考）

> **【经验假设】** 下表全部数值均来自 PEK 2024 年 7–12 月历史源码，仅作本项目不可变配置对象的初始候选值，正式上线前须按阶段 0 / 2B / 3A 实测数据校准。

| 模块 | 参数含义 | 历史数值 | 物理单位 | 源码出处 |
|---|---|---|---|---|
| 地面轨迹过滤 | 地面地速上限 / 相对时间窗 | `110`（≈59.4 kt） / `[-30, 129600]` | km/h / s | `source/aug_dec/track/extract.py:L76-L77` |
| 无跳变子序列 | 最大合理移速 / 容差 | `40` / `45` | m/s / m | `source/july/getwin2.py:L14`、`route15.py:L15` |
| 轨迹抽稀 | 最小保留间距 / 末点吸附 | `25` / `5` | m / m | `source/july/newcompare.py:L22-L23` |
| 窗口质检 | 最少点数 / 去重点 / 移动范围 | `5` / `4` / `100` | 点 / 点 / m | `source/july/route15.py:L9,L16` |
| 端点偏离质检 | 机位端 / 跑道端线性容限 | `80 + 10·dt` / `150 + 20·dt` | m (dt: s) | `source/july/route15.py:L13-L14` |
| 路径分解 | 共享前缀比例 / 最少机位数 | `0.80` / `2` | 比例 / 个 | `source/july/branch.py:L40,L45` |
| 过站配对 | 合法停留范围 / 短过站阈值 | `[300, 86400]` / `10800` (180 min) | s / s | `turn.py:L21-L22`、`base_builder.py:L182` |
| 疑似拖拽 | 近位距离 / 速度 / 异位中心距 | `20` / `3.704` (2 kt) / `100` | m / km/h / m | `v3_eval.py:L30-L35`、`v3export.py:L18` |
| 跑道穿越 | 跑道半宽 / 穿越最大间隔 / 短间隔阈值 | `25` 或 `30` / `120` / `30` | m / s / s | `source/upstream/work/edge_b.py:L34,L62,L81` |
| 动静切换 | 零速阈值 / 低速阈值 / 簇半径 | `0.1` / `3.705` (2 kt) / `24` | km/h / km/h / m | `source/upstream/work/boundary.py:L13-L22` |
| 轨迹推断核 | 距离截断 / 命中半径 / 软投票温度 / 阻尼 | `320` / `100` / `15` / `n^0.2475` | m / m / 无量纲 | `route_dist.c:L22-L23`、`core.py:L81-L84` |
| 频次推断 | 最少参考样本 / 首位占比 / 滑行时长 | `5` / `0.80` / `[60, 3600]` | 架次 / 比例 / s | `aug_dec/produce.py:L65` |
