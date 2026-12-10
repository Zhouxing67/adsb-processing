import { useState } from 'react';
import { RailFlightStandPopover } from '@/features/flights/RailFlightStandPopover';
import { RailStandAssignPanel } from '@/features/flights/RailStandAssignPanel';
import { useFlightFieldUpdateProcess } from '@/features/flights/useFlightFieldUpdateProcess';
import { standFieldUpdate } from '@/features/flights/flightFieldUpdates';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import type { WorkbenchState } from '@/api/types';

export function FieldProcessHarness() {
  const [rejections, setRejections] = useState(0);
  const process = useFlightFieldUpdateProcess(standFieldUpdate);
  const queued = useStandAssignStore(store => store.queuedKeys);
  const entries = useMapLayerStore(store => store.flightsLayer.entries);
  const isolated = useMapLayerStore(store => store.flightsLayer.isolatedKey);
  const error = useStatusStore(store => store.error);
  return <>
    <RailFlightStandPopover flightKey="A" label="A" standOptions={['009', '010']} />
    <button onClick={() => {
      void process.saveOne('D', '009').catch(() => setRejections(value => value + 1));
      void process.saveOne('D', '009').catch(() => setRejections(value => value + 1));
    }}>submit twice</button>
    <output data-testid="process-pending">{String(process.isPending)}</output>
    <output data-testid="process-rejections">{rejections}</output>
    <button onClick={() => {
      mapActions.addFlights({ entries: ['A', 'B', 'C'].map(key => ({ key, value: { label: key } })) });
      mapActions.isolateFlight({ key: 'A' });
      standAssignActions.setTargetStand('009');
      standAssignActions.setQueued(['A', 'B']);
    }}>prepare map queue</button>
    <RailStandAssignPanel state={{ edges: { features: [] } } as unknown as WorkbenchState} displayedKeys={[...entries.keys()]} />
    <output data-testid="process-queue">{[...queued].join(',')}</output>
    <output data-testid="process-map">{[...entries.keys()].join(',')}</output>
    <output data-testid="process-isolated">{isolated}</output>
    <output data-testid="process-error">{error}</output>
  </>;
}
