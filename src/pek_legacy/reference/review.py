"""July route15.py:3–19. Input distances are metres, gaps are seconds."""

ALLOWED = {"无机位坐标", "端点观测不足", "覆盖或间隔未达标", "其他双端样本", "同位样本"}


def review(
    tier: str,
    flags: tuple[str, ...],
    stand_m: float | None,
    runway_m: float,
    stand_gap_s: float,
    runway_gap_s: float,
    jump: float,
    movement: float,
    duration: float,
    length: float | None,
) -> list[str]:
    if tier not in ALLOWED:
        return [tier]
    z = []
    for f in ("起降较原值偏移", "时长异常", "多次越界", "近远属性冲突"):
        if f in flags:
            z.append(f)
    if stand_m is not None and stand_m > 80 + 10 * stand_gap_s:
        z.append("机位端偏离")
    if runway_m > 150 + 20 * runway_gap_s:
        z.append("跑道端偏离")
    if jump > 45:
        z.append("点位跳变")
    if movement < 100:
        z.append("移动范围不足100米")
    if length and abs(duration) * 40 + 45 < length:
        z.append("时长与路程不符")
    return z
