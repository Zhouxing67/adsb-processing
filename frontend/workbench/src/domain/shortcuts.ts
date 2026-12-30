import { defineAppHotkeys, formatForDisplay } from '@tanstack/react-hotkeys';

// Business handlers live with their controllers. Only navigation repeats.
const commands = {
  graphUndo: { hotkey: 'Mod+Z', meta: { name: '撤销图编辑', group: '图编辑' } },
  graphSave: { hotkey: 'Mod+S', meta: { name: '保存图修改', group: '图编辑' } },
  toolInspect: { hotkey: '1', meta: { name: '查看', group: '图编辑' } },
  toolSplit: { hotkey: '2', meta: { name: '分割点', group: '图编辑' } },
  toolDraw: { hotkey: '3', meta: { name: '绘制连接', group: '图编辑' } },
  toolDerive: { hotkey: '4', meta: { name: '来源构造', group: '图编辑' } },
  toolCollapse: { hotkey: '5', meta: { name: '简化拓扑', group: '图编辑' } },
  toolCluster: { hotkey: '6', meta: { name: '机坪', group: '图编辑' } },
  toolDelete: { hotkey: '7', meta: { name: '删除', group: '图编辑' } },
  toggleHeader: { hotkey: 'F8', meta: { name: '显示或隐藏顶部栏', group: '导航' } },
  help: { hotkey: '?', meta: { name: '快捷键', group: '导航' } },
  observationNumbers: { hotkey: 'N', meta: { name: '观测点序号', group: '地图查看' } },
  search: { hotkey: '/', meta: { name: '搜索表格', group: '导航' } },
  previous: { hotkey: 'ArrowUp', meta: { name: '上一条', group: '导航' }, options: { requireReset: false } },
  previousTask: { hotkey: 'ArrowLeft', meta: { name: '上一条任务', group: '导航' }, options: { requireReset: false } },
  next: { hotkey: 'ArrowDown', meta: { name: '下一条', group: '导航' }, options: { requireReset: false } },
  nextTask: { hotkey: 'ArrowRight', meta: { name: '下一条任务', group: '导航' }, options: { requireReset: false } },
  previousPage: { hotkey: 'PageUp', meta: { name: '上一页', group: '导航' }, options: { requireReset: false } },
  nextPage: { hotkey: 'PageDown', meta: { name: '下一页', group: '导航' }, options: { requireReset: false } },
  first: { hotkey: 'Home', meta: { name: '第一条', group: '导航' } },
  last: { hotkey: 'End', meta: { name: '最后一条', group: '导航' } },
  exit: { hotkey: 'Escape', meta: { name: '显示全部', group: '地图查看' } },
  focus: { hotkey: 'C', meta: { name: '定位', group: '地图查看' } },
  pin: { hotkey: 'P', meta: { name: '加入地图', group: '地图查看' } },
  pinPage: { hotkey: 'Shift+P', meta: { name: '本页追加到地图', group: '地图查看' } },
  verify: { hotkey: 'V', meta: { name: '通过', group: '审校处理' } },
  reject: { hotkey: 'X', meta: { name: '拒绝', group: '审校处理' } },
  verifyNext: { hotkey: 'Shift+V', meta: { name: '通过并下一条', group: '审校处理' } },
  rejectNext: { hotkey: 'Shift+X', meta: { name: '拒绝并下一条', group: '审校处理' } },
  compare: { hotkey: 'F', meta: { name: '支撑航班叠加', group: '地图查看' } },
  issue: { hotkey: 'I', meta: { name: '异常归档', group: '审校处理' } },
  runway: { hotkey: 'W', meta: { name: '修改跑道', group: '审校处理' } },
  stand: { hotkey: 'S', meta: { name: '修改机位', group: '审校处理' } },
  match: { hotkey: 'M', meta: { name: '重新匹配', group: '审校处理' } },
  trajectory: { hotkey: 'T', meta: { name: '原始轨迹', group: '地图查看' } },
  path: { hotkey: 'R', meta: { name: '匹配路径', group: '地图查看' } },
  checkRow: { hotkey: 'Space', meta: { name: '勾选当前行', group: '导航' } },
  mark: { hotkey: 'Space', meta: { name: '待改标记', group: '机位标记' } },
  markNext: { hotkey: 'Shift+Space', meta: { name: '标记并下一条', group: '机位标记' } },
  enter: { hotkey: 'Enter', meta: { name: '进入详情', group: '导航' } },
  back: { hotkey: 'Escape', meta: { name: '取消或返回', group: '导航' } },
  commit: { hotkey: 'Enter', meta: { name: '提交排序', group: '导航' } },
  remove: { hotkey: 'Delete', meta: { name: '删除观测点', group: '导航' } },
  confirm: { hotkey: 'Enter', meta: { name: '确认操作', group: '面板操作' } },
} as const;

export const shortcutActions = defineAppHotkeys(commands);
export type ShortcutAction = keyof typeof commands;
export const shortcutDisplay = { keyLabels: { Enter: 'Enter', Delete: 'Delete' } };
export function shortcutHint(action: ShortcutAction | [ShortcutAction, ShortcutAction], label?: string) {
  const keys = Array.isArray(action) ? action : [action];
  const hint = keys.map(key => formatForDisplay(commands[key].hotkey, shortcutDisplay)).join('/');
  return (label ?? commands[keys[0]].meta.name) + ' (' + hint + ')';
}

export const inspectionHints = {
  previous: shortcutHint(['previous', 'previousTask']),
  next: shortcutHint(['next', 'nextTask']),
  exit: shortcutHint('exit'),
};

export const hotkeyDefaults = {
  hotkey: { ignoreInputs: true, ignoreDefaultPrevented: true, requireReset: true },
} as const;

// Root commands survive drill-down. Only the visible list gets paging and search.
export function flightScopes(pane: string, category: string, support: boolean, editing: boolean, tableSource: boolean) {
  if (editing) return pane === 'observations' ? ['observations'] : [];
  if (pane === 'observations') return [support ? 'routes' : 'flights', pane];
  if (pane === 'stem-routes' || pane === 'stem-flights') return ['stems', pane];
  if (pane === 'route-flights') return ['routes', pane];
  if (pane === 'map' && category === 'layers') return ['map'];
  const task = pane === 'map' ? category : pane;
  const scopes = [task, task + '-table'];
  if (pane !== 'map' || tableSource) scopes.push(task + '-catalogue');
  if (pane === 'map') scopes.push('map');
  return scopes;
}
