import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { partsOptions } from '@/api/routeQueries';
import { FLIGHT_COLORS } from '@/domain/palette';
import type { MapPreviewLine } from '@/features/map/types';
import { usePathOverlay } from '@/state/routes/usePathOverlay';

export function usePathOverlayData(graph: string) {
  const target = usePathOverlay(s => s.target?.graph === graph ? s.target : null);
  const query = useQuery(partsOptions(graph, target?.mode === 'candidate' ? 'flight_key' : 'route_id', target?.id ?? ''));
  const data = !query.isFetching && !query.isError ? query.data : undefined;
  const overlays = useMemo(() => {
    const lines: MapPreviewLine[] = [];
    if (!target || !data?.stem_id) return lines;
    const { mode } = target;
    if (mode !== 'link') {
      lines.push({ geometry: { type: 'LineString', coordinates: data.stem },
        color: FLIGHT_COLORS[mode === 'candidate' ? 1 : 0], emphasis: true });
    }
    if (mode !== 'stem') {
      for (const [key, coordinates] of Object.entries(data.links)) {
        if (mode === 'shared' || key === data.link_id) {
          lines.push({ geometry: { type: 'LineString', coordinates }, color: FLIGHT_COLORS[2], emphasis: true });
        }
      }
    }
    if (lines.length && target.junction && data.junction) {
      lines.push({ geometry: { type: 'Point', coordinates: data.junction }, color: FLIGHT_COLORS[0], emphasis: true });
    }
    return lines;
  }, [target, data]);
  return { target, overlays, data, error: query.isError, loading: query.isFetching };
}
