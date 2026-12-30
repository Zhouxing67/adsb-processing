# 工作台设计规范

本规范适用于 `frontend/workbench`，以航班、路径、观测记录、地图轨道和辅助侧栏的公共实现为基准。新增界面复用这些规则；未统一的旧界面按改动范围逐步接入。视觉调整不得改变筛选、选择、巡检、暂留、写入、点选、排序预览或快捷键行为。

## 权威来源与职责

| 内容 | 唯一维护位置 | 使用方式 |
|---|---|---|
| 颜色、字体、尺寸、圆角、阴影与间距变量 | `src/styles/index.css` | 调整公共变量，不在业务页复制数值 |
| 控件、容器与布局 | `src/components/ui/`、`src/styles/controls.css` | 组合公共组件，通过语义参数选择规格 |
| 交互状态与叠加 | `src/styles/states.css` | 声明 `data-current`、`data-highlighted`、`active`、`disabled` |
| 表格角色与操作列 | `src/components/ui/table.tsx`、`src/styles/tables.css` | 声明列角色、对齐和操作槽数 |
| 业务状态名称与语义色 | `src/domain/statusPresentation.ts`、`src/domain/palette.ts` | 引用映射，不复制状态判断和色板 |
| 地图文字与 CSS 解析 | `src/features/map/mapLabelStyle.ts`、`useMapLabelStyle.ts` | Canvas / Deck 共用解析后的变量 |
| 编号避让与绘制 | `src/domain/mapLabelLayout.ts`、`src/features/map/useObservationLabelRenderer.ts` | 复用布局算法，不另建编号渲染分支 |

文档解释规则与使用方式，代码是当前数值的唯一来源。修改公共契约时，同步更新本规范、调用方和相应检查；不要在文档、页面或测试中新增第二套业务状态映射。

## 状态语义和叠加

| 状态 | 声明 | 表现与约束 |
|---|---|---|
| 当前巡检项 / 当前观测记录 | `workbench-state-item` + `data-current` | 公共浅蓝底与左侧指示线；hover 不覆盖当前态 |
| 临时定位高亮 | `data-highlighted` | 独立轮廓，可与当前态叠加 |
| 键盘焦点 | 公共控件的 `:focus-visible` | 独立焦点轮廓，不借用当前态 |
| 批量勾选 | `Checkbox` 的选中状态 | 不把勾选、地图成员身份或暂留误画成当前行 |
| 暂留 / 不符合当前筛选 | `StatusBadge` | 保留事实信息，不对整行降透明度或等同禁用 |
| 控件激活 / 图层显示 / 地图成员 | `active`；切换按钮同时声明 `aria-pressed` | 公共激活颜色；普通 secondary 操作不代表当前项 |
| 禁用 | 原生 `disabled` | 仅作用于不可操作控件；图标操作可提供 `disabledReason` |
| 忙碌 | `busy` / 公共加载组件 | 业务层决定是否可取消、是否禁用，不由视觉组件推断 |

表格固定列跟随行底色，避免重复着色。高亮、当前态、焦点各有职责，不互相替代。Checkbox、Radio 使用公共焦点与禁用规则，不建立页面专用版本。

```tsx
<TableRow className="group workbench-state-item" data-current={isCurrent} data-highlighted={isHighlighted}>
  {/* 数据单元格 */}
</TableRow>
<IconActionButton inline label="显示轨迹" active={visible} aria-pressed={visible}
  disabled={!available} disabledReason="无轨迹" onClick={toggleVisible}>
  <Eye />
</IconActionButton>
```

标签页获得焦点后仍允许工作区业务快捷键（如 F、M）；方向键、Home/End、空格和回车保留标签自身的导航与激活行为。输入框和其他输入控件继续阻止业务快捷键，避免编辑时误触。

编辑弹层打开后聚焦主要输入框；重命名选中原文字，返回搜索时恢复搜索焦点。普通匹配确认聚焦提交按钮，破坏性确认保留取消焦点。中文输入法组词期间的 Enter 不提交；快捷键打开的编辑关闭后恢复原操作位置的焦点。

## 状态标签与行内操作

- 状态使用 `StatusBadge`；主状态保留圆点，补充事实使用 `dot={false}`，紧凑卡片可用 `compact`。
- 语义色从状态映射获取；不在页面中定义成功、异常、失败的颜色分支。异常归档与结构异常是不同事实，保留各自语义。
- 纯图标操作使用 `IconActionButton`，提供简短动作 `label`；行内操作声明 `inline`，使用公共命中区、图标尺寸和间距。
- 用 `tone` 表达操作语义，用 `active` 表达激活；可逆的移出地图操作使用中性语义。数据删除沿用现有危险操作和确认流程。
- 隐显用 `reveal`，禁用解释用 `disabledReason`，忙碌用 `busy`，不靠局部透明度和 hover 类重写。
- Tooltip 使用简短动作名和必要对象；快捷键统一为 `动作 (键)`，由 `shortcutHint` 格式化，不加“点击”“按下”“快捷键”等说明。开关提示使用成对的动作（如“显示原始轨迹”/“隐藏原始轨迹”），禁用时只说明原因。完整 ID、错误原因和截断数据保留原文；纯操作提示使用公共字体，真实 ID、数据内容可以使用等宽字体。

## 表格

所有数据表格使用 `ViewHeader`、`DataTableContainer`、`PaginationFooter`；不以 Radix `ScrollArea` 包裹 `Table`。

- `Table` 显式声明 `actionSlots`，无操作列时为 `0`。操作列使用 `TableActionHead`、`TableActionCell`、`TableActions`，不手算列宽。
- 通过 `kind` 区分 `text`、`identifier`、`numeric`、`time`、`selection`、`sequence`、`note`；数字和序号默认右对齐，选择列居中，可用 `align` 明确覆盖。
- 表格正文、表头、辅助内容分别使用公共字体层级。标识符、数值与时间使用公共等宽字体规则。
- `DataTableContainer` 根据面板宽度适配操作列：不超过 640px 时操作列随内容横向滚动，避免遮挡主要数据；较宽时保持右侧固定。表头继续纵向固定，所有操作仍可通过滚动和键盘访问。
- 行高是内容基线，不是裁剪上限；多行内容用 `TableCellStack`、`TableSecondary`，保留自然增长。
- 编辑单元格用 `InlineEditTrigger`，辅助标识符操作用 `TableSecondaryLink`，不在业务组件重写字号、行高、padding 或操作列背景。

## 控件、容器和侧栏

- 按钮、输入框、选择器使用公共 size 与 variant；不要以局部 `h-*`、padding、圆角、阴影修补已定义的语义角色。
- 筛选使用 `FilterBar`、`FilterRow`，操作分组使用 `ControlGroup`；过滤、重置与刷新使用 `wrap={false}` 作为整体换行，避免图标单独落行；分段选择使用 `SegmentedFilter`、`SegmentedFilterItem`。
- 地图浮动栏使用 `FloatingToolbar`、`ToolbarSeparator`；辅助侧栏使用 `ViewHeader`、`PanelSection`、`MetricGrid` 和 `Card`。
- 弹层使用 `PopoverContent padding="form|menu|none"`；静态容器与浮动容器通过公共 surface 区分。
- 垂直 `ScrollArea` 内容按视口宽度收缩；卡片信息与操作可分组换行，不以横向裁切隐藏动作。
- 页面可控制布局宽度、flex/grid、滚动、响应式排列、截断和必要的外间距。不要把合理布局差异作为规范违规处理。

### 表格子视图

- 主视图仅有地图、航班和路径库。航班表可进入观测记录，路径表可进入支撑航班，再进入观测记录。子视图沿用所属窗格，分屏时拖动所属主视图标签。
- 表格通过计数进入子视图。路径库的架次打开支撑航班，航班表和支撑航班表的观测点数打开观测记录。零值显示普通数字，操作列不重复提供入口。
- 支撑航班与观测记录共用 `DetailViewHeader`，左侧依次展示返回入口、标题、当前对象和状态。窄窗格允许对象信息与工具组换行，表格独立水平滚动。
- 支撑航班的时间列在窄窗格内允许日期与时分秒分行。观测记录按 UTC 展示，单日日期放在标题栏，跨日逐行保留日期。排序预览与只读历史沿用同一张表。
- `TableSubview` 保持父表挂载，返回时恢复父表焦点。巡检命令由父级工作流管理，当前表格处理局部导航和编辑。观测编辑器与地图选点共用一个会话，同一时刻只打开一份观测记录。
- 从地图点选观测点时，若航班窗格不可见，临时打开地图与航班分屏。退出时恢复原布局，用户主动更换的布局优先。

航班和支撑航班的操作列通过「地面详情」打开只读弹窗，字段名居左、值居右。地图航班卡片与观测记录标题栏使用同一入口。航班工作流的地图选择栏独立保存宽度，最小宽度由 `--traffic-sidebar-min-width` 控制。完整路径、主段、连接段和共享主段保持单行。

路径库通过「完整路径」「主路径」切换浏览粒度。主路径沿用路径库窗格、表格和侧栏，关联完整路径与参考航班使用表内子视图。两种模式的地图选择相互独立，只有完整路径允许审核。主路径和侧栏色点共用 `stemColor`，连接段保留原分段图层的琥珀色。主路径和连接段使用交通图层绘制、定位与导出。仅在单条主路径叠加关联完整路径时，由主路径工作区将该主路径标记为前景，置于其他交通对象上方，保留单独显示时的中心线、颜色、线宽、描边、方向箭头与起止点。多条主路径、仅叠加连接段或参考航班时沿用标准绘制规则。关联完整路径和参考航班均为只读终点，选择行可在当前主路径上临时比对。

### 关联对象表格

支撑航班、参考航班和关联完整路径共用标题操作、选择列、批量操作栏、行操作和分页。支撑航班保留范围筛选、参考资格与观测记录入口，审核和巡检自动叠加偏好收在更多操作中。标题栏不重复显示父级长度、边数和架次。

- 当前行提供单条临时比对。切换行只替换该对象。固定比对通过行尾图标或批量叠加追加，与临时对象按唯一标识合并。
- 勾选独立于当前行、固定比对与地图成员。表头只勾选当前页，翻页和排序保留勾选。勾选后显示批量操作栏。切换筛选范围时清空勾选。
- 加入地图会追加到对应的手动集合，跳过已有成员，保留巡检来源和视角。切换父级或返回主表清除勾选与比对，手动集合保留。

### 地图右侧栏

- 航班和图编辑工作区通过 `useSurfaceInspector` 显示地图要素详情和机坪检查。机坪内查看边时，返回按钮回到原组。关闭当前层后显示仍有效的上层内容。没有有效内容时移除右栏、宽度调节柄和顶栏开关。
- 图编辑工作区优先显示运行图，其次依次为编辑确认、来源构造预览、来源线详情和公共浏览内容。来源线和机坪以实际解析到的对象为准。路径覆盖率、异常筛选和支撑航班分别由弹窗、路径表和路径表子视图承载。
- `useRailLayout` 只收起当前上下文。收起保留组件和输入状态，暂停栏内快捷键。显式重新选中地图要素或切换检查对象时自动展开。仅定位、悬停或刷新数据不应触发展开。
- 右栏面板使用 `InspectorPanel`。标题、可选返回动作和关闭动作固定在 `ViewHeader`，正文在 `ScrollArea` 内滚动，提交操作使用固定且可换行的页脚。长标识符保留完整标题，最小宽度下操作仍可达。

## 地图标注

观测点编号使用 `--map-number-*`，机位标注使用 `--map-stand-*`，徽标使用 `--map-badge-size`。编号按屏幕像素保持可读，机位文字保留现有缩放和旋转规则，始终绘制全部视口内机位编号，不因标签碰撞隐藏。机位编号与观测点序号共用等宽字体，采用 `--map-stand-background` 浅色衬底及独立的紧凑 padding，不再使用文字描边。

- 编号优先保证当前点与悬停点，拥挤时允许省略普通编号，不改变真实序号和点选身份。
- 复用公共避让布局，保留当前点必显、边界处理、引导线及与轨迹、机位文字的避让。
- 点选仍由 Deck 图层负责，Canvas 文字不接管点击。N 开关及排序预览继续使用原有状态。
- 用 `useMapLabelStyle` 订阅样式；根主题、样式表与字体变化触发缓存失效和重绘，平移缩放复用已解析的快照，不逐帧读取 computed style。
- 直接修改 CSSOM（`insertRule`、`replaceSync`）后调用 `invalidateMapLabelStyle()` 或派发 `workbench:theme-change`；不要建立第二份主题缓存。

## 开发与变更流程

1. 开发前阅读本规范及所在目录的 `AGENTS.md`，查找已有变量、组件和状态映射。
2. 能复用时直接使用；缺少能力时先扩展公共契约，再接入调用方，不创建页面专用副本。
3. 公共规范变更必须说明影响范围，检查航班、路径、观测记录和侧栏中相关调用方；保留数据写入、快捷键和导航行为。
4. 用结构检查防止明确的违规，用浏览器检查验证叠加、键盘可达性、固定列和变量实时调整。静态检查不等于完整视觉验收。
5. 确需临时偏离时，按[例外清单](../../frontend/workbench/design-exceptions.json)的契约登记，并在本次变更说明中解释；不得通过扩大豁免、关闭测试或把测试夹具排除来规避问题。

## 门禁与验收

从仓库根目录运行：

```powershell
pnpm --dir frontend/workbench design:check
pnpm --dir frontend/workbench lint
pnpm --dir frontend/workbench test:unit
pnpm --dir frontend/workbench build
pnpm --dir frontend/workbench test:design
.venv\Scripts\python.exe -m pytest -q tests/test_architecture.py
```

业务交互有变动风险时追加相关 `test:state` / `test:browser`；Python 测试遵守根 `AGENTS.md`。`test:design` 自行管理临时 Vite 服务，无需手工启动服务器。

[CI 工作流](../../.github/workflows/design-system.yml)中的 Design system gate 在 PR 和 push 上运行上述静态、单元、构建与设计浏览器检查。架构检查用 `--noconftest`，因其仅扫描源代码，无需加载数据库夹具。浏览器失败时保留 trace。

仓库管理员应在受保护分支的 ruleset / branch protection 中将 Design system gate 设为合并必需检查，并禁止绕过失败检查。工作流文件本身不能启用远端分支保护。代码评审仍须确认语义、交互和视觉是否合理，不能仅凭门禁全绿接受设计变化。

## 例外制度

机器清单为 `frontend/workbench/design-exceptions.json`，当前没有临时豁免。公共规范已明确允许的地图像素布局、圆形点标记、整体布局宽度及数据字体角色不属于临时例外。

每条临时例外必须包含：

| 字段 | 要求 |
|---|---|
| `id` | 唯一稳定编号 |
| `rule` | 现有 DS 规则编号 |
| `file` | 扫描范围内的精确相对文件路径，禁止通配和父目录跳转 |
| `anchor` | 对应 JSX 开始标签内的稳定文本，恰好命中一处违规 |
| `reason`、`owner` | 偏离原因及维护责任人或团队 |
| `createdOn`、`expiresOn` | ISO 日期，期限 1–90 天，到期当天起门禁失败 |
| `removalCondition` | 明确可核验的移除条件 |

过期、缺项、重复、歧义和不再命中违规的条目都会令门禁失败。修复代码时同时删除例外；延期必须重新说明原因及移除条件，不得将例外默认为永久规则。非自动检查覆盖的设计差异，应先扩展检查或作为普通规范变更说明，不能用清单伪称已获自动豁免。

当前机器规则：DS001 行内操作几何、DS002 图标切换激活态、DS003 标签外观、DS004 表格操作槽、DS005 弹层表面。扫描 `src/app/`、`src/features/` 及公共巡检控件；公共基础组件实现和普通布局不做全局类名封禁。检查器处理直接 JSX 与命名导入别名；动态 class/style、props spread 或运行时拼接仍需要评审和浏览器检查，不得利用这些边界绕过规范。

## 互斥工作流的装配与共享边界

- 后端分别由 `graph/application.py:create_graph_app` 和 `flights/application.py:create_flight_app` 装配。图工作流拥有可变编辑会话；航班工作流使用固定图快照，不创建编辑器或挂载图编辑路由。数据库由调用方关闭，航班应用生命周期只关闭自己创建的匹配资源。启动入口分别位于 `graph/server.py` 与 `flights/server.py`；顶层包不重导出两套工厂，`server.py` 仅提供通用服务器启动。
- 前端 `app/App.tsx` 根据首次工作台状态挂载一个工作流根组件，不提供运行时模式切换。`GraphWorkspace` 拥有编辑状态机和未保存离开提醒；`FlightWorkspace` 拥有航班、路径、观测记录及巡检生命周期。
- `features/surface/` 提供搜索、详情和拓扑浏览。`useSurfaceBrowseStore` 保存选择、定位及浏览面板状态；`useEditorStore` 只保存编辑工具、冲突和未保存状态。共享浏览不导入两边的业务控制器或状态。
- `WorkspaceShell` 和 `MapWorkspacePane` 只负责布局、展示及导出。两个工作流各自提供地图交互、侧栏内容和操作；共享地图通过参数接收观测点和交通高亮，不自行订阅航班业务状态。相机属于公共地图状态，交通分类属于航班状态。
- 编辑操作由图工作流通过 `SurfaceEditingContext` 显式提供；只读浏览没有该适配器。布局转换继续集中在 `app/useWorkspaceLayout.ts`：公共 hook 仅持有侧栏、相机开关和图层设置，`useGraphWorkspaceLayout` 追加编辑开关，`useFlightWorkspaceLayout` 追加分屏、拖放与巡检打开动作，不按模式创建另一工作流的状态。拖放标签继续由 `features/layout/WorkspaceFooter.tsx` 渲染。

- 图编辑工作流通过 `SourceEdgesControl` 向共享 Inspector 注入来源线控件；航班工作流不显示或加载来源线。交通比较的选中项由航班适配器传给地图，公共渲染层不订阅路径巡检 store。
- `/api/state` 是航班图标识的唯一来源，不再兼容缺少 `graph_id` 的旧后端。图命令类型只接收含 `expected_revision` 的 POST 请求契约，不能调用航班或路径审核接口。
- 回归测试检查根组件和共享地图的传递运行时依赖（含重导出、动态导入，排除纯类型导入），并在独立 Python 进程中禁止另一工作流模块被导入。
