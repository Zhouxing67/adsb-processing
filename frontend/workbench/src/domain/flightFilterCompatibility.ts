/** Reject contradictory filters without silently changing the user's other choices. */
interface FlightFilterConstraints {
  status: string;
  failureType: string;
  routeId: string;
  routeLibraryStatus: string;
  conflictType: string;
  decodedOdType: string;
  releasedInferenceOnly?: boolean;
}

export function flightFilterConflict(filters: FlightFilterConstraints): string | null {
  const {
    status,
    failureType,
    routeId,
    routeLibraryStatus,
    conflictType,
    decodedOdType,
    releasedInferenceOnly,
  } = filters;
  if (failureType && status && status !== 'failed') return '失败类型只能与匹配失败组合';
  if ((routeLibraryStatus || routeId.trim()) && ((status && status !== 'success') || failureType)) {
    return '关联路径筛选只能与匹配成功组合';
  }
  if (releasedInferenceOnly && ((status && status !== 'success') || failureType)) {
    return '已发布推断候选筛选只能与匹配成功组合';
  }
  if (conflictType && status === 'unmatched') return '标签冲突不能与未匹配组合';
  if (decodedOdType && status === 'unmatched') return '轨迹解码不能与未匹配组合';
  return null;
}
