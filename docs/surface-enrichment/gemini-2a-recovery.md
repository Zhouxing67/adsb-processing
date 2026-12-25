# Gemini 任务　阶段 2A 恢复路径质检

请直接完成编码与合成测试。先读根目录 AGENTS.md、[路线图](roadmap.md) 的阶段 2A 和 1B、[高速段报告](phase-2a-segments.md)，以及 `src/path_map/{path,quality,kinematic_quality,batch}.py` 和 `src/surface_enrichment/recovery/runway.py`。只新增两个文件。

- `src/path_map/quality/recovery.py`
- `tests/test_recovery_quality.py`

实现可单独调用的纯函数，供机位、跑道两种补全的重匹配结果共用。

```python
def assess_recovery(
    outcome: MatchOutcome, chronological_flight: Flight, *,
    movement: Literal["arrival", "departure"],
    expected_stand: str, expected_runway: str,
    config: RecoveryConfig = RecoveryConfig(),
) -> RecoveryQuality: ...
```

- 使用 frozen slots 数据类。返回 `direction`（`aligned / axis_only / conflict / unknown`）、`coverage: PathCoverage | None`、`motion: KinematicSummary | None`、`stage: str | None`、`blockers: tuple[str, ...]`、`warnings: tuple[str, ...]`。原因码稳定、去重、顺序确定。不可输出自动写回或参考库准入许可。
- 先校验成功状态、非空路径、路径拓扑与 OD、进离港、机位、跑道。只用 Path 自有接口。优先核对 `Path.od.runway_direction`，方向冲突或候选不在 `runway_refs` 中必须阻断。接口未定向且双向时保留 axis_only 警告，单方向且相符才可判 aligned。禁止用 MatchOutcome 回显的输入跑道证明方向。明确处理无 OD、匹配失败和无观测。
- 复用 `evaluate_path_coverage`、`summarize_flight_motion`、`Path.has_closed_loop` 和 `Path.reversals`。使用传入的真实时间顺序观测，不排序、不改输入，不使用 Matcher 的占位时间。闭环、运动学跳点（超额 >45 m）列入 blockers。折返、重复/逆序时间、少于 5 点、少于 4 个位置、移动不足 100 m、覆盖率 <0.5、最大间隙 >500 m 列入 warnings。数值阈值可配置、拒绝非法值。无时间窗口不推断正式滑行质检结论。
- 记录匹配阶段，缺失阶段及 od_bounded 提示待独立验证。禁止写库、访问业务数据、改 Matcher、共享导出、脚本、已有测试或文档。不要提交 Git。
- 合成测试覆盖上述分支、同轴反向、阈值等号、组合异常、确定性与输入不变性。至少使用一条真实构造的 Path 验证接口。执行 `.venv\Scripts\python.exe -m pytest -q tests/test_recovery_quality.py tests/test_path_quality.py tests/test_kinematic_quality.py`，对新增文件运行虚拟环境 Ruff 和 ty。报告接口、原因码、测试结果和未决项。如需数据库，只报告阻塞，不操作业务库。
