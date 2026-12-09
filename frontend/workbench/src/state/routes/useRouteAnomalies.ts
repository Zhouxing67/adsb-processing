import { routeAnomalyOptions } from '@/api/routeQueries';
import { useQuery } from '@tanstack/react-query';
import { useRouteInspectionStore } from './useRouteInspectionStore';

export function useRouteAnomalies() {
  const routeIds = useRouteInspectionStore(store => store.anomalyRouteIds);
  return useQuery({ ...routeAnomalyOptions(routeIds ?? []), enabled: routeIds !== null });
}
