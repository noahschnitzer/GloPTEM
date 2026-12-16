/** Metres in a readable unit. */
export function formatLength(metres: number): string {
  const size = Math.abs(metres);
  const [scale, unit] = size >= 1e-6 ? [1e6, "µm"] : size >= 1e-9 || size === 0 ? [1e9, "nm"] : [1e12, "pm"];
  return `${Number((metres * scale).toPrecision(3))} ${unit}`;
}

export const formatPoint = (p: [number, number] | null): string =>
  p ? `${formatLength(p[0])}, ${formatLength(p[1])}` : "unknown";

/** The same with its day, for what may be read long afterwards. */
export const formatDate = (time: string): string => `${time.slice(0, 10)} ${formatTime(time)}`;

export const formatTime = (time: string): string => `${time.slice(11, 19)} UTC`;

/** Largest one-sigma uncertainty in any direction. */
export function largestSigma([[xx, xy], [, yy]]: [[number, number], [number, number]]): number {
  return Math.sqrt((xx + yy) / 2 + Math.hypot((xx - yy) / 2, xy));
}
