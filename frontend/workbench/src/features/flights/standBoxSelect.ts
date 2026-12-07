import type { MapFlightEntry } from '@/api/types';
import type { GeoBounds } from '@/domain/geometry';

function pointInBounds(point: [number, number], bounds: GeoBounds): boolean {
  const [lng, lat] = point;
  return lng >= bounds.minLng && lng <= bounds.maxLng && lat >= bounds.minLat && lat <= bounds.maxLat;
}

/**
 * Find map flights whose trajectory start or end point falls within the given bounds.
 * Checking both endpoints covers both departures (start at stand) and arrivals (end at stand)
 * without matching flights that only taxi past the box mid-route.
 */
export function findFlightsByEndpointBounds(
  entries: Map<string, MapFlightEntry>,
  bounds: GeoBounds,
): string[] {
  const matched: Array<[string, number]> = [];
  entries.forEach((entry, key) => {
    const line = entry.geometry.flight.features.find(feature => feature.geometry.type === 'LineString');
    if (!line || line.geometry.type !== 'LineString') return;
    const coords = line.geometry.coordinates;
    if (coords.length === 0) return;
    const first = coords[0];
    const last = coords[coords.length - 1];
    if (pointInBounds(first, bounds) || pointInBounds(last, bounds)) {
      matched.push([key, entry.slot]);
    }
  });
  matched.sort((left, right) => left[1] - right[1]);
  return matched.map(([key]) => key);
}
