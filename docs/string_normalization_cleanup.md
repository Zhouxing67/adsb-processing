# Gemini 执行计划：移除业务层重复的字符串清洗

目标是在 DuckDB 导入、工作台请求和机场图加载已经规范化字段的前提下，移除重复转换。范围限 Python 调用链，跳过 `sql/`。假定数据库全量重导，工作台通过 FastAPI 写入。

## 1. 先清理仅消费请求 DTO 的服务方法

在 `src/airport_workbench/flights/workbench.py` 核对 `FlightFilter.validate`、`update_stand`、`update_stands_batch` 的调用方。对已由对应 Pydantic 字段处理的 `query`、`route_id`、`stand`，直接传值。保留范围校验、批量去重、事务和匹配结果失效处理。

在 `src/airport_workbench/routes/service.py` 清理单条及批量审核方法中重复的备注 trim。保留 `clear_note` 的优先级：未提供备注应保留已有备注，显式清空应删除备注。列表、选择和异常检测的单值过滤参数可用同样方法核对。每处转换都要检查实际调用方；若有绕过 DTO 的生产路径，应追到该路径的输入边界。

## 2. 单独处理列表与查询

路径筛选的三个状态要分别测试：未传列表时查询全部；显式传入全空白列表时返回零条；空白与有效值混合时只匹配有效值。可将已规范化元素的重复 `.strip()` 改成过滤空字符串，保留传给 repository 的 `None` 与 `[]` 的区别。航班列表中 `stands=['']` 和 `runways=['']` 代表筛选空机位和空跑道，需保留空字符串。

检查 `src/flight/catalogue.py` 和 `src/route_library/repository.py` 的查询入口。只有在所有调用方保证已 trim 时才删除查询词的重复 trim。保留不区分大小写搜索所需的 `lower()`、`casefold()` 和 SQL 比较表达式，也要保留机位冲突计数、去重、空集短路及枚举合法性检查。

## 3. 最后清理 matcher

在 `src/path_map/matcher.py` 分别追踪 `_is_valid_pure_path`、`_flight_runway_spec` 的 `flight.runway_ref`。检查工作台、CLI 和批处理构造 `Flight` 的入口。只有各支持路径都提供规范化的已报告跑道时，才删除对整串跑道的重复 `.upper()`。

推断跑道可包含 `01L / 19R`。保留逐段拆分、段内边缘空白处理、空段过滤及 OD 比对；若与既有 `parse_runway_refs` 语义一致，可复用它。保留领域层对空机位、空跑道、非法 movement 和未知 OD 的拒绝逻辑。

## 分批验收

1. 按上述顺序分三批修改，每批先运行相关用例。测试使用 `.venv\Scripts\python.exe -m pytest -q`。服务层和查询批次覆盖 `tests/test_workbench_flights.py`、`tests/test_workbench_routes_and_issues.py`、`tests/test_route_library.py`；matcher 批次覆盖 `tests/test_path_map*.py` 对应的实际测试文件及批处理调用。
2. 保留并运行 `tests/test_ingest_csv_to_postgres.py` 和 `tests/test_graph_persistence.py`。验收包含 Python 空白集合与 DuckDB 实际 trim、非法图属性、拒绝清空已分类边后修订号和机位索引稳定，以及合法类型变更成功。
3. 最后运行全套 pytest、`.venv\Scripts\ty.exe check src` 及改动文件的 Ruff 检查。PostgreSQL 集成测试会重置项目测试库。Windows 单进程出现原生访问冲突时，记录栈并用独立 pytest 进程分批复跑，分别报告结果。
4. 交付清单按字段列出删除位置、上游保证、保留的业务语义和实际测试结果。避免用全局替换批量删除字符串方法。
