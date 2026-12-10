import { useFlightInspectionStore } from '@/state/flights/useFlightInspectionStore';
import { shortcutHint } from '@/domain/shortcuts';
import { api } from '@/api/client';
import { useFlightFieldUpdateProcess } from './useFlightFieldUpdateProcess';
import { standFieldUpdate } from './flightFieldUpdates';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { IconActionButton, PopoverFooter } from '@/components/ui/workbench-shell';
import { standPreviewActions } from '@/state/flights/useStandPreviewStore';
import { PencilSimple as Pencil } from '@phosphor-icons/react';
import { useEffect, useMemo, useState } from 'react';

interface RailFlightStandPopoverProps {
  defaultOpen?: boolean;
  onOpenChange?(open: boolean): void;
  captureRetained?(key: string): () => void;
  flightKey: string;
  label: string;
  standOptions: string[];
}

export function RailFlightStandPopover({
  defaultOpen = false, onOpenChange,
  flightKey,
  captureRetained,
  label,
  standOptions,
}: RailFlightStandPopoverProps) {
  const inspecting = useFlightInspectionStore(store => store.active);
  const [open, setOpen] = useState(defaultOpen);
  /** null = not yet chosen; '' = empty stand; non-empty = stand ref */
  const [value, setValue] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [showRecommendations, setShowRecommendations] = useState(false);
  const [recommendations, setRecommendations] = useState<Awaited<ReturnType<typeof api.recommendStands>> | null>(null);
  const [recommendationError, setRecommendationError] = useState('');
  const process = useFlightFieldUpdateProcess(standFieldUpdate, {
    prepare: () => captureRetained?.(flightKey),
    successMessage: (_result, request) => `已将 ${label} 机位修改为 ${request.value ?? '空机位'}`,
  });
  const saving = process.isPending;

  useEffect(() => {
    if (!open) return;
    standPreviewActions.setPreviewStand(value || null);
    return () => standPreviewActions.setPreviewStand(null);
  }, [open, value]);

  useEffect(() => {
    if (!open || !showRecommendations) return;
    const controller = new AbortController();
    setRecommendations(null);
    setRecommendationError('');
    api
      .recommendStands(flightKey, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) setRecommendations(result);
      })
      .catch(failure => {
        if (!controller.signal.aborted) {
          setRecommendationError(failure instanceof Error ? failure.message : '推荐读取失败');
        }
      });
    return () => controller.abort();
  }, [flightKey, open, showRecommendations]);

  const editableStands = useMemo(() => {
    const query = search.trim().toLowerCase();
    const candidates = ['', ...standOptions];
    if (!query) return candidates;
    return candidates.filter(stand => (stand || '空机位').toLowerCase().includes(query));
  }, [search, standOptions]);

  const handleSave = async () => {
    if (value === null || saving) return;
    try {
      await process.saveOne(flightKey, value);
      setOpen(false);
      onOpenChange?.(false);
    } catch {
      // The process reports failure; retain this draft for retry.
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={nextOpen => {
        setOpen(nextOpen);
        onOpenChange?.(nextOpen);
        if (nextOpen) {
          setShowRecommendations(false);
          setValue(null);
          setSearch('');
        }
      }}
    >
      <PopoverTrigger asChild>
        <IconActionButton
          size="icon-xs"
          reveal="rail"
          className="h-5 w-5 [&_svg]:size-3"
          label={`修改 ${label} 机位`}
          tooltip={inspecting ? shortcutHint('stand') : '修改机位'}
        >
          <Pencil />
        </IconActionButton>
      </PopoverTrigger>
      {open && (
        <PopoverContent
          side="right"
          align="start"
          role="dialog"
          aria-label={`编辑 ${label} 机位`}
          className="w-64 space-y-2.5 p-3"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">修改机位</span>
            <Button variant="outline" size="xs" onClick={() => setShowRecommendations(prev => !prev)}>
              {showRecommendations ? '返回机位搜索' : '推荐机位'}
            </Button>
          </div>
          {!showRecommendations && (
            <Input
              type="search"
              aria-label="搜索可选机位"
              placeholder="搜索机位"
              value={search}
              onChange={event => setSearch(event.target.value)}
            />
          )}
          <ScrollArea className="h-44">
            <RadioGroup
              value={value === null ? '__unset__' : value || '__empty__'}
              onValueChange={next => {
                const resolved = next === '__empty__' ? '' : next;
                setValue(resolved);
                standPreviewActions.setPreviewStand(resolved || null);
              }}
              onMouseLeave={() => standPreviewActions.setPreviewStand(value || null)}
              className="gap-0.5 pr-2"
            >
              {showRecommendations && !recommendations && (
                <small role="status" className="px-2 text-muted-foreground">
                  {recommendationError || '正在查找推荐机位…'}
                </small>
              )}
              {showRecommendations && recommendations && (
                recommendations.high.length === 0 ? (
                  <small role="status" className="px-2 text-muted-foreground">
                    暂无推荐机位
                  </small>
                ) : (
                  <div className="space-y-1 py-1">
                    <Badge variant="secondary">高置信度</Badge>
                    {recommendations.high.map(candidate => (
                      <Label
                        key={candidate.stand}
                        onMouseEnter={() => standPreviewActions.setPreviewStand(candidate.stand)}
                        className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal hover:bg-accent"
                      >
                        <RadioGroupItem value={candidate.stand} aria-label={candidate.stand} />
                        <span>
                          {candidate.stand}
                          <small className="block text-muted-foreground">
                            {`停靠端 ${candidate.consecutive_points} 个点，最近 ${candidate.nearest_m.toFixed(1)} 米`}
                          </small>
                        </span>
                      </Label>
                    ))}
                  </div>
                )
              )}
              {!showRecommendations &&
                editableStands.map(stand => {
                  const standLabel = stand || '空机位';
                  return (
                    <Label
                      key={stand || '__empty'}
                      onMouseEnter={() => standPreviewActions.setPreviewStand(stand || null)}
                      className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal text-foreground hover:bg-accent"
                    >
                      <RadioGroupItem value={stand || '__empty__'} aria-label={standLabel} />
                      <span>{standLabel}</span>
                    </Label>
                  );
                })}
            </RadioGroup>
          </ScrollArea>
          <PopoverFooter>
            <Button variant="ghost" size="sm" onClick={() => { setOpen(false); onOpenChange?.(false); }}>
              取消
            </Button>
            <Button variant="default" size="sm" disabled={value === null || saving} onClick={() => void handleSave()}>
              保存
            </Button>
          </PopoverFooter>
        </PopoverContent>
      )}
    </Popover>
  );
}
