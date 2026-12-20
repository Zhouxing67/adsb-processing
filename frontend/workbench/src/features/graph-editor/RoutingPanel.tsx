import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/api/client';
import type { SelectedFeature, WorkbenchState } from '@/api/types';
import { workbenchQueryKeys } from '@/api/workbenchQueries';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Spinner } from '@/components/ui/spinner';
import { Button } from '@/components/ui/button';
import { InspectorPanel } from '@/components/ui/inspector-panel';
import { SegmentedFilter, SegmentedFilterItem } from '@/components/ui/control-layout';
import { formatEdgeId, isNodeFeature } from '@/domain/features';
import { ROUTING_COLORS } from '@/domain/palette';
import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { editorActions } from '@/state/editor/useEditorStore';
import { useGraphCommands, useGraphBusy } from './useGraphCommands';
import { RoleSelect } from '../surface/RoleSelect';
import { continuous, edgeKey, issueNames, roleNames, savedRole, type Edge, type Mode, type Choice } from '../surface/routing';

type Draft = { revision?: number; active: boolean; edges: Edge[]; role?: Choice };

export function useRoutingEditor(state: WorkbenchState | undefined | null, active: boolean) {
  const revision = state?.revision;
  const [draft, set] = useState<Draft>({ revision, active, edges: [] });
  const [mode, setMode] = useState<Mode>('arrival');
  if (revision !== draft.revision || active !== draft.active) set({ revision, active, edges: [] });
  const { edges, role } = draft;
  const keys = useMemo(() => new Set(edges.map(e => edgeKey(e.properties.id))), [edges]);
  const body = {
    expected_revision: revision ?? 0,
    edges: role ? edges.map(e => e.properties.id) : [],
    role: role && role !== 'auto' ? role : null,
  };
  const query = useQuery({
    queryKey: workbenchQueryKeys.routing(body),
    queryFn: ({signal}) => api.graphCommand('/api/graph/routing-preview', body, signal),
    enabled: active && revision !== undefined, retry: false, staleTime: Infinity, gcTime: 30000,
  });
  const preview = query.data?.revision === revision ? query.data : undefined;
  const overlay = useMemo(() => active ? { mode, keys, preview } : undefined, [active,mode,keys,preview]);
  const pick = (feature: SelectedFeature) => {
    if (isNodeFeature(feature) || feature.properties.aeroway !== 'taxiway') return;
    const key = edgeKey(feature.properties.id);
    const next = keys.has(key) ? edges.filter(e => edgeKey(e.properties.id) !== key) : [...edges,feature];
    set({ active, revision, edges: next, role: next.length ? role : undefined });
  };
  return { overlay, pick, preview, mode, setMode, draft, set, body, error: query.error, loading: query.isFetching };
}
export type RoutingEditor = ReturnType<typeof useRoutingEditor>;

export function RoutingPanel({ editor, state }: { editor: RoutingEditor; state: WorkbenchState }) {
  const { preview, mode, setMode, draft, set, body, pick, error, loading } = editor;
  const { edges, role } = draft;
  const { runGraphCommand } = useGraphCommands();
  const busy = useGraphBusy();
  const roles = new Set(edges.map(savedRole));
  const current = roles.size > 1 ? 'mixed' : edges.length ? savedRole(edges[0]) : 'auto';
  const lookup = new Map(state.edges.features.map(e => [edgeKey(e.properties.id),e]));
  const policies = new Map(preview?.edges.map(r => [edgeKey(r.edge),r]));
  const clear = () => set({ ...draft, edges: [], role: undefined });
  const apply = async () => {
    if (await runGraphCommand('/api/graph/edge-roles',body)) clear();
  };
  return <InspectorPanel title="运行图" closeLabel="退出运行图" onClose={() => editorActions.setTool('inspect')}>
      <div className="grid min-w-0 grid-cols-1 gap-4 p-4 text-sm">
        <SegmentedFilter>
          {(['physical','arrival','departure'] as const).map((m,i) =>
            <SegmentedFilterItem key={m} pressed={mode===m} onClick={() => setMode(m)}>{['物理图','进港图','离港图'][i]}</SegmentedFilterItem>)}
        </SegmentedFilter>
        {mode !== 'physical' && <div className="grid grid-cols-2 gap-2 text-xs">
          {Object.entries(ROUTING_COLORS).map(([k,color]) => <span key={k} className="flex items-center gap-2">
            <span aria-hidden style={{backgroundColor:color}} className="h-2 w-3 rounded-sm" />
            {({ ...roleNames, disabled:'禁用', conflict:'冲突', parking_position:'机位', selected:'已选' } as Record<string,string>)[k]}
          </span>)}
        </div>}
        {mode !== 'physical' && <p className="text-xs text-muted-foreground">双箭头机位可从两端进出，不可穿行。</p>}
        <div aria-live="polite" className="text-xs text-muted-foreground">
          {error ? <Alert variant="destructive"><AlertDescription>{error.message}</AlertDescription></Alert>
            : loading ? <span className="flex items-center gap-2"><Spinner />正在计算运行图…</span>
            : preview && mode !== 'physical'
              ? preview.edges.reduce((n, r) => n + r[mode].length, 0) + ' 个有向状态' : '物理路网'}
        </div>
        <div className="flex items-center justify-between">
          <h3>已选 {edges.length} 条滑行道</h3>
          <Button size="sm" variant="ghost" disabled={!edges.length} onClick={clear}>清空</Button>
        </div>
        {!edges.length && <p className="text-xs text-muted-foreground">点选滑行道，再次点选可移除。</p>}
        <Button size="sm" variant="outline" disabled={!edges.length} onClick={() => set({...draft,edges:continuous(state.edges.features,edges)})}>选择连续段</Button>
        <RoleSelect value={role ?? current} disabled={!edges.length} onChange={value => set({...draft,role:value})}/>
        {(role ?? current) === 'runway_crossing' && <p className="text-xs text-muted-foreground">选中同一跑道交点两侧的滑行道。仅供双向穿越，不作起降出入口。</p>}
        {role && role !== current && <p className="text-xs text-muted-foreground">标注预览，尚未应用。</p>}
        <Button disabled={busy || !preview || !role || role===current || !edges.length} onClick={() => void apply()}>应用标注</Button>
        {!!preview?.issues.length && <div className="grid gap-1">
          <h3>待复核 {preview.issues.length}</h3>
          {preview.issues.map((issue,i) => <div key={i} className="grid gap-1">
            <div className="flex flex-wrap gap-2">
              <span>{issue.blocking ? '冲突' : '提示'}</span>
              <span>{issueNames[issue.code] ?? issue.code}</span>
            </div>
            {issue.edges.map(id => {
              const feature = lookup.get(edgeKey(id));
              return feature && <Button key={edgeKey(id)} size="sm" variant="outline" onClick={() => surfaceBrowseActions.focusFeature(feature)}>{formatEdgeId(id)}</Button>;
            })}
          </div>)}
        </div>}
        {edges.map(edge => {
          const id = edge.properties.id;
          const r = policies.get(edgeKey(id));
          return <div className="grid gap-1 border-t pt-2" key={edgeKey(id)}>
            <div className="flex flex-wrap justify-between">
              <Button variant="ghost" size="sm" onClick={() => surfaceBrowseActions.focusFeature(edge)}>{formatEdgeId(id)}</Button>
              <Button variant="ghost" size="sm" onClick={() => pick(edge)}>移除</Button>
            </div>
            {r && <span className="text-xs text-muted-foreground">{r.source==='manual'?'人工':'推导'} · {roleNames[r.effective as Choice] ?? r.effective}
              {mode !== 'physical' && (r[mode].length===2?' · 双向':!r[mode].length?' · 禁用':' · 单向')}</span>}
          </div>;
        })}
      </div>
  </InspectorPanel>;
}
