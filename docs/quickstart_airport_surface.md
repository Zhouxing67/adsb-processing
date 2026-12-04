# 主线一：机场图构建与人工修订（AirportSurface）

本主线负责离线生成并人工修订机场地面路网 JSON（如 `data/graphs/zbaa_final.json`），**完全基于本地文件，不依赖 PostgreSQL 数据源**。

> 原理与数据结构见 [机场图数据设计](airport_surface.md) 与 [机场图模块指南](../src/airport_surface/README.md)；总览入口见 [快速上手总览](quickstart.md)。

```mermaid
flowchart LR
    A["OSM / traffic"] --> B["原始图<br/>zbaa_raw.json"]
    B --> C["机场图编辑器<br/>人工检查与修复"]
    C --> D["已确认图<br/>zbaa_final.json"]
    D -. "填入 config.local.toml<br/>graph_path" .-> E["主线三：路径匹配"]
```

---

## 1. 前置准备

在仓库根目录完成基础 Python 依赖安装与前端构建（若已在总览步骤中完成可跳过）：

```powershell
uv sync
pnpm --dir frontend/workbench install --frozen-lockfile
pnpm --dir frontend/workbench build
```

---

## 2. 从 OSM 自动构建原始图（可选）

若已有原始图或修订图（如 `data/graphs/zbaa_raw.json` / `zbaa_final.json`），可直接跳至第 3 节。

需要从 OSM 重新生成原始机场图时，先安装建图依赖组再运行统一命令：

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
| `--force` | 允许覆盖已存在的输出文件。 |

---

## 3. 人工检查与修订

支持两种启动方式，默认均监听 `http://127.0.0.1:8765/`，并支持 `--host`、`--port`、`--no-browser`（例如 `--port 8877 --no-browser`）。

### 3.1 直接查看或就地编辑已有机场图

```powershell
uv run adsb surface edit --graph data/graphs/zbaa_final.json
```

- 省略 `--graph` 时默认加载 `data/graphs/zbaa_final.json`。
- 页面中的「保存」会直接写回当前打开的文件。

### 3.2 从原始图生成独立修订版（保留原图）

```powershell
uv run adsb surface edit `
  --graph data/graphs/zbaa_raw.json `
  --output data/graphs/zbaa_final.json
```

- 目标文件已存在时请更换 `--output` 或加 `--force`。
- 指定 `--output` 后，页面中的「保存」和「完成」均写入 `--output`，「完成」随后自动停止服务。

---

## 4. 编辑器操作要点

- **查看与检查**：页面初始处于只读查看状态，可按节点、边端点或机位编号 `ref` 搜索，也可打开拓扑检查面板定位断头路、孤立节点与属性缺失。
- **进入编辑**：点击「编辑图」后，左侧工具支持切分边、绘制缺失连接、从来源边派生连接、预览并收缩节点集合，以及删除节点或边；属性浮层可修改 `aeroway`（`taxiway`、`runway`、`parking_position`）、`name` 和 `ref`。
- **保存生效**：「保存属性」仅应用到当前会话（支持「撤销」）；点击顶部「保存」或「完成」才会执行不变量校验并写入 JSON 文件。
- **对接下游**：修订完成后，将最终图路径写入 `config.local.toml` 的 `graph_path = 'data/graphs/zbaa_final.json'`，即可供 [主线三：路径匹配](quickstart_matching.md) 使用。
