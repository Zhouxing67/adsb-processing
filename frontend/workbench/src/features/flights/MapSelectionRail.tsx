import { useMapViewStore, selectMapCategory as setTab } from '@/state/flights/useMapViewStore';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { shortcutHint } from '@/domain/shortcuts';
import { useRouteTableInspectionStore } from '@/state/routes/useRouteTableInspectionStore';
import { useRouteWorkspaceInspection } from '@/features/routes/RouteWorkspace';
import { useMapEntries } from '@/features/map/useMapEntries';
import { ODPanel } from './ODBackfill';
import type { FlightInspection } from './useFlightInspection';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import type { MapFlightEntry, WorkbenchState } from '@/api/types';
import { useMatchIssues } from '@/api/useWorkbenchQueries';
import { mapActions } from '@/state/map/mapActions';
import { showStatus } from '@/state/notifications/useStatusStore';
import { Eye, EyeSlash as EyeOff, Stack as Layers, Airplane as Plane, Path as Route, Tag } from '@phosphor-icons/react';
import { useCallback, useMemo, useState, useSyncExternalStore } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { readCachedFlightRunways } from '@/api/flightQueries';
import { useMatchIssueMutation } from './useMatchIssueMutation';

import { Button } from '@/components/ui/button';
import { Empty, EmptyDescription } from '@/components/ui/empty';
import { InspectionStepper, InspectionSourceSwitch, MapRailFooter } from '@/components/ui/inspection-stepper';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { extractGraphRunwayOptions, formatFlightLabel, isParkingEdgeFeature } from '@/domain/features';
import type { LayerSettings } from '@/features/surface/Inspector';
import { Inspector } from '@/features/surface/Inspector';
import { FLOW_CORRIDOR_THRESHOLD } from '@/features/map/pathOverlay';
import { useRailInspection } from '@/features/map/useRailInspection';
import { cn } from '@/lib/utils';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import type { MapFlightMeta } from '@/state/map/useMapLayerStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useShallow } from 'zustand/react/shallow';
import { MapFlightRailItem } from './MapFlightRailItem';
import { MapRouteList } from './MapRouteList';
import { RailStandAssignPanel } from './RailStandAssignPanel';

interface MapSelectionRailProps {
  flightInspection: FlightInspection;
  state: WorkbenchState;
  layers: LayerSettings;
  onLayers(value: LayerSettings): void;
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
}: MapSelectionRailProps) {
  const inspectionFlightsVisible = useFlightInspectionStore(store => store.visible);
  const inspectionRoutesVisible = useRouteTableInspectionStore(store => store.visible);
  const routeInspection = useRouteWorkspaceInspection();
  const { issueKeys } = useMatchIssues();
  const { pinFlight } = useMapEntries();
  const { updateIssues } = useMatchIssueMutation();
  const flightsLayer = useMapLayerStore(store => store.flightsLayer);
  const standAssign = useStandAssignStore(
    useShallow(store => ({
      active: store.active,
      viewLockedOnStand: store.viewLockedOnStand,
      scopedKeys: store.scopedKeys,
      queuedKeys: store.queuedKeys,
    })),
  );
  const queryClient = useQueryClient();
  const subscribeFlightCache = useCallback((onStoreChange: () => void) => (
    queryClient.getQueryCache().subscribe(event => {
      const key = event.query.queryKey;
      if (key[0] === 'flights' && (key[1] === 'catalogue' || key[1] === 'detail')) onStoreChange();
    })
  ), [queryClient]);
  const tab = useMapViewStore(store => store.category);
  const onlyCurrentCategory = useMapViewStore(store => store.onlyCurrentCategory);
  const [loadingDetailKey, setLoadingDetailKey] = useState<string | null>(null);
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

  const updateMapEntry = (key: string, patch: Partial<MapFlightMeta>) => {
    useFlightInspectionStore.getState().updateVisibility(key, patch);
  };
  const openDetail = async (key: string) => {
    setLoadingDetailKey(key);
    try {
      inspection.select(key);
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
  const graphRunwayOptions = useMemo(
    () => extractGraphRunwayOptions(state.edges.features),
    [state.edges.features],
  );

  const inspection = flightInspection;
  const { isolatedKey } = inspection;
  const isolate = (key: string | null) => { if (key) inspection.select(key); else inspection.showAll(); };
  const sortedFlights = useMemo<Array<[string, MapFlightEntry]>>(() => inspection.source === 'table'
    ? inspection.rows.map(({ item }, slot) => [item.flight_key, inspection.entries.get(item.flight_key) ?? {
      label: formatFlightLabel(item), slot, trajectoryVisible: true, pathVisible: true,
      geometry: { flight_key: item.flight_key, flight_id: item.flight_id,
        flight: { type: 'FeatureCollection', features: [] }, path: null, match: item.match },
    }])
    : [...inspection.entries].sort((a, b) => a[1].slot - b[1].slot), [inspection]);
  const displayedFlights = useMemo(() => {
    if (!standAssign.active || standAssign.scopedKeys === null) return sortedFlights;
    const allowed = new Set(standAssign.scopedKeys);
    return sortedFlights.filter(([key]) => allowed.has(key));
  }, [sortedFlights, standAssign.active, standAssign.scopedKeys]);
  const displayedFlightKeys = useMemo(() => displayedFlights.map(([key]) => key), [displayedFlights]);
  const manualRunwaySnapshot = useSyncExternalStore(
    subscribeFlightCache,
    () => (
      inspection.source === 'manual'
        ? JSON.stringify([...readCachedFlightRunways(queryClient, displayedFlightKeys)])
        : ''
    ),
  );
  const cachedManualRunways = useMemo(
    () => (
      manualRunwaySnapshot
        ? new Map<string, string | null>(JSON.parse(manualRunwaySnapshot) as Array<[string, string | null]>)
        : new Map<string, string | null>()
    ),
    [manualRunwaySnapshot],
  );
  const tableRunways = useMemo(
    () => (inspection.source === 'table'
      ? new Map(inspection.rows.map(row => [row.item.flight_key, row.item.runway ?? null]))
      : new Map<string, string | null>()),
    [inspection.source, inspection.rows],
  );
  const mapFlightInspection = useRailInspection({
    sortedEntries: displayedFlights,
    isolatedKey: isolatedKey,
    highlighted: flightsLayer.highlighted,
  });

  const tabTitle = tab === 'flights' ? '地图航班' : tab === 'routes' ? '地图路径' : '机场网络与图层';

  return (
    <aside data-shortcut-context="map" className="map-selection relative z-[900] col-start-1 row-start-2 flex h-full min-h-0 min-w-0 flex-col border-r border-border bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <strong className="truncate text-[15px] font-semibold text-foreground">{tabTitle}</strong>
        {tab === 'flights' && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{displayedFlights.length}</span>
            <IconActionButton
              active={standAssign.active}
              size="icon-xs"

              label="机位巡检修改"
              aria-pressed={standAssign.active}
              onClick={() => (standAssign.active ? standAssignActions.close() : standAssignActions.open())}
            >
              <Tag className="h-3.5 w-3.5" />
            </IconActionButton>
            <IconActionButton
              size="icon-xs"
              className="text-muted-foreground hover:text-foreground"
              label={inspectionFlightsVisible ? '隐藏地图航班图层' : '显示地图航班图层'}
              tooltip={inspectionFlightsVisible ? '隐藏航班图层' : '显示航班图层'}
              active={inspectionFlightsVisible}
              aria-pressed={inspectionFlightsVisible}
              onClick={() => useFlightInspectionStore.getState().toggleVisible()}
            >
              {inspectionFlightsVisible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5 opacity-60" />}
            </IconActionButton>
          </div>
        )}
        {tab === 'routes' && (
          <div className="flex items-center gap-1">
            <span className="text-[11px] text-muted-foreground tabular-nums">{routeInspection?.keys.length ?? 0}</span>
            <IconActionButton
              size="icon-xs"
              className="text-muted-foreground hover:text-foreground"
              label={inspectionRoutesVisible ? '隐藏地图路径图层' : '显示地图路径图层'}
              tooltip={inspectionRoutesVisible ? '隐藏路径图层' : '显示路径图层'}
              active={inspectionRoutesVisible}
              aria-pressed={inspectionRoutesVisible}
              onClick={() => useRouteTableInspectionStore.getState().toggleVisible()}
            >
              {inspectionRoutesVisible ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5 opacity-60" />}
            </IconActionButton>
          </div>
        )}
      </div>

      {tab !== 'layers' && <div className="shrink-0 border-b border-border px-3 py-2">
        {tab === 'flights'
          ? <InspectionSourceSwitch source={inspection.source} label="航班地图来源" onTable={() => inspection.start()} onManual={inspection.stop} />
          : routeInspection && <InspectionSourceSwitch source={routeInspection.source} label="路径地图来源" onTable={() => routeInspection.start()} onManual={routeInspection.stop} />}
      </div>}

      {tab === 'flights' && (
        <>
          {standAssign.active && (
            <RailStandAssignPanel state={state} displayedKeys={displayedFlightKeys} />
          )}
          <InspectionStepper
            total={displayedFlights.length}
            currentIndex={mapFlightInspection.currentIndex}
            onPrev={() => inspection.step(-1)}
            onNext={() => inspection.step(1)}
            showAllHint={shortcutHint('all')}
            showAllShortcut="Esc"
            onShowAll={inspection.showAll}
          />
          {isolatedKey && <ODPanel od={inspection.od} />}
          {inspection?.error && <Button variant="outline" size="sm" onClick={inspection.retry}>重新加载航班</Button>}
          <ScrollArea className="min-h-0 flex-1 bg-background/60">
            <div className="divide-y divide-border/60 px-2 py-1">
              {displayedFlights.length === 0 && (
                <Empty className="py-12">
                  <EmptyDescription>尚无地图展示航班</EmptyDescription>
                </Empty>
              )}
              {displayedFlights.map(([key, entry]) => (
                <MapFlightRailItem
                  key={key}
                  flightKey={key}
                  onSelect={() => { if (inspection.currentKey === key) inspection.focus(key); inspection.select(key); }}
                  onIsolate={() => isolate(isolatedKey === key ? null : key)}
                  onPin={() => void pinFlight(key, entry.label)}
                  pin={inspection.source === 'table'}
                  pinned={flightsLayer.entries.has(key)}
                  entry={entry}
                  current={inspection.currentKey === key}
                  retentionLabel={inspection.source === 'table' ? inspection.rows.find(row => row.item.flight_key === key && row.retained)?.retentionLabel : undefined}
                  isolated={isolatedKey === key}
                  highlighted={mapFlightInspection.flashingKey === key}
                  isIssue={issueKeys.has(key)}
                  togglingIssue={togglingIssue.has(key)}
                  loadingDetail={loadingDetailKey === key}
                  denseMode={displayedFlights.length >= FLOW_CORRIDOR_THRESHOLD}
                  standAssignActive={standAssign.active}
                  queuedForStand={standAssign.queuedKeys.has(key)}
                  standOptions={graphStandOptions}
                  runwayOptions={graphRunwayOptions}
                  currentRunway={
                    inspection.source === 'table'
                      ? tableRunways.get(key)
                      : cachedManualRunways.get(key)
                  }
                  setItemRef={mapFlightInspection.setItemRef}
                  onUpdateEntry={updateMapEntry}
                  onMatchFlight={flightKey => inspection.match(flightKey)}
                  onToggleIssue={(flightKey, label, reason) => void toggleIssue(flightKey, label, reason)}
                  onOpenDetail={flightKey => void openDetail(flightKey)}
                />
              ))}

            </div>
          </ScrollArea>

          {inspection.source === 'table' ? <div className="flex justify-between border-t border-border p-2">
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

      {tab === 'routes' && routeInspection && <MapRouteList splitView={splitView} tableInspection={routeInspection} />}

      {tab === 'layers' && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background/60">
          <div className="shrink-0 border-b border-border p-3">
            <Label className="flex items-center gap-2 text-xs">
              <Checkbox checked={onlyCurrentCategory} onCheckedChange={value => useMapViewStore.setState({ onlyCurrentCategory: value === true })} />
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
            { key: 'flights' as const, label: '航班', count: flightInspection.keys.length, icon: Plane },
            { key: 'routes' as const, label: '路径', count: routeInspection?.keys.length ?? 0, icon: Route },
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
