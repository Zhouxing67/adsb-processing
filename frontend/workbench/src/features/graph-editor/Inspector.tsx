import { AEROWAY_EDGE_COLORS, FLIGHT_COLORS, INTERMEDIATE_NODE_COLOR } from '@/domain/palette';
import { Crosshair } from '@phosphor-icons/react';
import { useMemo } from 'react';
import type { WorkbenchState } from '@/api/types';
import { Checkbox } from '@/components/ui/checkbox';
import { Empty } from '@/components/ui/empty';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Separator } from '@/components/ui/separator';
import { partitionAirportGraph } from '@/features/map/graphLayers';
import { StandClusterPanel } from './StandClusterPanel';

export interface LayerSettings {
  base: 'none' | 'osm' | 'satellite';
  taxiways: boolean;
  runways: boolean;
  runwayInterfaces: boolean;
  sourceEdges: boolean;
  parking: boolean;
  standLabels: boolean;
  intermediateNodes: boolean;
  spreadRoutes: boolean;
  colorByCluster: boolean;
}

interface InspectorProps {
  state: WorkbenchState;
  layers: LayerSettings;
  onLayers(value: LayerSettings): void;
  sourceEdgeCount?: number;
  activeClusterId?: number | null;
  onFocusCluster?(clusterId: number): void;
  embedded?: boolean;
}

export function Inspector({
  state,
  layers,
  onLayers,
  sourceEdgeCount,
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
    { label: '节点', value: state.node_count.toLocaleString(), tone: 'text-accent-teal' },
    { label: '边', value: state.edge_count.toLocaleString(), tone: 'text-accent-amber' },
    ...(state.flight_mode
      ? [{ label: '航班', value: state.flight_count.toLocaleString(), tone: 'text-primary' }]
      : []),
  ];

  const topologyMetrics = topology
    ? [
        {
          label: '连通分量',
          value: topology.component_count.toLocaleString(),
          tone: topology.component_count > 1 ? 'text-accent-amber' : 'text-accent-teal',
        },
        { label: '最大分量', value: topology.largest_component.toLocaleString(), tone: 'text-accent-teal' },
        { label: '度为 1', value: topology.dangling_count.toLocaleString(), tone: 'text-accent-amber' },
        { label: '机位聚类', value: standClusters.length.toLocaleString(), tone: 'text-primary' },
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
        <div className={embedded ? 'space-y-4 p-4' : 'space-y-5 p-5'}>
          <div className="overflow-hidden rounded-lg border border-border/80 bg-background tabular-nums">
            <div
              className={
                primaryMetrics.length === 3
                  ? 'grid grid-cols-3 divide-x divide-border/60'
                  : 'grid grid-cols-2 divide-x divide-border/60'
              }
            >
              {primaryMetrics.map(metric => (
                <div key={metric.label} className="px-3 py-2.5">
                  <span className="block text-[11px] text-muted-foreground">{metric.label}</span>
                  <strong className={`mt-0.5 block truncate text-base leading-tight font-semibold ${metric.tone}`}>
                    {metric.value}
                  </strong>
                </div>
              ))}
            </div>
            {topologyMetrics.length > 0 && (
              <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 border-t border-border/70 bg-muted/40 px-3 py-2 text-xs">
                {topologyMetrics.map(metric => (
                  <div key={metric.label} className="flex items-baseline justify-between gap-2">
                    <span className="text-[11px] text-muted-foreground">{metric.label}</span>
                    <span className={`font-semibold ${metric.tone}`}>{metric.value}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

        <section className="space-y-3 border-b border-border pb-5">
          <h3 className="m-0 text-xs font-semibold text-foreground">图层与底图</h3>
          <div className="grid gap-2 text-xs text-muted-foreground">
            <RadioGroup
              value={layers.base}
              onValueChange={value => onLayers({ ...layers, base: value as LayerSettings['base'] })}
              className="gap-2"
            >
              <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground">
                <RadioGroupItem value="osm" aria-label="OpenStreetMap" />
                <span>OpenStreetMap</span>
              </Label>
              <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground">
                <RadioGroupItem value="satellite" aria-label="ESRI 卫星" />
                <span>ESRI 卫星</span>
              </Label>
              <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground">
                <RadioGroupItem value="none" aria-label="无底图" />
                <span>无底图</span>
              </Label>
            </RadioGroup>
            <Separator className="my-1" />
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground tabular-nums">
              <Checkbox
                checked={layers.taxiways}
                onCheckedChange={checked => onLayers({ ...layers, taxiways: checked === true })}
              />
              <span>滑行道（{partition.taxiwayEdges.length}）</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground tabular-nums">
              <Checkbox
                checked={layers.runways}
                onCheckedChange={checked => onLayers({ ...layers, runways: checked === true })}
              />
              <span>跑道（{partition.runwayEdges.length}）</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground tabular-nums">
              <Checkbox
                checked={layers.runwayInterfaces}
                onCheckedChange={checked => onLayers({ ...layers, runwayInterfaces: checked === true })}
              />
              <span>跑道接口（{partition.runwayInterfaceNodes.length}）</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground tabular-nums">
              <Checkbox
                checked={layers.parking}
                onCheckedChange={checked => onLayers({ ...layers, parking: checked === true })}
              />
              <span>停机位（{parking}）</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground">
              <Checkbox
                checked={layers.standLabels}
                onCheckedChange={checked => onLayers({ ...layers, standLabels: checked === true })}
              />
              <span>机位编号</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground">
              <Checkbox
                checked={layers.colorByCluster}
                onCheckedChange={checked => onLayers({ ...layers, colorByCluster: checked === true })}
              />
              <span>按机位类别着色</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground tabular-nums">
              <Checkbox
                checked={layers.intermediateNodes}
                onCheckedChange={checked => onLayers({ ...layers, intermediateNodes: checked === true })}
              />
              <span>中间节点（{partition.intermediateNodes.length}）</span>
            </Label>
            <Label className="flex cursor-pointer items-center gap-2 font-normal text-foreground tabular-nums">
              <Checkbox
                checked={layers.sourceEdges}
                onCheckedChange={checked => onLayers({ ...layers, sourceEdges: checked === true })}
              />
              <span>
                原始来源线{sourceEdgeCount !== undefined ? `（${sourceEdgeCount}）` : ''}
              </span>
            </Label>
          </div>
        </section>

        <section className="space-y-3 border-b border-border pb-5">
          <h3 className="m-0 text-xs font-semibold text-foreground">地图图例</h3>
          <div className="grid gap-2 text-[11px] text-muted-foreground">
            <span className="flex items-center gap-2.5">
              <i className="h-[3px] w-4 rounded-full" style={{ backgroundColor: AEROWAY_EDGE_COLORS.taxiway }} />
              滑行道
            </span>
            <span className="flex items-center gap-2.5">
              <i className="h-[3px] w-4 rounded-full" style={{ backgroundColor: AEROWAY_EDGE_COLORS.runway }} />
              跑道
            </span>
            <span className="flex items-center gap-2.5">
              <i className="grid h-4 w-4 place-items-center rounded-[3px] bg-accent-amber text-xs font-bold not-italic text-primary-foreground">
                R
              </i>
              跑道接口
            </span>
            <span className="flex items-center gap-2.5">
              <i className="h-[3px] w-4 rounded-full" style={{ backgroundColor: AEROWAY_EDGE_COLORS.parking_position }} />
              停机位
            </span>
            <span className="flex items-center gap-2.5">
              <i className="h-2 w-2 rounded-full" style={{ backgroundColor: INTERMEDIATE_NODE_COLOR }} />
              中间节点
            </span>
            <span className="flex items-center gap-2.5">
              <i className="h-0 w-4 border-t-[3px] border-dashed border-accent-teal" />
              原始来源线
            </span>
            {state.flight_mode && (
              <>
                <span className="flex items-center gap-2.5">
                  <i className="h-0 w-4 border-t-[3px] border-dashed" style={{ borderColor: FLIGHT_COLORS[0] }} />
                  原始轨迹
                </span>
                <span className="flex items-center gap-2.5">
                  <i className="h-[3px] w-4 rounded-full" style={{ backgroundColor: FLIGHT_COLORS[0] }} />
                  匹配路径
                </span>
              </>
            )}
          </div>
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
            <h3 className="m-0 text-xs font-normal text-muted-foreground">选择一个图要素</h3>
          </Empty>
        )}
        </div>
      </ScrollArea>
    </aside>
  );
}
