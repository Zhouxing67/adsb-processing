import { AEROWAY_EDGE_COLORS, FLIGHT_COLORS, INTERMEDIATE_NODE_COLOR } from '@/domain/palette';
import { Crosshair } from '@phosphor-icons/react';
import { useMemo } from 'react';
import type { ReactNode } from 'react';
import type { WorkbenchState } from '@/api/types';
import { Checkbox } from '@/components/ui/checkbox';
import { Empty } from '@/components/ui/empty';
import { Label } from '@/components/ui/label';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Toggle } from '@/components/ui/toggle';
import { partitionAirportGraph } from '@/features/map/graphLayers';
import { StandClusterPanel } from './StandClusterPanel';

export interface LayerSettings {
  base: 'none' | 'osm' | 'satellite';
  taxiways: boolean;
  runways: boolean;
  runwayInterfaces: boolean;
  runwayLabels: boolean;
  sourceEdges: boolean;
  parking: boolean;
  standLabels: boolean;
  intermediateNodes: boolean;
  spreadRoutes: boolean;
  colorByCluster: boolean;
  clusterLabels: boolean;
}

interface InspectorProps {
  state: WorkbenchState;
  layers: LayerSettings;
  onLayers(value: LayerSettings): void;
  sourceEdgesControl?: ReactNode;
  activeClusterId?: number | null;
  onFocusCluster?(clusterId: number): void;
  embedded?: boolean;
}

const BASE_LAYER_OPTIONS: ReadonlyArray<{ value: LayerSettings['base']; label: string }> = [
  { value: 'osm', label: 'OSM' },
  { value: 'satellite', label: '卫星' },
  { value: 'none', label: '无底图' },
];

export function Inspector({
  state,
  layers,
  onLayers,
  sourceEdgesControl,
  activeClusterId,
  onFocusCluster,
  embedded = false,
}: InspectorProps) {
  const partition = useMemo(() => partitionAirportGraph(state), [state]);
  const parking = partition.parkingEdges.length;
  const clusteredParking = partition.parkingEdges.filter(item => item.properties.cluster_id != null).length;
  const topology = state.topology;
  const standClusters = state.stand_clusters ?? [];

  const primaryMetrics = [
    { label: '节点', value: state.node_count.toLocaleString() },
    { label: '边', value: state.edge_count.toLocaleString() },
    ...(state.flight_mode ? [{ label: '航班', value: state.flight_count.toLocaleString() }] : []),
  ];

  const topologyMetrics = topology
    ? [
        {
          label: '连通分量',
          value: topology.component_count.toLocaleString(),
          warn: topology.component_count > 1,
        },
        { label: '最大分量', value: topology.largest_component.toLocaleString(), warn: false },
        { label: '度为 1', value: topology.dangling_count.toLocaleString(), warn: false },
        { label: '机位组', value: standClusters.length.toLocaleString(), warn: false },
      ]
    : [];

  return (
    <aside className={embedded ? 'flex h-full min-h-0 w-full flex-col bg-transparent' : 'flex h-full min-h-0 w-full flex-col bg-background'}>
      {!embedded && (
        <div className="flex h-14 shrink-0 items-center border-b border-border px-4">
          <h1 className="m-0 text-[15px] font-semibold text-foreground">机场网络与图层</h1>
        </div>
      )}
      <ScrollArea className="min-h-0 flex-1">
        <div className={embedded ? 'space-y-4 p-3.5' : 'space-y-4 p-4'}>
          <div className="overflow-hidden rounded-md border border-border/80 bg-background tabular-nums">
            <div
              className={
                primaryMetrics.length === 3
                  ? 'grid grid-cols-3 divide-x divide-border/60'
                  : 'grid grid-cols-2 divide-x divide-border/60'
              }
            >
              {primaryMetrics.map(metric => (
                <div key={metric.label} className="px-3 py-2">
                  <span className="block text-[11px] text-muted-foreground">{metric.label}</span>
                  <strong className="mt-0.5 block truncate font-mono text-sm leading-tight font-semibold text-foreground">
                    {metric.value}
                  </strong>
                </div>
              ))}
            </div>
            {topologyMetrics.length > 0 && (
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 border-t border-border/70 bg-muted/40 px-3 py-2 text-xs">
                {topologyMetrics.map(metric => (
                  <div key={metric.label} className="flex items-baseline justify-between gap-2">
                    <span className="text-[11px] text-muted-foreground">{metric.label}</span>
                    <span
                      className={
                        metric.warn
                          ? 'font-mono text-xs font-semibold text-accent-amber'
                          : 'font-mono text-xs font-medium text-foreground'
                      }
                    >
                      {metric.value}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <section className="space-y-2.5 border-b border-border pb-4">
            <h3 className="m-0 text-xs font-semibold text-foreground">图层与底图</h3>
            <div
              role="radiogroup"
              aria-label="底图"
              className="grid grid-cols-3 gap-1 rounded-md border border-border/80 bg-muted/50 p-0.5"
            >
              {BASE_LAYER_OPTIONS.map(option => {
                const selected = layers.base === option.value;
                return (
                  <Toggle
                    key={option.value}
                    size="xs"
                    role="radio"
                    aria-checked={selected}
                    pressed={selected}
                    className={
                      selected
                        ? 'h-6 w-full rounded-sm bg-background text-[11px] font-medium text-foreground shadow-2xs hover:bg-background'
                        : 'h-6 w-full rounded-sm bg-transparent text-[11px] font-normal text-muted-foreground hover:text-foreground'
                    }
                    onClick={() => onLayers({ ...layers, base: option.value })}
                  >
                    {option.label}
                  </Toggle>
                );
              })}
            </div>

            <div className="grid gap-1 text-xs">
              <Label className="flex cursor-pointer items-center justify-between gap-2 rounded px-1.5 py-1 font-normal text-foreground hover:bg-background">
                <span className="flex items-center gap-2">
                  <Checkbox
                    checked={layers.taxiways}
                    onCheckedChange={checked => onLayers({ ...layers, taxiways: checked === true })}
                  />
                  <i className="h-[3px] w-3.5 shrink-0 rounded-full" style={{ backgroundColor: AEROWAY_EDGE_COLORS.taxiway }} />
                  <span>滑行道</span>
                </span>
                <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                  {partition.taxiwayEdges.length}
                </span>
              </Label>

              <Label className="flex cursor-pointer items-center justify-between gap-2 rounded px-1.5 py-1 font-normal text-foreground hover:bg-background">
                <span className="flex items-center gap-2">
                  <Checkbox
                    checked={layers.runways}
                    onCheckedChange={checked => onLayers({ ...layers, runways: checked === true })}
                  />
                  <i className="h-[3px] w-3.5 shrink-0 rounded-full" style={{ backgroundColor: AEROWAY_EDGE_COLORS.runway }} />
                  <span>跑道</span>
                </span>
                <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                  {partition.runwayEdges.length}
                </span>
              </Label>

              <Label className="flex cursor-pointer items-center justify-between gap-2 rounded px-1.5 py-1 pl-7 font-normal text-muted-foreground hover:bg-background hover:text-foreground">
                <span className="flex items-center gap-2">
                  <Checkbox
                    checked={layers.runwayInterfaces}
                    onCheckedChange={checked => onLayers({ ...layers, runwayInterfaces: checked === true })}
                  />
                  <i className="grid h-3.5 w-3.5 shrink-0 place-items-center rounded-[3px] bg-accent-amber font-mono text-[11px] leading-none font-bold not-italic text-primary-foreground">
                    R
                  </i>
                  <span>跑道口</span>
                </span>
                <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                  {partition.runwayInterfaceNodes.length}
                </span>
              </Label>

              <Label className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 pl-7 font-normal text-muted-foreground hover:bg-background hover:text-foreground">
                <Checkbox
                  checked={layers.runwayLabels}
                  onCheckedChange={checked => onLayers({ ...layers, runwayLabels: checked === true })}
                />
                <span>跑道头编号</span>
              </Label>

              <Label className="flex cursor-pointer items-center justify-between gap-2 rounded px-1.5 py-1 font-normal text-foreground hover:bg-background">
                <span className="flex items-center gap-2">
                  <Checkbox
                    checked={layers.parking}
                    onCheckedChange={checked => onLayers({ ...layers, parking: checked === true })}
                  />
                  <i className="h-[3px] w-3.5 shrink-0 rounded-full" style={{ backgroundColor: AEROWAY_EDGE_COLORS.parking_position }} />
                  <span>停机位</span>
                </span>
                <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{parking}</span>
              </Label>

              <Label className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 pl-7 font-normal text-muted-foreground hover:bg-background hover:text-foreground">
                <Checkbox
                  checked={layers.standLabels}
                  onCheckedChange={checked => onLayers({ ...layers, standLabels: checked === true })}
                />
                <span>机位编号</span>
              </Label>

              <Label className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 pl-7 font-normal text-muted-foreground hover:bg-background hover:text-foreground">
                <Checkbox
                  checked={layers.colorByCluster}
                  onCheckedChange={checked => onLayers({ ...layers, colorByCluster: checked === true })}
                />
                <span>机坪分区</span>
              </Label>

              <Label className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 pl-11 font-normal text-muted-foreground hover:bg-background hover:text-foreground">
                <Checkbox
                  checked={layers.clusterLabels}
                  disabled={!layers.colorByCluster}
                  onCheckedChange={checked => onLayers({ ...layers, clusterLabels: checked === true })}
                />
                <span>机坪名称</span>
              </Label>

              <Label className="flex cursor-pointer items-center justify-between gap-2 rounded px-1.5 py-1 font-normal text-foreground hover:bg-background">
                <span className="flex items-center gap-2">
                  <Checkbox
                    checked={layers.intermediateNodes}
                    onCheckedChange={checked => onLayers({ ...layers, intermediateNodes: checked === true })}
                  />
                  <span className="grid w-3.5 shrink-0 place-items-center">
                    <i className="h-2 w-2 rounded-full" style={{ backgroundColor: INTERMEDIATE_NODE_COLOR }} />
                  </span>
                  <span>中间节点</span>
                </span>
                <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                  {partition.intermediateNodes.length}
                </span>
              </Label>

              {sourceEdgesControl}
            </div>

            {state.flight_mode && (
              <div className="flex items-center gap-4 pt-1 text-[11px] text-muted-foreground">
                <span className="flex items-center gap-1.5">
                  <i className="h-0 w-3.5 border-t-2 border-dashed" style={{ borderColor: FLIGHT_COLORS[0] }} />
                  原始轨迹
                </span>
                <span className="flex items-center gap-1.5">
                  <i className="h-[2.5px] w-3.5 rounded-full" style={{ backgroundColor: FLIGHT_COLORS[0] }} />
                  匹配路径
                </span>
              </div>
            )}
          </section>

          {(state.capabilities.can_edit_graph || (state.stand_clusters?.length ?? 0) > 0) && (
            <StandClusterPanel
              clusters={state.stand_clusters ?? []}
              totalParkingEdges={parking}
              clusteredParkingEdges={clusteredParking}
              canEdit={state.capabilities.can_edit_graph}
              activeClusterId={activeClusterId}
              onFocusCluster={onFocusCluster}
            />
          )}

          {!embedded && (
            <Empty className="gap-2 py-8">
              <Crosshair className="h-5 w-5 opacity-50" />
              <h3 className="m-0 text-xs font-normal text-muted-foreground">选择图要素</h3>
            </Empty>
          )}
        </div>
      </ScrollArea>
    </aside>
  );
}
