# adsb-processing

数据准备核心包含机场图、航班、轨迹匹配、路径库和场面增强算法。所有模块位于 [adsb_processing](src/adsb_processing/) 下。核心不导入 CLI 或工作台，也不要求安装 Web 服务。

日常开发在仓库根目录运行 `uv sync`，使用根项目的锁文件和测试环境。需要从 OSM 建图时使用 `uv sync --group graph-build`。单独构建核心包可在根目录运行 `uv build projects/adsb-processing --wheel`。

```python
from adsb_processing.airport_surface import load_graph
from adsb_processing.path_map import Matcher, MatchConfig
```

独立安装只提供 Python 代码。运行数据、机场图、数据库配置和 [SQL](../../sql/schema/) 仍由调用方提供。依赖仓库默认资源的命令从根目录执行。

领域依赖由 [架构测试](../../tests/test_architecture.py) 约束。修改核心时，同时检查根应用和子项目。

```powershell
.venv\Scripts\ruff.exe check
.venv\Scripts\ty.exe check src projects/adsb-processing/src
.venv\Scripts\python.exe -m pytest -q
```
