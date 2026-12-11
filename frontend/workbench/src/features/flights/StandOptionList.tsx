import type { ReactNode } from 'react';
import type { useStandPicker } from './useStandPicker';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { standPreviewActions } from '@/state/flights/useStandPreviewStore';

interface StandOptionListProps {
  picker: ReturnType<typeof useStandPicker>;
  value: string;
  restoreStand: string | null;
  onSelect(stand: string): void;
  previewFor?(stand: string): string | null;
  children?: ReactNode;
}

export function StandOptionList({ picker, value, restoreStand, onSelect, previewFor = stand => stand || null, children }: StandOptionListProps) {
  const { stands, showRecommendations, recommendation } = picker;
  const recommendations = recommendation.isFetching || recommendation.isError ? undefined : recommendation.data;
  return (
    <ScrollArea className="h-44">
      <RadioGroup
        value={value}
        onValueChange={next => {
          const stand = next === '__empty__' ? '' : next;
          onSelect(stand);
          standPreviewActions.setPreviewStand(previewFor(stand));
        }}
        onMouseLeave={() => standPreviewActions.setPreviewStand(restoreStand || null)}
        className="gap-0.5 pr-2"
      >
        {children}
        {showRecommendations && !recommendations && (
          <small role="status" className="px-2 text-muted-foreground">
            {recommendation.error
              ? (recommendation.error instanceof Error && recommendation.error.message) || '推荐读取失败'
              : '正在查找推荐机位…'}
          </small>
        )}
        {showRecommendations && recommendations && (recommendations.high.length === 0 ? (
          <small role="status" className="px-2 text-muted-foreground">暂无推荐机位</small>
        ) : (
          <div className="space-y-1 py-1">
            <Badge variant="secondary">高置信度</Badge>
            {recommendations.high.map(candidate => (
              <Label key={candidate.stand}
                onMouseEnter={() => standPreviewActions.setPreviewStand(candidate.stand)}
                className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal hover:bg-accent">
                <RadioGroupItem value={candidate.stand} aria-label={candidate.stand} />
                <span>{candidate.stand}<small className="block text-muted-foreground">
                  {`停靠端 ${candidate.consecutive_points} 个点，最近 ${candidate.nearest_m.toFixed(1)} 米`}
                </small></span>
              </Label>
            ))}
          </div>
        ))}
        {!showRecommendations && stands.map(stand => (
          <Label key={stand || '__empty'}
            onMouseEnter={() => standPreviewActions.setPreviewStand(stand || null)}
            className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal text-foreground hover:bg-accent">
            <RadioGroupItem value={stand || '__empty__'} aria-label={stand || '空机位'} />
            <span>{stand || '空机位'}</span>
          </Label>
        ))}
      </RadioGroup>
    </ScrollArea>
  );
}
