import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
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
  const partial = useFlightFieldUpdateProcess({
    ...standFieldUpdate,
    updateMany: async (keys: string[]) => ({ updated: 1, completedKeys: keys.slice(0, 1), failedError: new Error('写入失败') }),
    refresh: async () => { throw new Error('刷新失败'); },
  });
  const queued = useStandAssignStore(store => store.queuedKeys);
  const entries = useMapLayerStore(store => store.flightsLayer.entries);
  const isolated = useFlightInspectionStore(store => store.currentKey);
  const error = useStatusStore(store => store.error);
  return <>
    <RailFlightStandPopover flightKey="A" label="A" standOptions={['009', '010']} />
    <button onClick={() => {
      void process.saveOne('D', '009').catch(() => setRejections(value => value + 1));
      void process.saveOne('D', '009').catch(() => setRejections(value => value + 1));
    }}>submit twice</button>
    <button onClick={() => void partial.saveMany(['A', 'B'], '009').catch(() => {})}>partial and refresh failure</button>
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
