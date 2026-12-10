import { FlightInspectionRail } from './FlightInspectionRail';
import type { FlightInspection } from './useFlightInspection';
import type { WorkbenchState } from '@/api/types';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useNavigationStore } from '@/state/workbench/useNavigationStore';
import { Eye, EyeSlash as EyeOff, Stack as Layers, Airplane as Plane, Path as Route, Tag } from '@phosphor-icons/react';
import { useEffect, useMemo, useState } from 'react';
import { useMatchIssueMutation } from './useMatchIssueMutation';

import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, MapRailFooter } from '@/components/ui/inspection-stepper';
import { KeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { isParkingEdgeFeature } from '@/domain/features';
import type { LayerSettings } from '@/features/graph-editor/Inspector';
import { Inspector } from '@/features/graph-editor/Inspector';
import { FLOW_CORRIDOR_THRESHOLD } from '@/features/map/pathOverlay';
import { useRailInspection } from '@/features/map/useRailInspection';
import { cn } from '@/lib/utils';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import type { MapFlightMeta } from '@/state/map/useMapLayerStore';
import { useMapLayerStore, useResolvedMapFlights, useResolvedMapRoutes } from '@/state/map/useMapLayerStore';
import { useShallow } from 'zustand/react/shallow';
import { MapFlightRailItem } from './MapFlightRailItem';
import { MapRouteList } from './MapRouteList';
import { RailStandAssignPanel } from './RailStandAssignPanel';

type RailTab = 'flights' | 'routes' | 'layers';

interface MapSelectionRailProps {
  flightInspection?: FlightInspection;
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
  flightInspection,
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
  const standAssign = useStandAssignStore(
    useShallow(store => ({
      active: store.active,
      viewLockedOnStand: store.viewLockedOnStand,
      scopedKeys: store.scopedKeys,
      queuedKeys: store.queuedKeys,
    })),
  );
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

  const resolvedFlights = useResolvedMapFlights();
  const resolvedRoutes = useResolvedMapRoutes();

  const updateMapEntry = (key: string, patch: Partial<MapFlightMeta>) => {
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

  const graphStandOptions = useMemo(() => {
    const refs = new Set<string>();
    for (const edge of state.edges.features) {
      if (isParkingEdgeFeature(edge) && edge.properties.ref) {
        refs.add(edge.properties.ref);
      }
    }
    return [...refs].sort();
  }, [state.edges.features]);

  const sortedFlights = useMemo(
    () => [...resolvedFlights].sort((a, b) => a[1].slot - b[1].slot),
    [resolvedFlights],
  );
  const displayedFlights = useMemo(() => {
    if (!standAssign.active || standAssign.scopedKeys === null) return sortedFlights;
    const allowed = new Set(standAssign.scopedKeys);
    return sortedFlights.filter(([key]) => allowed.has(key));
  }, [sortedFlights, standAssign.active, standAssign.scopedKeys]);
  const displayedFlightKeys = useMemo(() => displayedFlights.map(([key]) => key), [displayedFlights]);
  const sortedRoutes = useMemo(
    () => [...resolvedRoutes].sort((a, b) => a[1].slot - b[1].slot),
    [resolvedRoutes],
  );

  const toggleIsolatedFlightIssue = async () => {
    const currentIndex = flightsLayer.isolatedKey
      ? displayedFlights.findIndex(([key]) => key === flightsLayer.isolatedKey)
      : -1;
    if (currentIndex < 0) {
      if (displayedFlights.length > 0) {
        showStatus('请先单独显示一条航班，再按 I 切换异常归档');
      }
      return;
    }
    const [key, entry] = displayedFlights[currentIndex];
    if (togglingIssue.has(key)) return;
    await toggleIssue(key, entry.label, entry.geometry.match.error);
  };

  const toggleIsolatedStandQueue = () => {
    if (!standAssign.active || displayedFlights.length === 0) return;
    const currentIndex = flightsLayer.isolatedKey
      ? displayedFlights.findIndex(([key]) => key === flightsLayer.isolatedKey)
      : -1;
    if (currentIndex < 0) {
      mapActions.isolateFlight({ key: displayedFlights[0][0] });
      return;
    }
    const [key] = displayedFlights[currentIndex];
    standAssignActions.toggleQueued(key);
    const nextIndex = currentIndex + 1;
    if (nextIndex < displayedFlights.length) {
      mapActions.isolateFlight({ key: displayedFlights[nextIndex][0] });
    }
  };

  const mapFlightInspection = useRailInspection({
    kind: 'flights',
    sortedEntries: displayedFlights,
    isolatedKey: flightsLayer.isolatedKey,
    highlighted: flightsLayer.highlighted,
    onIsolate: key => mapActions.isolateFlight({ key }),
    onFocus: key => {
      if (standAssign.active && standAssign.viewLockedOnStand) return;
      mapActions.focusFlight({ key, preserveView: splitView });
    },
    onFitAll: () => mapActions.fitFlights({ preserveView: splitView }),
    onHighlightMatch: () => setTab('flights'),
    extraBindings: [
      { key: 'i', label: '切换异常归档', category: '地图巡检', onTrigger: () => void toggleIsolatedFlightIssue() },
      ...(standAssign.active
        ? [{ key: ' ', label: '标记待改并下一条', category: '机位修改', onTrigger: toggleIsolatedStandQueue }]
        : []),
    ],
  });

  const windowBounds = useMemo(() => {
    const total = displayedFlights.length;
    const limit = 80;
    if (total <= limit) return { start: 0, end: total };
    if (mapFlightInspection.currentIndex >= 0) {
      const start = Math.max(0, Math.min(mapFlightInspection.currentIndex - 20, total - limit));
      return { start, end: Math.min(total, start + limit) };
    }
    return { start: 0, end: limit };
  }, [displayedFlights.length, mapFlightInspection.currentIndex]);
  const visibleFlights = useMemo(
    () => displayedFlights.slice(windowBounds.start, windowBounds.end),
    [displayedFlights, windowBounds],
  );

  useEffect(() => { if (flightInspection?.active) setTab('flights'); }, [flightInspection?.active]);

  const tabTitle = tab === 'flights' ? flightInspection?.active ? '航班巡检' : '地图航班' : tab === 'routes' ? '地图路径' : '机场网络与图层';

  return (
    <aside className="map-selection relative z-[900] col-start-1 row-start-2 flex h-full min-h-0 min-w-0 flex-col border-r border-border bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <strong className="truncate text-[15px] font-semibold text-foreground">{tabTitle}</strong>
        {tab === 'flights' && !flightInspection?.active && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{flightsLayer.entries.size}</span>
            {flightInspection && <Button size="xs" variant="outline" onClick={() => flightInspection.start()}>表格巡检</Button>}
            <IconActionButton
              variant={standAssign.active ? 'secondary' : 'ghost'}
              size="icon-xs"
              className={standAssign.active ? 'text-primary' : 'text-muted-foreground hover:text-foreground'}
              label="机位巡检修改"
              aria-pressed={standAssign.active}
              onClick={() => (standAssign.active ? standAssignActions.close() : standAssignActions.open())}
            >
              <Tag className="h-3.5 w-3.5" />
            </IconActionButton>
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

      {tab === 'flights' && flightInspection?.active ? <FlightInspectionRail inspection={flightInspection} /> : tab === 'flights' && (
        <>
          <KeyboardShortcuts scope="inspection"
            enabled={
              tab === 'flights' &&
              (splitView || currentView === 'map') &&
              flightsLayer.visible &&
              displayedFlights.length > 0
            }
            bindings={mapFlightInspection.bindings}
          />
          {standAssign.active && (
            <RailStandAssignPanel state={state} displayedKeys={displayedFlightKeys} />
          )}
          <InspectionStepper
            total={displayedFlights.length}
            currentIndex={mapFlightInspection.currentIndex}
            onPrev={() => mapFlightInspection.step(-1)}
            onNext={() => mapFlightInspection.step(1)}
            onShowAll={mapFlightInspection.showAll}
          />
          <ScrollArea className="min-h-0 flex-1 bg-background/60">
            <div className="divide-y divide-border/60 px-2 py-1">
              {displayedFlights.length === 0 && (
                <Empty className="py-12">
                  <EmptyDescription>尚无地图展示航班</EmptyDescription>
                </Empty>
              )}
              {windowBounds.start > 0 && (
                <div className="px-2 py-1 text-center text-[11px] text-muted-foreground tabular-nums">
                  上方已折叠 {windowBounds.start} 条
                </div>
              )}
              {visibleFlights.map(([key, entry]) => (
                <MapFlightRailItem
                  key={key}
                  flightKey={key}
                  entry={entry}
                  isolated={flightsLayer.isolatedKey === key}
                  highlighted={mapFlightInspection.flashingKey === key}
                  isIssue={issueKeys.has(key)}
                  togglingIssue={togglingIssue.has(key)}
                  submitting={submitting.has(key)}
                  loadingDetail={loadingDetailKey === key}
                  denseMode={displayedFlights.length >= FLOW_CORRIDOR_THRESHOLD}
                  standAssignActive={standAssign.active}
                  queuedForStand={standAssign.queuedKeys.has(key)}
                  standOptions={graphStandOptions}
                  setItemRef={mapFlightInspection.setItemRef}
                  onUpdateEntry={updateMapEntry}
                  onMatchFlight={(flightKey, label) => void matchFlight(flightKey, label)}
                  onToggleIssue={(flightKey, label, reason) => void toggleIssue(flightKey, label, reason)}
                  onOpenDetail={flightKey => void openDetail(flightKey)}
                />
              ))}
              {windowBounds.end < displayedFlights.length && (
                <div className="px-2 py-1 text-center text-[11px] text-muted-foreground tabular-nums">
                  其余 {displayedFlights.length - windowBounds.end} 条
                </div>
              )}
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
            { key: 'flights' as const, label: '航班', count: flightInspection?.active ? flightInspection.rows.length : flightsLayer.entries.size, icon: Plane },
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
