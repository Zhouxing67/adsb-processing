import { useMapLabelStyle } from '@/features/map/useMapLabelStyle';
import { collectStandLabels, partitionAirportGraph } from '@/features/map/graphLayers';
import { getMapLabelStyle } from '@/features/map/mapLabelStyle';
import { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { WebMercatorViewport } from '@deck.gl/core';
import { Button } from '@/components/ui/button';
import type { WorkbenchState } from '@/api/types';
import { useObservationLabelRenderer } from '@/features/map/useObservationLabelRenderer';
import { useStandLabelRenderer } from '@/features/map/useStandLabelLayer';
import type { NumberedObservationPick } from '@/features/map/deckViewport';
import '@/styles/index.css';

const state = { nodes: { features: [] }, edges: { features: [{ type: 'Feature', properties: { aeroway: 'parking_position', ref: 'GATE', u: 'a', v: 'b' },
  geometry: { type: 'LineString', coordinates: [[116.00035, 40.0004], [116.00045, 40.0004]] } }, { type: 'Feature', properties: { aeroway: 'parking_position', ref: 'TURN', u: 'c', v: 'd' }, geometry: { type: 'LineString', coordinates: [[115.9996, 40.0003], [115.9997, 40.0004]] } }] } } as unknown as WorkbenchState;
interface Drawn { text: string; x: number; y: number; font: string; color: string; background: string; box: number[]; angle: number }
function Harness() {
  const labelStyle = useMapLabelStyle();
  const [protect, setProtect] = useState(false);
  const [show, setShow] = useState(true);
  const [preview, setPreview] = useState(false);
  const [zoom, setZoom] = useState(17);
  const [pan, setPan] = useState(0);
  const [drawn, setDrawn] = useState<Drawn[]>([]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const points = useMemo<NumberedObservationPick[]>(() => {
    const ids = Array.from({ length: 80 }, (_, index) => index);
    if (preview) { ids.splice(ids.indexOf(70), 1); ids.unshift(70); }
    return ids.map((id, index) => ({ kind: 'observation', observationId: String(id), hoverId: `observation:test:${id}`,
      sequence: index + 1, tooltip: '', position: [116 + Math.max(0, id - 74) * 0.00003, 40] }));
  }, [preview]);
  const annotations = useObservationLabelRenderer(points, '70', null, show);
  const labels = useMemo(() => collectStandLabels(partitionAirportGraph(state).parkingEdges, state.nodes.features), []);
  const render = useStandLabelRenderer({ labels, annotations: (ctx, viewport, width, height, boxes) => {
    const frame = annotations(ctx, viewport, width, height, boxes);
    return protect ? { ...frame, protectedRects: [{ x: 0, y: 0, width, height }] } : frame;
  } });
  useEffect(() => {
    const ctx = canvas.current!.getContext('2d')!;
    const text = ctx.fillText.bind(ctx), rect = ctx.fillRect.bind(ctx);
    const calls: Drawn[] = [];
    let background = '', box: number[] = [];
    ctx.fillRect = (x, y, width, height) => { background = String(ctx.fillStyle); box = [x, y, width, height]; rect(x, y, width, height); };
    ctx.fillText = (value, x, y) => { calls.push({ text: value, x, y, font: ctx.font, color: String(ctx.fillStyle), background, box, angle: Math.atan2(ctx.getTransform().b, ctx.getTransform().a) * 180 / Math.PI }); text(value, x, y); };
    render(canvas.current, new WebMercatorViewport({ width: 640, height: 320, longitude: 116 + pan, latitude: 40, zoom }), 640, 320);
    ctx.fillText = text;
    ctx.fillRect = rect;
    setDrawn(calls);
  }, [labelStyle, render, points, show, zoom, pan, protect]);
  return <>
    <Button onClick={() => setProtect(value => !value)}>Protect stands</Button>
    <output data-testid="stand-angles">{JSON.stringify(collectStandLabels(partitionAirportGraph(state).parkingEdges, state.nodes.features).map(label => ({ text: label.ref, angle: label.angleDeg })))}</output>
    <Button onClick={() => setShow(value => !value)}>Numbers</Button>
    <Button onClick={() => setPreview(value => !value)}>Preview</Button>
    <Button onClick={() => setZoom(value => value + 0.1)}>Zoom</Button>
    <Button onClick={() => setPan(value => value + 0.00001)}>Pan</Button>
    <canvas ref={canvas} className="pointer-events-none" />
    <output data-testid="palette">{JSON.stringify({ selected: getMapLabelStyle().selectionColor, warning: getMapLabelStyle().warningColor })}</output>
    <output data-testid="drawn">{JSON.stringify(drawn)}</output>
  </>;
}
createRoot(document.getElementById('root')!).render(<Harness />);
