import type { EdgeIdentity, WorkbenchState } from '@/api/types';
import type { GraphPostResponse } from '@/api/client';

export type Preview = GraphPostResponse<'/api/graph/routing-preview'>;
export type Rule = Preview['edges'][number];
export type Role = NonNullable<Rule['role']>;
export type Edge = WorkbenchState['edges']['features'][number];
export type Mode = 'physical' | 'arrival' | 'departure';
export type Choice = Role | 'auto';
export const roleNames = {
  auto: '自动判断', normal: '普通滑行道', runway_connector: '跑道连接道',
  rapid_exit: '快速脱离道', runway_entry: '专用跑道入口', runway_crossing: '跑道穿越道',
} satisfies Record<Choice, string>;
export const issueNames: Record<string, string> = {
  incomplete_crossing: '缺少跑道另一侧穿越边', ambiguous_crossing: '穿越道配对不唯一',
  orphan_crossing: '穿越道未连接跑道', same_side_crossing: '穿越边未分处跑道两侧',
  normal_at_runway: '接口标为普通滑行道', ambiguous_stand: '机位端不明确',
  orphan_connector: '未连接跑道', connector_cycle: '连接道成环', multiple_roots: '多个接口争用',
  disconnected_role: '上下游用途不通', runway_to_runway: '直接连接两条跑道',
  unlinked_crossing: '几何相交但未连接', unmarked_gap: '上游缺少标注',
};
export function edgeKey({ u, v, key }: EdgeIdentity) {
  return (u < v ? u + '/' + v : v + '/' + u) + '/' + key;
}
export function savedRole(edge: Edge): Choice {
  return (edge.properties.editable_attributes.role as Role | undefined) ?? 'auto';
}
export function continuous(edges: Edge[], seeds: Edge[]): Edge[] {
  const incident = new Map<string, Edge[]>();
  for (const edge of edges) {
    const { u, v } = edge.properties.id;
    for (const n of [u,v]) {
      const list = incident.get(n) ?? [];
      list.push(edge);
      incident.set(n,list);
    }
  }
  const seen = new Set(seeds);
  for (const edge of seen) {
    const { u, v } = edge.properties.id;
    for (const node of [u,v]) {
      const list = incident.get(node) ?? [];
      if (list.length !== 2) continue;
      const next = list.find(e => e !== edge);
      if (next?.properties.aeroway === 'taxiway' && savedRole(next) === savedRole(edge)) seen.add(next);
    }
  }
  return [...seen];
}
