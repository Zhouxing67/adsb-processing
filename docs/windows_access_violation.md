# Windows 间歇性 Access Violation 与内存损坏排查记录

本文记录项目在 Windows 环境下（包括离线大批量路径匹配、机场图构建校验）遇到的间歇性 `Windows fatal exception: access violation` 及伴随的离奇运行时异常的排查过程、纯 Python 最小复现样例、根因分析与工程建议。

---

## 1. 复现环境

| 项目 | 值 |
|---|---|
| 操作系统 | `Windows-11-10.0.26200-SP0` |
| Python 版本 | `3.13.15 (main, Sep 1 2026, 14:16:48) [MSC v.1944 64 bit (AMD64)]`（`uv` 托管独立构建 `cpython-3.13-windows-x86_64-none`） |
| GIL 状态 | `True`（标准带 GIL 构建） |

---

## 2. 观测到的异常现象

在高频循环（例如大批量航班匹配、`validate_source_intervals` 遍历、或纯 Python 压力循环）中，同一份代码在不同运行次序下会随机出现以下**纯 Python 逻辑层面不可能发生**的异常：

| 异常表现 | 含义 |
|---|---|
| `AttributeError: 'str' object has no attribute 'get'` / `'LineString'` / `'code'` | 局部变量原本持有边属性 `dict`，运行中指针错位指向了其他对象（如 `'parking_position'`、`LineString` 或 `code` 对象）。 |
| `TypeError: 'int' object is not callable`（发生在 `tuple(...)` 调用处） | 连内置类型对象 `tuple` 的引用都被破坏。 |
| `MemoryError`（发生在返回空列表的列表推导式） | 并非真的内存耗尽，而是对象头/长度字段损坏导致分配异常。 |
| `ValueError: generator already executing` | 单线程同步代码中的全新生成器表达式 `<genexpr>` 出现状态位损坏。 |
| `Fatal Python error: _PyEval_EvalFrameDefault: Executing a cache.` | CPython 3.13 自适应字节码解释器在执行内联缓存时读到了损坏的指令/缓存状态。 |
| `Windows fatal exception: access violation`（或进程静默异常退出） | 野指针解引用，操作系统直接终止进程。 |

---

## 3. 二分排查过程

从最早暴露问题的 `build_airport_graph.py` 出发，逐层剥离依赖，得到如下对照结果：

| 阶段 | 测试内容 | 结果 | 结论 |
|---|---|---|---|
| 1 | `build_graph("ZBAA", "EPSG:32650")`（默认 GC） | 稳定失败（`AttributeError` / `TypeError` / `access violation`） | 问题可稳定触发。 |
| 2 | 同上，加 `gc.disable()` | 全部通过（`nodes=1963 edges=2739`） | 触发频率与 GC / 堆活动高度相关。 |
| 3 | 不导入 `traffic`，仅 `load_graph("data/graphs/zbaa_final.json")` + 循环 1,000 次 `derived_edges("nonexistent")` | 稳定复现（`AttributeError: 'LineString' object has no attribute 'get'`） | 排除 `traffic` 与 OSM 解析。 |
| 4 | 同样循环，加 `gc.disable()` | 通过 | 再次验证与堆分配/GC 压力高度相关。 |
| 5 | 零项目代码，仅测试单个第三方库 `import` + 纯 Python 循环 | `import numpy` 触发 `MemoryError`；`import pyproj` 触发 `AttributeError: 'code' object has no attribute 'get'` | 不是某一个特定 C 扩展（如 `shapely`）独有。 |
| 6 | **零第三方库**：仅导入 Python 标准库 + 纯内置数据结构（`list`/`tuple`/`dict`/`str`/`dataclass`）跑 5 轮 | 第 3 轮触发 `Windows fatal exception: access violation`，第 4 轮静默崩溃 | **彻底排除项目业务代码与所有第三方 C 扩展（`networkx`、`shapely`、`pyproj`、`numpy`、`duckdb` 等）。** |
| 7 | 同上纯标准库脚本，加 `gc.disable()` 跑 5 轮 | 虽全部打印 `PASS`，但第 1 轮仍出现 `ValueError: generator already executing` | 即使关闭循环 GC，单线程生成器状态仍偶发损坏，说明问题出在更底层的解释器或硬件层面。 |

---

## 4. 纯 Python 最小复现样例

以下脚本**不依赖任何第三方库和项目代码**，只使用 Python 标准库与内置数据结构（`list`、`tuple`、`dict`、`str`、`dataclass`）。在 PowerShell 中直接执行（连续跑 5 轮以覆盖随机性）：

```powershell
for ($t = 1; $t -le 5; $t++) {
    Write-Output "--- Run $t ---"
    .venv\Scripts\python.exe -X faulthandler -c "
import asyncio, email, inspect, pathlib, typing, decimal, json, re, urllib.request
from dataclasses import dataclass
@dataclass(frozen=True, slots=True)
class Seg: source_id: str
def read_segs(d): return d.get('segs') or ()
edges = [(str(i), str(i+1), 0, {'segs': (Seg(f's-{i//3}'),)}) for i in range(2700)]
for _ in range(3000):
    _ = [(u,v,k,d) for u,v,k,d in edges if any(s.source_id == 'x' for s in read_segs(d))]
print('PASS')
"
}
```

典型崩溃输出：

```text
--- Run 3 ---
Windows fatal exception: access violation

Current thread 0x0000b35c (most recent call first):
  File "<string>", line 9 in <genexpr>
  File "<string>", line 9 in <module>
```

## 5. 已知范围与待验证原因

上面的单线程脚本在当时的 Windows 环境中也能触发异常。这将排查范围缩小到了项目依赖之外，但现有记录不足以确定具体原因。保留解释器版本、运行次数和完整错误输出，再做两组对照：

1. 在同一机器上更换 Python 补丁版本，比较相同脚本的失败频率。
2. 在另一台机器上使用相同解释器构建重复运行。结合两组结果判断下一步应检查解释器、系统环境还是硬件稳定性。有限轮次全部通过仍可能漏掉间歇故障。

## 6. 对当前项目的影响

来源区间验证已改为单遍归集图边，减少重复扫描。批处理入口为 `uv run adsb match batch`。排查时可用 `--workers 1 --limit 100` 缩小输入和并发范围。进度刷新会写出部分 JSONL，只有整次运行成功结束后才会写出 `summary.json`。
