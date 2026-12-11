import { SourceEdgesControl } from './SourceEdgesControl';
import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import type { NodeId, WorkbenchState } from '@/api/types';
import { Button } from '@/components/ui/button';
import type { MapHighlightState } from '@/features/map/types';
import { cn } from '@/lib/utils';
import { Stack as Layers, Graph as Network } from '@phosphor-icons/react';
import type { LayerSettings } from '../surface/Inspector';
import { Inspector } from '../surface/Inspector';
import type { AngleMeasureEdge } from '../surface/TopologyPanel';
import { TopologyPanel } from '../surface/TopologyPanel';

interface GraphLeftRailProps {
  state: WorkbenchState;
  layers: LayerSettings;
  onLayers(value: LayerSettings): void;
  sourceEdgeCount?: number;
  activeClusterId: number | null;
  onFocusCluster(clusterId: number): void;
  angleMeasureActive: boolean;
  angleEdges: AngleMeasureEdge[];
  onToggleAngleMeasure(): void;
  onClearAngleEdges(): void;
  onSetMapHighlight(state: MapHighlightState): void;
  onReviewCluster(clusterId: number | null): void;
  onLoadCollapse(nodeIds: NodeId[], autoPreview: boolean): void;
}

export function GraphLeftRail({
  state,
  layers,
  onLayers,
  sourceEdgeCount,
  activeClusterId,
  onFocusCluster,
  angleMeasureActive,
  angleEdges,
  onToggleAngleMeasure,
  onClearAngleEdges,
  onSetMapHighlight,
  onReviewCluster,
  onLoadCollapse,
}: GraphLeftRailProps) {
  const topologyOpen = useSurfaceBrowseStore(store => store.topologyOpen);
  const tab = topologyOpen ? 'topology' : 'layers';
  const title = tab === 'topology' ? '拓扑概览' : '机场网络与图层';

  return (
    <aside className="graph-left-rail relative z-[900] col-start-1 row-start-2 flex h-full min-h-0 min-w-0 flex-col border-r border-border bg-muted">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-4">
        <h2 className="m-0 truncate text-[15px] font-semibold text-foreground">{title}</h2>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden bg-background/60">
        {tab === 'layers' ? (
          <Inspector
            state={state}
            layers={layers}
            onLayers={onLayers}
            sourceEdgesControl={<SourceEdgesControl checked={layers.sourceEdges} count={sourceEdgeCount}
              onChange={sourceEdges => onLayers({ ...layers, sourceEdges })} />}
            activeClusterId={activeClusterId}
            onFocusCluster={onFocusCluster}
            embedded
          />
        ) : (
          <TopologyPanel
            embedded
            angleMeasureActive={angleMeasureActive}
            angleEdges={angleEdges}
            reviewedClusterId={activeClusterId}
            onToggleAngleMeasure={onToggleAngleMeasure}
            onClearAngleEdges={onClearAngleEdges}
            onSetMapHighlight={onSetMapHighlight}
            onReviewCluster={onReviewCluster}
            onLoadCollapse={onLoadCollapse}
          />
        )}
      </div>

      <div
        role="tablist"
        aria-label="左侧栏切换"
        className="grid shrink-0 grid-cols-2 gap-1 border-t border-border bg-muted px-1.5 py-2"
      >
        {(
          [
            { key: 'layers' as const, label: '图层', icon: Layers },
            { key: 'topology' as const, label: '拓扑', icon: Network },
          ] as const
        ).map(item => {
          const Icon = item.icon;
          const active = tab === item.key;
          return (
            <Button
              key={item.key}
              role="tab"
              aria-selected={active}
              variant={active ? 'default' : 'ghost'}
              size="xs"
              className={cn(
                'h-7 gap-1 px-1.5 text-xs [&_svg]:size-3.5',
                !active && 'text-muted-foreground hover:text-foreground',
              )}
              onClick={() => surfaceBrowseActions.setPanel({ panel: 'topologyOpen', value: item.key === 'topology' })}
            >
              <Icon />
              <span>{item.label}</span>
            </Button>
          );
        })}
      </div>
    </aside>
  );
}
