/** Shared visual palettes and domain labels across workbench views. */

export const FLIGHT_COLORS = [
  '#1d5fa7',
  '#147a6e',
  '#b86429',
  '#4c5f8f',
  '#2d7a53',
  '#a64949',
  '#2c7896',
  '#806538',
] as const;

// Reserve the shared overlay's amber for connecting segments.
const stemColors = FLIGHT_COLORS.filter(color => color !== FLIGHT_COLORS[2]);
export function stemColor(slot: number) {
  return stemColors[slot % stemColors.length];
}

export const MOVEMENT_LABELS: Record<string, string> = {
  arrival: '进港',
  departure: '离港',
  unknown: '未知',
};

export const MATCH_STATUS_LABELS: Record<string, string> = {
  unmatched: '未匹配',
  success: '成功',
  failed: '失败',
};

export const OD_FIELD_LABELS = { stand: '机位', runway: '跑道' } as const;
export const MATCH_CONFLICT_LABELS = {
  none: '无冲突',
  any: '任一冲突',
  stand: '机位冲突',
  runway: '跑道冲突',
  both: '机位和跑道冲突',
} as const;

export const DECODED_OD_FILTER_LABELS = {
  stand: '已解码机位',
  runway: '已解码跑道',
  both: '完整解码',
  stand_only: '仅解码机位',
  runway_only: '仅解码跑道',
  none: '均未解码',
} as const;

export const MATCH_FALLBACK_LABELS = {
  no_path: '轨迹无可行路径',
  incomplete_od: '轨迹端点不完整',
  direction_mismatch: '轨迹进离港方向不符',
} as const;

export const MATCH_STAGE_LABELS = { trajectory: '轨迹直配', od_bounded: 'OD 约束匹配' } as const;

export const MATCH_FAILURE_TYPE_LABELS: Record<string, string> = {
  unknown_od: '未知 OD',
  missing_od: '缺失 OD',
  invalid_od: '无效 OD',
  no_candidates: '无候选边',
  no_legal_path: '无合法路径',
  no_movement: '无进出港',
  system: '系统异常',
};

export const ROUTE_STATUS_LABELS: Record<string, string> = {
  candidate: '待审校',
  verified: '已通过',
  rejected: '已拒绝',
  manual: '手动',
};

export const ROUTE_LIBRARY_FILTER_LABELS = {
  unimported: '未入库',
  imported: '已入库',
  not_rejected: '未拒绝',
  rejected: '已拒绝',
} as const;

export const ROUTING_COLORS = {
  runway_connector: '#1d5fa7', rapid_exit: '#147a6e', runway_entry: '#c86428',
  runway_crossing: '#334155',
  parking_position: '#9a684d', disabled: '#8995a5', conflict: '#c84040', selected: '#65b6f4',
} as const;

export const AEROWAY_EDGE_COLORS = {
  taxiway: '#9a684d',
  runway: '#1d5fa7',
  parking_position: '#dc6b32',
  other: '#64748b',
} as const;

export const INTERMEDIATE_NODE_COLOR = '#416878';
export const RUNWAY_INTERFACE_COLOR = '#c86428';

export const PAIR_PREVIEW_COLORS = [
  '#1d5fa7',
  '#147a6e',
  '#c86428',
  '#db2777',
  '#0284c7',
  '#16a34a',
] as const;

export const INCIDENT_EDGE_COLORS = [
  '#147a6e',
  '#c86428',
  '#db2777',
  '#16a34a',
  '#0284c7',
  '#d97706',
  '#7c3aed',
  '#dc2626',
] as const;

export const ROUTE_ANOMALY_LABELS: Record<string, string> = {
  closed_loop: '闭合环路',
  invalid_reversal: '异常折返',
};

const STAND_CLUSTER_COLORS = [
  '#147a6e',
  '#c86428',
  '#be185d',
  '#4d7c0f',
  '#b45309',
  '#0e7490',
  '#9f1239',
  '#a16207',
  '#0f766e',
  '#c2410c',
  '#047857',
  '#b91c1c',
] as const;

export const UNCLUSTERED_STAND_COLOR = '#94a3b8';

export const MAP_OVERLAY_COLORS = {
  blockedTurn: '#dc2626',
  passableTurn: '#1d5fa7',
  mutedContext: '#94a3b8',
  reconnectedEdge: '#147a6e',
  removedEdge: '#c84040',
  hoveredEdge: '#c86428',
  warningCluster: '#c86428',
  clusterContext: '#1d5fa7',
  clusterFocusEdge: '#db2777',
  hubPoint: '#db2777',
} as const;

export const SOURCE_EDGE_COLORS = {
  osm: '#147a6e',
  manual: '#c86428',
  unreferenced: '#0f766e',
  selected: '#1d5fa7',
  covered: '#64748b',
  missing: '#147a6e',
  preview: '#1d5fa7',
  endpointReuse: '#147a6e',
  endpointCreate: '#c86428',
  endpointSplit: '#1d5fa7',
} as const;

export const SOURCE_TYPE_LABELS: Record<string, string> = {
  osm: 'OSM 原始线',
  manual: '手绘来源线',
};

export function standClusterColor(cId: number): string {
  const index = Math.abs(cId - 1) % STAND_CLUSTER_COLORS.length;
  return STAND_CLUSTER_COLORS[index];
}

export type RgbaColor = [number, number, number, number];

/** Converts a `#rrggbb` or `#rgb` hex color into an `[r, g, b, a]` tuple for WebGL layers. */
export function hexToRgba(hex: string, alpha = 255): RgbaColor {
  const normalized = hex.replace('#', '');
  const full =
    normalized.length === 3
      ? normalized
          .split('')
          .map(ch => ch + ch)
          .join('')
      : normalized;
  const value = Number.parseInt(full, 16);
  if (Number.isNaN(value)) return [100, 116, 139, alpha];
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255, alpha];
}
