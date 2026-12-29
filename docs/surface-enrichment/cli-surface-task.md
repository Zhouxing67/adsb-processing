# 开发任务：统一地面业务命令 adsb surface

**优先级**　先于[第 0 层重构](pek-domain-architecture.md#layer-zero)交付，一轮完成。Gemini 实施和自测，Codex 独立审查。本文只调整实施顺序，不改变第 0 层任务内容。

**交付目标**　用户通过 `adsb surface` 运行现有九项地面业务，并查询当前图的构建状态。保留原有业务规则、机场范围、参数默认值、事务边界和结果。无需重做 PEK 保真审计。

**范围外**　不接入工作台，不改算法、候选集、数据库结构、匹配轨迹模型或已有发布规则。不新增发布、撤销、全流程编排、任务队列或调度。其他独立脚本不在本轮清理范围。

## 1. 命令清单与兼容要求

下表省略统一前缀 `adsb surface`。前四项均支持 `--write` 和 `--timings`。其中 `turnaround`、`reference`、`infer` 支持 `--airport`，默认北京首都。`timing` 固定北京首都。所有布尔开关默认关闭，另有注明的除外。输出字段以迁移前工作区脚本为准。

| 命令 | 原脚本（已迁移删除） | 专用参数与行为 |
|---|---|---|
| `turnaround` | `scripts/build_turnarounds.py` → [build.py](../../src/cli/surface/build.py) | 用默认 `StopConfig()` 预筛，仅写入模式调用 `save_screening`。保留 flights、pairs、shared、write |
| `timing` | `scripts/build_surface_times.py` → [build.py](../../src/cli/surface/build.py) | `--screen-first`、`--models`、`--include-fast`、`--provider/--no-provider`（默认启用）、可重复整数 `--flight-pk`、`--trace`。保留 PEK 跑道宽度、counts 和可选 traces |
| `reference` | `scripts/build_reference_library.py` → [build.py](../../src/cli/surface/build.py) | `--stand-aprons PATH`、`--ratio FLOAT`（0.8）、`--max-tail-edges INT`（默认无上限）。保留分解配置和原报告 |
| `infer` | `scripts/build_route_inferences.py` → [build.py](../../src/cli/surface/build.py) | `--stand-aprons PATH` 与 `--no-stand-aprons` 互斥。保留机坪来源及 `apron_mapping.source`。只替换当前图离线结果，重建后保持未发布 |
| `audit turnaround` | `scripts/preview_turnarounds.py` → [audit.py](../../src/cli/surface/audit.py) | 必填 `--airport`，支持 `--clusters`、布尔 `--replay`、`--review-list`。保留遮蔽进港机位、同一事务内重放及候选清单 |
| `audit runway` | `scripts/audit_runways.py` → [audit.py](../../src/cli/surface/audit.py) | 必填 `--airport`，`--replay INT` 默认 0，按方向指定样本数。保留 graph 和 counts |
| `audit timing` | `scripts/audit_surface_times.py` → [audit.py](../../src/cli/surface/audit.py) | 固定北京首都，`--stride INT` 默认 1。保留诊断宽度、diagnostic_only 和统计字段 |
| `recover` | `scripts/apply_surface_od.py` → [recover.py](../../src/cli/surface/recover.py) | `--airport` 默认北京首都，可选 `--write`。必须提供 `--flight-pk INT`、`--graph-id`、`--updated-at`、`--field stand\|runway`、`--value`。每次只复核一班一个字段 |
| `evaluate` | `scripts/evaluate_route_inferences.py` → [evaluate.py](../../src/cli/surface/evaluate.py) | 当前 PEK 留出评估，无必填参数。保留分组切分、四种降质场景、机坪映射回退、统计口径和报告文件 |
| `status` | 新增 → [status.py](../../src/cli/surface/status.py) | 无必填参数，读取配置所指向的当前图，不提供写入选项 |

### 必须保留的边界

- **参数错误**：`timing --screen-first` 仅允许全量 `--write`，与任何 `--flight-pk` 互斥。`--trace` 必须有显式主键。过站 `--review-list` 必须配合 `--replay`。上述错误、推断机坪参数冲突、缺少必填参数及无效字段在调用业务前失败。
- **时刻**：重复主键按原逻辑去重，保留配对联动，trace 仅针对显式主键。预筛联算继续调用同一个 `surface_batch`，任一步失败整体回滚。不得改成两个顺序提交的 CLI 调用。
- **机坪**：推断显式禁用传空映射，指定 CSV 则读该文件。无显式选项时优先图内映射，再按原条件回退北京首都默认 CSV，否则为空映射。保留 `None` 和 `{}` 的区别。参考构建和评估分别沿用自己的来源规则。
- **恢复**：保持 ISO 时间解析及偏移量，复用 `Approval`、`apply_review` 和 `review_tier`。保留图和更新时间核验、重匹配、质检、审计及原子写回。预览不得留下持久修改，拒绝与异常不得部分提交。
- **输出**：已有 JSON 命令保持字段、类型、空值和时间表示。日志及计时发往 stderr。恢复保留单行等级文本。评估保持数据库只读、可重复读，仍将 JSON 写至 `docs/surface-enrichment/phase-c3-holdout.json`，保留进度信息。测试在临时目录验证文件，避免覆盖已有报告。帮助中注明文件副作用。
- **写入**：只有四个构建命令和 `recover` 接受 `--write`。缺省不持久化数据库变更。业务拒绝沿用原有结果语义，参数错误与执行异常返回非零退出码，错误信息不得泄露 DSN。

## 2. status 的最小契约

用 `load_settings()` 取得配置，按现有 `load_graph` 和 `graph_id` 确定当前图。只读查询 [public.surface_builds](../../sql/schema/create_core_tables.sql#L214) 当前图的一行。建议将查询放在 [flight.surface_builds](../../src/flight/surface_builds.py) 或邻近读取模块，CLI 只组装输出。无需扫描航班或轨迹表。

| 场景 | 预期 stdout 与退出行为 |
|---|---|
| 存在记录 | 单个 JSON 对象，包含 `graph_id`、`available: true` 和下列数据库字段 |
| 当前图无记录 | 成功退出，输出 `graph_id`、`available: false`，其余字段为 null，不借用其他图记录 |
| 记录过期或未发布 | 成功退出，原样返回标记、原因和时间，不能自动重建、清除过期或授权发布 |
| 配置、图、连接或表缺失 | 非零退出，明确报错，不能伪装成无构建记录 |

返回字段为 `airport`、`match_count`、`reference_algorithm`、`reference_config`、`reference_built_at`、`inference_algorithm`、`inference_built_at`、`inference_released`、`stale`、`stale_reason`、`stale_at`。时间用带偏移量的 ISO 8601，缺值为 null，配置保留 JSON 对象。示例键名是本轮新增的接口约定。`available` 只表示存在元数据行，不推断过站、时刻或推断已完成。

## 3. 实施边界

1. 沿用 [WORKFLOW_HELP](../../src/cli/commands.py) 和 [WorkflowGroup](../../src/cli/app.py) 延迟分发，新增 `src/cli/surface/`，由包导出 `surface_app`，注册嵌套 `audit`。按构建、诊断、恢复、评估、状态组织即可。帮助不加载图或连接数据库，普通命令不因新入口预加载 pandas、LightGBM 等依赖。
2. 复用配置、连接管理、匹配配置、计时和现有项目入口，异常路径也要释放连接。将脚本内的评估、过站诊断等业务逻辑移至对应 `surface_enrichment` 模块。生产流程不反向依赖诊断或评估。禁止从 CLI 导入脚本、启动子进程运行脚本或直接导入 `pek_legacy`。
3. 在 [架构测试](../../tests/test_architecture.py) 仅为 `cli` 增加对 `surface_enrichment` 的必要依赖许可。将新增诊断、评估模块纳入生产隔离检查，迁移旧脚本检查时保留同等保护。不放宽工作台、领域包或 PEK 适配器边界。
4. 检索九个脚本的文件名和模块引用。特别迁移 [test_timing_pipeline.py](../../tests/test_timing_pipeline.py) 的脚本参数测试和 [test_pek_c3.py](../../tests/test_pek_c3.py) 的评估导入。迁移后无调用者的旧脚本删除，确有兼容需求时仅保留薄转发并列明原因。更新[快速入门](../guides/quickstart_matching.md)、现行指南和本文入口链接，避免删除脚本后留下断链。历史记录保留原执行背景。
5. 以开始实施时的工作区为基线，区分已有改动和本批 diff。不要顺手修改其他正在进行的重构。

## 4. 验收清单

- [ ] 在真实 Typer 根入口测试 `adsb --help`、`adsb surface --help`、`adsb surface audit --help` 和十个叶命令的帮助及名称。原有 workbench、match、graph、backup、doctor 仍可分发，导入隔离和补全测试通过。
- [ ] 每个迁移命令至少覆盖一次正常分发，核对传入业务函数的参数和实际输出。覆盖第 1 节的互斥、必填、默认值、重复参数、布尔反向开关和两个不同类型的 replay。对比 JSON 内容，不依赖缩进。
- [ ] 验证五个可写命令的默认预览与显式写入分支，审计命令、评估、状态拒绝 `--write`。验证 `--timings` 不污染 JSON。覆盖配置失败和业务异常的退出行为。
- [ ] 使用隔离测试库或现有数据库夹具验证关键副作用，包括预览前后数据一致、联算失败回滚、恢复失败无残留、推断重跑清除发布授权。不要在生产库执行写入验收。可复用已有集成用例，不要求全量跑机场。
- [ ] 覆盖第 2 节全部状态场景，另测同库多个图、只有参考构建及时间空值。评估沿用现有留出隔离断言，验证报告路径和内容。
- [ ] 按 [AGENTS.md](../../AGENTS.md) 运行相关测试与静态检查。新增 CLI 测试也须执行。以下为基础检查示例，Ruff 范围按实际修改文件补齐。

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_cli.py tests/test_workbench_import_isolation.py tests/test_architecture.py
.venv\Scripts\python.exe -m pytest -q tests/test_timing_pipeline.py tests/test_surface_batch.py tests/test_pek_c2.py tests/test_pek_c3.py tests/test_route_inference.py
.venv\Scripts\python.exe -m pytest -q tests/test_turnaround.py tests/test_runway_audit.py tests/test_recovery_rehearsal.py
.venv\Scripts\ty.exe check src
.venv\Scripts\ruff.exe check src/cli/surface
```

## 5. 交接给 Codex 审查

Gemini 提交改动清单、旧入口去向、十条命令的验证结果、测试命令及通过/失败/跳过数、未验证范围。列出任何输出或兼容性差异。缺少数据库时明确标注哪些仅验证到参数分发。

Codex 根据实际 diff 独立复核架构依赖、默认行为、写入边界、状态含义和调用者迁移，按风险复跑测试。存在未解释的业务差异、默认持久写入、发布行为变化或关键验证缺口时，不宣称整轮验收通过。
