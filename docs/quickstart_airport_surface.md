# 主线一：机场图构建与人工修订（AirportSurface）

本主线负责离线生成并人工修订机场地面路网 JSON（如 `data/graphs/zbaa_final.json`）。**建图与编辑完全基于本地文件，不依赖 PostgreSQL**；仅在执行 `adsb surface export-od` 同步机位/跑道字典时连接数据库。

> 原理与数据结构见 [机场图数据设计](airport_surface.md) 与 [机场图模块指南](../src/airport_surface/README.md)；总览入口见 [快速上手总览](quickstart.md)。

```mermaid
flowchart LR
    A["OSM / traffic<br/>(可选)"] --> B["原始图<br/>zbaa_raw.json"]
    B --> C["机场图编辑器<br/>人工检查与修复"]
    C --> D["已确认图<br/>zbaa_final.json"]
    D -. "填入 config.local.toml<br/>graph_path" .-> E["主线三：路径匹配"]
    D -. "adsb surface export-od" .-> F[("public.airports_od")]
```

---

## 1. 从 OSM 自动构建原始图（可选）

若已有原始图或修订图（如 `data/graphs/zbaa_raw.json` / `zbaa_final.json`），可直接跳至第 2 节。

需要从 OSM 重新生成原始机场图时，先安装可选建图依赖组再运行命令：

```powershell
uv sync --group graph-build

uv run --group graph-build adsb surface build `
  --airport ZBAA `
  --projection EPSG:32650 `
  --output data/graphs/zbaa_raw.json
```

| 参数 | 用途 |
|---|---|
| `--airport` | ICAO 机场代码（如 `ZBAA`）。 |
| `--projection` | 适合该机场的米制投影坐标系（首都机场为 `EPSG:32650`）。 |
| `--output` | 输出路径，省略时默认为 `data/graphs/<icao小写>_raw.json`。 |
| `--force` | 允许覆盖已存在的输出文件（默认拒绝覆盖）。 |

保存完成后命令会自动重新加载并核对 `graph_id` 完整性。

---

## 2. 人工检查与修订

启动浏览器机场图编辑器前需已构建前端产物（见 [部署指南](operations.md#12-从零部署步骤windows)）。默认监听 `http://127.0.0.1:8765/`，支持 `--host`、`--port`、`--no-browser`。

### 2.1 查看或就地编辑已有机场图

```powershell
.venv\Scripts\adsb.exe surface edit --graph data/graphs/zbaa_final.json
```

- 省略 `--graph` 时默认加载 `data/graphs/zbaa_final.json`。
- 页面中的「保存」会直接覆盖写回当前打开的文件。

### 2.2 从原始图生成独立修订版（保留原图）

```powershell
.venv\Scripts\adsb.exe surface edit `
  --graph data/graphs/zbaa_raw.json `
  --output data/graphs/zbaa_final.json
```

- 目标文件已存在时需更换 `--output` 或加 `--force`。
- 指定 `--output` 后，页面中的「保存」和「完成」均写入 `--output`，「完成」随后自动停止服务。

### 2.3 编辑器操作要点

- **查看与检查**：初始处于只读查看状态，可按节点、边端点或机位编号 `ref` 搜索，也可打开拓扑检查面板定位断头路、孤立节点与属性缺失。
- **进入编辑**：点击「编辑图」后，支持切分边、绘制缺失连接、从来源边派生连接、预览并收缩节点集合，以及删除节点或边；属性浮层可修改 `aeroway`（`taxiway`、`runway`、`parking_position`）、`name` 和 `ref`。
- **保存与校验**：「保存属性」仅作用于当前会话（支持 `Ctrl+Z` 撤销）；点击顶部「保存」或「完成」才会执行三项不变量校验并原子写入 JSON 文件。

---

## 3. 导出机场 OD 字典（可选）

可将机场图中的机位与跑道编号同步至 PostgreSQL `public.airports_od` 表（供下游 OD 查询使用）：

```powershell
# 默认模式：替换该机场在 public.airports_od 中的过期条目
.venv\Scripts\adsb.exe surface export-od --graph data/graphs/zbaa_final.json

# 增量模式：保留已有行，仅追加新条目
.venv\Scripts\adsb.exe surface export-od --graph data/graphs/zbaa_final.json --append
```

---

## 4. `graph_path`、`graph_id` 与持久化影响

- **`graph_path`**：写在 `config.local.toml` 顶部的文件路径（相对路径按仓库根目录解析），决定工作台、批处理、路径库导入与备份读取哪一份机场图。
- **`graph_id`**：由机场图拓扑、几何与属性计算出的确定性内容哈希。`public.flight_match_results` 与 `public.route_library` 均以 `graph_id` 作为版本分区键。
- **修改并保存机场图的影响**：
  - **修改了什么 / 保存在哪里**：直接原子覆盖 `--output`（或就地覆盖 `--graph`）指向的本地 JSON 文件，**不会删除或修改 PostgreSQL 中的任何旧记录**。
  - **对已有匹配结果与路径库的影响**：只要图内容发生变化，`graph_id` 就会改变。工作台切换到新图后，旧 `graph_id` 下的匹配结果与路径库不会显示在新图视图中（它们仍保留在数据库里，切回旧图仍可见）。若要基于新图开展工作，需重新运行匹配并执行 `adsb routes import`。
  - **撤销与备份建议**：会话内未保存的编辑可撤销；一旦覆盖写盘无法从编辑器回滚。**就地编辑生产机场图前，建议先运行 [`backup-workbench.bat`](../backup-workbench.bat) 或通过 `--output` 另存为新版本文件。**
