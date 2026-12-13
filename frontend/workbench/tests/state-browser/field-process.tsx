import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useCallback, useMemo, useState, useSyncExternalStore } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { extractGraphRunwayOptions } from '@/domain/features';
import { flightGeometryOptions, flightQueryKeys, readCachedFlightRunways } from '@/api/flightQueries';
import { useKeyboardShortcuts } from '@/components/ui/keyboard-shortcuts';
import { RailFlightStandPopover } from '@/features/flights/RailFlightStandPopover';
import { RailStandAssignPanel } from '@/features/flights/RailStandAssignPanel';
import { BatchRunwayPopover, RailFlightRunwayPopover, RunwayEditorCell } from '@/features/flights/RunwayEditor';
import { useFlightFieldUpdateProcess } from '@/features/flights/useFlightFieldUpdateProcess';
import { runwayFieldUpdate, standFieldUpdate } from '@/features/flights/flightFieldUpdates';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { mapActions } from '@/state/map/mapActions';
import { useStatusStore } from '@/state/notifications/useStatusStore';
import type { FlightItem, WorkbenchState } from '@/api/types';

export function FieldProcessHarness() {
  const [rejections, setRejections] = useState(0);
  const [shortcutHits, setShortcutHits] = useState(0);
  const [graphIndex, setGraphIndex] = useState(0);
  const [tableRunway, setTableRunway] = useState<string | null>('01');
  const process = useFlightFieldUpdateProcess(standFieldUpdate);
  const runwayProcess = useFlightFieldUpdateProcess(runwayFieldUpdate);
  const partial = useFlightFieldUpdateProcess({
    ...standFieldUpdate,
    updateMany: async (keys: string[]) => ({ updated: 1, completedKeys: keys.slice(0, 1), failedError: new Error('写入失败') }),
    refresh: async () => { throw new Error('刷新失败'); },
  });
  const queued = useStandAssignStore(store => store.queuedKeys);
  const entries = useMapLayerStore(store => store.flightsLayer.entries);
  const isolated = useFlightInspectionStore(store => store.currentKey);
  const error = useStatusStore(store => store.error);
  const queryClient = useQueryClient();
  const subscribeFlightCache = useCallback((onStoreChange: () => void) => (
    queryClient.getQueryCache().subscribe(event => {
      const key = event.query.queryKey;
      if (key[0] === 'flights' && (key[1] === 'catalogue' || key[1] === 'detail')) onStoreChange();
    })
  ), [queryClient]);
  const manualKeys = useMemo(() => ['M1', 'M2', 'M3'], []);
  const manualSnapshot = useSyncExternalStore(
    subscribeFlightCache,
    () => JSON.stringify([...readCachedFlightRunways(queryClient, manualKeys)]),
  );
  const manualRunways = useMemo(
    () => new Map<string, string | null>(JSON.parse(manualSnapshot) as Array<[string, string | null]>),
    [manualSnapshot],
  );
  const geomQuery = useQuery(flightGeometryOptions('A'));

  useKeyboardShortcuts([{
    id: 'test-bg-shortcut',
    chord: 'i',
    scope: 'global',
    handler: () => setShortcutHits(count => count + 1),
  }]);

  const graphEdges = graphIndex === 0
    ? [
        { geometry: { type: 'LineString' as const }, properties: { aeroway: 'runway', ref: '01/19' } },
        { geometry: { type: 'LineString' as const }, properties: { aeroway: 'runway', ref: '18L/36R' } },
      ]
    : [
        { geometry: { type: 'LineString' as const }, properties: { aeroway: 'runway', ref: '17L/35R' } },
      ];
  const runwayOptions = extractGraphRunwayOptions(graphEdges);
  const sampleItem = {
    flight_key: 'A',
    flight_id: 'A',
    runway: tableRunway,
  } as unknown as FlightItem;

  return <>
    <RailFlightStandPopover flightKey="A" label="A" standOptions={['009', '010']} />
    <RunwayEditorCell
      item={sampleItem}
      runwayOptions={runwayOptions}
      onSave={async (key, next) => {
        await runwayProcess.saveOne(key, next);
        setTableRunway(next);
      }}
    />
    <RailFlightRunwayPopover
      flightKey="A"
      label="A"
      currentRunway={tableRunway}
      runwayOptions={runwayOptions}
    />
    <BatchRunwayPopover
      selectedCount={2}
      disabled={false}
      runwayOptions={runwayOptions}
      onBatchSaveRunway={async next => {
        await runwayProcess.saveMany(['A', 'B'], next);
      }}
    />
    <button onClick={() => setGraphIndex(current => (current === 0 ? 1 : 0))}>switch graph</button>
    <button onClick={() => {
      queryClient.setQueryData(flightQueryKeys.catalogue({ page: 1 }), {
        items: [
          { flight_key: 'M1', runway: '01' },
          { flight_key: 'M2', runway: null },
        ],
      });
    }}>seed manual runway cache</button>
    <RailFlightRunwayPopover flightKey="M1" label="M1" currentRunway={manualRunways.get('M1')} runwayOptions={runwayOptions} />
    <RailFlightRunwayPopover flightKey="M2" label="M2" currentRunway={manualRunways.get('M2')} runwayOptions={runwayOptions} />
    <RailFlightRunwayPopover flightKey="M3" label="M3" currentRunway={manualRunways.get('M3')} runwayOptions={runwayOptions} />
    <output data-testid="runway-match-status">{geomQuery.data?.match.status ?? 'none'}</output>
    <output data-testid="shortcut-hits">{shortcutHits}</output>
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
