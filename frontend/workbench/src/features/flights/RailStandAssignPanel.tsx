import { invalidateAfterStandUpdate, updateStandsInBatches } from '@/api/flightQueries';
import type { WorkbenchState } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { isParkingEdgeFeature } from '@/domain/features';
import { editorActions } from '@/state/editor/useEditorStore';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { standPreviewActions } from '@/state/flights/useStandPreviewStore';
import { mapActions } from '@/state/map/mapActions';
import { useMapLayerStore } from '@/state/map/useMapLayerStore';
import { showError, showStatus } from '@/state/notifications/useStatusStore';
import { useQueryClient } from '@tanstack/react-query';
import { Selection as BoxSelect, Check, Crosshair, LockSimple as Lock, LockSimpleOpen as Unlock, X } from '@phosphor-icons/react';
import { useEffect, useMemo, useState } from 'react';
import { useShallow } from 'zustand/react/shallow';

interface RailStandAssignPanelProps {
  state: WorkbenchState;
  displayedKeys: string[];
}

export function RailStandAssignPanel({ state, displayedKeys }: RailStandAssignPanelProps) {
  const queryClient = useQueryClient();
  const { targetStand, boxSelectActive, viewLockedOnStand, scopedKeys, queuedKeys } = useStandAssignStore(
    useShallow(store => ({
      targetStand: store.targetStand,
      boxSelectActive: store.boxSelectActive,
      viewLockedOnStand: store.viewLockedOnStand,
      scopedKeys: store.scopedKeys,
      queuedKeys: store.queuedKeys,
    })),
  );
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const standOptions = useMemo(() => {
    const refs = new Set<string>();
    for (const edge of state.edges.features) {
      if (isParkingEdgeFeature(edge) && edge.properties.ref) {
        refs.add(edge.properties.ref);
      }
    }
    return [...refs].sort();
  }, [state.edges.features]);

  const filteredStands = useMemo(() => {
    const query = search.trim().toLowerCase();
    const candidates = ['', ...standOptions];
    if (!query) return candidates;
    return candidates.filter(stand => (stand || '空机位').toLowerCase().includes(query));
  }, [search, standOptions]);

  useEffect(() => {
    if (!pickerOpen) standPreviewActions.setPreviewStand(null);
    return () => standPreviewActions.setPreviewStand(null);
  }, [pickerOpen]);

  const focusTargetStand = (standRef: string | null) => {
    if (!standRef) return;
    const edge = state.edges.features.find(
      item => isParkingEdgeFeature(item) && item.properties.ref === standRef,
    );
    if (edge) editorActions.focusFeature(edge);
  };

  const handleCommit = async () => {
    if (targetStand === null || queuedKeys.size === 0 || submitting) return;
    const flightKeys = [...queuedKeys];
    const removedSet = new Set(flightKeys);
    const resolvedStand = targetStand.trim() || null;
    const prevIsolatedKey = useMapLayerStore.getState().flightsLayer.isolatedKey;
    let nextIsolatedKey: string | null = null;
    if (prevIsolatedKey && removedSet.has(prevIsolatedKey)) {
      const prevIdx = displayedKeys.indexOf(prevIsolatedKey);
      const remainingAfter = prevIdx >= 0 ? displayedKeys.slice(prevIdx + 1).find(k => !removedSet.has(k)) : undefined;
      const remainingFirst = displayedKeys.find(k => !removedSet.has(k));
      nextIsolatedKey = remainingAfter ?? remainingFirst ?? null;
    }
    setSubmitting(true);
    try {
      const { updated, completedKeys, failedError } = await updateStandsInBatches(flightKeys, resolvedStand);
      if (completedKeys.length > 0) {
        mapActions.removeFlights({ flightKeys: completedKeys });
        standAssignActions.pruneRemovedKeys(completedKeys);
        if (nextIsolatedKey && completedKeys.includes(prevIsolatedKey ?? '')) {
          mapActions.isolateFlight({ key: nextIsolatedKey });
        }
        await invalidateAfterStandUpdate(queryClient, completedKeys);
      }
      if (failedError !== null) {
        const message = failedError instanceof Error ? failedError.message : '批量修改机位失败';
        showError(updated > 0 ? `已更新 ${updated} 条航班机位，剩余批次失败：${message}` : message);
        return;
      }
      showStatus(`已将 ${updated} 条航班机位修改为 ${resolvedStand ?? '空机位'}`);
    } finally {
      setSubmitting(false);
    }
  };

  const targetLabel = targetStand === null ? '选择目标机位' : targetStand || '空机位';

  return (
    <div className="shrink-0 space-y-2 border-b border-border bg-background/80 px-3 py-2">
      <div className="flex items-center justify-between gap-1.5">
        <span className="text-xs font-medium text-foreground">机位巡检修改</span>
        <IconActionButton
          size="icon-xs"
          label="退出机位巡检修改"
          onClick={() => standAssignActions.close()}
        >
          <X className="h-3.5 w-3.5" />
        </IconActionButton>
      </div>

      <div className="flex items-center gap-1">
        <Popover
          open={pickerOpen}
          onOpenChange={nextOpen => {
            setPickerOpen(nextOpen);
            if (nextOpen) setSearch('');
          }}
        >
          <PopoverTrigger asChild>
            <Button variant="outline" size="xs" className="min-w-0 flex-1 justify-between font-normal">
              <span className="truncate">{targetLabel}</span>
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-60 space-y-2 p-2.5">
            <Input
              type="search"
              aria-label="搜索目标机位"
              placeholder="搜索机位"
              value={search}
              onChange={event => setSearch(event.target.value)}
            />
            <ScrollArea className="h-44">
              <RadioGroup
                value={targetStand === null ? '__unset__' : targetStand || '__empty__'}
                onValueChange={next => {
                  const resolved = next === '__empty__' ? '' : next;
                  standAssignActions.setTargetStand(resolved);
                  if (resolved) focusTargetStand(resolved);
                  setPickerOpen(false);
                }}
                onMouseLeave={() => standPreviewActions.setPreviewStand(null)}
                className="gap-0.5 pr-2"
              >
                {filteredStands.map(stand => {
                  const label = stand || '空机位';
                  return (
                    <Label
                      key={stand || '__empty'}
                      onMouseEnter={() => standPreviewActions.setPreviewStand(stand || null)}
                      className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal text-foreground hover:bg-accent"
                    >
                      <RadioGroupItem value={stand || '__empty__'} aria-label={label} />
                      <span>{label}</span>
                    </Label>
                  );
                })}
              </RadioGroup>
            </ScrollArea>
          </PopoverContent>
        </Popover>

        <IconActionButton
          variant="outline"
          size="icon-xs"
          label="定位目标机位"
          disabled={!targetStand}
          onClick={() => focusTargetStand(targetStand)}
        >
          <Crosshair className="h-3.5 w-3.5" />
        </IconActionButton>

        <IconActionButton
          variant={boxSelectActive ? 'secondary' : 'outline'}
          size="icon-xs"
          className={boxSelectActive ? 'text-primary' : undefined}
          label="框选地图航班"
          aria-pressed={boxSelectActive}
          onClick={() => standAssignActions.setBoxSelectActive(!boxSelectActive)}
        >
          <BoxSelect className="h-3.5 w-3.5" />
        </IconActionButton>

        <IconActionButton
          variant={viewLockedOnStand ? 'secondary' : 'outline'}
          size="icon-xs"
          className={viewLockedOnStand ? 'text-primary' : undefined}
          label="锁定巡检视角"
          aria-pressed={viewLockedOnStand}
          onClick={() => standAssignActions.setViewLockedOnStand(!viewLockedOnStand)}
        >
          {viewLockedOnStand ? <Lock className="h-3.5 w-3.5" /> : <Unlock className="h-3.5 w-3.5" />}
        </IconActionButton>
      </div>

      {scopedKeys !== null && (
        <div className="flex items-center justify-between gap-1">
          <Badge variant="secondary" className="gap-1 pr-1 text-[11px] font-normal tabular-nums">
            <span>框选 {displayedKeys.length} 条</span>
            <IconActionButton
              variant="ghost"
              size="icon-xs"
              label="清除框选范围"
              className="h-3.5 w-3.5 [&_svg]:size-2.5"
              onClick={() => {
                standAssignActions.setScopedKeys(null);
                mapActions.isolateFlight({ key: null });
              }}
            >
              <X />
            </IconActionButton>
          </Badge>
        </div>
      )}

      <div className="flex items-center justify-between gap-1.5 pt-0.5">
        <div className="flex items-center gap-1">
          <Button
            variant="ghost"
            size="xs"
            disabled={displayedKeys.length === 0}
            onClick={() => standAssignActions.setQueued(displayedKeys)}
          >
            全选
          </Button>
          <Button
            variant="ghost"
            size="xs"
            disabled={queuedKeys.size === 0}
            onClick={() => standAssignActions.clearQueued()}
          >
            清空
          </Button>
          <span className="text-[11px] text-muted-foreground tabular-nums">
            已标 {queuedKeys.size}
          </span>
        </div>

        <Button
          variant="default"
          size="xs"
          disabled={targetStand === null || queuedKeys.size === 0 || submitting}
          onClick={() => void handleCommit()}
        >
          <Check className="h-3 w-3" />
          <span>{submitting ? '提交中…' : '提交'}</span>
        </Button>
      </div>
    </div>
  );
}
