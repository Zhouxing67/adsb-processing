import { SurfaceDetailsButton } from './SurfaceDetailsButton';
import { StatusBadge } from '@/components/ui/status-badge';
import { matchActionLabel, matchStatusPresentation, SUPPLEMENTARY_STATUS } from '@/domain/statusPresentation';
import { shortcutHint } from '@/domain/shortcuts';
import type { MapFlightEntry } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Toggle } from '@/components/ui/toggle';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { pathColor } from '@/features/map/matchedPath';
import { FLIGHT_COLORS as colors } from '@/domain/palette';
import { cn } from '@/lib/utils';
import { standAssignActions } from '@/state/flights/useStandAssignStore';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { Eye, FileText, Flag, ArrowClockwise as Route, PushPin, PushPinSlash } from '@phosphor-icons/react';
import { memo } from 'react';
import { RailFlightStandPopover } from './RailFlightStandPopover';
import { RailFlightRunwayPopover } from './RunwayEditor';

interface MapFlightRailItemProps {
  flightKey: string;
  onPin(): void;
  onSelect(): void;
  onIsolate(): void;
  pin: boolean;
  pinned: boolean;
  entry: MapFlightEntry;
  isolated: boolean;
  current: boolean;
  retentionLabel?: string;
  highlighted: boolean;
  isIssue: boolean;
  togglingIssue: boolean;
  loadingDetail: boolean;
  standAssignActive: boolean;
  queuedForStand: boolean;
  standOptions: string[];
  runwayOptions: string[];
  currentRunway?: string | null;
  setItemRef(key: string, element: HTMLDivElement | null): void;
  onUpdateEntry(key: string, patch: Partial<MapFlightEntry>): void;
  onMatchFlight(key: string, label: string): void;
  onToggleIssue(key: string, label: string, reason?: string | null): void;
  onOpenDetail(key: string): void;
}

export const MapFlightRailItem = memo(function MapFlightRailItem({
  flightKey, onSelect, onIsolate, onPin, pin, pinned,
  entry,
  isolated,
  current,
  retentionLabel,
  highlighted,
  isIssue,
  togglingIssue,
  loadingDetail,
  standAssignActive,
  queuedForStand,
  standOptions,
  runwayOptions,
  currentRunway,
  setItemRef,
  onUpdateEntry,
  onMatchFlight,
  onToggleIssue,
  onOpenDetail,
}: MapFlightRailItemProps) {
  const slotColor = entry.trajectoryVisible ? colors[entry.slot % colors.length] : pathColor(flightKey.split(':', 1)[0]);
  const hasPath = Boolean(entry.geometry.path);
  const match = entry.geometry.match;
  const matchLabel = matchActionLabel(match.status);
  const labelParts = entry.label.split('_');
  const primaryLabel = labelParts[0] || entry.label;
  const rawSuffix = labelParts.slice(1).join('_');
  const shortSuffix = /^\d{8}$/.test(rawSuffix)
    ? `${rawSuffix.slice(4, 6)}-${rawSuffix.slice(6, 8)}`
    : rawSuffix.length > 10
      ? rawSuffix.slice(-6)
      : rawSuffix;

  const useNeutralBadge = !entry.trajectoryVisible && !current;

  return (
    <div
      data-flight-key={flightKey}
      data-current={current}
      ref={element => setItemRef(flightKey, element)}
      data-highlighted={highlighted ? 'true' : undefined}
      className="selected-chip workbench-list-item workbench-state-item group relative flex flex-col gap-1.5 px-2 py-2 transition-colors"
      onMouseEnter={() => useMapLayerStore.getState().setHoveredTarget({ kind: 'flight', key: flightKey })}
      onMouseLeave={() => {
        const current = useMapLayerStore.getState().hoveredTarget;
        if (current?.kind === 'flight' && current.key === flightKey) {
          useMapLayerStore.getState().setHoveredTarget(null);
        }
      }}
    >
      <div className="flex min-w-0 items-center gap-2">
        {standAssignActive && (
          <Checkbox
            aria-label={`标记 ${entry.label} 待改机位`}
            checked={queuedForStand}
            onCheckedChange={() => standAssignActions.toggleQueued(flightKey)}
          />
        )}
        <span
          aria-hidden="true"
          className={cn(
            'grid h-5 w-5 shrink-0 place-items-center rounded-full font-mono text-[11px] font-semibold leading-none tabular-nums transition-colors',
            useNeutralBadge
              ? 'border border-border bg-background text-muted-foreground group-hover:border-primary group-hover:bg-primary group-hover:text-primary-foreground'
              : 'text-white',
          )}
          style={
            useNeutralBadge
              ? undefined
              : { backgroundColor: slotColor }
          }
        >
          {entry.slot + 1}
        </span>
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              variant="ghost"
              size="xs"
              className="h-auto min-w-0 flex-1 justify-start gap-1.5 px-0 py-0 font-mono text-xs font-medium text-foreground hover:bg-transparent hover:text-primary"
              aria-label={`${entry.slot + 1} ${entry.label}`}
              onClick={onSelect}
            >
              <span className="truncate">{primaryLabel}</span>
              {shortSuffix && (
                <span className="max-w-[50%] truncate text-[11px] font-normal text-muted-foreground/75 tabular-nums">
                  {shortSuffix}
                </span>
              )}
            </Button>
          </TooltipTrigger>
          <TooltipContent side="right">
            {shortcutHint('focus')}
          </TooltipContent>
        </Tooltip>
        {retentionLabel && <StatusBadge dot={false}>{retentionLabel}</StatusBadge>}
        <div className="flex shrink-0 items-center gap-0.5">
          <IconActionButton inline
            variant="ghost"
            size="icon-xs"
            className="flight-isolate-action"
            active={isolated}
            reveal="rail"
            label={isolated ? '恢复全部航班' : `仅显示 ${entry.label}`}
            aria-pressed={isolated}
            tooltip={isolated ? '显示全部' : '仅显示此项'}
            onClick={onIsolate}
          >
            <Eye className="h-3 w-3" />
          </IconActionButton>
          <IconActionButton inline
            variant="ghost"
            size="icon-xs"
            className="flight-remove-action"
            active={pin && pinned}
            reveal="rail"
            disabledReason={pin && pinned ? '已加入地图' : undefined}
            label={pin ? `${pinned ? '已加入地图' : '加入地图'} ${entry.label}` : `移出地图 ${entry.label}`}
            tooltip={pin ? pinned ? '已加入地图' : shortcutHint('pin') : '移出地图'}
            disabled={pin && pinned}
            onClick={() => pin ? onPin() : mapActions.setFlight({ key: flightKey, value: null })}
          >
            {pin ? <PushPin className="h-3 w-3" /> : <PushPinSlash />}
          </IconActionButton>
          <IconActionButton inline
            variant="ghost"
            size="icon-xs"
            reveal="rail"
            label={`${matchLabel} ${entry.label}`}
            tooltip={shortcutHint('match', matchLabel)}
            onClick={() => onMatchFlight(flightKey, entry.label)}
          >
            <Route className="h-3 w-3" />
          </IconActionButton>
          <IconActionButton inline
            variant="ghost"
            size="icon-xs"
            tone="danger"
            active={isIssue}
            reveal="rail"
            busy={togglingIssue}
            label={isIssue ? `将 ${entry.label} 移出异常归档` : `将 ${entry.label} 加入异常归档`}
            aria-pressed={isIssue}
            tooltip={shortcutHint('issue', isIssue ? '移出异常归档' : '加入异常归档')}
            disabled={togglingIssue}
            onClick={() => onToggleIssue(flightKey, entry.label, match.error)}
          >
            <Flag weight={isIssue ? 'fill' : 'regular'} className="h-3 w-3" />
          </IconActionButton>
        </div>
      </div>

      <div className="flex min-w-0 flex-wrap items-center justify-between gap-1 pl-7">
        <div className="flex flex-wrap items-center gap-1">
          <StatusBadge compact tone={matchStatusPresentation(match.status).tone}>{matchStatusPresentation(match.status).label}</StatusBadge>
          {isIssue && <StatusBadge compact dot={false} tone={SUPPLEMENTARY_STATUS.issue.tone}>{SUPPLEMENTARY_STATUS.issue.label}</StatusBadge>}
          <Toggle
            size="xs"
            role="switch"
            pressed={entry.trajectoryVisible}
            aria-checked={entry.trajectoryVisible}
            aria-label={`${entry.label} 轨迹`}
            title={shortcutHint('trajectory', entry.trajectoryVisible ? '隐藏原始轨迹' : '显示原始轨迹')}
            className="h-5 gap-1 rounded-full px-2 text-[11px]"
            onClick={() => onUpdateEntry(flightKey, { trajectoryVisible: !entry.trajectoryVisible })}
          >
            <span
              aria-hidden="true"
              className={cn(
                'h-1.5 w-1.5 rounded-full',
                entry.trajectoryVisible ? 'bg-primary' : 'bg-muted-foreground/35',
              )}
            />
            轨迹
          </Toggle>
          <Toggle
            size="xs"
            role="switch"
            pressed={hasPath && entry.pathVisible}
            aria-checked={entry.pathVisible}
            aria-label={`${entry.label} 路径`}
            title={hasPath ? shortcutHint('path', entry.pathVisible ? '隐藏匹配路径' : '显示匹配路径') : '暂无匹配路径'}
            disabled={!hasPath}
            className="h-5 gap-1 rounded-full px-2 text-[11px]"
            onClick={() => hasPath && onUpdateEntry(flightKey, { pathVisible: !entry.pathVisible })}
          >
            <span
              aria-hidden="true"
              className={cn(
                'h-1.5 w-1.5 rounded-full',
                hasPath && entry.pathVisible ? 'bg-accent-teal' : 'bg-muted-foreground/35',
              )}
            />
            路径
          </Toggle>
        </div>

        <div className="flex items-center gap-0.5">
          <SurfaceDetailsButton flightKey={flightKey} label={entry.label} movement={flightKey.split(':', 1)[0]} status={match.status} />
          <RailFlightStandPopover
            flightKey={flightKey}
            label={entry.label}
            standOptions={standOptions}
          />
          <RailFlightRunwayPopover
            flightKey={flightKey}
            label={entry.label}
            currentRunway={currentRunway}
            runwayOptions={runwayOptions}
          />
          <IconActionButton inline
            size="icon-xs"
            reveal="rail"
            disabled={loadingDetail}
            label="查看观测记录"
            tooltip="查看观测记录"
            onClick={() => onOpenDetail(flightKey)}
          >
            <FileText />
          </IconActionButton>
        </div>
      </div>
    </div>
  );
});
