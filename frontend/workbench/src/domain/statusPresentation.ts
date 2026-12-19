import type { StatusPresentation } from '@/components/ui/status-badge';
import { MATCH_STATUS_LABELS, ROUTE_STATUS_LABELS } from './palette';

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
