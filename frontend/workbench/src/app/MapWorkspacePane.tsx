import { lazy, memo, Suspense, useState } from 'react';
import type { ReactNode } from 'react';
import { Spinner } from '@/components/ui/spinner';
import type { LayerSettings } from '@/features/surface/Inspector';
import type { MapViewProps } from '@/features/map/types';
import type { MapExportFormat } from '@/features/map/mapExport';
import { cn } from '@/lib/utils';
import { showError, showStatus } from '@/state/notifications/useStatusStore';

const MapView = lazy(async () => ({ default: (await import('@/features/map/MapView')).MapView }));
export interface MapExportOptions {
  includeAnnotations?: boolean;
}
interface MapWorkspacePaneProps {
  active: boolean;
  view: MapViewProps;
  layers: LayerSettings;
  toolbar(exporting: boolean, onExport: (format: MapExportFormat, options?: MapExportOptions) => void): ReactNode;
  children?: ReactNode;
}
/** Rendering and export only; workflows supply data and map interactions. */
export const MapWorkspacePane = memo(function MapWorkspacePane({ active, view, layers, toolbar, children }: MapWorkspacePaneProps) {
  const [opened, setOpened] = useState(active);
  if (active && !opened) setOpened(true);
  const [exporting, setExporting] = useState(false);
  const exportImage = async (format: MapExportFormat, options?: MapExportOptions) => {
    if (exporting) return;
    setExporting(true);
    try {
      const { exportAirportMap } = await import('@/features/map/mapExport');
      const result = await exportAirportMap({
        state: view.state,
        flights: view.flights,
        routes: view.routes ?? new Map(),
        selectedComparisonKey: view.selectedComparisonKey,
        comparisonTrajectories: view.comparisonTrajectories ?? new Map(),
        sourceEdges: view.sourceEdges ?? null,
        selectedSourceEdgeId: view.selectedSourceEdgeId ?? null,
        highlightOverlays: view.highlightOverlays,
        visibility: {
          taxiways: view.showTaxiways ?? true,
          runways: view.showRunways ?? true,
          runwayInterfaces: view.showRunwayInterfaces ?? false,
          parking: view.showParking ?? true,
          standLabels: view.showStandLabels ?? false,
          intermediateNodes: view.showIntermediateNodes ?? false,
          sourceEdges: view.showSourceEdges ?? false,
        },
        colorByCluster: view.colorByCluster ?? false,
        spreadRoutes: layers.spreadRoutes,
        includeAnnotations: options?.includeAnnotations ?? false,
      }, format);
      showStatus(`已导出 ${result.filename}`);
    } catch (error) {
      showError(error instanceof Error ? error.message : '图片导出失败');
    } finally {
      setExporting(false);
    }
  };
  return <section data-shortcut-context="map" className={cn('main-view map-view absolute inset-0 h-full w-full', !active && 'hidden')}>
    {(active || opened) && <Suspense fallback={<div className="grid h-full place-items-center"><Spinner /></div>}>
      <MapView {...view} />
    </Suspense>}
    {toolbar(exporting, (format, options) => void exportImage(format, options))}
    {children}
  </section>;
});
