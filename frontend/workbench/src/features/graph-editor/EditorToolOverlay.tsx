import { useGraphBusy } from '@/features/graph-editor/useGraphCommands';
import { useEditorStore } from '@/state/editor/useEditorStore';
import { PlusCircle, Selection as SquareDashedMousePointer } from '@phosphor-icons/react';
import { useEffect, useState } from 'react';

import type { EdgeIdentity, NodeId, StandCluster } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Toggle } from '@/components/ui/toggle';
import { formatClusterLabel } from '@/domain/features';
import type { Aeroway } from '@/domain/properties';
import { aerowayTypes } from '@/domain/properties';

interface EditorToolOverlayProps {
  collapseNodeIds: NodeId[];
  collapseBoxSelect: boolean;
  clusterEdges: EdgeIdentity[];
  standClusters: StandCluster[];
  clusterBoxSelect: boolean;
  selectionCount: number;
  drawPointCount: number;
  drawAddNodeMode: boolean;
  drawAeroway: Aeroway;
  drawRef: string;
  onDrawAddNodeModeChange(value: boolean): void;
  onDrawAerowayChange(value: Aeroway): void;
  onDrawRefChange(value: string): void;
  onCollapseBoxSelectChange(value: boolean): void;
  onPreviewCollapse(nodeIds: NodeId[]): Promise<void>;
  onClusterBoxSelectChange(value: boolean): void;
  onCreateCluster(name: string): Promise<boolean>;
  onAssignCluster(cId: number | null): Promise<boolean>;
  onUndoDrawPoint(): void;
  onFinishStubConnection(): Promise<void>;
  onReset(): void;
}

export function EditorToolOverlay({
  collapseNodeIds,
  collapseBoxSelect,
  clusterEdges,
  standClusters,
  clusterBoxSelect,
  selectionCount,
  drawPointCount,
  drawAddNodeMode,
  drawAeroway,
  drawRef,
  onDrawAddNodeModeChange,
  onDrawAerowayChange,
  onDrawRefChange,
  onCollapseBoxSelectChange,
  onPreviewCollapse,
  onClusterBoxSelectChange,
  onCreateCluster,
  onAssignCluster,
  onUndoDrawPoint,
  onFinishStubConnection,
  onReset,
}: EditorToolOverlayProps) {
  const editorTool = useEditorStore(store => store.tool);
  const graphBusy = useGraphBusy();
  const [newClusterName, setNewClusterName] = useState('');
  const [targetClusterId, setTargetClusterId] = useState('');

  const targetStillExists =
    targetClusterId !== '' && standClusters.some(cluster => String(cluster.c_id) === targetClusterId);
  const effectiveTargetClusterId = targetStillExists ? targetClusterId : '';

  useEffect(() => {
    if (targetClusterId !== '' && !targetStillExists) {
      setTargetClusterId('');
    }
  }, [targetClusterId, targetStillExists]);

  if (editorTool !== 'collapse' && editorTool !== 'draw' && editorTool !== 'cluster') return null;

  const handleCreateCluster = async () => {
    if (await onCreateCluster(newClusterName)) {
      setNewClusterName('');
    }
  };

  const handleAssignCluster = async () => {
    const parsed = Number(effectiveTargetClusterId);
    if (!Number.isInteger(parsed) || parsed < 1) return;
    await onAssignCluster(parsed);
  };

  return (
    <div className="pointer-events-none absolute left-[224px] top-3.5 z-[700] flex max-w-[calc(100%-240px)] flex-wrap items-start gap-2">
      {editorTool === 'collapse' && (
        <Card className="pointer-events-auto flex flex-wrap items-center gap-1.5 bg-background/95 p-1.5 shadow-sm">
          <Toggle
            variant="outline"
            size="default"
            pressed={collapseBoxSelect}
            aria-pressed={collapseBoxSelect}
            onClick={() => onCollapseBoxSelectChange(!collapseBoxSelect)}
            aria-label="框选节点"
            title="框选节点（Shift + 拖拽）"
          >
            <SquareDashedMousePointer className="h-3.5 w-3.5" />
            <span>框选节点</span>
          </Toggle>
          <Badge variant="secondary" className="h-7 px-2 text-xs tabular-nums">
            已选 {collapseNodeIds.length} 个节点
          </Badge>
          <Button
            variant="default"
            size="sm"
            disabled={collapseNodeIds.length < 2}
            onClick={() => void onPreviewCollapse(collapseNodeIds)}
          >
            预览简化（{collapseNodeIds.length}）
          </Button>
          <Button variant="ghost" size="sm" onClick={onReset}>
            清空选择
          </Button>
        </Card>
      )}
      {editorTool === 'cluster' && (
        <Card className="pointer-events-auto flex flex-wrap items-center gap-1.5 bg-background/95 p-1.5 shadow-sm">
          <Toggle
            variant="outline"
            size="default"
            pressed={clusterBoxSelect}
            aria-pressed={clusterBoxSelect}
            onClick={() => onClusterBoxSelectChange(!clusterBoxSelect)}
            aria-label="框选区域"
            title="框选机位（Shift + 拖拽）"
          >
            <SquareDashedMousePointer className="h-3.5 w-3.5" />
            <span>框选区域</span>
          </Toggle>
          <Badge variant="secondary" className="h-7 px-2 text-xs tabular-nums">
            已选 {clusterEdges.length} 条机位
          </Badge>
          <Input
            aria-label="新类别名称"
            placeholder="新类别名称（可选）"
            className="h-7 w-36 text-xs"
            value={newClusterName}
            onChange={event => setNewClusterName(event.target.value)}
          />
          <Button
            variant="default"
            size="sm"
            disabled={graphBusy || clusterEdges.length === 0}
            onClick={() => void handleCreateCluster()}
          >
            加入新类别
          </Button>
          {standClusters.length > 0 && (
            <>
              <Select value={effectiveTargetClusterId} onValueChange={setTargetClusterId}>
                <SelectTrigger aria-label="选择已有类别" className="h-7 w-[150px] text-xs">
                  <SelectValue placeholder="选择已有类别" />
                </SelectTrigger>
                <SelectContent>
                  {standClusters.map(cluster => (
                    <SelectItem key={cluster.c_id} value={String(cluster.c_id)}>
                      {formatClusterLabel(cluster)}（{cluster.stands.length}）
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Button
                variant="outline"
                size="sm"
                disabled={graphBusy || clusterEdges.length === 0 || !effectiveTargetClusterId}
                onClick={() => void handleAssignCluster()}
              >
                加入已有类别
              </Button>
            </>
          )}
          <Button
            variant="outline"
            size="sm"
            disabled={graphBusy || clusterEdges.length === 0}
            onClick={() => void onAssignCluster(null)}
          >
            移出类别
          </Button>
          <Button variant="ghost" size="sm" disabled={graphBusy || clusterEdges.length === 0} onClick={onReset}>
            清空
          </Button>
        </Card>
      )}
      {editorTool === 'draw' && (
        <Card className="pointer-events-auto flex flex-wrap items-center gap-1.5 bg-background/95 p-1.5 shadow-sm">
          {selectionCount === 0 && (
            <Toggle
              variant="outline"
              size="default"
              pressed={drawAddNodeMode}
              aria-pressed={drawAddNodeMode}
              onClick={() => onDrawAddNodeModeChange(!drawAddNodeMode)}
              aria-label="新建节点"
              title="点击地图空白处新建节点"
            >
              <PlusCircle className="h-3.5 w-3.5" />
              <span>新建节点</span>
            </Toggle>
          )}
          <Select value={drawAeroway} onValueChange={value => onDrawAerowayChange(value as Aeroway)}>
            <SelectTrigger aria-label="绘制边类型" className="h-7 w-[140px] text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {aerowayTypes.map(item => (
                <SelectItem key={item} value={item}>
                  {item}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Input
            aria-label="绘制边编号"
            placeholder="编号 ref"
            className="h-7 w-32 text-xs"
            value={drawRef}
            onChange={event => onDrawRefChange(event.target.value)}
          />
          {selectionCount > 0 && drawPointCount > 0 && (
            <Button
              variant="default"
              size="sm"
              disabled={graphBusy}
              onClick={() => void onFinishStubConnection()}
            >
              完成为断尾边
            </Button>
          )}
          {selectionCount > 0 && (
            <Button variant="outline" size="sm" disabled={drawPointCount === 0} onClick={onUndoDrawPoint}>
              撤销形状点
            </Button>
          )}
          {selectionCount > 0 && (
            <Button variant="ghost" size="sm" onClick={onReset}>
              取消
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
