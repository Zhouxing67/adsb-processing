import { useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { workbenchQueryKeys } from '@/api/workbenchQueries';
import { routeQueryKeys } from '@/api/routeQueries';
import { flightQueryKeys } from '@/api/flightQueries';
import type { WorkbenchState } from '@/api/types';
import { useRouteTableInspection } from '@/features/routes/useRouteTableInspection';
import { useRouteLibraryController } from '@/features/routes/useRouteLibraryController';
import { RouteFlightsPanel, type SupportPage } from '@/features/routes/RouteFlightsPanel';
import { Button } from '@/components/ui/button';
import { routeInspectionActions } from '@/state/routes/useRouteInspectionStore';
import { RouteCoverageDialog } from '@/features/routes/RouteCoveragePanel';
import { RouteAnomalyBadge } from '@/features/routes/RouteAnomalyBadge';
import { RailStandAssignPanel } from '@/features/flights/RailStandAssignPanel';
import { TooltipProvider } from '@/components/ui/tooltip';
import '@/styles/index.css';

const state = { graph_id: 'graph', flight_mode: true, capabilities: { can_edit_graph: false },
  nodes: { type: 'FeatureCollection', features: [] }, edges: { type: 'FeatureCollection', features: [{ type: 'Feature',
    properties: { id: 'edge', u: 'a', v: 'b', aeroway: 'parking_position', ref: '001' }, geometry: { type: 'LineString', coordinates: [[116, 40], [116.001, 40]] } }] } } as unknown as WorkbenchState;
const route = { route_id: 'R1', status: 'candidate', total_length_m: 100, edge_count: 2, flight_count: 0,
  stand_ref: '001', runway_ref: '01', matches_current_graph: true, movement: 'departure' };
const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } });
client.setQueryData(workbenchQueryKeys.state(), state);
client.setQueryData(workbenchQueryKeys.issues(), { flight_keys: [], count: 0 });
client.setQueryData(routeQueryKeys.geometry('R1'), { route, path: { type: 'FeatureCollection', features: [] } });
client.setQueryData(flightQueryKeys.catalogue({ route_id: 'R1', page: 1, page_size: 20, sort_by: 'start_time', sort_dir: 'desc' }), { items: [], total: 0, page: 0, page_size: 20, total_pages: 0 });
client.setQueryData(routeQueryKeys.coverage(), { fine_od_rate: 0.5, effective_od_rate: 0.5, fine_covered_ods: 1,
  effective_covered_ods: 1, total_ods: 2, effective_covered_stands: 1, total_stands: 2, clustered_stands: 0,
  cluster_count: 0, covered_runways: 0, total_runways: 1, by_movement: [], uncovered_clusters: [],
  uncovered_unclustered_stands: Array.from({ length: 50 }, (_, index) => String(index + 1).padStart(3, '0')), uncovered_runways: ['01'] });
function Harness() {
  const library = useRouteLibraryController(false, true);
  const inspection = useRouteTableInspection(library, () => {}, () => {});
  const memory = useRef<SupportPage | null>(null);
  const [focused, setFocused] = useState('');
  const [closed, setClosed] = useState('');
  return <><div className="flex gap-4">
    <div className="h-[600px] w-[320px]" data-testid="support"><RouteFlightsPanel inspection={inspection} memory={memory} routeId="R1" splitView onOpenDetail={async () => {}} onClose={() => setClosed('support')} /></div>
    <Button onClick={() => routeInspectionActions.setCoverageOpen(true)}>覆盖率</Button>
    <RouteCoverageDialog onFocusStand={setFocused} onFocusCluster={value => setFocused(String(value))} />
    <div className="h-[600px] w-[320px]" data-testid="anomalies"><RouteAnomalyBadge item={{ anomaly_status: 'anomalous', anomaly_reasons: [{ code: 'closed_loop', message: '节点 A' }] }} /></div>
  </div><div className="w-[320px]" data-testid="stand"><RailStandAssignPanel state={state} displayedKeys={['F1']} /></div>
    <output data-testid="focused">{focused}</output><output data-testid="closed">{closed}</output>
  </>;
}
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={client}><TooltipProvider><Harness /></TooltipProvider></QueryClientProvider>);
