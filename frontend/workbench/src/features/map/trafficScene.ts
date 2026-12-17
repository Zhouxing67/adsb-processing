import { arrowBatch, circleBatch, pathBatch, textBatch, type SceneBatch } from './sceneBatch';
import type { SceneStyle } from './sceneStyle';
import type { RgbaColor } from '@/domain/palette';
import type {
  buildComparisonTrafficData,
  flightPresentation,
  routePresentation,
  buildTrafficHighlightData,
  ComparisonPathDatum,
  ComparisonPointDatum,
  DeckArrowDatum,
  DeckObservationDotDatum,
  DeckOriginDatum,
  DeckPathDatum,
} from './trafficLayerData';

function dashUnits(item: DeckPathDatum | ComparisonPathDatum): [number, number] {
  if (!item.dash) return [0, 0];
  return [item.dash[0] / item.width, item.dash[1] / item.width];
}

function buildArrowIconLayers(
  idPrefix: string,
  data: DeckArrowDatum[],
  sizePx: number,
  withHalo = true,
): SceneBatch[] {
  if (data.length === 0) return [];
  const layers: SceneBatch[] = [];
  if (withHalo) {
    layers.push(
      arrowBatch<DeckArrowDatum>({
        id: `${idPrefix}-halo`,
        data,
        getPosition: d => d.position,
        getAngle: d => d.angle,
        getColor: [255, 255, 255, 235],
        getSize: sizePx + 3.5,
        pickable: false,
      }),
    );
  }
  layers.push(
    arrowBatch<DeckArrowDatum>({
      id: idPrefix,
      data,
      getPosition: d => d.position,
      getAngle: d => d.angle,
      getColor: d => d.color,
      getSize: sizePx,
      pickable: false,
    }),
  );
  return layers;
}

export function splitTrajectories(data: DeckPathDatum[]) {
  return { dashedTraj: data.filter(d => d.dash), solidTraj: data.filter(d => !d.dash) };
}

export function buildTrafficScene(
  route: ReturnType<typeof routePresentation>,
  flight: ReturnType<typeof flightPresentation>,
  comparison: ReturnType<typeof buildComparisonTrafficData>,
  labelStyle: SceneStyle,
  highlight: ReturnType<typeof buildTrafficHighlightData> = { highlightData: [], highlightArrows: [], highlightPoints: [] },
  trajectories = splitTrajectories(flight.flightTrajData),
) {
  const { routeAllData, routeSolidData, routeDashedData, routeArrows, useRouteCorridor } = route;
  const { flightTrajData, flightPathData, flightDotData, flightOriginData, flightArrows, bundle } = flight;
  const { comparisonPaths, comparisonDots, comparisonOrigins } = comparison;
  const { highlightData, highlightPoints, highlightArrows } = highlight;
  const { dashedTraj, solidTraj } = trajectories;
  const result: SceneBatch[] = [];
  if (routeAllData.length > 0) {
    const dimRouteContext = useRouteCorridor && highlightData.length > 0;
    if (!useRouteCorridor) {
      result.push(
        pathBatch<DeckPathDatum>({
          id: 'traffic-routes-halo',
          data: routeAllData,
          getPath: d => d.path,
          getColor: d => [255, 255, 255, d.haloAlpha],
          getWidth: d => d.haloWidth,
          widthMinPixels: 3.5,
          widthMaxPixels: 10.5,
          pickable: false,
        }),
      );
    }
    if (routeSolidData.length > 0) {
      result.push(
        pathBatch<DeckPathDatum>({
          id: 'traffic-routes-solid',
          data: routeSolidData,
          opacity: dimRouteContext ? 0.28 : 1,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthMinPixels: 1.5,
          widthMaxPixels: useRouteCorridor ? 4 : 8,
          pickable: true,
        }),
      );
    }
    if (routeDashedData.length > 0) {
      result.push(
        pathBatch<DeckPathDatum>({
          id: 'traffic-routes-dashed-hit',
          hitOnly: true,
          data: routeDashedData,
          getPath: d => d.path,
          getColor: [0, 0, 0, 1],
          getWidth: d => Math.max(d.width + 4, 8),
          pickable: true,
        }),
        pathBatch<DeckPathDatum>({
          id: 'traffic-routes-dashed',
          data: routeDashedData,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          getDashUnits: dashUnits,
          widthMinPixels: 1.5,
          widthMaxPixels: 8,
          pickable: true,
        }),
      );
    }
  }

  result.push(
    ...buildArrowIconLayers(
      'traffic-route-arrows',
      routeArrows,
      useRouteCorridor ? 7.5 : 10,
      !useRouteCorridor,
    ),
  );

  if (flightPathData.length > 0) {
    const dimFlightContext = bundle && highlightData.length > 0;
    if (!bundle) {
      result.push(
        pathBatch<DeckPathDatum>({
          id: 'traffic-flight-paths-halo',
          data: flightPathData,
          getPath: d => d.path,
          getColor: d => [255, 255, 255, d.haloAlpha],
          getWidth: d => d.haloWidth,
          widthMinPixels: 4,
          widthMaxPixels: 11,
          pickable: false,
        }),
      );
    }
    result.push(
      pathBatch<DeckPathDatum>({
        id: 'traffic-flight-paths',
        data: flight.flightStrokes,
        opacity: dimFlightContext ? 0.28 : 1,
        getPath: d => d.path,
        getColor: d => d.color,
        getWidth: d => d.width,
        widthMinPixels: bundle ? 1 : 1.5,
        widthMaxPixels: bundle ? 4 : 8,
        pickable: true,
      }),
    );
  }

  if (flightTrajData.length > 0) {
    if (solidTraj.length > 0) {
      result.push(
        pathBatch<DeckPathDatum>({
          id: 'traffic-flight-trajectories-solid',
          data: solidTraj,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          widthMinPixels: 1.5,
          widthMaxPixels: 6,
          pickable: true,
        }),
      );
    }
    if (dashedTraj.length > 0) {
      result.push(
        pathBatch<DeckPathDatum>({
          id: 'traffic-flight-trajectories-dashed-hit',
          hitOnly: true,
          data: dashedTraj,
          getPath: d => d.path,
          getColor: [0, 0, 0, 1],
          getWidth: d => Math.max(d.width + 4, 8),
          pickable: true,
        }),
        pathBatch<DeckPathDatum>({
          id: 'traffic-flight-trajectories-dashed',
          data: dashedTraj,
          getPath: d => d.path,
          getColor: d => d.color,
          getWidth: d => d.width,
          getDashUnits: dashUnits,
          widthMinPixels: 1.5,
          widthMaxPixels: 6,
          pickable: true,
        }),
      );
    }
  }

  if (flightDotData.length > 0) {
    result.push(
      circleBatch<DeckObservationDotDatum>({
        id: 'traffic-flight-dots',
        data: flightDotData,
        getPosition: d => d.position,
        getFillColor: [255, 255, 255, 255],
        getLineColor: d => d.color,
        getRadius: d => d.radius,
        getLineWidth: 2,
        pickable: true,
      }),
    );
  }

  result.push(
    ...buildArrowIconLayers(
      'traffic-flight-arrows',
      flightArrows,
      20,
    ),
  );

  if (!bundle && flightPathData.length) {
    const start = flightPathData[0];
    const end = flightPathData[flightPathData.length - 1];
    result.push(
      circleBatch<DeckPathDatum & { position: [number, number] }>({
        id: 'traffic-match-endpoints',
        data: [{ ...start, position: start.path[0] }, { ...end, position: end.path[end.path.length - 1] }],
        getPosition: d => d.position,
        getFillColor: d => d.color, getRadius: 7,
        getLineColor: [255, 255, 255, 255], getLineWidth: 2.5, pickable: true,
      }),
      circleBatch<DeckPathDatum>({
        id: 'traffic-match-start', data: [start], getPosition: d => d.path[0],
        getFillColor: [255, 255, 255, 255], getRadius: 4,
        getLineColor: start.color, getLineWidth: 1, pickable: false,
      }),
    );
  }

  if (flightOriginData.length > 0) {
    result.push(
      circleBatch<DeckOriginDatum>({
        id: 'traffic-flight-origins',
        data: flightOriginData,
        getPosition: d => d.position,
        getFillColor: d => d.color,
        getRadius: 9.5,
        getLineColor: [255, 255, 255, 240],
        getLineWidth: 1.5,
        pickable: true,
      }),
      textBatch<DeckOriginDatum>({
        id: 'traffic-flight-origin-labels',
        data: flightOriginData,
        getPosition: d => d.position,
        getText: d => d.label,
        getColor: [255, 255, 255, 255],
        getSize: labelStyle.badgeSize,
        fontWeight: 700,
        fontFamily: labelStyle.uiFont,
        pickable: false,
      }),
    );
  }

  if (highlightData.length > 0) {
    result.push(
      pathBatch<DeckPathDatum>({
        id: 'traffic-highlight-halo',
        data: highlightData,
        getPath: d => d.path,
        getColor: [255, 255, 255, 245],
        getWidth: d => d.haloWidth,
        widthMinPixels: 6.5,
        widthMaxPixels: 13,
        pickable: false,
      }),
      pathBatch<DeckPathDatum>({
        id: 'traffic-highlight-path',
        data: highlightData,
        getPath: d => d.path,
        getColor: d => d.color,
        getWidth: d => d.width,
        widthMinPixels: 3.5,
        widthMaxPixels: 9.5,
        pickable: false,
      }),
    );
  }

  result.push(...buildArrowIconLayers('traffic-highlight-arrows', highlightArrows, 11.5));

  if (highlightPoints.length > 0) {
    result.push(
      circleBatch<{ position: [number, number]; color: RgbaColor }>({
        id: 'traffic-highlight-points',
        data: highlightPoints,
        getPosition: d => d.position,
        getFillColor: [255, 255, 255, 255],
        getLineColor: d => d.color,
        getRadius: 4,
        getLineWidth: 2,
        pickable: false,
      }),
    );
  }

  if (comparisonPaths.length > 0) {
    result.push(
      pathBatch<ComparisonPathDatum>({
        id: 'traffic-comparison-trajectories',
        data: comparisonPaths,
        getPath: d => d.path,
        getColor: d => d.color,
        getWidth: d => d.width,
        getDashUnits: dashUnits,
        pickable: true,
      }),
    );
  }
  if (comparisonDots.length > 0) {
    result.push(
      circleBatch<ComparisonPointDatum>({
        id: 'traffic-comparison-dots',
        data: comparisonDots,
        getPosition: d => d.position,
        getFillColor: [255, 255, 255, 245],
        getLineColor: d => d.color,
        getRadius: 3.5,
        getLineWidth: 1.5,
        pickable: true,
      }),
    );
  }
  if (comparisonOrigins.length > 0) {
    result.push(
      circleBatch<ComparisonPointDatum>({
        id: 'traffic-comparison-origins',
        data: comparisonOrigins,
        getPosition: d => d.position,
        getFillColor: d => d.color,
        getRadius: 9,
        getLineColor: [255, 255, 255, 240],
        getLineWidth: 1.5,
        pickable: true,
      }),
      textBatch<ComparisonPointDatum>({
        id: 'traffic-comparison-origin-labels',
        data: comparisonOrigins,
        getPosition: d => d.position,
        getText: d => d.label ?? '',
        getColor: [255, 255, 255, 255],
        getSize: labelStyle.badgeSize,
        fontWeight: 700,
        fontFamily: labelStyle.uiFont,
        pickable: true,
      }),
    );
  }

  return result;
}
