import type { RouteItem } from '@/api/types';
import { StatusBadge } from '@/components/ui/status-badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { ROUTE_ANOMALY_LABELS } from '@/domain/palette';
import { ROUTE_CHECK_STATUS } from '@/domain/statusPresentation';

export function RouteAnomalyBadge({ item }: { item: Pick<RouteItem, 'anomaly_status' | 'anomaly_reasons'> }) {
  const { tone, label } = ROUTE_CHECK_STATUS[item.anomaly_status ?? 'unchecked'];
  if (!item.anomaly_reasons?.length) return <StatusBadge tone={tone} dot={false}>{label}</StatusBadge>;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <StatusBadge tabIndex={0} tone={tone} dot={false}>{label}</StatusBadge>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">
        {item.anomaly_reasons.map(reason => (
          <div key={reason.code}>{ROUTE_ANOMALY_LABELS[reason.code] ?? reason.code} {reason.message}</div>
        ))}
      </TooltipContent>
    </Tooltip>
  );
}
