import type { RgbaColor } from '@/domain/palette';

type Pair = [number, number];
export type Attribute<T, V> = V | ((datum: T) => V);
interface Batch<T> {
  id: string;
  data: T[];
  pickable: boolean;
  updateTriggers?: Record<string, unknown[]>;
}
export interface PathBatch<T> extends Batch<T> {
  getPath(d: T): Pair[];
  getColor: Attribute<T, RgbaColor>;
  getWidth: Attribute<T, number>;
  getDashUnits?: Attribute<T, Pair>;
  widthMinPixels?: number;
  widthMaxPixels?: number;
  opacity?: number;
  hitOnly?: boolean;
}
export interface PolygonBatch<T> extends Batch<T> {
  getPolygon(d: T): Pair[];
  getFillColor: Attribute<T, RgbaColor>;
  getLineColor?: Attribute<T, RgbaColor>;
  getLineWidth?: Attribute<T, number>;
  opacity?: number;
}
interface Marker<T> extends Batch<T> {
  getPosition(d: T): Pair;
}
export interface CircleBatch<T> extends Marker<T> {
  getFillColor: Attribute<T, RgbaColor>;
  getLineColor: Attribute<T, RgbaColor>;
  getRadius: Attribute<T, number>;
  getLineWidth: Attribute<T, number>;
}
export interface TextBatch<T> extends Marker<T> {
  getText(d: T): string;
  getColor: RgbaColor;
  getSize: number;
  fontFamily: string;
  fontWeight: number;
  getPixelOffset?(d: T): Pair;
  getBackgroundColor?: RgbaColor;
  getBorderColor?: RgbaColor;
  getBorderWidth?: number;
  backgroundPadding?: Pair;
}
export const ARROW_PATH = 'M5.5 4.8L19.2 12L5.5 19.2L9.2 12Z';
export interface ArrowBatch<T> extends Marker<T> {
  getAngle(d: T): number;
  getColor: Attribute<T, RgbaColor>;
  getSize: number;
}

// Keep the original data array and typed accessors together, without copying individual features.
export interface SceneRenderer<R> {
  path<T>(batch: PathBatch<T>): R;
  polygon<T>(batch: PolygonBatch<T>): R;
  circle<T>(batch: CircleBatch<T>): R;
  text<T>(batch: TextBatch<T>): R;
  arrow<T>(batch: ArrowBatch<T>): R;
}
export interface SceneBatch {
  id: string;
  render<R>(renderer: SceneRenderer<R>): R;
}
export function pathBatch<T>(batch: PathBatch<T>): SceneBatch {
  return { id: batch.id, render: renderer => renderer.path(batch) };
}
export function polygonBatch<T>(batch: PolygonBatch<T>): SceneBatch {
  return { id: batch.id, render: renderer => renderer.polygon(batch) };
}
export function circleBatch<T>(batch: CircleBatch<T>): SceneBatch {
  return { id: batch.id, render: renderer => renderer.circle(batch) };
}
export function textBatch<T>(batch: TextBatch<T>): SceneBatch {
  return { id: batch.id, render: renderer => renderer.text(batch) };
}
export function arrowBatch<T>(batch: ArrowBatch<T>): SceneBatch {
  return { id: batch.id, render: renderer => renderer.arrow(batch) };
}
