# Gemini 编码任务　阶段 1A 路径分解

请在本仓库完成阶段 1A 任务 A。先读根目录 AGENTS.md、[路线图](roadmap.md)、[阶段 0 复核](phase-0-review.md)和[阶段 1A 契约](phase-1a.md)。以任务 A 的签名、分组规则和验收样例为准。直接实现并测试。

只新增以下两个文件，保留其他人的工作。

- `src/path_map/decomposition.py`
- `tests/test_path_decomposition.py`

实现 `DecompositionInput`、`DecompositionConfig`、`RouteParts` 和 `decompose_routes`。复用 Path 和完整有向边键。同组最长种子优先，同长按 route_id 升序。离港只反转比较顺序，输出保留实际方向。处理单机位种子、完整前缀、平行边、比例取整和最大尾差。避免全量路径两两比较。

覆盖契约全部合成样例、非法输入、空输入、输入不变性和打乱顺序后的确定性。验证每条 Exact 恰好映射一次、边序列无损拼接和分合流节点。不要依赖 PEK 包、数据库或 route_library。不要修改共享导出、Matcher、观测读取、运动学模块、文档或检查配置。接口有冲突请记录并反馈。实库试算由集成方负责。

在 Windows 项目根目录运行以下检查。

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_path_decomposition.py tests/test_architecture.py
.venv\Scripts\ruff.exe check src/path_map/decomposition.py tests/test_path_decomposition.py
.venv\Scripts\ty.exe check src/path_map/decomposition.py
.venv\Scripts\ty.exe check src
```

区分本次引入的问题与既有全库检查失败。不要移除历史资料或禁用检查。交付文件清单、测试结果、算法复杂度和遗留问题，不提交 Git 变更。
