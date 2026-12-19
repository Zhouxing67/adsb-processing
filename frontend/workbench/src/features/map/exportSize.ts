export type MapExportFormat = 'png' | 'svg';

export interface MapExportOptions {
  includeAnnotations?: boolean;
  longSide?: number;
}

export const DEFAULT_LONG_SIDE = { svg: 1200, png: 2400 };
export const MAX_PNG_DIMENSION = 8192;

export function sizeError(longSide: number, format: MapExportFormat) {
  if (!Number.isSafeInteger(longSide) || longSide < 1) return '请输入正整数像素值';
  if (format === 'png' && longSide > MAX_PNG_DIMENSION) return `PNG 长边不能超过 ${MAX_PNG_DIMENSION} px`;
  return '';
}
