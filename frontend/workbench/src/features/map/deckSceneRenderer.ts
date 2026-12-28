import type { Layer } from '@deck.gl/core';
import type { PathStyleExtensionProps } from '@deck.gl/extensions';
import { PathStyleExtension } from '@deck.gl/extensions';
import { IconLayer, PathLayer, PolygonLayer, ScatterplotLayer, TextLayer } from '@deck.gl/layers';
import { ARROW_PATH, type PathBatch, type SceneBatch, type SceneRenderer } from './sceneBatch';

const DASH_EXTENSION = new PathStyleExtension({ dash: true });

const ARROW_ICON_URL = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">' +
    `<path d="${ARROW_PATH}" fill="#ffffff"/>` +
  '</svg>',
)}`;

const ARROW_ICON_MAPPING = {
  arrow: { x: 0, y: 0, width: 24, height: 24, anchorX: 12, anchorY: 12, mask: true },
};

const renderer: SceneRenderer<Layer> = {
  path<T>({ getDashUnits, hitOnly, ...props }: PathBatch<T>) {
    return new PathLayer<T, PathStyleExtensionProps<T>>({
      ...props, pickable: hitOnly || props.pickable, widthUnits: 'pixels', capRounded: true, jointRounded: true,
      ...(getDashUnits && { getDashArray: getDashUnits, dashJustified: true, extensions: [DASH_EXTENSION] }),
    });
  },
  polygon: props => new PolygonLayer({
    ...props, filled: true, stroked: Boolean(props.getLineColor), lineWidthUnits: 'pixels',
  }),
  circle: props => new ScatterplotLayer({
    ...props, radiusUnits: 'pixels', stroked: true, lineWidthUnits: 'pixels',
  }),
  text: props => new TextLayer({
    ...props, background: Boolean(props.getBackgroundColor), sizeUnits: 'pixels',
    getTextAnchor: 'middle', getAlignmentBaseline: 'center',
  }),
  arrow: props => new IconLayer({
    ...props, iconAtlas: ARROW_ICON_URL, iconMapping: ARROW_ICON_MAPPING,
    getIcon: () => 'arrow', sizeUnits: 'pixels',
  }),
};

export function renderDeckBatch(batch: SceneBatch): Layer {
  return batch.render(renderer);
}
