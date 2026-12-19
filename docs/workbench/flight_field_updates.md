# 航班字段修改流程

`useFlightFieldUpdateProcess` 是手动修改航班字段的应用层入口。目前表格单条/批量机位与跑道编辑、地图侧栏单条编辑和机位巡检队列均使用它。轨迹回填由 `ODBackfill.tsx` 独立提交。它逐班核对路径和标签快照，保留匹配结果。

## 新增字段

在 `frontend/workbench/src/features/flights/flightFieldUpdates.ts` 声明一个 `FlightFieldUpdateDefinition<Value>`，提供：

- `label`：字段名称。
- `normalize(value)`：标准化并校验输入；非法值直接抛出错误。
- `updateOne(key, value)`：单条写入接口。
- `updateMany(keys, value)`：分批写入，返回 `updated`、`completedKeys` 和 `failedError`。
- `refresh(client, completedKeys)`：写入后的查询刷新策略。修改会使匹配失效的字段，可复用 `invalidateAfterFlightFieldUpdate`。

编辑器通过 `saveOne(key, value)` 或 `saveMany(keys, value)` 调用，不自行串联请求与刷新。表格批量操作须先使用当前筛选的选择校验器获取 keys；地图巡检则传入其队列。

## 生命周期

1. 对目标去重，标准化输入。
2. `prepare(request)` 捕获提交前的界面位置，返回成功写入后执行的回调。
3. 执行单条写入或分批写入。
4. 仅对已成功写入的 keys 执行界面回调；部分失败时调用 `onPartialFailure`，移出已完成的勾选项。
5. 刷新成功写入的航班及关联查询。
6. 成功 resolve；写入失败或部分失败 reject，编辑器保留输入。

表格单条编辑与表格巡检侧栏编辑的 `prepare` 共用暂留行捕获函数；巡检侧栏批量编辑只捕获成功写入的行；手动地图队列的回调负责移除已处理航班及推进巡检位置；表格巡检队列只清理已完成的机位待改标记，不改动手动地图集合及隔离态。这些界面差异不进入字段接口。

写入成功后的刷新或界面回调失败会返回 `refreshError`，提示已保存但需刷新，不把它当成数据库写入失败。`FlightFieldUpdateFailure.result` 提供成功和失败 keys，供部分失败重试使用。单条 `updateOne` 失败同样包装为 `FlightFieldUpdateFailure`，其 `completedKeys` 为 `[]`，`failedKeys` 为本次去重后的 keys，且不触发提交回调或刷新。部分写入失败且成功部分的刷新也失败时，Hook 在同一错误提示中同时展示写入失败和“已保存部分刷新失败”，编辑器保留输入。Hook 还会立即拦截同一实例的重复提交。

机位编辑器直接传递原始输入给 `standFieldUpdate.normalize`，跑道编辑器共用 `runwayFieldUpdate`（后端按当前机场图单向跑道编号校验，且对无变化写入跳过更新与匹配失效）。

## 后端与验证

后端仍负责在事务内完成字段写入、历史决定清理、冲突清理和匹配失效；前端 process 不替代事务。

批量修改在前端按每批最多 5000 条（`BATCH_STAND_UPDATE_LIMIT`）分块顺序提交：每个分块在后端是一个独立数据库事务，单块内任意目标非法或写库失败会完整回滚该块；若超过 5000 条且后续分块失败，此前已提交的分块保持生效，前端会从勾选集合中移出已完成的 `completedKeys` 并刷新其缓存，仅保留剩余 `failedKeys` 供用户重试。

公共流程单元测试位于 `frontend/workbench/tests/flight-field-update.test.mjs`。新增字段应补充自身校验、接口与事务测试，公共失败处理不需要再次复制实现。
