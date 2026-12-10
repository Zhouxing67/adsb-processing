import { shortcutHint } from '@/domain/shortcuts';
import type { MapFlightEntry } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Toggle } from '@/components/ui/toggle';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton, RAIL_ACTION_REVEAL } from '@/components/ui/workbench-shell';
import { FLIGHT_COLORS as colors } from '@/domain/palette';
import { copyToClipboard } from '@/lib/clipboard';
import { cn } from '@/lib/utils';
import { standAssignActions } from '@/state/flights/useStandAssignStore';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { Eye, FileText, Flag, CircleNotch as LoaderCircle, Path as Route, PushPin, X } from '@phosphor-icons/react';
import { memo } from 'react';
import { RailFlightStandPopover } from './RailFlightStandPopover';

interface MapFlightRailItemProps {
  captureRetained?(key: string): () => void;
  flightKey: string;
  onPin?(): void;
  onSelect?(): void;
  onIsolate?(): void;
  pin?: boolean;
  pinned?: boolean;
  entry: MapFlightEntry;
  isolated: boolean;
  highlighted: boolean;
  isIssue: boolean;
  togglingIssue: boolean;
  submitting: boolean;
  loadingDetail: boolean;
  denseMode: boolean;
  standAssignActive: boolean;
  queuedForStand: boolean;
  standOptions: string[];
  setItemRef(key: string, element: HTMLDivElement | null): void;
  onUpdateEntry(key: string, patch: Partial<MapFlightEntry>): void;
  onMatchFlight(key: string, label: string): void;
  onToggleIssue(key: string, label: string, reason?: string | null): void;
  onOpenDetail(key: string): void;
}

export const MapFlightRailItem = memo(function MapFlightRailItem({
  captureRetained, flightKey, onSelect, onIsolate, onPin, pin, pinned,
  entry,
  isolated,
  highlighted,
  isIssue,
  togglingIssue,
  submitting,
  loadingDetail,
  denseMode,
  standAssignActive,
  queuedForStand,
  standOptions,
  setItemRef,
  onUpdateEntry,
  onMatchFlight,
  onToggleIssue,
  onOpenDetail,
}: MapFlightRailItemProps) {
  const slotColor = colors[entry.slot % colors.length];
  const hasPath = Boolean(entry.geometry.path);
  const match = entry.geometry.match;
  const matching = submitting;
  const matchLabel = matching ? '匹配中' : hasPath ? '重新匹配路径' : '匹配路径';
  const labelParts = entry.label.split('_');
  const primaryLabel = labelParts[0] || entry.label;
  const rawSuffix = labelParts.slice(1).join('_');
  const shortSuffix = /^\d{8}$/.test(rawSuffix)
    ? `${rawSuffix.slice(4, 6)}-${rawSuffix.slice(6, 8)}`
    : rawSuffix.length > 10
      ? rawSuffix.slice(-6)
      : rawSuffix;

  const useNeutralBadge = denseMode && !isolated && !highlighted;

  return (
    <div
      data-flight-key={flightKey}
      data-current={isolated}
      ref={element => setItemRef(flightKey, element)}
      data-highlighted={highlighted ? 'true' : undefined}
      className={cn(
        'selected-chip group relative flex flex-col gap-1.5 rounded-md px-2 py-2 transition-colors hover:bg-background',
        isolated && 'bg-background ring-1 ring-inset ring-primary/30 shadow-2xs',
        highlighted && 'bg-primary/5 ring-2 ring-inset ring-primary/45',
      )}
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
              : 'text-white shadow-2xs',
          )}
          style={
            useNeutralBadge
              ? undefined
              : { backgroundColor: isolated || highlighted ? 'var(--primary)' : slotColor }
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
              aria-label={onSelect ? `${entry.slot + 1} ${entry.label}` : undefined}
              onClick={() => {
                if (onSelect) { onSelect(); return; }
                const flightId = entry.geometry.flight_id;
                void copyToClipboard(flightId).then(
                  () => showStatus(`已复制航班 ID：${flightId}`),
                  () => showError('复制失败，请手动复制'),
                );
              }}
            >
              <span className="truncate">{primaryLabel}</span>
              {shortSuffix && (
                <span className="shrink-0 text-[11px] font-normal text-muted-foreground/75 tabular-nums">
                  {shortSuffix}
                </span>
              )}
            </Button>
          </TooltipTrigger>
          <TooltipContent side="right" className="font-mono text-[11px]">
            {onSelect ? shortcutHint('focus') : `复制 ${entry.geometry.flight_id}`}
          </TooltipContent>
        </Tooltip>
        <div className="flex shrink-0 items-center gap-0.5">
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            className={cn(
              'flight-isolate-action h-5 w-5',
              isolated
                ? 'bg-primary text-primary-foreground opacity-100 hover:bg-primary/90 hover:text-primary-foreground'
                : RAIL_ACTION_REVEAL,
            )}
            label={isolated ? '恢复全部航班' : `仅显示 ${entry.label}`}
            aria-pressed={isolated}
            tooltip={isolated ? '恢复全部地图航班' : '仅显示此航班'}
            onClick={() => onIsolate ? onIsolate() : mapActions.isolateFlight({ key: isolated ? null : flightKey })}
          >
            <Eye className="h-3 w-3" />
          </IconActionButton>
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            className={cn(
              'h-5 w-5',
              match.status === 'failed'
                ? 'text-destructive opacity-100'
                : matching
                  ? 'text-primary opacity-100'
                  : RAIL_ACTION_REVEAL,
            )}
            label={`${matchLabel} ${entry.label}`}
            tooltip={pin ? shortcutHint('match') : matchLabel}
            disabled={matching}
            onClick={() => onMatchFlight(flightKey, entry.label)}
          >
            {matching ? <LoaderCircle className="h-3 w-3 animate-spin" /> : <Route className="h-3 w-3" />}
          </IconActionButton>
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            className={cn(
              'h-5 w-5',
              isIssue
                ? 'text-destructive opacity-100 hover:text-destructive/80'
                : cn(RAIL_ACTION_REVEAL, 'hover:text-destructive'),
            )}
            label={isIssue ? `将 ${entry.label} 移出异常归档` : `将 ${entry.label} 加入异常归档`}
            aria-pressed={isIssue}
            tooltip={shortcutHint('issue')}
            disabled={togglingIssue}
            onClick={() => onToggleIssue(flightKey, entry.label, match.error)}
          >
            <Flag weight={isIssue ? 'fill' : 'regular'} className="h-3 w-3" />
          </IconActionButton>
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            className={cn('flight-remove-action h-5 w-5', RAIL_ACTION_REVEAL, 'hover:text-destructive')}
            label={pin ? `${pinned ? '已加入地图' : '加入地图'} ${entry.label}` : `移除 ${entry.label}`}
            tooltip={pin ? pinned ? '已加入地图' : shortcutHint('pin') : '移出地图'}
            disabled={pin && pinned}
            onClick={() => pin ? onPin?.() : mapActions.setFlight({ key: flightKey, value: null })}
          >
            {pin ? <PushPin className="h-3 w-3" /> : <X className="h-3 w-3" />}
          </IconActionButton>
        </div>
      </div>

      <div className="flex items-center justify-between gap-1 pl-7">
        <div className="flex items-center gap-1">
          <Toggle
            size="xs"
            role="switch"
            pressed={entry.trajectoryVisible}
            aria-checked={entry.trajectoryVisible}
            aria-label={`${entry.label} 轨迹`}
            title={pin ? shortcutHint('trajectory') : '显示/隐藏原始轨迹'}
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
            title={hasPath ? pin ? shortcutHint('path') : '显示/隐藏匹配路径' : '尚无匹配路径'}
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
          <RailFlightStandPopover
            flightKey={flightKey}
            captureRetained={captureRetained}
            label={entry.label}
            standOptions={standOptions}
          />
          <IconActionButton
            size="icon-xs"
            reveal="rail"
            disabled={loadingDetail}
            className="h-5 w-5 [&_svg]:size-3"
            label="详情"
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
