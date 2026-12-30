import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { useQueries, useQuery } from '@tanstack/react-query';
import { routeGeometryOptions, stemOptions } from '@/api/routeQueries';
import { useWorkbenchGraph, useWorkbenchState } from '@/api/useWorkbenchQueries';
import type { StemItem, TrafficRouteEntry } from '@/api/types';
import { buildEdgeGeometryIndex, buildPathFeatureCollectionFromEdges } from '@/domain/edgeGeometryIndex';
import { FLIGHT_COLORS, stemColor } from '@/domain/palette';
import { comparisonKeys } from '@/state/routes/useRouteInspectionStore';
import { useFlightComparison } from '@/state/routes/useRouteComparison';
import { inspectionNavigation, shortcut, taskNavigation } from '@/features/shared/inspectionShortcuts';
import { inspectionMetadata, useInspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useTableMemory } from '@/features/shared/useTableMemory';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { useStemInspectionStore } from '@/state/routes/useStemInspectionStore';
import { showStemDetail, type StemDetail, useStemMode } from '@/state/routes/useStemMode';

interface Options {
  openLayout(): void;
  revealRoutes(showMap?: boolean): void;
}

export const STEM_FILTER_DEFAULTS = {
  query: '',
  movement: '',
  runways: [] as string[],
  stands: [] as string[],
  minimum: '',
};
export const STEM_SORT_COLUMNS = ['reference_count', 'routeCount', 'standCount', 'total_length_m'] as const;
export type StemSortColumn = (typeof STEM_SORT_COLUMNS)[number];
export type StemRow = StemItem & { standCount: number; routeCount: number };

const emptyItems: StemItem[] = [];
const toOptions = (values: string[]) =>
  [...new Set(values)].sort().map(value => ({ value, label: value }));

function useStemController({ openLayout, revealRoutes }: Options) {
  const active = useStemMode(state => state.active);
  const detail = useStemMode(state => state.detail);
  const { graphId, error } = useWorkbenchGraph();
  const workbenchState = useWorkbenchState();
  const query = useQuery({ ...stemOptions(graphId ?? ''), enabled: active && !!graphId });
  const data = active && !query.isError ? query.data : undefined;
  const items = data?.items ?? emptyItems;
  const index = useMemo(() => new Map(items.map(item => [item.stem_id, item])), [items]);
  const edgeIndex = useMemo(
    () => buildEdgeGeometryIndex(workbenchState?.edges, workbenchState?.nodes),
    [workbenchState?.edges, workbenchState?.nodes],
  );

  const tableMemory = useTableMemory('stems', graphId, STEM_FILTER_DEFAULTS, STEM_SORT_COLUMNS);
  const { filters, page, pageSize, setPage, sort } = tableMemory;
  const runways = useMemo(() => toOptions(items.map(item => item.runway_ref)), [items]);
  const stands = useMemo(
    () => toOptions(items.flatMap(item => item.routes.map(route => route.stand_ref))),
    [items],
  );
  const filtered = useMemo<StemRow[]>(() => {
    const text = filters.query.trim().toLowerCase();
    const key = sort.sortBy ?? 'reference_count';
    const order = sort.sortDir === 'asc' ? 1 : -1;
    return items
      .filter(
        item =>
          (!filters.movement || item.movement === filters.movement) &&
          (!filters.runways.length || filters.runways.includes(item.runway_ref)) &&
          (!filters.stands.length || item.routes.some(route => filters.stands.includes(route.stand_ref))) &&
          item.reference_count >= Number(filters.minimum) &&
          (!text ||
            [item.stem_id, item.runway_ref, ...item.routes.flatMap(r => [r.route_id, r.stand_ref])].some(
              value => value.toLowerCase().includes(text),
            )),
      )
      .map(item => ({
        ...item,
        standCount: new Set(item.routes.map(route => route.stand_ref)).size,
        routeCount: item.routes.length,
      }))
      .sort((a, b) => order * (a[key] - b[key]) || a.stem_id.localeCompare(b.stem_id));
  }, [filters, items, sort]);

  const totalPages = Math.ceil(filtered.length / pageSize);
  const currentPage = Math.min(page, totalPages || 1);
  const pageRows = useMemo(
    () => filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize),
    [filtered, currentPage, pageSize],
  );

  const [manualIds, setManualIds] = useState<string[]>([]);
  const [links, setLinks] = useState(false);

  const manualSet = useMemo(() => new Set(manualIds), [manualIds]);

  const tableSource = useStemInspectionStore(state => state.active);
  const visibility = useStemInspectionStore(state => state.visibility);
  const manualMeta = useMemo(
    () => new Map(manualIds.filter(id => index.has(id)).map((id, slot) => [id, { slot, visible: true }])),
    [manualIds, index],
  );
  const metadata = useMemo(() => {
    const tableMeta = tableSource
      ? new Map(pageRows.map((row, slot) => [row.stem_id, { slot, visible: true }]))
      : null;
    return inspectionMetadata(tableMeta, manualMeta, visibility);
  }, [tableSource, pageRows, manualMeta, visibility]);

  const entries = useMemo(() => {
    const map = new Map<string, { item: StemItem; slot: number; visible: boolean }>();
    for (const [id, meta] of metadata) {
      const item = index.get(id);
      if (item) map.set(id, { item, slot: meta.slot, visible: meta.visible ?? true });
    }
    return map;
  }, [metadata, index]);

  const navigation = useInspectionNavigation({
    useStore: useStemInspectionStore,
    category: 'routes',
    metadata,
    entries,
    openLayout,
    loading: query.isFetching,
    page: currentPage,
    totalPages,
    setPage,
  });

  const displayedItems = useMemo(
    () => [...entries.values()].sort((a, b) => a.slot - b.slot),
    [entries],
  );

  const { isolatedKey, projection } = navigation;
  const { visible } = projection;
  const parent = detail && isolatedKey ? index.get(isolatedKey) : undefined;
  const scope = parent ? JSON.stringify([parent.stem_id, detail]) : '';
  const [selection, setSelection] = useState<{ scope: string; keys: string[] | null; current: string | null }>();
  useEffect(() => {
    setSelection(previous => previous?.scope === scope ? previous : undefined);
    if (detail && !parent && !query.isFetching) showStemDetail(null);
  }, [scope, detail, parent, query.isFetching]);
  const selected = selection?.scope === scope ? selection : undefined;
  const selectedKey = selected?.current ?? null;
  const flights = useFlightComparison(detail === 'flights' && parent ? parent.stem_id : null,
    selected ? selected.keys : [], detail === 'flights' ? selectedKey : null, true);
  const fixed = detail === 'flights' ? flights.fixed : selected?.keys ?? [];
  const keys = detail === 'flights' ? flights.flightKeys : comparisonKeys(fixed, selectedKey);
  const choose = (key: string) => setSelection({ scope, keys: selected ? selected.keys : [], current: key });
  const updateFixed = (next: string[]) => setSelection({ scope, keys: next, current: selectedKey });
  const comparing = !!keys.length || selected?.keys === null;
  const compare = () => setSelection({ scope, current: null,
    keys: comparing ? [] : detail === 'routes' ? parent?.routes.map(route => route.route_id) ?? [] : null });
  const routeKeys = detail === 'routes' ? keys : [];
  const routes = useQueries({ queries: routeKeys.map(routeGeometryOptions) });
  const foreground = visible && detail === 'routes' && projection.visibleEntries.size === 1 &&
    routes.some(route => route.data?.path.features.length);
  const base = useMemo(() => {
    const result = new Map<string, TrafficRouteEntry>();
    const targets = new Map<string, TrafficRouteEntry>();
    if (!data) return { result, targets };
    for (const [id, { item, slot }] of projection.visibleEntries) {
      const path = buildPathFeatureCollectionFromEdges(item.edges, edgeIndex);
      const stem = { owner: id, movement: item.movement, color: stemColor(slot), visible: true,
        label: `${id} ${item.runway_ref} ${Math.round(item.total_length_m)} m`, geometry: { path } };
      result.set(id, foreground ? { ...stem, foreground } : stem);
      const features = [...path.features];
      if (links) for (const link of new Set(item.routes.map(route => route.link_id))) {
        if (!link || !data.links[link]) continue;
        const key = 'link:' + link;
        const branch = buildPathFeatureCollectionFromEdges(data.links[link], edgeIndex);
        features.push(...branch.features);
        if (!result.has(key)) result.set(key, { ...stem, label: link, color: FLIGHT_COLORS[2], geometry: { path: branch } });
      }
      targets.set(id, { ...stem, geometry: { path: { ...path, features } } });
    }
    return { result, targets };
  }, [data, projection.visibleEntries, edgeIndex, links, foreground]);
  const traffic = routes.length ? new Map(base.result) : base.result;
  routes.forEach(({ data }, slot) => {
    if (visible && data) traffic.set(routeKeys[slot], { geometry: data, label: routeKeys[slot], visible: true, slot });
  });
  const [highlighted, highlight] = useState<{ key: string; seq: number } | null>(null);
  const pick = (key: string) => {
    const entry = traffic.get(key);
    if (!entry) return;
    if (!('owner' in entry)) return choose(key);
    navigation.select(entry.owner);
    highlight(previous => ({ key: entry.owner, seq: (previous?.seq ?? 0) + 1 }));
  };

  const showMap = () => {
    useStemInspectionStore.setState({ visible: true });
    selectMapCategory('routes');
    revealRoutes(true);
  };

  const append = (ids: string[], replace = false) => {
    setManualIds(previous => {
      const base = replace ? [] : previous;
      return [...new Set([...base, ...ids])];
    });
  };

  const add = (rows: StemItem[], replace = false) => {
    append(rows.map(item => item.stem_id), replace);
    useStemInspectionStore.setState({ active: false });
    showMap();
    if (rows.length) useStemInspectionStore.getState().fit();
  };

  const remove = (id: string) => {
    setManualIds(previous => previous.filter(key => key !== id));
  };

  const pin = (item: StemItem) => append([item.stem_id]);

  const inspect = (item: StemItem) => {
    if (!tableSource || !pageRows.some(row => row.stem_id === item.stem_id)) {
      pin(item);
      useStemInspectionStore.setState({ active: false, currentKey: item.stem_id, showAllPage: false });
    } else navigation.select(item.stem_id);
    navigation.focus(item.stem_id);
    showMap();
  };

  const openDetail = (id: string, view: StemDetail) => {
    if (!navigation.keys.includes(id)) useStemInspectionStore.getState().start(id);
    else navigation.select(id);
    navigation.focus(id);
    useMapLayerStore.getState().setHoveredTarget(null);
    showStemDetail(view);
    showMap();
  };

  const startTableInspection = (stemId?: string) => {
    navigation.start(stemId ?? pageRows[0]?.stem_id);
    revealRoutes(true);
  };

  const current = isolatedKey ? index.get(isolatedKey) : undefined;
  useHotkeys(active && navigation.active ? [
    ...taskNavigation(navigation),
    shortcut('pin', () => { if (current) pin(current); }, !!current),
    shortcut('compare', compare, !!parent),
  ] : [], { scope: 'stems' });
  useHotkeys(active && navigation.active
    ? inspectionNavigation(navigation, id => openDetail(id, 'routes')) : [], { scope: 'stems-table' });

  return active
    ? {
        items,
        index,
        filtered,
        pageRows,
        totalPages,
        currentPage,
        runways,
        stands,
        tableMemory,
        displayedItems,
        manualSet,
        navigation,
        traffic, targets: base.targets, pick, highlighted, openDetail, parent,
        comparison: { keys, fixed, comparing, updateFixed, choose, compare, current: selectedKey, trajectories: flights.trajectories,
          loading: flights.loading || routes.some(query => query.isFetching),
          error: flights.error || routes.find(query => query.error)?.error },
        visible, links,
        toggleVisible: () => useStemInspectionStore.getState().toggleVisible(),
        toggleLinks: (value: boolean) => {
          setLinks(value);
          if (isolatedKey) navigation.focus(isolatedKey);
        },
        fitAll: useStemInspectionStore.getState().fit,
        inspect,
        startTableInspection,
        pin,
        append,
        add,
        remove,
        showAll: navigation.showAll,
        clear: () => setManualIds([]),
        loading: query.isFetching || (!graphId && !error),
        available: data?.available,
        stale: !!data?.stale,
        failed: !!error || query.isError,
        refresh: query.refetch,
      }
    : null;
}

export type Stems = NonNullable<ReturnType<typeof useStemController>>;
const Context = createContext<Stems | null>(null);
export const useStems = () => useContext(Context);

export function StemProvider({ children, ...options }: Options & { children: ReactNode }) {
  const value = useStemController(options);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
