import type { WorkbenchState } from '@/api/types';
import { segmentScreenAngleDegrees } from '@/domain/geometry';
import { hexToRgba, ROUTING_COLORS } from '@/domain/palette';
import { edgeKey, type Mode, type Preview } from '../surface/routing';
import { arrowBatch, pathBatch, type SceneBatch } from './sceneBatch';

export interface RoutingOverlay { mode: Mode; keys: Set<string>; preview?: Preview }
type Pair = [number, number];
type Stroke = { path: Pair[]; color: string; disabled: boolean };

export function directionMarker(path: Pair[], forward: boolean, fraction = 0.5) {
  const lengths = path.slice(1).map(([x,y],i) => Math.hypot((x-path[i][0])*Math.cos(y*Math.PI/180),y-path[i][1]));
  let offset = lengths.reduce((a,b) => a+b,0)*fraction;
  for (const [i,len] of lengths.entries()) {
    if (len>0 && offset<=len) {
      const a=path[i], b=path[i+1], t=offset/len;
      const position: Pair = [a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t];
      return {position, angle:forward ? -segmentScreenAngleDegrees(a,b) : -segmentScreenAngleDegrees(b,a)};
    }
    offset-=len;
  }
}

export function routingScene(state: WorkbenchState, overlay?: RoutingOverlay): SceneBatch[] {
  if (!overlay) return [];
  const {mode,keys,preview} = overlay;
  const rules = new Map(preview?.edges.map(rule => [edgeKey(rule.edge),rule]));
  const selected: Pair[][]=[], lines: Stroke[]=[];
  const markers: Array<{position:Pair;angle:number;color:string}>=[];
  for (const feature of state.edges.features) {
    const id = feature.properties.id;
    const key = edgeKey(id);
    const path = feature.geometry.coordinates;
    if (keys.has(key)) selected.push(path);
    const rule = rules.get(key);
    if (mode==='physical' || !rule || rule.effective==='runway') continue;
    const starts = rule[mode];
    const disabled = !starts.length;
    const tone = rule.conflict ? 'conflict' : disabled ? 'disabled' : rule.effective;
    if (!(tone in ROUTING_COLORS)) continue;
    const color = ROUTING_COLORS[tone as keyof typeof ROUTING_COLORS];
    lines.push({path,color,disabled});
    if (starts.length===1) {
      const marker = directionMarker(path,starts[0]===id.u);
      if (marker) markers.push({...marker,color});
    } else if (starts.length===2 && (tone==='parking_position' || tone==='runway_crossing')) {
      for (const forward of [false,true]) {
        const marker = directionMarker(path,forward,forward ? 0.74 : 0.26);
        if (marker) markers.push({...marker,color});
      }
    }
  }
  return [
    pathBatch({id:'routing-selected',data:selected,pickable:false,getPath:p=>p,getWidth:9,getColor:hexToRgba(ROUTING_COLORS.selected,160)}),
    pathBatch({id:'routing-lines',data:lines,pickable:false,getPath:d=>d.path,getWidth:3,
      getColor:d=>hexToRgba(d.color),getDashUnits:d=>d.disabled?[2,2]:[1,0]}),
    arrowBatch({id:'routing-arrows',data:markers,pickable:false,getAngle:d=>d.angle,
      getColor:d=>hexToRgba(d.color),getSize:21,getPosition:d=>d.position}),
  ];
}
