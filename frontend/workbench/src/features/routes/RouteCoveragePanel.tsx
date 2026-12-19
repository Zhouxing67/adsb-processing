import { ControlGroup, MetricGrid } from '@/components/ui/control-layout';
import { Dialog } from '@/components/ui/dialog';
import { routeInspectionActions, useRouteInspectionStore } from '@/state/routes/useRouteInspectionStore';
import { Card } from '@/components/ui/card';
import { useState } from 'react';
import { CaretDown as ChevronDown, Crosshair, ArrowsClockwise as RefreshCw, X } from '@phosphor-icons/react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { IconActionButton, ViewHeader } from '@/components/ui/workbench-shell';
import { formatClusterLabel } from '@/domain/features';
import { MOVEMENT_LABELS } from '@/domain/palette';
import { cn } from '@/lib/utils';
import { routeQueryKeys } from '@/api/routeQueries';

type GapGroupKey = 'clusters' | 'stands' | 'runways';

interface RouteCoveragePanelProps {
  onFocusStand(standRef: string): void;
  onFocusCluster(clusterId: number): void;
  onClose(): void;
  active: boolean;
}

function formatPercent(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

function clampPercent(rate: number): number {
  return Math.max(0, Math.min(100, rate * 100));
}

export function RouteCoverageDialog({ onFocusStand, onFocusCluster }: Pick<RouteCoveragePanelProps, 'onFocusStand' | 'onFocusCluster'>) {
  const open = useRouteInspectionStore(store => store.coverageOpen);
  const close = () => routeInspectionActions.setPanel({ panel: 'coverageOpen', value: false });
  return (
    <Dialog open={open} label="覆盖率概览" onDismiss={close} className="h-[min(80dvh,680px)] w-[min(800px,94vw)]">
      <RouteCoveragePanel active={open} onClose={close}
        onFocusStand={ref => { close(); onFocusStand(ref); }}
        onFocusCluster={id => { close(); onFocusCluster(id); }} />
    </Dialog>
  );
}

function RouteCoveragePanel({
  onFocusStand,
  onFocusCluster,
  onClose,
  active,
}: RouteCoveragePanelProps) {
  const queryClient = useQueryClient();
  const [openGroup, setOpenGroup] = useState<GapGroupKey | null>('clusters');
  const coverageQuery = useQuery({
    enabled: active,
    queryKey: routeQueryKeys.coverage(),
    queryFn: ({ signal }) => api.routeCoverage(signal),
  });
  const coverage = coverageQuery.data ?? null;
  const loading = coverageQuery.isFetching;
  const error = coverageQuery.error instanceof Error ? coverageQuery.error.message : '';

  const metrics = coverage
    ? [
        {
          label: '细粒度 OD',
          value: formatPercent(coverage.fine_od_rate),
          sub: `${coverage.fine_covered_ods} / ${coverage.total_ods}`,
          tone: 'text-foreground',
        },
        {
          label: '聚类后 OD',
          value: formatPercent(coverage.effective_od_rate),
          sub: `${coverage.effective_covered_ods} / ${coverage.total_ods}`,
          tone: 'text-primary',
        },
        {
          label: '机位覆盖',
          value: `${coverage.effective_covered_stands} / ${coverage.total_stands}`,
          sub: `${coverage.clustered_stands} 个机位已归入 ${coverage.cluster_count} 组`,
          tone: 'text-accent-teal',
        },
        {
          label: '跑道覆盖',
          value: `${coverage.covered_runways} / ${coverage.total_runways}`,
          sub: coverage.uncovered_runways.length === 0 ? '全部已覆盖' : `缺 ${coverage.uncovered_runways.length} 条`,
          tone: coverage.uncovered_runways.length > 0 ? 'text-accent-amber' : 'text-accent-teal',
        },
      ]
    : [];

  const uncoveredClusters = coverage?.uncovered_clusters ?? [];
  const uncoveredUnclusteredStands = coverage?.uncovered_unclustered_stands ?? [];
  const uncoveredRunways = coverage?.uncovered_runways ?? [];

  const toggleGroup = (key: GapGroupKey, count: number) => {
    if (count === 0) return;
    setOpenGroup(current => (current === key ? null : key));
  };

  return (
    <aside className="relative flex h-full min-h-0 w-full flex-col bg-background">
      <ViewHeader>
        <h2 className="m-0 text-[15px] font-semibold text-foreground">覆盖率概览</h2>
        <ControlGroup>
          <IconActionButton
            variant="ghost"
            size="icon-xs"
            label="刷新覆盖率"
            tooltip="刷新覆盖率"
            disabled={loading}
            onClick={() => void queryClient.invalidateQueries({ queryKey: routeQueryKeys.coverage() })}
          >
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
          </IconActionButton>
          <IconActionButton variant="ghost" size="icon-xs" label="关闭覆盖率概览" onClick={onClose}>
            <X className="h-4 w-4" />
          </IconActionButton>
        </ControlGroup>
      </ViewHeader>

      <ScrollArea className="min-h-0 flex-1 bg-background">
        {loading && !coverage ? (
          <div className="grid place-items-center py-12">
            <Spinner className="h-5 w-5" />
          </div>
        ) : error ? (
          <div className="p-4 text-xs text-destructive">{error}</div>
        ) : coverage ? (
          <div className="divide-y divide-border px-4">
            <MetricGrid columns={4} className="py-4">
              {metrics.map(metric => (
                <Card key={metric.label} className="bg-muted/40 p-2">
                  <span className="block text-[11px] text-muted-foreground">{metric.label}</span>
                  <strong className={cn('mt-1 block text-base leading-tight font-semibold', metric.tone)}>
                    {metric.value}
                  </strong>
                  <span className="mt-0.5 block truncate text-[11px] text-muted-foreground/85">
                    {metric.sub}
                  </span>
                </Card>
              ))}
            </MetricGrid>

            <section className="space-y-3 py-4">
              <h3 className="m-0 text-xs font-semibold text-foreground">分方向 OD 覆盖</h3>
              <div className="space-y-3 text-xs tabular-nums">
                {coverage.by_movement.map(item => {
                  const uplift = item.effective_od_rate - item.fine_od_rate;
                  const finePct = clampPercent(item.fine_od_rate);
                  const effectivePct = clampPercent(item.effective_od_rate);
                  return (
                    <div key={item.movement} className="space-y-1.5">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="font-medium text-foreground">
                          {MOVEMENT_LABELS[item.movement] ?? item.movement}
                        </span>
                        <div className="flex items-baseline gap-1 text-right text-muted-foreground">
                          <span>{formatPercent(item.fine_od_rate)}</span>
                          <span className="text-muted-foreground/60">→</span>
                          <strong className="font-semibold text-primary">
                            {formatPercent(item.effective_od_rate)}
                          </strong>
                          {uplift > 0.0005 && (
                            <span className="text-[11px] text-accent-teal">
                              +{formatPercent(uplift)}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-muted">
                        <div
                          className="absolute inset-y-0 left-0 rounded-full bg-primary/35"
                          style={{ width: `${effectivePct}%` }}
                        />
                        <div
                          className="absolute inset-y-0 left-0 rounded-full bg-primary"
                          style={{ width: `${finePct}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            <section className="space-y-1.5 py-4">
              <h3 className="m-0 text-xs font-semibold text-foreground">缺失定位</h3>
              <div className="space-y-1 text-xs tabular-nums">
                <div className="rounded-md">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={uncoveredClusters.length === 0}
                    className={cn(
                      'w-full justify-between font-normal',
                      openGroup === 'clusters' && uncoveredClusters.length > 0 && 'bg-muted/70',
                    )}
                    onClick={() => toggleGroup('clusters', uncoveredClusters.length)}
                  >
                    <span className="flex items-center gap-1 text-muted-foreground">
                      {uncoveredClusters.length > 0 && (
                        <ChevronDown
                          className={cn(
                            'h-3 w-3 transition-transform',
                            openGroup !== 'clusters' && '-rotate-90',
                          )}
                        />
                      )}
                      未覆盖机位组
                    </span>
                    <span
                      className={cn(
                        uncoveredClusters.length > 0 ? 'font-semibold text-accent-amber' : 'text-muted-foreground',
                      )}
                    >
                      {uncoveredClusters.length}
                    </span>
                  </Button>
                  {openGroup === 'clusters' && uncoveredClusters.length > 0 && (
                    <div className="mt-1 max-h-48 space-y-0.5 overflow-auto workbench-inset-list bg-muted/30">
                      {uncoveredClusters.map(cluster => (
                        <Button
                          key={cluster.c_id}
                          variant="ghost"
                          size="xs"
                          className="w-full justify-between font-normal hover:bg-background"
                          title={cluster.stand_refs.join(', ')}
                          onClick={() => onFocusCluster(cluster.c_id)}
                        >
                          <span className="truncate text-xs text-foreground">
                            {formatClusterLabel(cluster)}
                          </span>
                          <span className="flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground">
                            {cluster.stand_refs.length} 机位
                            <Crosshair className="h-3 w-3 opacity-60" />
                          </span>
                        </Button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-md">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={uncoveredUnclusteredStands.length === 0}
                    className={cn(
                      'w-full justify-between font-normal',
                      openGroup === 'stands' && uncoveredUnclusteredStands.length > 0 && 'bg-muted/70',
                    )}
                    onClick={() => toggleGroup('stands', uncoveredUnclusteredStands.length)}
                  >
                    <span className="flex items-center gap-1 text-muted-foreground">
                      {uncoveredUnclusteredStands.length > 0 && (
                        <ChevronDown
                          className={cn(
                            'h-3 w-3 transition-transform',
                            openGroup !== 'stands' && '-rotate-90',
                          )}
                        />
                      )}
                      未覆盖独立机位
                    </span>
                    <span
                      className={cn(
                        uncoveredUnclusteredStands.length > 0
                          ? 'font-semibold text-accent-amber'
                          : 'text-muted-foreground',
                      )}
                    >
                      {uncoveredUnclusteredStands.length}
                    </span>
                  </Button>
                  {openGroup === 'stands' && uncoveredUnclusteredStands.length > 0 && (
                    <div className="mt-1 max-h-48 space-y-0.5 overflow-auto workbench-inset-list bg-muted/30">
                      {uncoveredUnclusteredStands.map(standRef => (
                        <Button
                          key={standRef}
                          variant="ghost"
                          size="xs"
                          className="w-full justify-between font-normal hover:bg-background"
                          onClick={() => onFocusStand(standRef)}
                        >
                          <span className="truncate text-xs text-foreground">{standRef}</span>
                          <Crosshair className="h-3 w-3 text-muted-foreground opacity-60" />
                        </Button>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-md">
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={uncoveredRunways.length === 0}
                    className={cn(
                      'w-full justify-between font-normal',
                      openGroup === 'runways' && uncoveredRunways.length > 0 && 'bg-muted/70',
                    )}
                    onClick={() => toggleGroup('runways', uncoveredRunways.length)}
                  >
                    <span className="flex items-center gap-1 text-muted-foreground">
                      {uncoveredRunways.length > 0 && (
                        <ChevronDown
                          className={cn(
                            'h-3 w-3 transition-transform',
                            openGroup !== 'runways' && '-rotate-90',
                          )}
                        />
                      )}
                      未覆盖跑道
                    </span>
                    <span
                      className={cn(
                        uncoveredRunways.length > 0 ? 'font-semibold text-accent-amber' : 'text-muted-foreground',
                      )}
                    >
                      {uncoveredRunways.length}
                    </span>
                  </Button>
                  {openGroup === 'runways' && uncoveredRunways.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1 workbench-inset-list bg-muted/30">
                      {uncoveredRunways.map(runway => (
                        <Badge key={runway} variant="outline" className="bg-background text-[11px] font-normal">
                          {runway}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </section>
          </div>
        ) : null}
      </ScrollArea>
    </aside>
  );
}
