import { lazy, memo, Suspense, useState } from 'react';
import type { ReactNode } from 'react';
import { Spinner } from '@/components/ui/spinner';
import type { LayerSettings } from '@/features/surface/Inspector';
import type { MapViewProps } from '@/features/map/types';
import type { MapExportFormat } from '@/features/map/mapExport';
import { cn } from '@/lib/utils';

const MapView = lazy(async () => ({ default: (await import('@/features/map/MapView')).MapView }));
interface MapWorkspacePaneProps {
  active: boolean;
  view: MapViewProps;
  layers: LayerSettings;
  toolbar(exporting: boolean, onExport: (format: MapExportFormat) => void): ReactNode;
  children?: ReactNode;
}
/** Rendering and export only; workflows supply data and map interactions. */
export const MapWorkspacePane = memo(function MapWorkspacePane({ active, view, layers, toolbar, children }: MapWorkspacePaneProps) {
  const [opened, setOpened] = useState(active);
  if (active && !opened) setOpened(true);
  const [exporting, setExporting] = useState(false);
  const exportImage = async (format: MapExportFormat) => {
    if (exporting) return;
    setExporting(true);
    try {
      const { exportAirportMap } = await import('@/features/map/mapExport');
      await exportAirportMap({ state: view.state, flights: view.flights, routes: view.routes ?? new Map(),
        selectedComparisonKey: view.selectedComparisonKey, comparisonTrajectories: view.comparisonTrajectories ?? new Map(), sourceEdges: view.sourceEdges ?? null,
        visibility: { taxiways: view.showTaxiways ?? true, runways: view.showRunways ?? true,
          runwayInterfaces: view.showRunwayInterfaces ?? false, parking: view.showParking ?? true,
          intermediateNodes: view.showIntermediateNodes ?? false, sourceEdges: view.showSourceEdges ?? false },
        colorByCluster: view.colorByCluster ?? false, spreadRoutes: layers.spreadRoutes }, format);
    } finally { setExporting(false); }
  };
  return <section data-shortcut-context="map" className={cn('main-view map-view absolute inset-0 h-full w-full', !active && 'hidden')}>
    {(active || opened) && <Suspense fallback={<div className="grid h-full place-items-center"><Spinner /></div>}>
      <MapView {...view} />
    </Suspense>}
    {toolbar(exporting, format => void exportImage(format))}
    {children}
  </section>;
});
