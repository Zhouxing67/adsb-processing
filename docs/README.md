# 项目文档索引

## surface-enrichment（地面数据补全与路径推断）

- [PEK 地面滑行业务与架构沉淀](surface-enrichment/pek-domain-architecture.md)
- [路线图与数据契约](surface-enrichment/roadmap.md)
- [PEK 原版业务规则研究](surface-enrichment/pek-business-rules.md)
- [PEK 一致性纠偏基准](surface-enrichment/pek-fidelity-plan.md)
- [PostgreSQL 数据基线](surface-enrichment/data-baseline.md)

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

## workbench（工作台交互与设计规范）

- [workbench-design-system.md](workbench/workbench-design-system.md)：工作台设计规范
- [flight_inspection.md](workbench/flight_inspection.md)：航班与路径表格巡检
- [flight_field_updates.md](workbench/flight_field_updates.md)：航班字段修改流程
- [keyboard_shortcuts.md](workbench/keyboard_shortcuts.md)：工作台快捷键

## maintenance（维护、变更与排查）

- [maintenance.md](maintenance/maintenance.md)：长期维护与 AI 接手指南
- [windows_access_violation.md](maintenance/windows_access_violation.md)：Windows 间歇性 Access Violation 排查记录
