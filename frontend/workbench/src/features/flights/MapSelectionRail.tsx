import { useMapDisplayStore, selectMapCategory as setTab } from '@/state/map/useMapDisplayStore';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { shortcutHint } from '@/domain/shortcuts';
import { shortcut } from '@/features/shared/inspectionShortcuts';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { useRouteWorkspaceInspection } from '@/features/routes/RouteWorkspace';
import { useMapEntries } from '@/features/map/useMapEntries';
import type { FlightInspection } from './useFlightInspection';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import type { MapFlightEntry, WorkbenchState } from '@/api/types';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { mapActions } from '@/state/map/mapActions';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useNavigationStore } from '@/state/workbench/useNavigationStore';
import { Eye, EyeSlash as EyeOff, Stack as Layers, Airplane as Plane, Path as Route, Tag } from '@phosphor-icons/react';
import { useMemo, useState } from 'react';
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
  const inspectionFlightsVisible = useFlightInspectionStore(store => store.visible);
  const inspectionRoutesVisible = useRouteTableInspectionStore(store => store.visible);
  const inspectingFlights = useFlightInspectionStore(store => store.active);
  const inspectingRoutes = useRouteTableInspectionStore(store => store.active);
  const routeInspection = useRouteWorkspaceInspection();
  const { issueKeys } = useMatchIssues();
  const { loadFlight } = useMapEntries();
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
  const tab = useMapDisplayStore(store => store.category);
  const onlyCurrentCategory = useMapDisplayStore(store => store.onlyCurrentCategory);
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

  const resolvedFlights = useResolvedMapFlights();
  const resolvedRoutes = useResolvedMapRoutes();

  const updateMapEntry = (key: string, patch: Partial<MapFlightMeta>) => {
    if (flightInspection?.active) {
      useFlightInspectionStore.getState().updateVisibility(key, patch);
      return;
    }
    const entry = flightsLayer.entries.get(key);
    if (entry) mapActions.setFlight({ key, value: { ...entry, ...patch } });
  };

  const pinFlight = async (key: string, label: string) => {
    try {
      const value = await loadFlight({ flight_key: key, label });
      if (!useMapLayerStore.getState().flightsLayer.entries.has(key)) mapActions.setFlight({ key, value });
    } catch (error) { showError(error instanceof Error ? error.message : '航班加载失败'); }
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

  const inspection = flightInspection?.active ? flightInspection : undefined;
  const isolatedKey = inspection ? inspection.showAllPage ? null : inspection.currentKey : flightsLayer.isolatedKey;
  const isolate = (key: string | null) => {
    if (inspection) { if (key) inspection.select(key); else inspection.showAll(); }
    else mapActions.isolateFlight({ key });
  };
  const sortedFlights = useMemo<Array<[string, MapFlightEntry]>>(() => inspection
    ? inspection.rows.map(({ item }, slot) => [item.flight_key, inspection.entries.get(item.flight_key) ?? {
      label: String(item.flight_number || item.flight_id), slot, trajectoryVisible: true, pathVisible: true,
      geometry: { flight_key: item.flight_key, flight_id: item.flight_id,
        flight: { type: 'FeatureCollection', features: [] }, path: null, match: item.match },
    }])
    : [...resolvedFlights].sort((a, b) => a[1].slot - b[1].slot), [inspection, resolvedFlights]);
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
    const currentIndex = isolatedKey
      ? displayedFlights.findIndex(([key]) => key === isolatedKey)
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

  const toggleIsolatedStandQueue = (advance = false) => {
    if (!standAssign.active || displayedFlights.length === 0) return;
    const currentIndex = isolatedKey
      ? displayedFlights.findIndex(([key]) => key === isolatedKey)
      : -1;
    if (currentIndex < 0) {
      isolate(displayedFlights[0][0]);
      return;
    }
    const [key] = displayedFlights[currentIndex];
    if (advance) standAssignActions.setQueued(new Set([...useStandAssignStore.getState().queuedKeys, key]));
    else standAssignActions.toggleQueued(key);
    const nextIndex = currentIndex + 1;
    if (advance && nextIndex < displayedFlights.length) {
      isolate(displayedFlights[nextIndex][0]);
    }
  };

  const mapFlightInspection = useRailInspection({
    sortedEntries: displayedFlights,
    isolatedKey: isolatedKey,
    highlighted: flightsLayer.highlighted,
    onIsolate: isolate,
    onFocus: key => {
      if (inspection) return;
      if (standAssign.active && standAssign.viewLockedOnStand) return;
      mapActions.focusFlight({ key, preserveView: splitView });
    },
    onFitAll: () => { if (!inspection) mapActions.fitFlights({ preserveView: splitView }); },
    extraBindings: [
      shortcut('issue', () => void toggleIsolatedFlightIssue()),
      ...(standAssign.active
        ? [shortcut('mark', () => toggleIsolatedStandQueue()), shortcut('markNext', () => toggleIsolatedStandQueue(true))]
        : []),
    ],
  });

  const windowBounds = useMemo(() => {
    const total = displayedFlights.length;
    const limit = inspection ? total : 80;
    if (total <= limit) return { start: 0, end: total };
    if (mapFlightInspection.currentIndex >= 0) {
      const start = Math.max(0, Math.min(mapFlightInspection.currentIndex - 20, total - limit));
      return { start, end: Math.min(total, start + limit) };
    }
    return { start: 0, end: limit };
  }, [inspection, displayedFlights.length, mapFlightInspection.currentIndex]);
  const visibleFlights = useMemo(
    () => displayedFlights.slice(windowBounds.start, windowBounds.end),
    [displayedFlights, windowBounds],
  );


  const tabTitle = tab === 'flights' ? flightInspection?.active ? '航班巡检' : '地图航班' : tab === 'routes' ? routeInspection?.active ? '路径巡检' : '地图路径' : '机场网络与图层';

  return (
    <aside data-shortcut-context="map" className="map-selection relative z-[900] col-start-1 row-start-2 flex h-full min-h-0 min-w-0 flex-col border-r border-border bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <strong className="truncate text-[15px] font-semibold text-foreground">{tabTitle}</strong>
        {tab === 'flights' && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{inspection ? displayedFlights.length : flightsLayer.entries.size}</span>
            {inspection && <Button size="xs" variant="outline" onClick={inspection.stop}>退出巡检</Button>}
            {flightInspection && !inspection && <Button size="xs" variant="outline" onClick={() => flightInspection.start()}>表格巡检</Button>}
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
              label={(inspection ? inspectionFlightsVisible : flightsLayer.visible) ? '隐藏地图航班图层' : '显示地图航班图层'}
              tooltip={(inspection ? inspectionFlightsVisible : flightsLayer.visible) ? '隐藏全部地图航班图层' : '显示全部地图航班图层'}
              aria-pressed={inspection ? inspectionFlightsVisible : flightsLayer.visible}
              onClick={() => inspection ? useFlightInspectionStore.getState().toggleVisible() : mapActions.toggleFlights()}
            >
              {(inspection ? inspectionFlightsVisible : flightsLayer.visible) ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5 opacity-60" />}
            </IconActionButton>
          </div>
        )}
        {tab === 'routes' && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{routeInspection?.active ? routeInspection.rows.length : routesLayer.entries.size}</span>
            {routeInspection && <Button size="xs" variant="outline" onClick={() => routeInspection.active ? routeInspection.stop() : routeInspection.start()}>{routeInspection.active ? '退出巡检' : '表格巡检'}</Button>}
            <IconActionButton
              size="icon-xs"
              className="text-muted-foreground hover:text-foreground"
              label={(routeInspection?.active ? inspectionRoutesVisible : routesLayer.visible) ? '隐藏地图路径图层' : '显示地图路径图层'}
              tooltip={(routeInspection?.active ? inspectionRoutesVisible : routesLayer.visible) ? '隐藏全部地图路径图层' : '显示全部地图路径图层'}
              aria-pressed={routeInspection?.active ? inspectionRoutesVisible : routesLayer.visible}
              onClick={() => routeInspection?.active ? useRouteTableInspectionStore.getState().toggleVisible() : mapActions.toggleRoutes()}
            >
              {(routeInspection?.active ? inspectionRoutesVisible : routesLayer.visible) ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5 opacity-60" />}
            </IconActionButton>
          </div>
        )}
      </div>

      {tab === 'flights' && (
        <>
          <KeyboardShortcuts scope="inspection"
            enabled={
              !inspectingFlights && !inspectingRoutes && tab === 'flights' &&
              (splitView || currentView === 'map') &&
              (Boolean(inspection) || flightsLayer.visible) &&
              (Boolean(inspection) || displayedFlights.length > 0)
            }
            contexts={['map']}
            bindings={mapFlightInspection.bindings}
          />
          {standAssign.active && (
            <RailStandAssignPanel state={state} captureRetained={inspection?.captureRetained} displayedKeys={displayedFlightKeys} />
          )}
          <InspectionStepper
            total={displayedFlights.length}
            currentIndex={mapFlightInspection.currentIndex}
            onPrev={() => mapFlightInspection.step(-1)}
            onNext={() => mapFlightInspection.step(1)}
            showAllHint={shortcutHint('all')}
            showAllShortcut={inspection ? null : 'Esc'}
            onShowAll={mapFlightInspection.showAll}
          />
          {inspection?.error && <Button variant="outline" size="sm" onClick={inspection.retry}>重新加载航班</Button>}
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
                  captureRetained={inspection?.captureRetained}
                  flightKey={key}
                  onSelect={inspection ? () => { if (inspection.currentKey === key) inspection.focus(key); inspection.select(key); } : undefined}
                  onIsolate={() => isolate(isolatedKey === key ? null : key)}
                  onPin={() => void pinFlight(key, entry.label)}
                  pin={Boolean(inspection)}
                  pinned={flightsLayer.entries.has(key)}
                  entry={entry}
                  isolated={isolatedKey === key}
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

          {inspection ? <div className="flex justify-between border-t border-border p-2">
            <Button size="sm" variant="outline" disabled={inspection.loading || inspection.page <= 1} onClick={() => inspection.changePage(-1)}>上一页</Button>
            <Button size="sm" variant="outline" disabled={inspection.loading || inspection.page >= inspection.totalPages} onClick={() => inspection.changePage(1)}>下一页</Button>
          </div> : <MapRailFooter
            disabled={!flightsLayer.entries.size}
            fitLabel="适配全部航班"
            clearLabel="清空地图航班"
            onFitAll={() => mapActions.fitFlights({ preserveView: splitView })}
            onClear={() => mapActions.clearFlights()}
          />}
        </>
      )}

      {tab === 'routes' && <MapRouteList sortedRoutes={sortedRoutes} splitView={splitView} tableInspection={routeInspection?.active ? routeInspection : undefined} />}

      {tab === 'layers' && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background/60">
          <div className="shrink-0 border-b border-border p-3">
            <Label className="flex items-center gap-2 text-xs">
              <Checkbox checked={onlyCurrentCategory} onCheckedChange={value => useMapDisplayStore.setState({ onlyCurrentCategory: value === true })} />
              仅显示当前分类
            </Label>
          </div>
          <div className="min-h-0 flex-1">
          <Inspector
            state={state}
            layers={layers}
            onLayers={onLayers}
            activeClusterId={activeClusterId}
            onFocusCluster={onFocusCluster}
            embedded
          />
          </div>
        </div>
      )}

      <div
        role="tablist"
        aria-label="左侧栏切换"
        onKeyDown={event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
          const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
          const target = (event.target as HTMLElement).closest<HTMLButtonElement>('[role="tab"]');
          const index = target ? tabs.indexOf(target) : -1;
          if (index < 0) return;
          event.preventDefault();
          const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
            : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
          setTab((['flights', 'routes', 'layers'] as const)[next]);
          tabs[next]?.focus();
        }}
        className="grid shrink-0 grid-cols-3 gap-1 border-t border-border bg-muted px-1.5 py-2"
      >
        {(
          [
            { key: 'flights' as const, label: '航班', count: flightInspection?.active ? flightInspection.rows.length : flightsLayer.entries.size, icon: Plane },
            { key: 'routes' as const, label: '路径', count: routeInspection?.active ? routeInspection.rows.length : routesLayer.entries.size, icon: Route },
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
