/** Key metadata only; business handlers stay in features. */
export const shortcutActions = {
  graphUndo: { key: 'z', mod: true, label: '撤销图编辑', category: '图编辑' },
  graphSave: { key: 's', mod: true, label: '保存图修改', category: '图编辑' },
  toolInspect: { key: '1', label: '查看', category: '图编辑' },
  toolSplit: { key: '2', label: '分割点', category: '图编辑' },
  toolDraw: { key: '3', label: '绘制连接', category: '图编辑' },
  toolDerive: { key: '4', label: '来源构造', category: '图编辑' },
  toolCollapse: { key: '5', label: '简化拓扑', category: '图编辑' },
  toolCluster: { key: '6', label: '机位聚类', category: '图编辑' },
  toolDelete: { key: '7', label: '删除', category: '图编辑' },
  help: { key: '?', label: '快捷键', category: '通用' },
  observationNumbers: { key: 'n', label: '观测点序号', category: '观测记录' },
  search: { key: '/', label: '搜索表格', category: '通用' },
  previous: { key: 'ArrowUp', label: '上一条', category: '巡检导航', repeat: true },
  previousAlt: { key: 'ArrowLeft', label: '上一条', category: '巡检导航', repeat: true },
  next: { key: 'ArrowDown', label: '下一条', category: '巡检导航', repeat: true },
  nextAlt: { key: 'ArrowRight', label: '下一条', category: '巡检导航', repeat: true },
  previousPage: { key: 'PageUp', label: '上一页', category: '巡检导航', repeat: true },
  nextPage: { key: 'PageDown', label: '下一页', category: '巡检导航', repeat: true },
  first: { key: 'Home', label: '第一条', category: '巡检导航' },
  last: { key: 'End', label: '最后一条', category: '巡检导航' },
  all: { key: 'a', label: '显示全部', category: '巡检导航' },
  exit: { key: 'Escape', label: '显示全部', category: '巡检导航' },
  restore: { key: 'Escape', label: '显示全部', category: '地图集合' },
  focus: { key: 'c', label: '定位', category: '巡检导航' },
  pin: { key: 'p', label: '加入地图', category: '巡检导航' },
  pinPage: { key: 'p', shift: true, label: '本页追加到地图', category: '地图集合' },
  verify: { key: 'v', label: '通过', category: '路径巡检' },
  reject: { key: 'x', label: '驳回', category: '路径巡检' },
  verifyNext: { key: 'v', shift: true, label: '通过并下一条', category: '路径巡检' },
  rejectNext: { key: 'x', shift: true, label: '驳回并下一条', category: '路径巡检' },
  compare: { key: 'f', label: '支撑航班叠加', category: '路径巡检' },
  related: { key: 'l', label: '支撑航班', category: '路径巡检' },
  issue: { key: 'i', label: '异常归档', category: '航班巡检' },
  stand: { key: 's', label: '修改机位', category: '航班巡检' },
  backfill: { key: '2', label: '回填 OD', category: '航班巡检' },
  match: { key: 'm', label: '重新匹配', category: '航班巡检' },
  trajectory: { key: 't', label: '原始轨迹', category: '航班巡检' },
  path: { key: 'r', label: '匹配路径', category: '航班巡检' },
  mark: { key: ' ', label: '待改标记', category: '机位修改', ignoreInButton: true },
  markNext: { key: ' ', shift: true, label: '标记并下一条', category: '机位修改', ignoreInButton: true },
} as const;
export type ShortcutAction = keyof typeof shortcutActions;
export function shortcutKeyText(binding: { key: string; mod?: boolean; shift?: boolean; alt?: boolean }) {
  const keys: Record<string, string> = { ' ': 'Space', ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', Escape: 'Esc', PageUp: 'PgUp', PageDown: 'PgDn' };
  return [binding.mod ? 'Ctrl/Cmd' : '', binding.alt ? 'Alt' : '', binding.shift ? 'Shift' : '', keys[binding.key] ?? (binding.key.length === 1 ? binding.key.toUpperCase() : binding.key)].filter(Boolean).join('+');
}
export const shortcutHint = (action: ShortcutAction, label: string = shortcutActions[action].label) => `${label} (${shortcutKeyText(shortcutActions[action])})`;
