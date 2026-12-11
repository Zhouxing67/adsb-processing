import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Eye, PushPin, ArrowClockwise } from '@phosphor-icons/react';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { StatusBadge } from '@/components/ui/status-badge';
import { TooltipProvider } from '@/components/ui/tooltip';
import { matchStatusPresentation, routeStatusPresentation, SUPPLEMENTARY_STATUS } from '@/domain/statusPresentation';
import '@/styles/index.css';

function Harness() {
  const [calls, setCalls] = useState(0);
  const [disabledCalls, setDisabledCalls] = useState(0);
  const failed = matchStatusPresentation('failed');
  const rejected = routeStatusPresentation('rejected');
  return <TooltipProvider delayDuration={0}>
    <div className="group p-4" data-testid="actions">
      <StatusBadge tone={failed.tone}>{failed.label}</StatusBadge>
      <StatusBadge compact tone={rejected.tone}>{rejected.label}</StatusBadge>
      <StatusBadge dot={false} tone={SUPPLEMENTARY_STATUS.issue.tone}>{SUPPLEMENTARY_STATUS.issue.label}</StatusBadge>
      <IconActionButton inline reveal="table" label="重新匹配"><ArrowClockwise /></IconActionButton>
      <IconActionButton inline active busy label="取消比对" onClick={() => setCalls(value => value + 1)}><Eye /></IconActionButton>
      <IconActionButton inline active disabled label="加入地图" disabledReason="已加入地图"
        onClick={() => setDisabledCalls(value => value + 1)}><PushPin /></IconActionButton>
    </div>
    <output data-testid="calls">{calls}</output>
    <output data-testid="disabled-calls">{disabledCalls}</output>
  </TooltipProvider>;
}
createRoot(document.getElementById('root')!).render(<Harness />);
