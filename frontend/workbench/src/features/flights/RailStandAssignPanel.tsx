import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { useStandPicker } from './useStandPicker';
import { StandOptionList } from './StandOptionList';
import { ControlGroup, PanelSection } from '@/components/ui/control-layout';
import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { useFlightFieldUpdateProcess } from './useFlightFieldUpdateProcess';
import { standFieldUpdate } from './flightFieldUpdates';
import type { WorkbenchState } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { IconActionButton } from '@/components/ui/workbench-shell';
import { isParkingEdgeFeature } from '@/domain/features';
import { standAssignActions, useStandAssignStore } from '@/state/flights/useStandAssignStore';
import { Selection as BoxSelect, Check, Crosshair, LockSimple as Lock, LockSimpleOpen as Unlock, X } from '@phosphor-icons/react';
import { useMemo, useState } from 'react';
import { useShallow } from 'zustand/react/shallow';

interface RailStandAssignPanelProps {
  state: WorkbenchState;
  displayedKeys: string[];
}

export function RailStandAssignPanel({ state, displayedKeys }: RailStandAssignPanelProps) {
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

  const standOptions = useMemo(() => {
    const refs = new Set<string>();
    for (const edge of state.edges.features) {
      if (isParkingEdgeFeature(edge) && edge.properties.ref) {
        refs.add(edge.properties.ref);
      }
    }
    return [...refs].sort();
  }, [state.edges.features]);

  const picker = useStandPicker({ open: pickerOpen, value: null, standOptions });
  const { search, setSearch } = picker;

  const focusTargetStand = (standRef: string | null) => {
    if (!standRef) return;
    const edge = state.edges.features.find(
      item => isParkingEdgeFeature(item) && item.properties.ref === standRef,
    );
    if (edge) surfaceBrowseActions.focusFeature(edge);
  };

  const process = useFlightFieldUpdateProcess(standFieldUpdate, {
    prepare: () => result => standAssignActions.pruneRemovedKeys(result.completedKeys),
    successMessage: (result, request) => `已将 ${result.updated} 架次航班机位修改为 ${request.value ?? '空机位'}`,
  });
  const visibleQueuedKeys = useMemo(
    () => displayedKeys.filter(key => queuedKeys.has(key)),
    [displayedKeys, queuedKeys],
  );
  const submitting = process.isPending;
  const handleCommit = async () => {
    if (targetStand === null || visibleQueuedKeys.length === 0 || submitting) return;
    try { await process.saveMany(visibleQueuedKeys, targetStand); }
    catch { /* The process reports failure and preserves uncommitted queue entries. */ }
  };

  const targetLabel = targetStand === null ? '选择目标机位' : targetStand || '空机位';

  return (
    <PanelSection tone="plain">
      <ControlGroup className="justify-between">
        <span className="text-xs font-medium text-foreground">机位巡检修改</span>
        <IconActionButton
          size="icon-xs"
          label="退出机位巡检修改"
          onClick={() => standAssignActions.close()}
        >
          <X className="h-3.5 w-3.5" />
        </IconActionButton>
      </ControlGroup>

      <ControlGroup>
        <Popover
          open={pickerOpen}
          onOpenChange={nextOpen => {
            setPickerOpen(nextOpen);
            if (nextOpen) picker.reset();
          }}
        >
          <PopoverTrigger asChild>
            <Button variant="outline" size="xs" className="min-w-0 flex-1 justify-between font-normal">
              <span className="truncate">{targetLabel}</span>
            </Button>
          </PopoverTrigger>
          <PopoverContent align="start" className="w-60 space-y-2 ">
            <Input
              type="search"
              aria-label="搜索目标机位"
              placeholder="搜索机位"
              value={search}
              onChange={event => setSearch(event.target.value)}
            />
            <StandOptionList picker={picker} value={targetStand === null ? '__unset__' : targetStand || '__empty__'}
              restoreStand={null} onSelect={stand => {
                standAssignActions.setTargetStand(stand);
                if (stand) focusTargetStand(stand);
                setPickerOpen(false);
              }} />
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
          variant="outline"
          active={boxSelectActive}
          size="icon-xs"
          label="框选地图航班"
          aria-pressed={boxSelectActive}
          onClick={() => standAssignActions.setBoxSelectActive(!boxSelectActive)}
        >
          <BoxSelect className="h-3.5 w-3.5" />
        </IconActionButton>

        <IconActionButton
          variant="outline"
          active={viewLockedOnStand}
          size="icon-xs"
          label="锁定巡检视角"
          aria-pressed={viewLockedOnStand}
          onClick={() => standAssignActions.setViewLockedOnStand(!viewLockedOnStand)}
        >
          {viewLockedOnStand ? <Lock className="h-3.5 w-3.5" /> : <Unlock className="h-3.5 w-3.5" />}
        </IconActionButton>
      </ControlGroup>

      {scopedKeys !== null && (
        <div className="flex items-center justify-between gap-1">
          <Badge variant="secondary" className="gap-1 pr-1 text-[11px] font-normal tabular-nums">
            <span>框选 {displayedKeys.length} 架次</span>
            <IconActionButton
              variant="ghost"
              size="icon-xs"
              label="清除框选范围"
              className="h-3.5 w-3.5 [&_svg]:size-2.5"
              onClick={() => {
                standAssignActions.setScopedKeys(null);
                useFlightInspectionStore.getState().showAll();
              }}
            >
              <X />
            </IconActionButton>
          </Badge>
        </div>
      )}

      <ControlGroup className="justify-between">
        <ControlGroup>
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
            disabled={visibleQueuedKeys.length === 0}
            onClick={() => standAssignActions.clearQueued()}
          >
            清空
          </Button>
          <span className="text-[11px] text-muted-foreground tabular-nums">
            已标 {visibleQueuedKeys.length}
          </span>
        </ControlGroup>

        <Button
          variant="default"
          size="xs"
          disabled={targetStand === null || visibleQueuedKeys.length === 0 || submitting}
          onClick={() => void handleCommit()}
        >
          <Check className="h-3 w-3" />
          <span>{submitting ? '提交中…' : '提交'}</span>
        </Button>
      </ControlGroup>
    </PanelSection>
  );
}
