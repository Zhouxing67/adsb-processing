import type { MapFlightEntry, WorkbenchState } from '@/api/types';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useNavigationStore } from '@/state/workbench/useNavigationStore';
import { Crosshair, Eye, EyeOff, FileText, Flag, Layers, LoaderCircle, Plane, Route, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useMatchIssueMutation } from './useMatchIssueMutation';

import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailFooter } from '@/components/ui/inspection-stepper';
import { KeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Toggle } from '@/components/ui/toggle';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { IconActionButton, RAIL_ACTION_REVEAL } from '@/components/ui/workbench-shell';
import { FLIGHT_COLORS as colors } from '@/domain/palette';
import type { LayerSettings } from '@/features/graph-editor/Inspector';
import { Inspector } from '@/features/graph-editor/Inspector';
import { useRailInspection } from '@/features/map/useRailInspection';
import { copyToClipboard } from '@/lib/clipboard';
import { cn } from '@/lib/utils';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { MapRouteList } from './MapRouteList';

type RailTab = 'flights' | 'routes' | 'layers';

interface MapSelectionRailProps {
  state: WorkbenchState;
  layers: LayerSettings;
  onLayers(value: LayerSettings): void;
  submitMatches(keys: string[], force: boolean): Promise<void>;
  splitView: boolean;
  activeClusterId?: number | null;
  onOpenDetail(flightKey: string): Promise<void>;
  onFocusCluster?(clusterId: number): void;
}

export function MapSelectionRail({
  state,
  layers,
  onLayers,
  splitView,
  activeClusterId,
  onOpenDetail,
  onFocusCluster,
  submitMatches,
}: MapSelectionRailProps) {
  const { issueKeys } = useMatchIssues();
  const currentView = useNavigationStore(store => store.view);
  const { updateIssues } = useMatchIssueMutation();
  const flightsLayer = useMapLayerStore(store => store.flightsLayer);
  const routesLayer = useMapLayerStore(store => store.routesLayer);
  const [tab, setTab] = useState<RailTab>('flights');
  const [loadingDetailKey, setLoadingDetailKey] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<Set<string>>(new Set());
  const [togglingIssue, setTogglingIssue] = useState<Set<string>>(new Set());

  const toggleIssue = async (key: string, label: string, reason?: string | null) => {
    const archived = issueKeys.has(key);
    setTogglingIssue(current => new Set(current).add(key));
    try {
      const res = await updateIssues({ mode: archived ? 'remove' : 'add', keys: [key], reason });
      if (res) showStatus(archived ? `已将 ${label} 移出异常航班归档` : `已将 ${label} 加入异常航班归档`);
    } finally {
      setTogglingIssue(current => {
        const next = new Set(current);
        next.delete(key);
        return next;
      });
    }
  };

  const matchFlight = async (key: string, label: string) => {
    setSubmitting(current => new Set(current).add(key));
    try {
      await submitMatches([key], true);
      showStatus(`已提交 ${label} 的路径匹配`);
    } catch (failure) {
      showError(failure instanceof Error ? failure.message : '匹配提交失败');
    } finally {
      setSubmitting(current => {
        const next = new Set(current);
        next.delete(key);
        return next;
      });
    }
  };

  useEffect(() => {
    if (routesLayer.highlighted || routesLayer.focusRequest) setTab('routes');
  }, [routesLayer.highlighted, routesLayer.focusRequest]);

  useEffect(() => {
    if (flightsLayer.focusRequest) setTab('flights');
  }, [flightsLayer.focusRequest]);

  const updateMapEntry = (key: string, patch: Partial<MapFlightEntry>) => {
    const entry = flightsLayer.entries.get(key);
    if (entry) mapActions.setFlight({ key, value: { ...entry, ...patch } });
  };

  const openDetail = async (key: string) => {
    setLoadingDetailKey(key);
    try {
      await onOpenDetail(key);
    } finally {
      setLoadingDetailKey(current => (current === key ? null : current));
    }
  };

  const sortedFlights = [...flightsLayer.entries].sort((a, b) => a[1].slot - b[1].slot);
  const sortedRoutes = [...routesLayer.entries].sort((a, b) => a[1].slot - b[1].slot);

  const toggleIsolatedFlightIssue = async () => {
    const currentIndex = flightsLayer.isolatedKey
      ? sortedFlights.findIndex(([key]) => key === flightsLayer.isolatedKey)
      : -1;
    if (currentIndex < 0) {
      if (sortedFlights.length > 0) {
        showStatus('请先单独显示一条航班，再按 I 切换异常归档');
      }
      return;
    }
    const [key, entry] = sortedFlights[currentIndex];
    if (togglingIssue.has(key)) return;
    await toggleIssue(key, entry.label, entry.geometry.match.error);
  };

  const flightInspection = useRailInspection({
    kind: 'flights',
    sortedEntries: sortedFlights,
    isolatedKey: flightsLayer.isolatedKey,
    highlighted: flightsLayer.highlighted,
    onIsolate: key => mapActions.isolateFlight({ key }),
    onFocus: key => mapActions.focusFlight({ key, preserveView: splitView }),
    onFitAll: () => mapActions.fitFlights({ preserveView: splitView }),
    onHighlightMatch: () => setTab('flights'),
    extraBindings: [{ key: 'i', label: '切换异常归档', category: '地图巡检', onTrigger: () => void toggleIsolatedFlightIssue() }],
  });

  const tabTitle = tab === 'flights' ? '地图航班' : tab === 'routes' ? '地图路径' : '机场网络与图层';

  return (
    <aside className="map-selection relative z-[900] col-start-1 row-start-2 flex h-full min-h-0 min-w-0 flex-col border-r border-border bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <strong className="truncate text-[15px] font-semibold text-foreground">{tabTitle}</strong>
        {tab === 'flights' && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{flightsLayer.entries.size}</span>
            <IconActionButton
              size="icon-xs"
              className="text-muted-foreground hover:text-foreground"
              label={flightsLayer.visible ? '隐藏地图航班图层' : '显示地图航班图层'}
              tooltip={flightsLayer.visible ? '隐藏全部地图航班图层' : '显示全部地图航班图层'}
              aria-pressed={flightsLayer.visible}
              onClick={() => mapActions.toggleFlights()}
            >
              {flightsLayer.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5 opacity-60" />}
            </IconActionButton>
          </div>
        )}
        {tab === 'routes' && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{routesLayer.entries.size}</span>
            <IconActionButton
              size="icon-xs"
              className="text-muted-foreground hover:text-foreground"
              label={routesLayer.visible ? '隐藏地图路径图层' : '显示地图路径图层'}
              tooltip={routesLayer.visible ? '隐藏全部地图路径图层' : '显示全部地图路径图层'}
              aria-pressed={routesLayer.visible}
              onClick={() => mapActions.toggleRoutes()}
            >
              {routesLayer.visible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5 opacity-60" />}
            </IconActionButton>
          </div>
        )}
      </div>

      {tab === 'flights' && (
        <>
          <KeyboardShortcuts scope="inspection"
            enabled={
              tab === 'flights' &&
              (splitView || currentView === 'map') &&
              flightsLayer.visible &&
              sortedFlights.length > 0
            }
            bindings={flightInspection.bindings}
          />
          <InspectionStepper
            total={sortedFlights.length}
            currentIndex={flightInspection.currentIndex}
            onPrev={() => flightInspection.step(-1)}
            onNext={() => flightInspection.step(1)}
            onShowAll={flightInspection.showAll}
          />
          <ScrollArea className="min-h-0 flex-1 bg-background/60">
            <div className="divide-y divide-border/60 px-2 py-1">
              {flightsLayer.entries.size === 0 && (
                <Empty className="py-12">
                  <EmptyDescription>尚无地图展示航班</EmptyDescription>
                </Empty>
              )}
              {sortedFlights.map(([key, entry]) => {
                const isolated = flightsLayer.isolatedKey === key;
                const highlighted = flightInspection.flashingKey === key;
                const slotColor = colors[entry.slot % colors.length];
                const hasPath = Boolean(entry.geometry.path);
                const match = entry.geometry.match;
                const matching = submitting.has(key) || match.status === 'queued' || match.status === 'matching';
                const matchLabel = matching ? '匹配中' : hasPath ? '重新匹配路径' : '匹配路径';
                return (
                  <div
                    key={key}
                    ref={element => flightInspection.setItemRef(key, element)}
                    data-highlighted={highlighted ? 'true' : undefined}
                    className={cn(
                      'selected-chip group relative flex flex-col gap-1 rounded-md py-1.5 pl-3 pr-1.5 transition-all hover:bg-background',
                      isolated && 'bg-background shadow-2xs',
                      highlighted && 'bg-accent/80 ring-2 ring-primary/45',
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className="absolute bottom-1.5 left-1 top-1.5 w-[3px] rounded-full"
                      style={{ backgroundColor: slotColor }}
                    />

                    <div className="flex min-w-0 items-center gap-1.5">
                      <span className="w-4 shrink-0 text-[11px] font-medium text-muted-foreground tabular-nums">
                        {entry.slot + 1}
                      </span>
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <Button
                            variant="ghost"
                            size="xs"
                            className="h-auto min-w-0 flex-1 justify-start px-0 py-0 text-xs font-medium text-foreground hover:bg-transparent hover:text-primary"
                            onClick={() => {
                              const flightId = entry.geometry.flight_id;
                              void copyToClipboard(flightId).then(
                                () => showStatus(`已复制航班 ID：${flightId}`),
                                () => showError('复制失败，请手动复制'),
                              );
                            }}
                          >
                            <span className="truncate">
                              {entry.label.includes('_') ? entry.label.split('_')[0] : entry.label}
                            </span>
                          </Button>
                        </TooltipTrigger>
                        <TooltipContent side="right" className="font-mono text-[11px]">
                          点击复制 {entry.geometry.flight_id}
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
                          onClick={() => mapActions.isolateFlight({ key: isolated ? null : key })}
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
                          tooltip={match.status === 'failed' && !matching ? `上次匹配失败：${match.error ?? '未生成路径'}。点击重试` : matchLabel}
                          disabled={matching}
                          onClick={() => void matchFlight(key, entry.label)}
                        >
                          {matching ? <LoaderCircle className="h-3 w-3 animate-spin" /> : <Route className="h-3 w-3" />}
                        </IconActionButton>
                        <IconActionButton
                          variant="ghost"
                          size="icon-xs"
                          className={cn(
                            'h-5 w-5',
                            issueKeys.has(key)
                              ? 'text-destructive opacity-100 hover:text-destructive/80'
                              : cn(RAIL_ACTION_REVEAL, 'hover:text-destructive'),
                          )}
                          label={issueKeys.has(key) ? `将 ${entry.label} 移出异常归档` : `将 ${entry.label} 加入异常归档`}
                          aria-pressed={issueKeys.has(key)}
                          tooltip={issueKeys.has(key) ? '已在异常归档中（点击移出）' : '加入异常归档'}
                          disabled={togglingIssue.has(key)}
                          onClick={() => void toggleIssue(key, entry.label, match.error)}
                        >
                          <Flag className={cn('h-3 w-3', issueKeys.has(key) && 'fill-current')} />
                        </IconActionButton>
                        <IconActionButton
                          variant="ghost"
                          size="icon-xs"
                          className={cn('flight-remove-action h-5 w-5', RAIL_ACTION_REVEAL, 'hover:text-destructive')}
                          label={`移除 ${entry.label}`}
                          tooltip="移出地图"
                          onClick={() => mapActions.setFlight({ key, value: null })}
                        >
                          <X className="h-3 w-3" />
                        </IconActionButton>
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-1 pl-5">
                      <div className="flex items-center gap-1">
                        <Toggle
                          size="xs"
                          role="switch"
                          pressed={entry.trajectoryVisible}
                          aria-checked={entry.trajectoryVisible}
                          aria-label={`${entry.label} 轨迹`}
                          title="显示/隐藏原始轨迹"
                          onClick={() => updateMapEntry(key, { trajectoryVisible: !entry.trajectoryVisible })}
                        >
                          轨迹
                        </Toggle>
                        <Toggle
                          size="xs"
                          role="switch"
                          pressed={hasPath && entry.pathVisible}
                          aria-checked={entry.pathVisible}
                          aria-label={`${entry.label} 路径`}
                          title={hasPath ? '显示/隐藏匹配路径' : '尚无匹配路径'}
                          disabled={!hasPath}
                          onClick={() => hasPath && updateMapEntry(key, { pathVisible: !entry.pathVisible })}
                        >
                          路径
                        </Toggle>
                      </div>

                      <div className="flex items-center gap-0.5">
                        <IconActionButton
                          size="icon-xs"
                          reveal="rail"
                          className="h-5 w-5 [&_svg]:size-3"
                          label="定位"
                          tooltip="在地图中定位"
                          onClick={() => mapActions.focusFlight({ key, preserveView: splitView })}
                        >
                          <Crosshair />
                        </IconActionButton>
                        <IconActionButton
                          size="icon-xs"
                          reveal="rail"
                          disabled={loadingDetailKey === key}
                          className="h-5 w-5 [&_svg]:size-3"
                          label="详情"
                          tooltip="查看观测记录"
                          onClick={() => void openDetail(key)}
                        >
                          <FileText />
                        </IconActionButton>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </ScrollArea>

          <MapRailFooter
            disabled={!flightsLayer.entries.size}
            fitLabel="适配全部航班"
            clearLabel="清空地图航班"
            onFitAll={() => mapActions.fitFlights({ preserveView: splitView })}
            onClear={() => mapActions.clearFlights()}
          />
        </>
      )}

      {tab === 'routes' && <MapRouteList sortedRoutes={sortedRoutes} splitView={splitView} />}

      {tab === 'layers' && (
        <div className="min-h-0 flex-1 overflow-hidden bg-background/60">
          <Inspector
            state={state}
            layers={layers}
            onLayers={onLayers}
            activeClusterId={activeClusterId}
            onFocusCluster={onFocusCluster}
            embedded
          />
        </div>
      )}

      <div
        role="tablist"
        aria-label="左侧栏切换"
        className="grid shrink-0 grid-cols-3 gap-1 border-t border-border bg-muted px-1.5 py-2"
      >
        {(
          [
            { key: 'flights' as const, label: '航班', count: flightsLayer.entries.size, icon: Plane },
            { key: 'routes' as const, label: '路径', count: routesLayer.entries.size, icon: Route },
            { key: 'layers' as const, label: '图层', count: null, icon: Layers },
          ] as const
        ).map(item => {
          const Icon = item.icon;
          const active = tab === item.key;
          return (
            <Button
              key={item.key}
              role="tab"
              aria-selected={active}
              variant={active ? 'default' : 'ghost'}
              size="xs"
              className={cn(
                'h-7 gap-1 px-1.5 text-xs [&_svg]:size-3.5',
                !active && 'text-muted-foreground hover:text-foreground',
              )}
              onClick={() => setTab(item.key)}
            >
              <Icon />
              <span>{item.label}</span>
              {item.count !== null && item.count > 0 && (
                <span className="text-[11px] tabular-nums opacity-80">{item.count}</span>
              )}
            </Button>
          );
        })}
      </div>
    </aside>
  );
}
