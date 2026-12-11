import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { useGraphCommands } from '@/features/graph-editor/useGraphCommands';
import { ArrowUUpLeft as Undo2 } from '@phosphor-icons/react';
import { useState } from 'react';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';

export function GraphHeaderActions({ editing }: { editing: boolean }) {
  const state = useWorkbenchState();
  const { runGraphCommand } = useGraphCommands();
  const [finishOpen, setFinishOpen] = useState(false);
  const command = async (path: '/api/undo' | '/api/save' | '/api/finish') => { await runGraphCommand(path); };
  return <>
        {state?.capabilities.can_edit_graph && editing && (
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={!state.can_undo}
              onClick={() => void command('/api/undo')}
            >
              <Undo2 className="h-3.5 w-3.5" />
              撤销
            </Button>
            <Button variant="default" size="sm" onClick={() => void command('/api/save')}>
              保存
            </Button>
            {state.can_finish && (
              <Button variant="secondary" size="sm" onClick={() => setFinishOpen(true)}>
                完成
              </Button>
            )}
          </>
        )}
      <AlertDialog open={finishOpen} onOpenChange={setFinishOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>完成并保存机场图？</AlertDialogTitle>
            <AlertDialogDescription>确认后将保存当前修改并结束编辑会话。</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>取消</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setFinishOpen(false);
                void command('/api/finish');
              }}
            >
              确认完成
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
  </>;
}
