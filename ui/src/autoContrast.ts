/** Finds the image that fills most of the view, and the range of intensities that can be seen in it. */
import { useEffect, useRef, useState } from "react";
import type { Preview } from "./previews";

type Point = [number, number];

export interface Drawn {
  path: string;
  name: string;
  corners: Point[]; // on screen, clockwise from the image's top left
  preview: Preview;
}

export interface Range {
  path: string;
  name: string;
  low: number;
  high: number;
  /** In detector units. Otherwise in shades of an older preview, which mean nothing for other images */
  shared: boolean;
}

const GRID = 96; // points across and down the view
const ENOUGH = 50; // points, to say anything
const CLIP = 0.005; // of the points shown as black, and as white; as CONTRAST in core/previews.py
const SETTLE = 150; // ms without moving
const EASE = 250; // ms

const pixels = new WeakMap<ImageBitmap, Uint8ClampedArray>();

function read(bitmap: ImageBitmap): Uint8ClampedArray {
  let data = pixels.get(bitmap);
  if (!data) {
    const context = new OffscreenCanvas(bitmap.width, bitmap.height).getContext("2d", { willReadFrequently: true })!;
    context.drawImage(bitmap, 0, 0);
    data = context.getImageData(0, 0, bitmap.width, bitmap.height).data;
    pixels.set(bitmap, data);
  }
  return data;
}

/** Where a screen point falls in an image, as fractions of its width and height. */
function within({ corners: [a, b, , d] }: Drawn, [x, y]: Point): Point | undefined {
  const [ux, uy, vx, vy] = [b![0] - a![0], b![1] - a![1], d![0] - a![0], d![1] - a![1]];
  const det = ux * vy - uy * vx;
  const [u, v] = [((x - a![0]) * vy - (y - a![1]) * vx) / det, ((y - a![1]) * ux - (x - a![0]) * uy) / det];
  return u >= 0 && u < 1 && v >= 0 && v < 1 ? [u, v] : undefined;
}

/** drawn: topmost first, so that an image only counts where nothing covers it. */
export function visibleRange(drawn: Drawn[], [width, height]: Point): Range | undefined {
  const seen = new Map<Drawn, Point[]>();
  for (let j = 0; j < GRID; j++) {
    for (let i = 0; i < GRID; i++) {
      const at: Point = [((i + 0.5) / GRID) * width, ((j + 0.5) / GRID) * height];
      for (const d of drawn) {
        const place = within(d, at);
        if (!place) continue;
        const own = seen.get(d);
        if (own) own.push(place);
        else seen.set(d, [place]);
        break;
      }
    }
  }
  const [most, places] = [...seen].sort((a, b) => b[1].length - a[1].length)[0] ?? [];
  if (!most || !places) return undefined;
  const { bitmap, levels } = most.preview;
  const data = read(bitmap);
  const values: number[] = [];
  for (const [u, v] of places) {
    const k = 4 * (Math.floor(v * bitmap.height) * bitmap.width + Math.floor(u * bitmap.width));
    if (data[k + 3]! > 127) values.push((256 * data[k]! + data[k + 1]!) / (257 * 255)); // packed as in core/previews.py
  }
  if (values.length < ENOUGH) return undefined;
  values.sort((a, b) => a - b);
  const [low, high] = [values[Math.floor(CLIP * values.length)]!, values[Math.ceil((1 - CLIP) * values.length) - 1]!];
  if (!(high > low)) return undefined;
  const { minimum, maximum } = levels ?? { minimum: 0, maximum: 1 };
  const real = (x: number) => minimum + x * (maximum - minimum);
  return { path: most.path, name: most.name, low: real(low), high: real(high), shared: !!levels };
}

/** The range to show, once the view has settled. find: read when it has. changes: anything that alters the view. */
export function useAutoContrast(on: boolean, find: () => Range | undefined, changes: unknown[]): Range | undefined {
  const [range, setRange] = useState<Range>();
  const latest = useRef(find);
  latest.current = find;
  const shown = useRef<Range>(undefined);
  useEffect(() => {
    if (!on) {
      shown.current = undefined;
      setRange(undefined);
      return;
    }
    let frame = 0;
    const timer = setTimeout(() => {
      const to = latest.current();
      if (!to) return; // nothing to go by, so leave it as it is
      const from = shown.current;
      const jump = !from || from.shared !== to.shared || matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (from && from.path === to.path && from.low === to.low && from.high === to.high) return;
      const start = performance.now();
      const step = (now: number) => {
        const t = jump ? 1 : Math.min(Math.max((now - start) / EASE, 0), 1);
        const next = t === 1 ? to : { ...to, low: from!.low + (to.low - from!.low) * t, high: from!.high + (to.high - from!.high) * t };
        shown.current = next;
        setRange(next);
        if (t < 1) frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    }, SETTLE);
    return () => {
      clearTimeout(timer);
      cancelAnimationFrame(frame);
    };
  }, [on, ...changes]);
  return range;
}
