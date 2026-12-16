# 环境重建、数据迁移与故障恢复

本文面向 Windows 单机运行场景，覆盖全新电脑部署、数据资产分级、日常备份与恢复、换机迁移及常见故障排查。

---

## 1. 全新电脑部署

### 1.1 环境依赖分级

日常运行不需要 Node.js、pnpm、开发工具或建图依赖：

| 使用场景 | 必需工具与依赖 | 说明 |
|---|---|---|
| **日常运行工作台 / 批处理 / 备份** | Python 3.13（`>=3.13,<3.14`）、`uv`、PostgreSQL 16+、已构建的 `web_dist/` | 执行 `uv sync` 即可；无需 PostGIS、Node.js 或 pnpm。 |
| **首次部署或前端更新后重建** | Node.js（推荐 20+）、pnpm（`package.json` 声明 `11.25.0`） | 仅构建 `src/airport_workbench/web_dist/` 时需要，构建后日常不再依赖。 |
| **从 OSM 自动建图（可选）** | `uv sync --group graph-build`（安装 `traffic>=2.13`） | 仅运行 `adsb surface build` 时需要；已有机场图 JSON 时无需安装。 |
| **开发与自动化测试（可选）** | `uv sync --group dev`（`pytest`、`ruff`、`ty`、`duckdb` 等） | 仅修改代码与验收时需要；前端浏览器测试另需 Playwright 与本机 Edge。 |

### 1.2 从零部署步骤（Windows）

在仓库根目录用 PowerShell 依次执行：

1. **安装前置软件**：安装 [uv](https://docs.astral.sh/uv/)（可自动托管 Python 3.13）和 **PostgreSQL 16+**（本地安装或通过 SSH 隧道连接远程服务器）。如需首次构建前端，再安装 Node.js 与 pnpm。
2. **同步 Python 运行环境**：
   ```powershell
   uv sync
   ```
   如需自动建图再执行 `uv sync --group graph-build`。
3. **准备 PostgreSQL 数据库与核心表**：在 PostgreSQL 中新建业务库（如 `adsb`），执行核心建表 DDL（若准备直接从备份包恢复，可跳过手动建库建表，改用第 3 节 `adsb backup restore`）：
   ```powershell
   psql "postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb" -v ON_ERROR_STOP=1 -1 -f sql/schema/create_core_tables.sql
   ```
4. **初始化本地配置文件**：
   ```powershell
   Copy-Item config.example.toml config.local.toml
   ```
   编辑 `config.local.toml`，填写实际 `graph_path`（相对路径按仓库根目录解析）与 `[database].dsn`：
   ```toml
   graph_path = 'data/graphs/zbaa_final.json'

   [database]
   dsn = 'postgresql+psycopg://postgres:YOUR_PASSWORD@127.0.0.1:5432/adsb'
   ```
5. **构建前端静态资源**（若尚未拥有 `src/airport_workbench/web_dist/`）：
   ```powershell
   pnpm --dir frontend/workbench install --frozen-lockfile
   pnpm --dir frontend/workbench build
   ```
6. **执行环境自检并首次启动**：
   ```powershell
   .venv\Scripts\adsb.exe doctor
   ```
   全部显示 `[通过]` 后，双击根目录 [`start-workbench.bat`](../start-workbench.bat) 即可使用。

---

## 2. 数据资产清单

重点保护**不可重新生成**的资产（原始数据、人工修订的机场图、人工审校与路径库成果）：

| 数据资产 | 实际存储位置 | 是否可重新生成 | 是否需要单独备份 |
|---|---|---|---|
| **原始 ADS-B 数据** | 用户自存的月度 `.csv` 与 `airport_boundary.geojson` | 否（外部采集原始源） | **必须单独长期归档**（不包含在工作台备份包内） |
| **机场图（修订版）** | `config.local.toml` 的 `graph_path`（默认 `data/graphs/zbaa_final.json`） | 部分可从 OSM 重建，但人工拓扑修复不可逆 | **包含在工作台备份包内**；其他草稿图需单独保存 |
| **PostgreSQL 业务数据** | PostgreSQL 7 张核心表（航班、观测点、导入台账、匹配结果等） | 原始轨迹可重导，匹配结果可重算（耗时长） | **包含在工作台备份包内** |
| **人工修改与回填的 OD 标签** | `public.flights`（`stand`、`org_runway`、`dst_runway`、`od_review`）与 `public.match_issues` | **否（不可逆人工劳动）** | **包含在工作台备份包内**（强烈建议异盘副本） |
| **路径库与审核备注** | `public.route_library`（`status`、`note`、手动路径等） | **否（审核状态与备注不可逆）** | **包含在工作台备份包内**（强烈建议异盘副本） |
| **本地配置** | 仓库根目录 `config.local.toml`（及导入用的 `ingest.toml`） | 可按模板重写，但需记住连接与参数 | **需单独安全保存**（不含在备份包内，含密码请勿入 Git） |
| **科研导出成果** | 浏览器下载目录（SVG/PNG）与 `outputs/path_map/`（批处理报告） | 可重新导出或重跑 | 论文定稿成果建议单独归档（不含在备份包内） |
| **前端构建产物** | `src/airport_workbench/web_dist/` | 是（`pnpm --dir frontend/workbench build`） | 否 |
| **Python 虚拟环境** | `.venv/` | 是（`uv sync`） | 否 |

---

## 3. 日常备份与恢复

### 3.1 创建与校验备份

备份前请先保存机场图编辑器中的未保存修改，并等待工作台批量匹配任务完成。

- **日常一键备份**：双击根目录 [`backup-workbench.bat`](../backup-workbench.bat)。
- **命令行备份与离线校验**：
  ```powershell
  # 创建快照（默认写入 outputs/backups/adsb-<YYYYMMDD-HHMMSS-ffffff>Z.zip，UTC 时间）
  .venv\Scripts\adsb.exe backup create
  # 也可指定输出目录：.venv\Scripts\adsb.exe backup create --output D:\adsb-backups

  # 离线校验完整性（无需连接数据库）
  .venv\Scripts\adsb.exe backup verify outputs/backups/adsb-20261213-061851-780832Z.zip
  ```

**备份内容与边界**：
- **包含**：同一 `REPEATABLE READ READ ONLY` 数据库快照中的全部 **7 张业务表**（`flights`、`adsb_observations`、`ingest_batches`、`match_issues`、`route_library`、`flight_match_results`、`airports_od`，含自增序列状态与每表 SHA-256/行数校验）、当前 `graph_path` 对应的 `graph.json`（含 `graph_id` 与 SHA-256 校验）以及 `manifest.json`。创建完成后会自动重新校验一次，备份期间若机场图被修改则中止并报错。
- **不包含**：`config.local.toml`、原始 CSV、其他未激活的机场图、未保存的编辑、导出文件、数据库角色/权限及项目源码。
- **安全与异盘提醒**：
  - 备份文件**未经加密**，内含完整航班与轨迹数据，请勿上传至公开网盘或提交到 Git。
  - 默认仅保存在本机 `outputs/backups/` 且**不会自动清理旧备份**。本机备份无法抵御硬盘损坏或误删目录，每次重要审校后请将已校验的 ZIP 复制一份到**另一块物理磁盘或移动硬盘**。

### 3.2 恢复到全新数据库

仅恢复自己保存的可信备份包（恢复过程只执行仓库内置的 `sql/schema/create_core_tables.sql` 与 `create_recovery_database.sql`，不执行压缩包内的任何 SQL）。

**前置要求**：
- 使用与备份时表结构一致的项目代码版本。
- `config.local.toml` 中的 `[database].dsn` 指向目标 PostgreSQL 服务器（主机、端口、账号密码有效；**即使原业务库或原机场图文件已经不存在，仍可执行恢复**）。
- 该数据库账号必须能连接维护库 `postgres`，并具备 PostgreSQL **建库权限（`CREATEDB`）**；若使用 `--force-cover` 覆盖已有库，还需具备目标库的拥有者或超级用户权限。

**执行恢复**：

```powershell
# 默认恢复到全新数据库（--new-db 须以小写字母开头，仅含小写字母、数字和下划线，最长 63 位）
.venv\Scripts\adsb.exe backup restore outputs/backups/<备份文件名>.zip --new-db adsb_recovered

# 如需同库覆盖已有数据库，追加 --force-cover（先在临时库完整恢复校验，通过后再原子切换并断开旧连接）
.venv\Scripts\adsb.exe backup restore outputs/backups/<备份文件名>.zip --new-db adsb --force-cover
```

恢复行为与安全保护：
1. 先离线校验备份包中的 `manifest.json`、机场图哈希/标识与 7 张表哈希/行数；默认模式下若目标库名或 `data/recovered/<new_db>.json` 已存在，直接拒绝覆盖；无论是否开启 `--force-cover`，一律拒绝覆盖系统库（`postgres`/`template0`/`template1`）。
2. 默认模式直接新建 `<new_db>` 并导入全部 7 张表；`--force-cover` 模式先在独立临时库建表、导入全部 7 张表、校验行数并重置自增序列，提交成功后再踢掉目标库活跃连接、将旧库重命名挪开、把临时库重命名为目标库（若改名失败立刻把旧库改回原名），最后才删除旧库，确保中途失败不伤原库。
3. 将备份中的机场图独立写入 `data/recovered/<new_db>.json`（开启 `--force-cover` 且目标图文件已存在时，先比对 SHA-256，一致则静默跳过，不一致则同盘原子替换）。
4. **不修改当前 `config.local.toml`**。

**切换到恢复后的环境**：
1. 退出正在运行的工作台，先备份一份当前 `config.local.toml`。
2. 在 `config.local.toml` 顶部（所有 `[section]` 之前）设置 `graph_path = 'data/recovered/adsb_recovered.json'`，并将 `[database].dsn` 中的数据库名改为 `adsb_recovered`（主机、端口和凭据不变）。
3. 运行 `.venv\Scripts\adsb.exe doctor` 确认新库、新图与核心表均 `[通过]`，再启动工作台核对近期人工审校记录。

**失败处理与回退**：
- 若建库后导入中断，表和数据事务会回滚，但可能留下一个空的 `<new_db>`。此时**保持原 `config.local.toml` 不变**，排查失败原因（常见为代码版本列不匹配或磁盘空间不足）后，换一个新的 `--new-db` 名称重试。
- 切换后如需切回原数据库与原机场图：退出工作台，还原之前的 `config.local.toml` 副本并重启即可；两个数据库的后续编辑相互独立。

---

## 4. 换电脑与重装系统

```text
旧电脑备份 → 核对备份完整性 → 保存配置及独立资产 → 新电脑部署运行环境 → 恢复数据库与机场图 → 调整配置 → 运行环境自检 → 核实人工审核成果
```

1. **旧电脑收尾**：保存机场图、停止工作台，运行 `backup-workbench.bat` 生成最新快照，并用 `adsb backup verify <zip>` 确认校验通过。
2. **拷贝独立资产**：将已校验的备份 ZIP、`config.local.toml`（记下连接参数与自定义 `[matching]` 参数）、原始 CSV、边界文件及重要科研导出成果一并拷贝到外置存储；记录当前项目 Git 提交版本或打包代码目录。
3. **新电脑搭建环境**：安装 `uv`、PostgreSQL 16+、Node.js + pnpm，拉取同版本代码，执行 `uv sync` 与 `pnpm --dir frontend/workbench install --frozen-lockfile && pnpm --dir frontend/workbench build`。
4. **准备临时配置**：在新电脑创建 `config.local.toml`，将 `[database].dsn` 指向新电脑的 PostgreSQL 服务器（账号需有 `CREATEDB` 权限；库名可先填 `postgres` 或预期的业务库名，此时该业务库尚不存在也没关系）。
5. **恢复数据与机场图**：执行 `.venv\Scripts\adsb.exe backup restore <备份路径>.zip --new-db adsb`，程序会自动新建 `adsb` 库并将机场图写入 `data/recovered/adsb.json`。
6. **切换配置并自检**：将 `config.local.toml` 顶部的 `graph_path` 改为 `'data/recovered/adsb.json'`（或复制到 `data/graphs/` 后指向新路径），将 `[database].dsn` 的库名改为 `adsb`，运行 `.venv\Scripts\adsb.exe doctor` 确认全部通过。
7. **核实业务成果**：双击 `start-workbench.bat`，抽查航班总数、最近人工编辑的机位/OD 审核记录、路径库 `verified` / `rejected` 状态及备注是否完整一致。

---

## 5. 常见故障排查

遇到任何启动或运行异常，优先在仓库根目录运行 `.venv\Scripts\adsb.exe doctor` 获取逐项诊断：

| 现象 | 可能原因 | 处理方法 |
|---|---|---|
| 双击 `start-workbench.bat` 立即报错或提示找不到入口 | `.venv\Scripts\adsb.exe` 缺失或未初始化虚拟环境 | 在仓库根目录执行 `uv sync`，确认 `.venv\Scripts\adsb.exe` 生成后再启动。 |
| `doctor` 报 `[失败] Python`（版本不符或缺少依赖） | Python 非 3.13 或虚拟环境损坏/依赖不全 | 删除损坏的 `.venv` 后重新执行 `uv sync`（无需安装 `graph-build` 或 `dev` 组）。 |
| `doctor` 报 `无法连接到 PostgreSQL 服务` 或连接超时 | PostgreSQL 服务未启动、主机/端口错误或远程 SSH 隧道断开 | 在 Windows 服务中启动 PostgreSQL；核对 `config.local.toml` 的主机与端口；远程库先重建 `ssh -L` 隧道。 |
| `doctor` 报 `数据库认证失败（用户名或密码错误）` | `[database].dsn` 中用户名或密码与 PostgreSQL 不一致 | 核对 `config.local.toml` 的账号密码；含特殊字符的密码需做 URL 编码。 |
| `doctor` 报 `目标数据库不存在` 或 `[失败] 数据表` | `dsn` 库名拼写错误，或新库尚未执行核心建表 DDL | 核对库名；若为新库，执行 `sql/schema/create_core_tables.sql` 建表。 |
| 启动提示端口 `8765` 已被占用 | 工作台已在另一个窗口运行，或其他程序占用了该端口 | 检查任务栏/终端是否已开启工作台（勿重复启动）；若被其他程序占用，关闭该程序或在 `config.local.toml` 修改 `[workbench].port`。 |
| 页面返回 HTTP 503 或 `doctor` 报 `[失败] 前端` | 未构建前端、`web_dist/index.html` 为空/编码损坏或缺失脚本资源 | 在仓库根目录执行 `pnpm --dir frontend/workbench install --frozen-lockfile` 与 `pnpm --dir frontend/workbench build`。 |
| `doctor` 报 `[失败] 机场图`（未找到或无法加载） | `config.local.toml` 的 `graph_path` 写错、相对路径不对或 JSON 损坏 | 检查 `graph_path` 是否相对于仓库根目录有效；文件损坏时从备份恢复。 |
| 工作台打开后看不到已有匹配结果或路径库 | 机场图被编辑保存后 `graph_id` 已变化，与库中旧记录的 `graph_id` 不一致 | 确认 `graph_path` 是否指向原图；若确为新版本图，需在新图上重新运行匹配与 `adsb routes import`。 |
| `adsb backup create` 失败 | 备份期间正在保存机场图、数据库连接异常、或磁盘空间不足 | 暂停机场图编辑与批量任务，检查磁盘空间与数据库连接后重试。 |
| `adsb backup restore` 失败 | 默认模式下目标库名或 `data/recovered/<new_db>.json` 已存在、账号缺少 `CREATEDB`/目标库拥有者权限、指定了系统库、备份包损坏或代码版本表列不匹配 | 保持原配置不动；按提示更换全新 `--new-db`（或确认后加 `--force-cover` 覆盖非系统库）、补齐权限、先用 `backup verify` 验证压缩包，或切回备份时的代码版本。 |
