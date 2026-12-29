import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { useQuery } from '@tanstack/react-query';
import { stemOptions } from '@/api/routeQueries';
import { useWorkbenchGraph, useWorkbenchState } from '@/api/useWorkbenchQueries';
import type { StemItem } from '@/api/types';
import { buildEdgeGeometryIndex, buildPolylineFromEdges } from '@/domain/edgeGeometryIndex';
import { FLIGHT_COLORS, stemColor } from '@/domain/palette';
import { createEmptyBounds, extendBoundsWithCoord, isValidBounds } from '@/features/map/deckViewport';
import type { MapPreviewLine } from '@/features/map/types';
import { taskNavigation } from '@/features/shared/inspectionShortcuts';
import { inspectionMetadata, useInspectionNavigation } from '@/features/shared/useInspectionNavigation';
import { useTableMemory } from '@/features/shared/useTableMemory';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { useStemInspectionStore } from '@/state/routes/useStemInspectionStore';
import { useStemMode } from '@/state/routes/useStemMode';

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
  const [selectedLink, selectLink] = useState<string | null>(null);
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

  const stemCoords = useCallback(
    (item: StemItem) => buildPolylineFromEdges(item.edges, edgeIndex),
    [edgeIndex],
  );
  const linkCoords = useCallback(
    (linkId: string) => {
      const edges = data?.links[linkId];
      return edges ? buildPolylineFromEdges(edges, edgeIndex) : [];
    },
    [data?.links, edgeIndex],
  );

  const fitItems = useCallback(
    (rows: StemItem[], includeLinks: boolean, linkId?: string | null) => {
      const bounds = createEmptyBounds();
      for (const row of rows) {
        for (const [x, y] of stemCoords(row)) extendBoundsWithCoord(bounds, x, y);
        for (const { link_id: id } of row.routes) {
          if (!id || (!includeLinks && id !== linkId)) continue;
          for (const [x, y] of linkCoords(id)) extendBoundsWithCoord(bounds, x, y);
        }
      }
      if (isValidBounds(bounds)) {
        surfaceBrowseActions.focusFeature({
          geometry: {
            type: 'LineString',
            coordinates: [
              [bounds.minLng, bounds.minLat],
              [bounds.maxLng, bounds.maxLat],
            ],
          },
        });
      }
    },
    [stemCoords, linkCoords],
  );

  const { focusRequest, fitVersion, isolatedKey, visible } = navigation.projection.visible
    ? {
        focusRequest: navigation.projection.focusRequest,
        fitVersion: navigation.projection.fitVersion,
        isolatedKey: navigation.isolatedKey,
        visible: true,
      }
    : {
        focusRequest: navigation.projection.focusRequest,
        fitVersion: navigation.projection.fitVersion,
        isolatedKey: navigation.isolatedKey,
        visible: false,
      };

  useEffect(() => {
    if (!active || !focusRequest) return;
    const item = index.get(focusRequest.key);
    if (item) fitItems([item], links && selectedLink === null, selectedLink);
  }, [active, focusRequest, index, fitItems, links, selectedLink]);

  useEffect(() => {
    if (!active || !fitVersion) return;
    const targetItems = displayedItems.map(entry => entry.item);
    if (targetItems.length) fitItems(targetItems, links);
  }, [active, fitVersion, displayedItems, fitItems, links]);

  const overlays = useMemo(() => {
    const result: MapPreviewLine[] = [];
    if (!visible || !data) return result;
    const seen = new Set<string>();
    for (const [id, entry] of navigation.projection.visibleEntries) {
      const coords = stemCoords(entry.item);
      if (coords.length >= 2) {
        result.push({
          geometry: { type: 'LineString', coordinates: coords },
          color: stemColor(entry.slot),
          emphasis: Boolean(isolatedKey),
        });
      }
      for (const { link_id: linkId } of entry.item.routes) {
        const showThisLink = links || (id === isolatedKey && linkId === selectedLink);
        if (!linkId || seen.has(linkId) || !showThisLink) continue;
        seen.add(linkId);
        const coordsLink = linkCoords(linkId);
        if (coordsLink.length >= 2) {
          result.push({
            geometry: { type: 'LineString', coordinates: coordsLink },
            color: FLIGHT_COLORS[2],
            emphasis: true,
          });
        }
      }
    }
    return result;
  }, [visible, data, navigation.projection.visibleEntries, stemCoords, linkCoords, isolatedKey, links, selectedLink]);

  const showMap = () => {
    useStemInspectionStore.setState({ visible: true });
    selectMapCategory('routes');
    revealRoutes(true);
  };

  const add = (rows: StemItem[], replace = false) => {
    setManualIds(previous => {
      const base = replace ? [] : previous;
      return [...new Set([...base, ...rows.map(item => item.stem_id)])];
    });
    selectLink(null);
    useStemInspectionStore.setState({ active: false, visible: true, showAllPage: true });
    showMap();
    if (rows.length) fitItems(rows, links);
  };

  const remove = (id: string) => {
    setManualIds(previous => previous.filter(key => key !== id));
    if (id === isolatedKey) selectLink(null);
  };

  const pin = (item: StemItem) => {
    setManualIds(previous => (previous.includes(item.stem_id) ? previous : [...previous, item.stem_id]));
  };

  const inspect = (item: StemItem, linkId?: string | null) => {
    selectLink(linkId ?? null);
    if (linkId !== undefined) setLinks(false);
    const inTable = tableSource && pageRows.some(row => row.stem_id === item.stem_id);
    if (inTable) {
      navigation.select(item.stem_id);
      navigation.focus(item.stem_id);
      showMap();
      return;
    }
    setManualIds(previous => (previous.includes(item.stem_id) ? previous : [...previous, item.stem_id]));
    useStemInspectionStore.setState({
      active: false,
      visible: true,
      currentKey: item.stem_id,
      showAllPage: false,
    });
    showMap();
    fitItems([item], links && linkId === undefined, linkId);
  };

  const startTableInspection = (stemId?: string) => {
    selectLink(null);
    navigation.start(stemId ?? pageRows[0]?.stem_id);
    revealRoutes(true);
  };

  const showAll = () => {
    selectLink(null);
    navigation.showAll();
  };

  useHotkeys(active && !detail && navigation.active ? taskNavigation(navigation) : [], { scope: 'stems' });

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
        overlays,
        visible,
        links,
        selectedLink,
        toggleVisible: () => useStemInspectionStore.getState().toggleVisible(),
        toggleLinks: (value: boolean) => {
          setLinks(value);
          selectLink(null);
          if (isolatedKey) {
            const focused = index.get(isolatedKey);
            if (focused) fitItems([focused], value);
          }
        },
        fitAll: () => {
          selectLink(null);
          useStemInspectionStore.getState().fit();
        },
        inspect,
        startTableInspection,
        pin,
        add,
        remove,
        showAll,
        clear: () => {
          setManualIds([]);
          selectLink(null);
        },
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
