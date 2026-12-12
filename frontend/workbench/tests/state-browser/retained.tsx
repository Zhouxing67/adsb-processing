import { useCallback } from 'react';
import { useFlightPanelController } from '@/features/flights/useFlightPanelController';
import { useFlightInspection } from '@/features/flights/useFlightInspection';
import { MapSelectionRail } from '@/features/flights/MapSelectionRail';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import { flightCatalogueOptions } from '@/api/flightQueries';
import { routeQueryKeys, routeGeometryOptions } from '@/api/routeQueries';
import { useMapLayerStore, useResolvedMapRoutes } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';
import { FlightPanel } from '@/features/flights/FlightPanel';

const noop = async () => {};
export function RetainedHarness() {
  const state = useWorkbenchState();
  const controller = useFlightPanelController({ active: true, splitView: true, onOpenDetail: noop, submitMatches: noop });
  const inspection = useFlightInspection(controller, useCallback(() => {}, []));
  useEffect(() => {
    mapActions.setRoute({ routeId: 'R', value: { label: 'R' } });
    return () => mapActions.clearRoutes();
  }, []);
  const metadata = useMapLayerStore(store => store.routesLayer.entries);
  useQuery(routeGeometryOptions('R'));
  const routes = useResolvedMapRoutes(metadata);
  const support = useQuery(flightCatalogueOptions({ route_id: 'R', page: 1, page_size: 20, sort_by: 'start_time', sort_dir: 'desc' }));
  const list = useQuery({ queryKey: routeQueryKeys.library({}), queryFn: () => api.routes({}) });
  return <>
    <output data-testid="map-support">{routes.get('R')?.geometry.route.flight_count}</output>
    <output data-testid="panel-support">{support.data?.total}</output>
    <output data-testid="list-support">{list.data?.items[0]?.flight_count}</output>
    <output data-testid="retained-focus-seq">{inspection.projection?.focusRequest?.seq ?? 0}</output>
    <output data-testid="retained-inspection-key">{inspection.currentKey}</output>
    <aside data-testid="retained-inspection-rail">{<MapSelectionRail flightInspection={inspection} state={{ ...state!, edges: state?.edges ?? { type: 'FeatureCollection', features: [] } }}
          layers={{} as never} onLayers={() => {}} splitView onOpenDetail={noop} />}</aside>
    <div style={{ position: 'relative', height: 700 }}>
      <FlightPanel controller={controller} inspection={inspection} tracking={false} progress={null} submitMatches={noop} onOpenDetail={noop} />
    </div>
  </>;
}
