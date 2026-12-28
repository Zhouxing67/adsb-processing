import { createContext, useContext, useMemo, useState, type ReactNode } from 'react';
import { useHotkeys } from '@tanstack/react-hotkeys';
import { rowNavigation, shortcut } from '@/features/shared/inspectionShortcuts';
import { useQuery } from '@tanstack/react-query';
import { stemOptions } from '@/api/routeQueries';
import { useWorkbenchGraph } from '@/api/useWorkbenchQueries';
import type { StemItem } from '@/api/types';
import { createEmptyBounds, extendBoundsWithCoord, isValidBounds } from '@/features/map/deckViewport';
import { FLIGHT_COLORS, stemColor } from '@/domain/palette';
import type { MapPreviewLine } from '@/features/map/types';
import { selectMapCategory } from '@/state/flights/useMapViewStore';
import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { useStemMode } from '@/state/routes/useStemMode';

interface Options {
  openLayout(): void;
  revealRoutes(showMap?: boolean): void;
}

const empty: StemItem[] = [];

function useStemController({ openLayout, revealRoutes }: Options) {
  const active = useStemMode(state => state.active);
  const detail = useStemMode(state => state.detail);
  const { graphId, error } = useWorkbenchGraph();
  const query = useQuery({ ...stemOptions(graphId ?? ''), enabled: active && !!graphId });
  const data = active && !query.isError && !query.isFetching ? query.data : undefined;
  const items = data?.items ?? empty;
  const index = useMemo(() => new Map(items.map(item => [item.stem_id, item])), [items]);
  const [ids, setIds] = useState<string[]>([]);
  const [isolated, isolate] = useState<string | null>(null);
  const [links, setLinks] = useState(false);
  const [visible, setVisible] = useState(true);
  const [selectedLink, selectLink] = useState<string | null>(null);
  const mapped = useMemo(() => ids.flatMap(id => index.get(id) ?? []), [ids, index]);
  const current = mapped.find(item => item.stem_id === isolated);
  const overlays = useMemo(() => {
    const result: MapPreviewLine[] = [];
    if (!visible || !data) return result;
    const seen = new Set<string>();
    mapped.forEach((item, slot) => {
      if (current && item !== current) return;
      result.push({ geometry: { type: 'LineString', coordinates: item.coordinates },
        color: stemColor(slot), emphasis: !!current });
      for (const { link_id: id } of item.routes) {
        if (!id || !data.links[id] || seen.has(id) || (!links && !(current && id === selectedLink))) continue;
        seen.add(id);
        result.push({ geometry: { type: 'LineString', coordinates: data.links[id] },
          color: FLIGHT_COLORS[2], emphasis: true });
      }
    });
    return result;
  }, [mapped, current, visible, data, links, selectedLink]);

  function fit(rows: StemItem[], includeLinks: boolean, linkId?: string | null) {
    const bounds = createEmptyBounds();
    for (const row of rows) {
      for (const [x, y] of row.coordinates) extendBoundsWithCoord(bounds, x, y);
      for (const { link_id: id } of row.routes) {
        if (!id || (!includeLinks && id !== linkId)) continue;
        for (const [x, y] of data?.links[id] ?? []) extendBoundsWithCoord(bounds, x, y);
      }
    }
    if (isValidBounds(bounds)) surfaceBrowseActions.focusFeature({ geometry: {
      type: 'LineString', coordinates: [[bounds.minLng, bounds.minLat], [bounds.maxLng, bounds.maxLat]],
    } });
  }
  function showMap() {
    setVisible(true);
    selectMapCategory('routes');
    revealRoutes(true);
  }
  function showAll() {
    isolate(null);
    selectLink(null);
  }
  function add(rows: StemItem[], replace = false) {
    const group = replace ? rows : mapped.concat(rows);
    setIds([...new Set(group.map(item => item.stem_id))]);
    showAll();
    showMap();
    fit(group, links);
  }
  function remove(id: string) {
    setIds(previous => previous.filter(key => key !== id));
    if (id === isolated) showAll();
  }
  function inspect(item: StemItem, linkId?: string | null) {
    if (!ids.includes(item.stem_id)) setIds(previous => [...previous, item.stem_id]);
    isolate(item.stem_id);
    selectLink(linkId ?? null);
    if (linkId !== undefined) setLinks(false);
    showMap();
    fit([item], links && linkId === undefined, linkId);
  }
  function start(rows: StemItem[]) {
    if (!rows.length) return;
    setIds(rows.map(item => item.stem_id));
    setVisible(true);
    selectMapCategory('routes');
    openLayout();
    isolate(rows[0].stem_id);
    selectLink(null);
    fit([rows[0]], links);
  }
  useHotkeys(active && !detail ? [
    ...rowNavigation(current ? mapped.indexOf(current) : -1, mapped.length, i => inspect(mapped[i]), visible),
    shortcut('exit', showAll, !!current),
  ] : [], { scope: 'stems' });
  return active ? {
    items, index, mapped, current, overlays, visible, setVisible, links, selectedLink,
    toggleLinks: (value: boolean) => {
      setLinks(value);
      selectLink(null);
      if (current) fit([current], value);
    },
    fitAll: () => { showAll(); setVisible(true); fit(mapped, links); },
    inspect, add, remove, showAll, start, clear: () => { setIds([]); showAll(); },
    loading: query.isFetching || (!graphId && !error), available: data?.available,
    stale: !!data?.stale,
    failed: !!error || query.isError, refresh: query.refetch,
  } : null;
}

export type Stems = NonNullable<ReturnType<typeof useStemController>>;
const Context = createContext<Stems | null>(null);
export const useStems = () => useContext(Context);

export function StemProvider({ children, ...options }: Options & { children: ReactNode }) {
  const value = useStemController(options);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
