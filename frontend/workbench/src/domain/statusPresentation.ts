import type { StatusPresentation } from '@/components/ui/status-badge';
import { MATCH_STATUS_LABELS, ROUTE_STATUS_LABELS } from './palette';

const referenceReasons: Record<string,string> = {
  unsupported_edge: '跑道边界证据不足', coverage_gap: '轨迹断档', bounded_evidence: '端点证据不足',
  low_coverage: '覆盖率不足', bounded_endpoint_support: '端点支撑不足', unsupported_block: '轮挡证据不足',
  od_unresolved: '起终点待核', label_mismatch: '标签不符', tow_review: '拖拽待核',
  timing_review: '时刻待核', missing_window: '缺滑行窗口', runway_direction_conflict: '跑道方向冲突',
  few_points: '观测点不足', kinematic_jump: '轨迹跳点', missing_geometry: '缺少几何',
  few_positions: '位置不足', stand_distance: '偏离机位', little_movement: '移动不足',
  route_not_passed: '路径未通过', no_eligible_geometry: '无可用路径', window_jump: '窗口内跳点',
  shared_or_unchecked: '共轨或未检查', runway_distance: '偏离跑道', length_duration: '长度与时长不符',
  route_unbound: '未绑定路径', stale_evidence: '证据过期', unknown_stage: '匹配阶段未知',
  invalid_order: '时序异常', closed_loop: '路径闭环',
};

export function referenceReason(reasons?: string[] | null) {
  if (!reasons) return '—';
  return reasons.length ? reasons.map(code => referenceReasons[code] ?? code).join('、') : '已准入';
}

export const timingTiers: Record<string, string> = {
  estimated: '估算', priority: '优先样本', turnaround_check: '过站待核',
  block_check: '轮挡待核', missing_duration: '时长缺失', shared_track: '共轨',
};
export const timingSources: Record<string, string> = {
  track_fit: '轨迹拟合', track_observed: '轨迹观测', track_extrapolated: '轨迹外推', reported: '报送',
  model_estimated: '模型估算', missing: '缺失',
};
export const trackRoles = {
  single: '未发现共轨', primary: '共轨主记录', secondary: '共轨从记录', unresolved: '共轨待核',
};
export const towStatuses = {
  same_stand: '未见换位', suspected_tow: '疑似拖拽', mismatch_unconfirmed: '异位待核', insufficient: '信息不足',
};
export const surfaceTurnaroundFilterLabels = {
  suspected_tow: '疑似拖拽',
  mismatch_unconfirmed: '异位待核',
  same_stand: '未见换位',
  insufficient: '信息不足',
  unpaired: '未配对',
} as const;
export const unpairedReasons: Record<string, string> = {
  shared: '共轨隔离',
  no_registration: '缺注册号',
  no_counterpart: '无对侧航班',
  ambiguous_timestamp: '同机同秒歧义',
  no_time: '缺事件时刻',
  orphan_departure: '无前置进港',
  orphan_arrival: '无后续离港',
};
export const standCandidateSources: Record<string, string> = {
  paired_turnaround: '过站配对',
};
export const inferencePresentation = {
  same_od_track: '同 OD 轨迹', high: '高置信度', medium: '中置信度', low: '低置信度',
};

export function matchStatusPresentation(status: string): StatusPresentation {
  return { label: MATCH_STATUS_LABELS[status] ?? status,
    tone: status === 'success' ? 'success' : status === 'failed' ? 'danger' : 'neutral' };
}
export function matchActionLabel(status: string): string {
  return status === 'unmatched' ? '匹配' : status === 'failed' ? '重试' : '重新匹配';
}
export function routeStatusPresentation(status: string): StatusPresentation {
  return { label: ROUTE_STATUS_LABELS[status] ?? status,
    tone: status === 'verified' || status === 'manual' ? 'success' : status === 'rejected' ? 'danger' : 'neutral' };
}
export const ROUTE_CHECK_STATUS = {
  unchecked: { label: '未检测', tone: 'neutral' },
  passed: { label: '正常', tone: 'success' },
  anomalous: { label: '异常', tone: 'danger' },
} as const satisfies Record<string, StatusPresentation>;

export const SUPPLEMENTARY_STATUS = {
  issue: { label: '异常归档', tone: 'danger' },
  oldGraph: { label: '旧图', tone: 'warning' },
} as const satisfies Record<string, StatusPresentation>;
