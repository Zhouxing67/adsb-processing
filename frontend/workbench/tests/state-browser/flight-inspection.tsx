import { useCallback, useState } from 'react';
import { FlightPanel } from '@/features/flights/FlightPanel';
import { FlightInspectionRail } from '@/features/flights/FlightInspectionRail';
import { useFlightPanelController } from '@/features/flights/useFlightPanelController';
import { useFlightInspection } from '@/features/flights/useFlightInspection';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';

const noop = async () => {};
export function FlightInspectionHarness() {
  const [layout, setLayout] = useState('table');
  const openLayout = useCallback(() => setLayout('map,flights'), []);
  const controller = useFlightPanelController({ active: true, splitView: true, onOpenDetail: noop, submitMatches: noop });
  const inspection = useFlightInspection(controller, openLayout);
  const isolated = useMapLayerStore(store => store.flightsLayer.isolatedKey);
  const background = useMapLayerStore(store => store.flightsLayer.entries.has('BACKGROUND'));
  return <>
    <output data-testid="inspection-layout">{layout}</output>
    <output data-testid="inspection-current">{inspection.currentKey}</output>
    <output data-testid="inspection-isolated">{isolated}</output>
    <output data-testid="inspection-background">{String(background)}</output>
    <button onClick={() => mapActions.setFlight({ key: 'BACKGROUND', value: { label: 'background' } })}>add background</button>
    <button onClick={() => controller.applyFilters({ ...controller.filters, query: 'B' })}>filter B</button>
    <div style={{ display: 'flex', height: 650 }}>
      <aside data-testid="inspection-rail" style={{ display: 'flex', flexDirection: 'column', width: 260 }}>
        {inspection.active && <FlightInspectionRail inspection={inspection} />}
      </aside>
      <div style={{ position: 'relative', flex: 1 }}>
        <FlightPanel tracking={false} progress={null} submitMatches={noop} onOpenDetail={noop}
          controller={controller} inspection={inspection} splitView />
      </div>
    </div>
  </>;
}
