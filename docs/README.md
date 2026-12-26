# 项目文档索引

## surface-enrichment（地面数据补全与路径推断）

- [路线图与数据契约](surface-enrichment/roadmap.md)
- [参考库与推断发布](surface-enrichment/phase-3a.md)
- [工作台使用与部署](surface-enrichment/phase-3b.md)

## guides（快速上手与运维）

- [quickstart.md](guides/quickstart.md)：快速上手总览
- [quickstart_airport_surface.md](guides/quickstart_airport_surface.md)：机场图构建与人工修订
- [quickstart_data_source.md](guides/quickstart_data_source.md)：数据源搭建与航班导入
- [quickstart_matching.md](guides/quickstart_matching.md)：路径匹配、人工审校与科研导出
- [operations.md](guides/operations.md)：环境重建、数据迁移与故障恢复

## algorithm（路网模型与匹配算法）

- [airport_surface.md](algorithm/airport_surface.md)：机场地面路网数据设计与构建架构
- [path_map.md](algorithm/path_map.md)：路径匹配算法与模块架构
- [edge_dtw.md](algorithm/edge_dtw.md)：边级状态对偶图 DTW 算法文档
- [edge_dtw_math.md](algorithm/edge_dtw_math.md)：Edge-DTW 的 Max-Plus 矩阵形式化表述
- [path_map_performance.md](algorithm/path_map_performance.md)：路径匹配性能优化说明

## dual-routing（进离港双运行图专题）

- [airport_dual_routing.md](dual-routing/airport_dual_routing.md)：进离港双运行图实施方案
- [airport_dual_routing_validation.md](dual-routing/airport_dual_routing_validation.md)：阶段 0 和 1 迁移验收记录
- [airport_dual_routing_stage2.md](dual-routing/airport_dual_routing_stage2.md)：阶段 2 双运行图构建与验收
- [airport_dual_routing_stage3.md](dual-routing/airport_dual_routing_stage3.md)：阶段 3 运行图与用途标注
- [airport_dual_routing_stage4.md](dual-routing/airport_dual_routing_stage4.md)：阶段 4 匹配接入与试运行记录

## workbench（工作台交互与设计规范）

- [workbench-design-system.md](workbench/workbench-design-system.md)：工作台设计规范
- [flight_inspection.md](workbench/flight_inspection.md)：航班与路径表格巡检
- [flight_field_updates.md](workbench/flight_field_updates.md)：航班字段修改流程
- [keyboard_shortcuts.md](workbench/keyboard_shortcuts.md)：工作台快捷键

## maintenance（维护、变更与排查）

- [maintenance.md](maintenance/maintenance.md)：长期维护与 AI 接手指南
- [release-2026-12-13.md](maintenance/release-2026-12-13.md)：工作台封版验收记录（2026-12-13）
- [warehouse_refactor_2026_12_16.md](maintenance/warehouse_refactor_2026_12_16.md)：数据仓库重构与业务变更说明（2026-12-16）
- [windows_access_violation.md](maintenance/windows_access_violation.md)：Windows 间歇性 Access Violation 排查记录
