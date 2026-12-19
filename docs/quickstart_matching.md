# 主线三：路径匹配、人工审校与科研导出指南

本主线从本地加载 [主线一](quickstart_airport_surface.md) 产出的机场图（`graph_path`），连接 [主线二](quickstart_data_source.md) 的 PostgreSQL 业务库（`database.dsn`），完成批量路径匹配、人工审校、路径库管理以及科研成果导出。

> 算法原理见 [路径匹配算法](path_map.md)；表格巡检细节见 [航班与路径表格巡检](flight_inspection.md)；快捷键见 [工作台快捷键](keyboard_shortcuts.md)。

---

## 1. 离线批量路径匹配（Batch）

### 1.1 运行命令与主要参数

本分支默认使用进离港双图。CLI 和工作台都读取 TOML 的 `[matching]` 段，设置 `routing_mode = "legacy"` 可对照旧结果。双图目前处于[试运行](airport_dual_routing_stage4.md)，请使用独立测试库或先备份。切换模式后，即使传入 `--resume`，配置不同的记录也会重算并覆盖原结果。

```powershell
# 全量匹配进港与离港航班
.venv\Scripts\adsb.exe match batch

# 小规模验证（进、离港各最多 10 条）
.venv\Scripts\adsb.exe match batch --limit 10

# 中断后续跑（跳过当前图和匹配配置下已有正式结果的航班）
.venv\Scripts\adsb.exe match batch --resume
```

主要命令行参数（均在 `adsb match batch --help` 中定义）：

| 参数 | 说明 |
|---|---|
| `--graph <路径>` | 覆盖 `config.local.toml` 中的 `graph_path`。 |
| `--output-dir <目录>` | 覆盖 `[batch].output_dir`（默认 `outputs/path_map`）。 |
| `--limit <N>` | 进、离港各自最多处理的航班数；`0` 生成零航班报告；省略为全量。 |
| `--workers <N>` | 覆盖 `[batch].workers`。两者均省略时自动选择（最多 12），设 `1` 串行运行便于排查。 |
| `--progress-interval <N>` | 每处理 N 条打印进度（默认 100，`0` 关闭），不影响数据库提交频率。 |
| `--resume` | 跳过当前 `graph_id` 下在 `public.flight_match_results` 已有正式匹配记录的航班（要求匹配参数、运行模式和规则版本相同，含失败记录，旧版独立解码记录除外）。 |

算法超参数在 `config.local.toml` 的 `[matching]` 节配置，详见 `config.example.toml` 与 [路径匹配算法 §6](path_map.md#6-参数配置与批量执行)。

### 1.2 结果检查、失败状态与重算影响

- **持久化与本地报告**：每条航班的匹配状态（`matched` / `failed`）、有向边序列与诊断信息直接写入 PostgreSQL `public.flight_match_results`；全部完成后按北京时间在 `outputs/path_map/<YYYYMMDD_HHMMSS>/summary.json` 输出汇总（成功率、失败分类、耗时）。
- **常见失败状态**：缺机位/跑道边界、轨迹点过少、无有效候选边、转角约束下不可达等（详见 [路径匹配算法 §5](path_map.md#5-失败分类与已知限制)）。
- **重新匹配的影响**：
  - 工作台普通提交仅跳过正在匹配的航班，以及当前图下配置一致且已成功的航班；强制重算会覆盖旧结果。
  - **重算会清除对应航班在 `public.flight_match_results` 上与 `route_library` 的旧关联（`route_id`）**，但不会删除 `route_library` 中已审核的路径状态与备注。重算完成后再执行路径库导入即可重新建立关联。请避免同时运行批处理重算与路径库导入。

### 1.3 匹配性能报告

两端使用相同的 `[matching]` 参数。工作台默认继承 `[batch].workers`，可用 `[workbench].match_workers` 单独覆盖。两项均省略时自动选择进程数。命令行的 `--workers` 只影响本次 CLI 任务。

CLI 和工作台共用 `[batch].output_dir`，默认目录为 `outputs/path_map`。CLI 以进港、离港分别处理，工作台按提交的航班顺序处理。两端每批最多读取和写入 1,000 班。每个方向或任务结束时提交剩余结果，进度数字只代表已完成计算的航班数。

- CLI 报告保存在 `<时间>/summary.json`，`batches` 中另有分方向统计。
- 工作台每次实际入队的任务生成 `workbench/<时间>_<任务ID>/summary.json`。全部跳过时没有新任务。

两端在写入线程结束后生成报告。`status` 表示任务完成（`completed`）、异常退出（`failed`）或取消（`cancelled`），与单班匹配是否成功无关。CLI 收到可捕获的 Ctrl+C 时按取消处理。任务中途退出时，`total_flights` 包含已计算的航班，实际提交数量见 `performance.written_flights`。强制终止进程可能无法生成报告。
- 工作台的 `requested_flights`、`queued_flights`、`skipped_flights` 分别记录请求、入队和跳过数量。任务中断时，`total_flights` 为已统计的匹配结果数，`performance.written_flights` 为成功提交的结果数，包含匹配失败的记录。

| 指标 | 含义 |
|---|---|
| `elapsed_seconds` | 整个任务经过的时间，单位为秒 |
| `matching_seconds` | 各航班匹配耗时之和，并行时可超过任务总耗时 |
| `performance.read_seconds` / `read_batches` | 加载航班及构建输入的累计秒数和批次数 |
| `performance.read_wait_seconds` | 匹配端等待空预取队列提供数据的累计秒数 |
| `performance.write_seconds` / `write_batches` | 数据库写入及提交的累计秒数和成功批次数 |
| `performance.write_wait_seconds` | 写入队列已满时，提交端等待空位的累计秒数 |

读取、计算和写入同时进行，以上耗时不能相加。比较不同运行时，先核对路网、航班数和进程设置。读取等待长时检查输入加载，写入等待长时检查数据库提交。

---

## 2. 路径库生成与维护

将 `public.flight_match_results` 中当前 `graph_id` 匹配成功的去重路径写入 `public.route_library`：

```powershell
# 默认模式：替换当前 graph_id 下旧的 candidate 路径，保留 verified / rejected / manual 记录
.venv\Scripts\adsb.exe routes import

# 增量追加模式：保留已有 candidate，仅插入新路径
.venv\Scripts\adsb.exe routes import --graph data/graphs/zbaa_final.json --append

# 清空指定 graph_id 全部路径（含已审校与手动路径，保留航班匹配结果；不可撤销）
.venv\Scripts\adsb.exe routes clear --graph data/graphs/zbaa_final.json
```

CLI 默认替换时，若没有匹配记录会报错。若记录全部失败或缺少必要字段等导致可导入路径为零，则保留原候选。只要有可导入路径，默认模式仍会替换当前图的全部旧候选。需要保留旧候选时用 `--append`。

工作台内的「导入路径库」始终采用**增量模式**（保留已有 `candidate`）；清空路径库前建议先备份。

---

## 3. 工作台人工审校与分析

双击 [`start-workbench.bat`](../start-workbench.bat)（或运行 `.venv\Scripts\adsb.exe match workbench`）打开航班工作台。工作台模式下**机场图为只读**。

- **航班筛选与巡检**：在「航班」页按航班号/ID、进出港、匹配状态、机位、日期范围、观测点数或异常归档筛选（下推 PostgreSQL 分页）。通过表头「巡检航班」或行操作进入**表格巡检**分屏，使用方向键、`PageUp/PageDown`、`C` 定位、`Esc` 展示全部快速核查。
- **手动地图集合 vs 表格巡检**：
  - **手动地图集合**由显式加图或 `P` / `Shift+P`（Pin）维护，跨筛选保留；
  - **表格巡检**仅实时投影当前表格页与暂留行，**不会污染手动地图集合**，退出巡检即恢复原有手动画布（详见 [航班与路径表格巡检](flight_inspection.md)）。
- **机位、跑道与轨迹回填**
  - 在航班表格或地图侧栏手动修改机位、跑道，会清除当前图旧匹配。按 `M` 可按通常的两阶段规则重新匹配。
  - 新匹配根据跑道接口几何推断方向，不再使用轨迹航向。历史结果不会自动更新，使用旧记录回填前请先重新匹配并核对解码值。
  - 标准匹配自动保存第一阶段独立识别的机位和跑道。巡检侧栏并列显示当前值和解码值。即使匹配失败或使用了第二阶段约束，也能回填第一阶段已识别的端点。进离港方向矛盾时禁止回填。跑道方向不明确时仅可回填已识别的机位，跑道原值或空值保持不变。
  - 核对后按 `2` 回填 OD，或点击单个字段的「回填」。离港写起飞机场跑道，进港写到达机场跑道。已有值会被覆盖，冲突诊断会更新，正式路径和状态保持不变。按 `M` 重新匹配可验证修订结果。
  - 工作台仅提供当前航班的回填操作，勾选多架航班不会扩大回填范围。
  - 第一阶段 OD 存在现有的 `diagnostics.decoded_od` 中，无需改表。历史独立解码记录在工作台视为未匹配。旧正式结果没有第一阶段 OD 时需重跑，已成功的航班勾选「重跑已匹配航班」。重跑会清除原路径库关联，需重新导入路径库。
- **路径库审核与轨迹比对**：在路径表或路径巡检中按 `V` 通过、`X` 驳回（`Shift+V/X` 审校并下一条），编辑备注；按 `L` 打开关联支撑航班侧栏，按 `F` 叠加前 5 条支撑航班轨迹进行比对（不隐式加入手动画布）。

---

## 4. 科研成果导出

### 4.1 地图导出（SVG / 高分辨率 PNG）

在工作台地图顶部工具栏点击 **「导出图片」**：

- **导出长边（px）** 留空时，SVG 默认长边为 1200 px，PNG 默认长边为 2400 px。可直接输入正整数或选择 800、1200、1800、2400 四档预设。自定义长边对两种格式都生效，PNG 上限为 8192 px。点击「恢复默认」可清空设置。
- 最终长边包含留白和可选比例尺，短边按比例计算。更改导出尺寸会等比缩放地图和标注，保留原有取景与 SVG 内部坐标。

- 在导出菜单中勾选 **「附带比例尺」**，即可按导出投影比例与参考纬度生成地面比例尺。
- 航班匹配路径与路径库路径共同参与绘制。单条路径显示流线，多条路径逐条显示为半透明线束。开启 **「共边分束」** 可以将共享滑行段的线条横向展开。偏移仅用于视觉区分，不改变匹配结果。
- **导出内容与当前状态的严格一致性**：导出画面直接取自当前工作台投影，受以下状态共同影响——左侧「图层」开关（滑行道、跑道、跑道接口、机位、机位标号、中间节点、来源边）、「仅显示当前分类」开关、当前表格筛选与巡检投影（或手动地图集合）、逐条显隐/隔离状态以及支撑航班比对选择与高亮。**导出仅在浏览器本地下载文件，不修改数据库或机场图。**

### 4.2 OD 数据导出

- **机场图 OD 字典写入数据库**：运行 `.venv\Scripts\adsb.exe surface export-od` 将当前机场图的机位与跑道编号同步到 `public.airports_od`。
- **去重机位清单导出 CSV**：在 DataGrip 或 `psql` 中执行 `sql/export/list_distinct_stands.sql` 并将结果导出为 CSV。

---

## 5. 持久化操作与备份建议速查

| 操作 | 修改内容与保存位置 | 是否覆盖已有结果 | 能否撤销 / 恢复 | 建议先备份？ |
|---|---|---|---|---|
| 批量匹配（`match batch` / 工作台提交） | 写入 `public.flight_match_results`；CLI 和工作台另写各自的 `summary.json` | 配置变化、不带 `--resume` 或强制重算会覆盖旧匹配并清除 `route_id` 关联 | 不可直接撤销，但可重跑或从备份恢复 | 全量重算前建议备份 |
| 导入路径库（`routes import` / 工作台导入） | 写入 `public.route_library` 并更新匹配结果 `route_id` | CLI 默认替换旧 `candidate`（保留已审校/手动）；`--append` 与工作台仅增量追加 | 新增可清理，已替换的 `candidate` 需重导 | 常规导入无需；重大换图前建议备份 |
| 清空路径库（`routes clear` / 页面清空） | 删除指定 `graph_id` 在 `public.route_library` 的**全部**路径 | **是（含 `verified`/`rejected`/`manual` 与备注）** | **不可撤销**，只能从备份恢复 | **必须先备份** |
| 机位、跑道人工编辑 | 更新 `public.flights` 并清除当前图旧匹配 | 覆盖所选字段 | 手工改回并重匹配 | 批量修改前建议备份 |
| OD 回填 | 按当前航班的解码值 写入 `public.flights` | 覆盖或补齐可确定字段 | 无自动撤销，可对照原始 CSV 手工修正 | 回填前核对当前航班 |
| 路径审核状态 / 备注 / 异常归档 | 更新 `public.route_library` 或 `public.match_issues` | 更新当前记录状态或备注 | 可在界面重新修改 | 阶段性审校完成后及时备份 |
| 地图 SVG / PNG 导出 | 浏览器下载到本地文件 | 否 | 不涉及库内数据 | 否 |
