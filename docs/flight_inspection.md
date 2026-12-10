# 航班与路径表格巡检

地图左栏的“航班”Tab 统一使用 `InspectionStepper`、`RailStandAssignPanel` 和 `MapFlightRailItem`。默认展示手动地图集合；通过表头“巡检航班”、行操作“巡检此航班”或侧栏“表格巡检”进入表格巡检，工作区显示地图与航班表格分屏。

## 两种队列

- 手动地图集合来自 `useMapLayerStore.flightsLayer.entries`，单行加图、勾选后“加入地图”和巡检行尾 Pin 显式加入。复选框仅控制批量选择，手动集合跨筛选保留。
- 表格巡检实时投影唯一表格控制器的 `displayRows`，包括编辑后暂留行；完整展示当前页，不做 80 条截断。
- 两种模式共用轨迹/路径开关、机位编辑、重新匹配、异常归档与观测详情。手动模式行尾为“移出地图”，巡检模式为“加入地图”，已加入时禁用并标明状态。

## 状态与几何

`FlightWorkspaceProvider` 在 Workspace 下持有唯一表格控制器和巡检协调 hook。表格交互不向 Workspace 传播更新；地图通过单独的投影上下文和 memo 边界订阅地图所需数据。暂留行投影在数据不变时保持引用稳定。

`useFlightInspectionStore` 仅保存 active、currentKey、showAllPage 和按 flight_key 记录的轨迹/路径显隐覆盖，默认全部显示。队列记录仍归表格，几何仍归 TanStack Query。

单条模式订阅 `flightGeometryOptions(currentKey)`。点击“全部”或开启框选后展示本页全部；通过集中 Query key 的批量查询，仅为缺失或已失效的几何调用 `api.flightGeometriesBatch`，复用现有紧凑几何解码并写入同一份几何缓存。尚未读取几何的侧栏行仍可导航，不为列表的每一行发送单独请求。失败时提供重试入口。

`MapWorkspacePane` 在巡检中直接渲染队列的几何投影，不向手动 flightsLayer 写入临时记录，也不修改手动 isolatedKey。退出后立即使用原有手动图层及隔离态；只有显式 Pin 会留下新记录。巡检侧栏编辑复用表格暂留行捕获，避免当前项因不再符合筛选而消失。机位批量修改在巡检中仅清理已完成的待改标记，不删除手动地图航班。框选使用当前巡检投影，批量提交限制在本页和框选范围内。

## 导航与视角

侧栏、表格行操作和非交互单元格切换同一个当前项，并将当前项滚入可视区域。方向键在页内逐条巡检，到首尾停止；PageUp/PageDown 与侧栏分页同步切换表格页。新页加载后从第一条开始；“全部”模式保留。Escape 或“退出巡检”结束巡检。筛选仍沿用原有选择清理和 useTableMemory 持久化规则。

定位只在巡检开启、当前键切换且几何可用时执行一次，或由用户点击当前航班主动执行；尊重机位巡检的“锁定巡检视角”。编辑、几何刷新和表格加载状态变化不会再次定位。

两张表均不再使用全局反向翻页适配器；`pageNavigation.ts`、注册器和页步进协调器已删除。底部拖拽 Tab 分屏、路径库巡检和普通地图跨筛选对比保持原有方式。

## 验证

`tests/state-browser/flight-inspection.spec.ts` 覆盖 100 行导航、分页、几何批量缓存、Pin、手动集合与隔离态保护，以及改机位后的视角保持；字段流程与暂留行另有对应测试。


## 路径表格巡检

`RouteWorkspaceProvider` 与航班 Provider 对称，在 Workspace 下持有唯一路径控制器。表头“巡检路径”、行操作“巡检此路径”及侧栏路径 Tab 的“表格巡检”均打开地图与路径表格分屏，展开左栏并切至路径 Tab。航班与路径表格巡检互斥，启动一侧即停止另一侧。

`useRouteTableInspectionStore` 仅保存 active、currentRouteId、showAllPage 和按 route_id 记录的显隐覆盖。`useRouteTableInspection` 的队列始终来自 `displayRows`，完整展示当前页及暂留行，不保存记录或队列副本。单条订阅 `routeGeometryOptions`；“全部”通过集中 Query key 调用 `loadRoutesBatch`，仅批量读取缺失或已失效的几何，写回同一 Query 缓存。

`MapRouteList` 共用两种模式的步进、审校、关联航班和支撑航班对比 UI。巡检中按 V 通过、X 驳回、F 切换支撑航班叠加、L 切换关联航班面板，方向键切换当前项，PageUp/PageDown 或侧栏分页切换表格页，Escape 退出。切换当前路径时跟随已打开的关联航班面板，并尊重 autoOverlayOnStep。开启巡检前的关联航班与对比选择在退出时恢复。

地图使用巡检投影覆盖可见路径及聚焦请求，不写入手动 routesLayer，也不改变其 isolatedKey、显隐和聚焦状态。行尾 Pin 显式加入手动集合；已加入时标明状态并禁用。退出即恢复手动集合和隔离态。只有启动、切换路径或用户主动定位会发出新聚焦请求，状态、备注和几何刷新均不会重置视角。

## 共享暂留行

`features/shared/useRetainedRows.ts` 提供泛型展示锚点与投影，接受 getKey、resolveItem 和 matchesFilter。航班与路径仅保留薄适配层，更新后的记录、详情和筛选成员资格继续从 Query 读取。成功写入前捕获原位锚点，失败不提交；筛选、排序、页大小或页码变化清理锚点，迟到的写入不能将旧页记录放回新页。

路径审校继续使用 `useUpdateRouteReview` / `useBatchUpdateRouteReview`。单条状态或备注修改在成功后、刷新列表前提交暂留锚点；例如 candidate 改为 verified/rejected 后保留原位，禁用批量复选框，仍可继续核查或反悔。筛选成员资格以服务端筛选查询为准。路径表格与侧栏审校共用这条流程。

路径回归位于 `tests/state-browser/route-inspection.spec.ts`，覆盖零污染退出、审校暂留与视角保持、完整页面、批量缓存、Pin、分页、对比联动以及两种巡检互斥。


## 快捷键上下文

完整键位与保护规则见 [工作台快捷键](keyboard_shortcuts.md)。表格巡检处理器已从侧栏移入持续挂载的协调 hook，收起左栏或切换 Tab 不会使巡检键位失效；表格、地图与关联航班面板按交互上下文分配按键。Space 只标记，Shift+Space 标记并下一条；V/X 原位审校，Shift+V/X 成功后推进。

Shift+P 将当前页（含暂留行）追加到手动画布，两张表共用既有批量加载与确认。已加入项跳过，不覆盖手动集合，不改变勾选、隔离和视角；取消确认不会加图。
