import type { ReactNode } from 'react';
import type { useStandPicker } from './useStandPicker';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Separator } from '@/components/ui/separator';
import { standAssignActions } from '@/state/flights/useStandAssignStore';

interface StandOptionListProps {
  picker: ReturnType<typeof useStandPicker>;
  value: string;
  restoreStand: string | null;
  onSelect(stand: string): void;
  previewFor?(stand: string): string | null;
  children?: ReactNode;
}

export function StandOptionList({ picker, value, restoreStand, onSelect, previewFor = stand => stand || null, children }: StandOptionListProps) {
  const { stands, recommendations } = picker;
  return (
    <ScrollArea className="h-44">
      <RadioGroup
        value={value}
        onValueChange={next => {
          const stand = next === '__empty__' ? '' : next;
          onSelect(stand);
          standAssignActions.setPreviewStand(previewFor(stand));
        }}
        onMouseLeave={() => standAssignActions.setPreviewStand(restoreStand || null)}
        className="gap-0.5 pr-2"
      >
        {children}
        {recommendations.length > 0 && (
          <div className="space-y-1 py-1">
            <div className="px-2 text-xs font-medium text-muted-foreground">推荐机位</div>
            {recommendations.map(candidate => (
              <Label key={candidate.stand}
                onMouseEnter={() => standAssignActions.setPreviewStand(candidate.stand)}
                className="flex cursor-pointer items-start gap-2 rounded px-2 py-1 font-normal hover:bg-accent">
                <RadioGroupItem value={candidate.stand} aria-label={candidate.stand} className="mt-0.5" />
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5">
                    <span>{candidate.stand}</span>
                    <Badge variant="secondary" className="px-1.5 py-0 text-xs font-normal">
                      {candidate.kind === 'turnaround' ? '过站' : '轨迹'}
                    </Badge>
                  </span>
                  <small className="block text-muted-foreground">{candidate.detail}</small>
                </span>
              </Label>
            ))}
            {stands.length > 0 && <Separator className="my-1" />}
          </div>
        )}
        {stands.map(stand => (
          <Label key={stand || '__empty'}
            onMouseEnter={() => standAssignActions.setPreviewStand(stand || null)}
            className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 font-normal text-foreground hover:bg-accent">
            <RadioGroupItem value={stand || '__empty__'} aria-label={stand || '空机位'} />
            <span>{stand || '空机位'}</span>
          </Label>
        ))}
      </RadioGroup>
    </ScrollArea>
  );
}
