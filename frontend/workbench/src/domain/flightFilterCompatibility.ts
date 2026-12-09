/** Reject contradictory filters without silently changing the user's other choices. */
interface FlightFilterConstraints {
  status: string;
  failureType: string;
  routeId: string;
  rejectedRoutes: boolean;
  conflictType: string;
  odField: string;
  odState: string;
  stands: readonly string[];
  runways: readonly string[];
}

export function flightFilterConflict(filters: FlightFilterConstraints): string | null {
  const { status, failureType, routeId, rejectedRoutes, conflictType, odField, odState, stands, runways } = filters;
  if (failureType && status && status !== 'failed') return '失败类型只能与匹配失败组合';
  if ((rejectedRoutes || routeId.trim()) && ((status && status !== 'success') || failureType)) {
    return '关联路径筛选只能与匹配成功组合';
  }
  if (conflictType && status === 'unmatched') return '标签冲突不能与未匹配组合';
  if (['ready', 'pending', 'recheck', 'rejected'].includes(odState)
    && ((status && status !== 'success') || failureType)) {
    return '待补全候选只能与匹配成功组合';
  }
  if (odField && odState === 'accepted') return '已采纳补全的字段不再缺失，请取消缺失字段筛选';
  if (odField === 'stand' && stands.length && !stands.includes('')) return '缺机位不能同时指定非空机位';
  if (odField === 'runway' && runways.length && !runways.includes('')) return '缺跑道不能同时指定非空跑道';
  return null;
}
