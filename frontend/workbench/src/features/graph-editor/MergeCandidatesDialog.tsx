import { Crosshair, X } from 'lucide-react';
import type { NodeId } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { ScrollArea } from '@/components/ui/scroll-area';
import type { GraphDialogState } from './types';

type MergeCandidatesDialogState = Extract<GraphDialogState, { kind: 'merge-candidates' }>;

interface MergeCandidatesDialogProps {
  dialog: MergeCandidatesDialogState;
  onClose(): void;
  onMergeCandidate(nodeIds: NodeId[], revision: number): Promise<void>;
  onFocusNodes?(nodeIds: NodeId[]): void;
}

export function MergeCandidatesDialog({
  dialog,
  onClose,
  onMergeCandidate,
  onFocusNodes,
}: MergeCandidatesDialogProps) {
  return (
    <aside className="details relative flex h-full w-full flex-col bg-background">
      <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-border px-5">
        <div>
          <h2 className="m-0 text-[15px] leading-tight font-semibold text-foreground">疑似重复图节点</h2>
          <p className="mt-0.5 text-[11px] leading-tight text-muted-foreground">候选距离 ≤ 0.5 m</p>
        </div>
        <Button variant="ghost" size="icon-xs" aria-label="关闭" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>
      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-2.5 p-4">
          {dialog.preview.candidates.map((candidate, index) => (
            <Card key={index} className="space-y-2 bg-muted/40 p-3 text-xs shadow-none">
              <strong className="block font-medium text-foreground tabular-nums">
                候选 {index + 1} · 最大距离 {candidate.max_distance_m.toFixed(3)} m
              </strong>
              <p className="m-0 break-words text-muted-foreground">
                {candidate.nodes.map(node => node.node_id).join('、')}
              </p>
              <div className="flex items-center gap-1.5">
                <Button
                  variant="default"
                  size="sm"
                  onClick={() => void onMergeCandidate(candidate.node_ids, dialog.preview.revision)}
                >
                  检查并合并
                </Button>
                {onFocusNodes && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => onFocusNodes(candidate.node_ids)}
                  >
                    <Crosshair className="h-3.5 w-3.5" />
                    定位
                  </Button>
                )}
              </div>
            </Card>
          ))}
        </div>
      </ScrollArea>
    </aside>
  );
}
