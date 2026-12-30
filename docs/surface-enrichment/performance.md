# 北京首都地面增强性能基线

## 首次实测（2026-12-30，开发库）

采集目录 `outputs/performance/20261230_000617`，代码版本 `dd3a5836` 加本次诊断脚本。Windows，Python 3.13.14，PostgreSQL 18.7，24 逻辑核，约 16 GiB 内存。仅一次带采样的全量运行，三条命令合计 2,340.4 秒，不含 Matcher 和事后校验。

| 阶段 | 墙钟秒 | 进程 CPU 秒 | 峰值工作集 GiB | 客户端 execute 秒 |
|---|---:|---:|---:|---:|
| 预筛及六时刻 | 801.7 | 410.5 | 2.16 | 418.2 |
| 参考库 | 250.7 | 81.0 | 0.98 | 82.8 |
| 离线推断 | 1,288.0 | 718.0 | 2.96 | 453.0 |

共 241,500 班，119,722 对过站，188,778 条参考评估，152,707 班准入，36,071 个推断目标，1,786 班推断成功（高 130、中 534、低 1,122）。构建核对时 stale=false，inference_released=false。旧构建曾过期，计数一致不足以证明逐班一致。

### 主要发现

1. 推断的 1,111.1 秒目标处理与持久化包含一条 429.14 秒的旧结果清理 UPDATE（flight/inference_store.py 的 replace_results）。37 批写入只用 11.69 秒。事后同一目标集合的等价只读 SELECT 用 Hash Right Anti Join，返回 0 行，用时 0.626 秒。原 UPDATE 的实际计划未记录。下文在临时副本复现了统计信息变化导致的计划退化。
2. 推断 36,464 个非空活跃栈样本中有 31,190 个包含 distance_prepared。按调用点分为主段复核 22,582、同 OD 或拼接 8,603、邻位 5。证据显示主段复核共 4,492,134 对，另外 fit 共 1,759,251 对。主段复核池中位数 669，P95 为 2,631，最大 5,492。复核证据会落库，不能按最终采用次数直接删减。
3. 预筛 294.4 秒。预筛与六时刻的 profiles 写入分别为 64.18 和 149.26 秒，两次刷新合计 148.83 秒，483 次时刻锁查询仅 2.09 秒。另有轨迹与特征 142.5 秒、模型 74.8 秒。参考库的质量写入用时 47.72 秒，跑道距离 rwydist 出现在 1,242/4,073 个活跃样本中。

### 清理 SQL 对照实验

本次范围覆盖整个地面增强业务，包括 flight 持久化和 pek_legacy 计算，排除 Matcher。仅分析，未修改业务代码。复现过程使用同一 REPEATABLE READ 事务内的会话临时副本，复制原表列、默认值和索引，不复制外键。按参考构建的十个字段填入 188,778 行，先 ANALYZE 临时表模拟推断字段尚空时的统计，再从当前开发库回填 36,071 个未准入目标的全部推断字段并收集 RETURNING 主键。用于复现的 UPDATE 一次回填，正式流程分批写。以下为 EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) 单次结果，均无需清除任何行。结束后回滚。

| 统计信息 | 清理谓词 | 计划 | 耗时 | 计划文件 |
|---|---|---|---:|---|
| 回填前 | 原 NOT EXISTS | Nested Loop Anti | 430.782 s | pre_original.json |
| 回填前 | 排除 NULL 的 NOT IN | hashed SubPlan | 1.054 s | pre_notin.json |
| 回填后重新 ANALYZE | 原 NOT EXISTS | Hash Right Anti | 1.266 s | post_original.json |
| 回填后重新 ANALYZE | 排除 NULL 的 NOT IN | hashed SubPlan | 1.214 s | post_notin.json |

回填前的统计让优化器把满足推断字段条件的行数估为 1，实际 36,071。原计划的 Function Scan 循环 36,071 次，平均每轮读 18,036 行，Join Filter 排除 650,540,485 对。更新统计后只扫描一次主键集合。此次重放足以解释原先的数量级，无法追溯原执行时是否还有锁等待等因素。

候选改写只替换排除本批主键的谓词，保留图过滤、全部旧证据判定与清空字段。外侧 flight_pk 在表结构中非空，内侧显式去除 NULL。

```sql
q.flight_pk NOT IN (
    SELECT w.pk FROM unnest(CAST(:written AS bigint[])) AS w(pk)
    WHERE w.pk IS NOT NULL
)
```

原条件和候选条件在开发库做只读逐主键对比。目标不变、缩至 18,000、空集、前 100 个重复并加 NULL、不相交集合分别选中 0、18,071、36,071、35,971、36,071 行，五组差集均为空。当前配置下 36,071、72,000、120,000、188,778 个键的候选计划均使用哈希子计划，后三组仅 EXPLAIN。更大数组、不同内存设置或通用计划可能改变选择。上线前仍需在隔离库验证重复写入、真实清理和跨图隔离，并在实际构建链复测。不要按本次空清理结果删除清理步骤。

在 Windows 仓库根目录执行。使用现有匹配结果，按顺序运行联合预筛与六时刻、参考库、离线推断。沿用 [CLI 全量重建](../guides/quickstart_surface.md) 的模型、高速点、写入与计时选项。脚本只接受本机 127.0.0.1:5432 的 adsb_local，检测到已发布的推断时中止。运行会替换派生数据，各阶段独立提交。开始前确认可以覆盖旧结果，期间避免编辑路径、航班、观测或图文件。

### 方案 A 实施后单独重跑推断（2026-12-30）

在 `flight.inference_store.replace_results` 采用上述过滤 NULL 的 NOT IN，保留原来的清理范围和发布规则。隔离 PostgreSQL 测试覆盖跨批次写入、仅剩旧证据、目标缩减、清空及跨图隔离。开发库沿用同一参考构建，仅重跑 infer，使用同一 50 Hz 采样设置。数据见 `outputs/performance/20261230_012241_infer/comparison.json`。

| 测量项 | 基线秒 | 复测秒 |
|---|---:|---:|
| 推断命令墙钟 | 1,287.98 | 951.37 |
| 输入与供体 | 169.79 | 153.31 |
| 目标处理与持久化 | 1,111.10 | 792.43 |
| 其中 37 批结果写入 | 11.69 | 17.10 |
| 其中失效结果清理 | 429.14 | 1.44 |

复测写入 36,071 行，清理 0 行。清理快 427.70 秒，其余环节合计慢 91.09 秒，整条命令净省 336.61 秒（26.1%）。基线紧接参考库重建，复测时统计信息已更新。两次实测差值不能全部归因于谓词改写，旧统计条件下的对照见上表。

复测前后对该图 188,778 条 flight_surface_routes 按 flight_pk 排序，除 inference_computed_at 外整行 JSONB 的 SHA-256 校验值逐条一致，也都与首次基线 routes.tsv 一致。完整推断 JSON 一致，构建登记只有 inference_built_at 变化，stale=false 且 inference_released=false。未重跑匹配、预筛、时刻或参考构建。

## 航班间测距迁移核对

以 `dd3a583` 的项目实现为对照，重用北京首都开发库只读快照。按本次读取顺序核对前 5,000 个目标，记录到 295,565 次预计算和 932,105 次双向比较。预计算数组及 9,321,050 个 float64 指标逐位一致，目标决策和数据库中保存的诊断证据均未见差异。此次提前结束重放，未全量验收。生产仍使用 NumPy。

另取 2,000 对实际目标与 fit 供体的原始观测，采用相同的简化平面投影、预打包数组、单线程和 NumPy 汇总。16 轮交替预热后对照中，C++ 与 Numba 扫描中位数分别为 109.6 和 113.6 毫秒，计入共同汇总后分别为 255.1 和 259.6 毫秒。两者相对 NumPy 的十项指标均无位差。各轮四分位区间重叠，且同期在做迁移核对。实验不含业务窗口、打包和读写，不能外推为生产加速比。原始统计见本机 `outputs/distance-probe/native.json`。

## Numba 正式接入后复测（2026-12-30）

本机 `outputs/performance/20261230_093544_numba/` 下的 `comparison.json` 对照 SQL 优化后的 `20261230_012241_infer`。沿用同一参考构建，只执行一次 infer 写入，py-spy 50 Hz。Python 3.13.14、NumPy 2.5.3、Numba 0.68.1、llvmlite 0.50.0。测试已生成编译缓存，本轮未单独测量冷编译。

| 项目 | NumPy 秒 | Numba 秒 |
|---|---:|---:|
| 整条命令 | 951.37 | 1169.38 |
| 输入及供体准备 | 153.31 | 524.54 |
| 其中证据和窗口 | 77.29 | 189.14 |
| 其中轨迹读取及整理 | 63.89 | 288.33 |
| 其中索引 | 3.50 | 22.62 |
| 目标处理及写入 | 792.43 | 627.53 |
| 进程 CPU 时间 | 816.59 | 691.42 |

目标阶段缩短 20.8%，全命令耗时增加 22.9%。双向测距在目标阶段执行，供体准备包含预计算和新增的有限坐标检查。供体阶段各子项均变慢，单次复测无法归因。运行中一次系统抽样显示可用内存约 1.2 GiB，不能由此认定瓶颈是换页。测距栈在非空样本中的占比由 86.0% 降至 43.1%，不能折算为墙钟秒数。

同进程微基准 `micro.json` 用 flight_pk 排序的前 2,000 对带 fit.j 的目标与供体原始轨迹，使用同一简化平面投影和预计算。预热后交替运行 8 轮，十项指标位级差异为零。仅双向比较的每轮中位数从 298.33 毫秒降到 31.84 毫秒（9.37 倍）。不含窗口、读取、预计算、投票与写回。

复测写入 36,071 行，清理 0 行。完整 JSON 与基线一致。按 flight_pk 比较 188,778 条本图航班记录，排除 inference_computed_at 的整行 SHA-256 校验值在运行前后及 SQL 优化后的基线间完全一致。构建登记只有 inference_built_at 变化。未对全量轨迹对的所有中间浮点值逐位复算。

## 采集

工具装在独立目录。以下环境变量仅供当前 PowerShell 会话使用。

```powershell
uv pip install --target outputs/surface-tools py-spy==0.4.4 psutil==7.2.2
$env:PYTHONPATH=(Resolve-Path outputs/surface-tools).Path
$env:PATH=(Resolve-Path outputs/surface-tools/bin).Path+';'+$env:PATH
.venv\Scripts\python.exe scripts/profile_surface.py --write
```

每次创建一个 `outputs/performance/YYYYMMDD_HHMMSS/` 目录。脚本使用 Python 进程自身报告的 PID 附加 py-spy，避开虚拟环境启动器。若采样或 CLI 失败，查阅该阶段的 `spy.log` 和 `timings.log`。采样失败时 CLI 仍可能已成功提交，重新运行前检查 `adsb surface status`。

## 解读

- `environment.json` 保存版本、硬件和采样率。每阶段的 `result.json` 保留 CLI 原始业务计数，`metrics.json` 包含命令、墙钟秒数、当前进程 CPU 秒数、峰值工作集字节数与 SQL 统计。墙钟包含启动、预检、分析开销，排除阶段间等待和事后校验。CPU 与内存不含 PostgreSQL。
- `timings.log` 使用已有 StageTimer。联合预筛总计含 screening 子项，供体准备含 donors 子项，两次 turnaround.refresh 分别位于各自的持久化阶段。按三条命令墙钟合计，不能将这些项目再次累加。
- SQLAlchemy 的 cursor 事件统计客户端 execute 往返，保留语句模板，不记录绑定参数。流式游标后续 fetch、Python 对象构造、JSON 编码及提交没有计入 execute。它与阶段计时、调用栈可能重叠。
- `profile.json` 可用 Speedscope 查看。报告统计 50 Hz 下各线程非空采样栈，inclusive 为函数在栈中出现的样本数，leaf_lines 为栈顶行，distance_callers 按测距调用方文件与行号拆分。采样频次无法直接换算为调用次数、墙钟秒数或确定的提速空间。不同提交之间需重新核对行号。
- `workload.json` 记录构建状态、供体数与未准入目标的候选规模。pooled_pairs 和 fit_pairs 分别累加证据里的 pooled.nt 与 fit.nt，后者含同 OD 和拼接，二者都不覆盖邻位分支。method 是最终决策，其他分支也可能执行过。
- `profiles.tsv`、`pairs.tsv`、`routes.tsv` 按航班主键保存逐行校验值，过站按进港主键。排除计算时间，保留输入更新时间、诊断证据和发布标记。比较时固定数据库输入、图、配置、时区、依赖和模型条件。校验值差异可定位需复核的航班，不能重建原始行。输入没有被冻结，做业务等价性验收前需另存对应输入快照。报告含本机路径和航班主键，请留在本机。

## 离线重汇总

替换目录名后执行，无需数据库连接。只重建 `summary.json`，不会覆盖实测数据。

```powershell
.venv\Scripts\python.exe scripts/surface_profile_report.py outputs/performance/YYYYMMDD_HHMMSS
```
