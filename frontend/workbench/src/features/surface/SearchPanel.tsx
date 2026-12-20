import { shortcutActions } from '@/domain/shortcuts';
import { isComposingKey } from '@/lib/keyboard';
import { surfaceBrowseActions, useSurfaceBrowseStore } from '@/state/map/useSurfaceBrowseStore';
import { IconActionButton } from '@/components/ui/workbench-shell';
import type { EdgeProperties, GeoFeature, LineGeometry, SelectedFeature } from '@/api/types';
import { useWorkbenchState } from '@/api/useWorkbenchQueries';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { getHotkeyManager, useHotkey } from '@tanstack/react-hotkeys';
import { Label } from '@/components/ui/label';
import { formatEdgeId, isNodeFeature, isParkingEdgeFeature, isSameEdge } from '@/domain/features';
import { cn } from '@/lib/utils';
import { showStatus } from '@/state/notifications/useStatusStore';
import { Crosshair, X } from '@phosphor-icons/react';
import { useLayoutEffect, useState } from 'react';

type EdgeFeature = GeoFeature<LineGeometry, EdgeProperties>;

interface SearchPanelProps {
  /** Shift right to avoid overlapping the left-side editing ToolDock. */
  avoidToolDock?: boolean;
}

export function SearchPanel({ avoidToolDock = false }: SearchPanelProps) {
  const searchOpen = useSurfaceBrowseStore(store => store.searchOpen);
  const selectedFeature = useSurfaceBrowseStore(store => store.selected);
  const workbenchState = useWorkbenchState();
  const [query, setQuery] = useState('');
  const [stand, setStand] = useState('');
  const [edgeU, setEdgeU] = useState('');
  const [edgeV, setEdgeV] = useState('');
  const [matchedEdges, setMatchedEdges] = useState<EdgeFeature[]>([]);

  useLayoutEffect(() => {
    if (searchOpen) return getHotkeyManager().activateScope('search', { exclusive: true });
  }, [searchOpen]);
  useHotkey(shortcutActions.back, () => surfaceBrowseActions.setPanel({ panel: 'searchOpen', value: false }),
    { scope: 'search', ignoreInputs: false });

  if (!searchOpen || !workbenchState) return null;

  const select = (feature: SelectedFeature | undefined, label: string) => {
    setMatchedEdges([]);
    if (feature) surfaceBrowseActions.selectFeature({ value: feature, focus: true });
    else showStatus(`未找到 ${label}`);
  };

  const selectEdgeMatches = (matches: EdgeFeature[], label: string) => {
    if (matches.length === 0) {
      setMatchedEdges([]);
      showStatus(`未找到 ${label}`);
      return;
    }
    const sorted = [...matches].sort((a, b) => a.properties.key - b.properties.key);
    surfaceBrowseActions.selectFeature({ value: sorted[0], focus: true });
    if (sorted.length > 1) {
      setMatchedEdges(sorted);
      showStatus(`找到 ${sorted.length} 条平行边（${label}）`);
    } else {
      setMatchedEdges([]);
    }
  };

  const search = () => {
    const needle = query.trim().toLocaleLowerCase();
    if (!needle) {
      showStatus('请输入节点 ID 或边 ID');
      return;
    }
    const nodeMatch =
      workbenchState.nodes.features.find(
        item => item.properties.id.toLocaleLowerCase() === needle,
      ) ??
      workbenchState.nodes.features.find(
        item => item.properties.id.toLocaleLowerCase().includes(needle),
      );
    if (nodeMatch) {
      select(nodeMatch, query.trim());
      return;
    }
    // Accept edge identifiers copied before keys were displayed in brackets.
    const edgeQuery = needle.replace(/\s+·\s+(\d+)$/, '[$1]');
    const exactEdgeMatches = workbenchState.edges.features.filter(
      item => formatEdgeId(item.properties.id).toLocaleLowerCase() === edgeQuery,
    );
    const edgeMatches = exactEdgeMatches.length
      ? exactEdgeMatches
      : workbenchState.edges.features.filter(
          item => formatEdgeId(item.properties.id).toLocaleLowerCase().includes(edgeQuery),
        );
    if (edgeMatches.length > 1) {
      // If all matched edges share the same endpoint pair, show them as a parallel-edge group
      const firstPair = [edgeMatches[0].properties.u, edgeMatches[0].properties.v].map(String).sort().join('|');
      const allParallel = edgeMatches.every(
        item => [item.properties.u, item.properties.v].map(String).sort().join('|') === firstPair,
      );
      if (allParallel) {
        selectEdgeMatches(edgeMatches, query.trim());
        return;
      }
    }
    select(edgeMatches[0], query.trim());
  };

  const searchStand = () => {
    const needle = stand.trim().toLocaleLowerCase();
    if (!needle) {
      showStatus('请输入机位编号');
      return;
    }
    select(
      workbenchState.edges.features.find(
        item => isParkingEdgeFeature(item) && String(item.properties.ref ?? '').toLocaleLowerCase() === needle,
      ),
      `机位 ${stand.trim()}`,
    );
  };

  const searchEdge = () => {
    const u = edgeU.trim();
    const v = edgeV.trim();
    if (!u || !v) {
      showStatus('请输入边的两个端点 ID');
      return;
    }
    const pair = [u, v].sort().join('|');
    const matches = workbenchState.edges.features.filter(
      item => [item.properties.u, item.properties.v].map(String).sort().join('|') === pair,
    );
    selectEdgeMatches(matches, `边 ${u}—${v}`);
  };

  const selectedEdge = selectedFeature && !isNodeFeature(selectedFeature) ? selectedFeature : null;

  return (
    <Card
      className={cn(
        'absolute top-[62px] z-[1050] max-h-[calc(100%-78px)] w-80 space-y-3 overflow-auto bg-background/95 p-4 shadow-lg backdrop-blur-xs',
        avoidToolDock ? 'left-[194px]' : 'left-3.5',
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="m-0 text-[15px] font-semibold text-foreground">搜索图要素</h2>
        <IconActionButton
          variant="ghost"
          size="icon-xs"
          label="关闭搜索面板"
          onClick={() => surfaceBrowseActions.setPanel({ panel: 'searchOpen', value: false })}
        >
          <X className="h-4 w-4" />
        </IconActionButton>
      </div>

      <Label className="grid gap-1.5 font-normal text-muted-foreground">
        <span>节点或边 ID</span>
        <div className="flex items-center gap-1.5">
          <Input
            value={query}
            onChange={event => setQuery(event.target.value)}
            onKeyDown={event => {
              if (isComposingKey(event.nativeEvent)) return;
              if (event.key === 'Enter') search();
            }}
            placeholder="节点 ID 或边 ID"
          />
          <Button variant="outline" size="default" className="w-[76px] shrink-0" onClick={search}>
            选中
          </Button>
        </div>
      </Label>

      <Label className="grid gap-1.5 font-normal text-muted-foreground">
        <span>机位编号</span>
        <div className="flex items-center gap-1.5">
          <Input
            value={stand}
            onChange={event => setStand(event.target.value)}
            onKeyDown={event => {
              if (isComposingKey(event.nativeEvent)) return;
              if (event.key === 'Enter') searchStand();
            }}
            placeholder="例如 A01"
          />
          <Button variant="outline" size="default" className="w-[76px] shrink-0" onClick={searchStand}>
            定位机位
          </Button>
        </div>
      </Label>

      <Label className="grid gap-1.5 font-normal text-muted-foreground">
        <span>边的两个端点</span>
        <div className="flex items-center gap-1.5">
          <Input
            value={edgeU}
            onChange={event => setEdgeU(event.target.value)}
            onKeyDown={event => {
              if (isComposingKey(event.nativeEvent)) return;
              if (event.key === 'Enter') searchEdge();
            }}
            placeholder="端点 A"
          />
          <span className="shrink-0 text-muted-foreground">—</span>
          <Input
            value={edgeV}
            onChange={event => setEdgeV(event.target.value)}
            onKeyDown={event => {
              if (isComposingKey(event.nativeEvent)) return;
              if (event.key === 'Enter') searchEdge();
            }}
            placeholder="端点 B"
          />
          <Button variant="outline" size="default" className="w-[76px] shrink-0" onClick={searchEdge}>
            选中边
          </Button>
        </div>
      </Label>

      {matchedEdges.length > 1 && (
        <div className="space-y-1.5 border-t border-border pt-3">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="font-semibold text-foreground">平行边匹配结果</span>
            <Badge variant="secondary" className="h-5 px-1.5 text-[11px] tabular-nums">
              {matchedEdges.length} 条
            </Badge>
          </div>
          <div className="max-h-40 space-y-1 overflow-auto">
            {matchedEdges.map(edge => {
              const edgeId = formatEdgeId(edge.properties.id);
              const active = Boolean(selectedEdge && isSameEdge(selectedEdge.properties, edge.properties));
              const lengthM = Math.round(edge.properties.geometry_length_m);
              const meta = [edge.properties.aeroway, edge.properties.ref].filter(Boolean).join(' ');
              return (
                <Button
                  key={edgeId}
                  variant={active ? 'secondary' : 'ghost'}
                  size="xs"
                  className={cn(
                    'h-auto w-full flex-col items-stretch gap-0.5 rounded-md border px-2 py-1.5 text-left font-normal',
                    active ? 'border-primary/50 bg-primary/5' : 'border-border/60 hover:border-primary/40',
                  )}
                  onClick={() => surfaceBrowseActions.selectFeature({ value: edge, focus: true })}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-medium text-foreground tabular-nums">
                      key = {edge.properties.key}
                    </span>
                    <span className="flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground tabular-nums">
                      {lengthM} m
                      <Crosshair className="h-3 w-3 opacity-60" />
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                    <span className="truncate">{meta || edgeId}</span>
                    {edge.properties.source_type && (
                      <span className="shrink-0 uppercase">{edge.properties.source_type}</span>
                    )}
                  </div>
                </Button>
              );
            })}
          </div>
        </div>
      )}
    </Card>
  );
}
