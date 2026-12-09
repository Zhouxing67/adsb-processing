import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { routeQueryKeys, routeFlightsOptions } from '@/api/routeQueries';
import { useResolvedMapRoutes } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';
import { FlightPanel } from '@/features/flights/FlightPanel';

export function RetainedHarness() {
  useEffect(() => {
    mapActions.setRoute({ routeId: 'R', value: { label: 'R' } });
    return () => mapActions.clearRoutes();
  }, []);
  const routes = useResolvedMapRoutes();
  const support = useQuery(routeFlightsOptions('R'));
  const list = useQuery({ queryKey: routeQueryKeys.library({}), queryFn: () => api.routes({}) });
  return <>
    <output data-testid="map-support">{routes.get('R')?.geometry.route.flight_count}</output>
    <output data-testid="panel-support">{support.data?.total}</output>
    <output data-testid="list-support">{list.data?.items[0]?.flight_count}</output>
    <div style={{ position: 'relative', height: 700 }}>
      <FlightPanel tracking={false} progress={null} submitMatches={async () => {}} onOpenDetail={async () => {}} />
    </div>
  </>;
}
