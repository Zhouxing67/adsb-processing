# 阶段 2 · 双运行图构建与验收

## 调用方式

~~~python
rules = airport.routing_rules()
for issue in rules.issues:
    print(issue.code, issue.edges, issue.blocking)

# 有冲突时，仅供诊断
preview = airport.routing_graph("departure", preview=True)

# 有阻断项时抛出 airport_surface.routing_rules.RoutingConflict
rules.validate()
arrival = airport.routing_graph("arrival")
departure = airport.routing_graph("departure")
~~~

省略 movement 时沿用阶段 1 的双向拓扑。Matcher 尚未接入双图。preview 仅用于诊断，不可将预览结果用于正式匹配。任意阻断项都会阻止正式调用，即使已生成预览缓存。

## 输入和输出

- 对 taxiway 使用 role。缺省为自动，normal 截断自动延伸，runway_connector 指定普通连接道。rapid_exit 仅进港，runway_entry 仅离港。按完整物理边 ID 读取属性。专用功能结束于最后一条标注边。标注时应覆盖整个专用段。
- 通过 rules.edges[canonical_edge_id(edge)] 获取 role、effective、source、root、arrival、departure 和 disabled_reason(movement)。两图均禁用的冲突边在预览中没有可用方向。
- 机位端优先采用唯一的 parking_position 节点标记，缺失时查找唯一的末端。两端均接通且无标记时不能根据坐标顺序决定进出方向。
- 按接口向外遍历到第一个分叉，人工连接段可以继续延伸。不同接口通往同一公共交叉点时，分支各自结束。接口只开放该方向的跑道进出和滑跑转移。首版未开放任何穿越许可。
- 每个 AirportGraph 快照按需共享投影、规则和切线，按方向与 RoutingConfig 拆分路由缓存。序列化的图文档不含派生数据。编辑后应创建新快照。直接修改 NetworkX 数据后应重新构造 AirportGraph，避免沿用原有索引与缓存。
- 无效角色和非滑行道用途在输入阶段报错。方向冲突、孤立标注、多根争用、环路和专用段不可达会阻断正式构图。未标注间隙与无拓扑连接的几何穿越作为复核提示，不能据此自动判断通行许可。

## 验证

运行 `.venv/Scripts/python.exe -m pytest -q tests/test_operational_routing.py tests/test_surface_routing.py`。覆盖方向、单向机位、交叉点、树状分支、专用段中途接入、跑道绕行、平行边、几何误差、缓存及版本隔离。小图逐对比较 CSR 与 NetworkX 最短距离，真实机场图检查有向状态、转移与图版本。

在阶段 0 对应的 ZBAA 物理图上，未写入任何人工标注。2,353 条物理边中有 58 条推导为连接道。当前结果只反映诊断预览。

| 图 | 有向状态 | 转移 |
|---|---:|---:|
| 原双向 | 4,706 | 7,182 |
| 进港预览 | 4,256 | 6,053 |
| 离港预览 | 4,256 | 6,053 |

27 条机位边涉及 24 个机位编号，均因两端接通且无端点标记而报告 ambiguous_stand。这些边在预览中被禁用。正式启用前需要核实机位拓扑并完成专用通道标注。原有 229 架次和两个合成失败输入通过旧入口回放，结果 SHA-256 与阶段 0 一致。这项检查仅确认旧匹配行为保留。双图对真实路径、耗时和成功率的影响留待接入匹配后验证。
