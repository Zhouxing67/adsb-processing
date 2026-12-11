import { surfaceBrowseActions } from '@/state/map/useSurfaceBrowseStore';
import { api } from '@/api/client';
import type { DeriveEndpointSpec, DeriveSourcePreview, SourceEdgeFeature } from '@/api/types';
import { useGraphCommands } from '@/features/graph-editor/useGraphCommands';
import { editorActions, useEditorStore } from '@/state/editor/useEditorStore';
import { showStatus } from '@/state/notifications/useStatusStore';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { SOURCE_EDGE_COLORS } from '@/domain/palette';
import type { MapPreviewLine } from '@/features/map/types';
import type { DerivePickMode } from './DeriveSourcePanel';
import { graphQueryKeys } from '@/api/graphQueryKeys';

export function useSourceEdgesLayer(
  revision: number | undefined,
  showSourceEdges: boolean,
  inspectedSourceId: string | null,
  clearInspectedSource: () => void,
  clearOverlaps: () => void,
) {
  const query = useQuery({
    queryKey: graphQueryKeys.sourceEdges(revision ?? 0),
    queryFn: ({ signal }) => api.sourceEdges(signal),
    enabled: revision !== undefined && showSourceEdges,
    placeholderData: keepPreviousData,
  });
  const sourceEdges = query.data?.source_edges ?? null;
  const inspectedSourceEdge = useMemo(
    () =>
      inspectedSourceId
        ? sourceEdges?.features.find(item => item.properties.source_id === inspectedSourceId) ?? null
        : null,
    [inspectedSourceId, sourceEdges],
  );
  useEffect(() => {
    if (!showSourceEdges) {
      clearInspectedSource();
      clearOverlaps();
    }
  }, [showSourceEdges, clearInspectedSource, clearOverlaps]);

  return { sourceEdges, inspectedSourceEdge };
}

export function useDeriveSourceController() {
  const editorTool = useEditorStore(store => store.tool);
  const { runGraphCommand, previewGraphCommand, cancelGraphPreview } = useGraphCommands();
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [inspectedSourceId, setInspectedSourceId] = useState<string | null>(null);
  const [startSpec, setStartSpec] = useState<DeriveEndpointSpec | null>(null);
  const [endSpec, setEndSpec] = useState<DeriveEndpointSpec | null>(null);
  const [pickMode, setPickMode] = useState<DerivePickMode>('source');
  const [preview, setPreview] = useState<DeriveSourcePreview | null>(null);
  const [overlapCandidates, setOverlapCandidates] = useState<SourceEdgeFeature[]>([]);

  const previewRequest = useRef(0);
  const clear = useCallback(() => {
    previewRequest.current += 1;
    cancelGraphPreview();
    setSourceId(null);
    setStartSpec(null);
    setEndSpec(null);
    setPickMode('source');
    setPreview(null);
    setOverlapCandidates([]);
  }, [cancelGraphPreview]);

  useEffect(() => {
    if (editorTool === 'derive') setInspectedSourceId(null);
  }, [editorTool]);

  useEffect(() => {
    // Invalidate synchronously, including tool changes batched into one React render.
    const unsubscribe = useEditorStore.subscribe((next, previous) => {
      if (next.tool !== previous.tool || next.graphConflictVersion !== previous.graphConflictVersion) clear();
    });
    return () => {
      unsubscribe();
      previewRequest.current += 1;
    };
  }, [clear]);

  const requestPreview = useCallback(
    async (
      nextSourceId: string,
      nextStart: DeriveEndpointSpec | null,
      nextEnd: DeriveEndpointSpec | null,
    ) => {
      if (useEditorStore.getState().tool !== 'derive') return null;
      const request = ++previewRequest.current;
      const result = await previewGraphCommand('/api/derive-source-preview', {
        source_id: nextSourceId,
        start: nextStart,
        end: nextEnd,
      });
      if (request !== previewRequest.current || useEditorStore.getState().tool !== 'derive') return null;
      if (result) {
        setSourceId(nextSourceId);
        setStartSpec(nextStart);
        setEndSpec(nextEnd);
        setPreview(result);
      }
      return result;
    },
    [previewGraphCommand],
  );

  const selectSourceEdge = useCallback(
    async (nextSourceId: string) => {
      setOverlapCandidates([]);
      const result = await requestPreview(nextSourceId, null, null);
      if (result) {
        setPickMode('start');
        showStatus(`已选中来源线 ${nextSourceId}。可确认整线，或在地图上设置起点和终点`);
      }
    },
    [requestPreview],
  );

  const pickPointOnSource = useCallback(
    async (longitude: number, latitude: number) => {
      if (!sourceId) return;
      if (pickMode === 'start') {
        const nextStart: DeriveEndpointSpec = { longitude, latitude, create_new_node: false };
        const result = await requestPreview(sourceId, nextStart, endSpec);
        if (result) {
          setPickMode('end');
          showStatus('已设置起点。请点击来源线设置终点，或直接确认');
        }
      } else if (pickMode === 'end') {
        const nextEnd: DeriveEndpointSpec = { longitude, latitude, create_new_node: false };
        const result = await requestPreview(sourceId, startSpec, nextEnd);
        if (result) {
          setPickMode('start');
          showStatus('已设置终点。请在右侧面板检查并确认构造');
        }
      }
    },
    [sourceId, pickMode, startSpec, endSpec, requestPreview],
  );

  const handleSourceEdgeClick = useCallback(
    (matches: SourceEdgeFeature[], clickPoint: [number, number]): boolean => {
      if (editorTool === 'derive') {
        if (
          sourceId &&
          (pickMode === 'start' || pickMode === 'end') &&
          matches.some(item => item.properties.source_id === sourceId)
        ) {
          void pickPointOnSource(clickPoint[0], clickPoint[1]);
          return true;
        }
        if (matches.length > 1) {
          setOverlapCandidates(matches);
          showStatus(`命中 ${matches.length} 条重叠来源线，请选择一条`);
          return true;
        }
        if (matches.length === 1) {
          void selectSourceEdge(matches[0].properties.source_id);
          return true;
        }
        return false;
      }
      if (editorTool === 'inspect') {
        if (matches.length > 1) {
          setOverlapCandidates(matches);
          showStatus(`命中 ${matches.length} 条重叠来源线，请选择一条查看`);
          return true;
        }
        if (matches.length === 1) {
          surfaceBrowseActions.selectFeature({ value: null });
          setInspectedSourceId(matches[0].properties.source_id);
          setOverlapCandidates([]);
          showStatus(`已选中原始来源线 ${matches[0].properties.source_id}`);
          return true;
        }
      }
      return false;
    },
    [editorTool, sourceId, pickMode, pickPointOnSource, selectSourceEdge],
  );

  const selectOverlapCandidate = useCallback(
    (feature: SourceEdgeFeature) => {
      setOverlapCandidates([]);
      if (editorTool === 'derive') {
        void selectSourceEdge(feature.properties.source_id);
      } else {
        surfaceBrowseActions.selectFeature({ value: null });
        setInspectedSourceId(feature.properties.source_id);
        showStatus(`已选中原始来源线 ${feature.properties.source_id}`);
      }
    },
    [editorTool, selectSourceEdge],
  );

  const startDeriveFromInspected = useCallback(
    (nextSourceId: string) => {
      setInspectedSourceId(null);
      editorActions.setTool('derive');
      void selectSourceEdge(nextSourceId);
    },
    [selectSourceEdge],
  );

  const handleMapClick = useCallback(
    (longitude: number, latitude: number): boolean => {
      if (editorTool !== 'derive' || !sourceId) return false;
      if (pickMode === 'start' || pickMode === 'end') {
        void pickPointOnSource(longitude, latitude);
        return true;
      }
      return false;
    },
    [editorTool, sourceId, pickMode, pickPointOnSource],
  );

  const updateEndpoint = useCallback(
    (which: 'start' | 'end', spec: DeriveEndpointSpec) => {
      if (!sourceId) return;
      if (which === 'start') {
        void requestPreview(sourceId, spec, endSpec);
      } else {
        void requestPreview(sourceId, startSpec, spec);
      }
    },
    [sourceId, startSpec, endSpec, requestPreview],
  );

  const useWholeLine = useCallback(() => {
    if (!sourceId) return;
    void requestPreview(sourceId, null, null);
  }, [sourceId, requestPreview]);

  const applyInterval = useCallback(
    (lo: number, hi: number) => {
      if (!sourceId) return;
      void requestPreview(
        sourceId,
        { station_m: lo, create_new_node: false },
        { station_m: hi, create_new_node: false },
      );
    },
    [sourceId, requestPreview],
  );

  const confirm = useCallback(async () => {
    if (useEditorStore.getState().tool !== 'derive' || !sourceId || !preview?.can_submit) return;
    const result = await runGraphCommand('/api/derive-source-confirm', {
      source_id: sourceId,
      start: startSpec,
      end: endSpec,
      expected_revision: preview.revision,
    });
    if (result !== null) {
      clear();
    }
  }, [sourceId, preview, startSpec, endSpec, runGraphCommand, clear]);

  const previewOverlays = useMemo<MapPreviewLine[]>(() => {
    if (!preview) return [];
    const overlays: MapPreviewLine[] = [];

    for (const geom of preview.coverage.all_covered_geometries) {
      overlays.push({
        geometry: geom,
        color: SOURCE_EDGE_COLORS.covered,
        dashed: true,
      });
    }

    if (preview.coverage.status === 'uncovered' && preview.preview_geometry) {
      overlays.push({
        geometry: preview.preview_geometry,
        color: SOURCE_EDGE_COLORS.preview,
        emphasis: true,
      });
    } else {
      for (const geom of preview.coverage.missing_geometries) {
        overlays.push({
          geometry: geom,
          color: SOURCE_EDGE_COLORS.missing,
          emphasis: true,
        });
      }
      for (const geom of preview.coverage.covered_geometries) {
        overlays.push({
          geometry: geom,
          color: SOURCE_EDGE_COLORS.endpointCreate,
          emphasis: true,
          dashed: true,
        });
      }
    }

    const endpointColor = (action: 'reuse_node' | 'create_node' | 'split_edge') =>
      action === 'reuse_node'
        ? SOURCE_EDGE_COLORS.endpointReuse
        : action === 'split_edge'
          ? SOURCE_EDGE_COLORS.endpointSplit
          : SOURCE_EDGE_COLORS.endpointCreate;

    overlays.push({
      geometry: { type: 'Point', coordinates: preview.start.active_position },
      color: endpointColor(preview.start.action),
      emphasis: true,
    });
    overlays.push({
      geometry: { type: 'Point', coordinates: preview.end.active_position },
      color: endpointColor(preview.end.action),
      emphasis: true,
    });

    return overlays;
  }, [preview]);

  return {
    sourceId,
    inspectedSourceId,
    activeSourceId: sourceId ?? inspectedSourceId,
    clearInspectedSource: useCallback(() => setInspectedSourceId(null), []),
    preview,
    pickMode,
    setPickMode,
    overlapCandidates,
    setOverlapCandidates,
    clearOverlaps: useCallback(() => setOverlapCandidates([]), []),
    selectOverlapCandidate,
    startDeriveFromInspected,
    previewOverlays,
    selectSourceEdge,
    handleSourceEdgeClick,
    handleMapClick,
    updateEndpoint,
    useWholeLine,
    applyInterval,
    confirm,
    cancel: clear,
  };
}
