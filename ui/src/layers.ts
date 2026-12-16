import type { Acquisition, Placement } from "./records";

type Point = [number, number];

export interface Layer {
  acquisition: Acquisition;
  children: Layer[];
}

/** Corners of an image on the specimen, in metres, where the solution draws it. */
export function corners(a: Acquisition, p: Placement | undefined): Point[] | null {
  const affine = p?.pixel_to_specimen ?? p?.stage_pixel_to_specimen;
  if (!affine || !a.shape) return null;
  const [[xx, xy, tx], [yx, yy, ty]] = affine;
  const [w, h] = a.shape;
  const at = (x: number, y: number): Point => [xx * x + xy * y + tx, yx * x + yy * y + ty];
  return [at(0, 0), at(w, 0), at(w, h), at(0, h)];
}

/** Signed area: positive when the corners run anticlockwise. */
export const signedArea = (q: Point[]) => q.reduce((s, [x, y], k) => s + x * q[(k + 1) % q.length]![1] - q[(k + 1) % q.length]![0] * y, 0) / 2;

/** Whether `point` lies inside the convex `outer`, allowing `slack` metres outside each edge. */
export function inside(outer: Point[], [x, y]: Point, slack: number): boolean {
  const turn = Math.sign(signedArea(outer));
  return outer.every(([ax, ay], k) => {
    const [bx, by] = outer[(k + 1) % outer.length]!;
    const length = Math.hypot(bx - ax, by - ay);
    return (turn * ((bx - ax) * (y - ay) - (by - ay) * (x - ax))) / length >= -slack;
  });
}

/**
 * Images nested by field of view: each sits under the smallest image that holds all of it, so one only partly
 * inside another goes under the next image that holds both. Unplaced images, and those inside nothing, are roots.
 */
export function layers(acquisitions: Acquisition[], placements: Map<string, Placement>): Layer[] {
  const drawn = acquisitions.flatMap((a) => {
    const q = corners(a, placements.get(a.id));
    return q ? [{ a, q, area: Math.abs(signedArea(q)) }] : [];
  });
  // Larger first; an image of the same size counts as larger only if it came first, so there are no cycles.
  const larger = (b: (typeof drawn)[number], c: (typeof drawn)[number]) =>
    Math.abs(b.area - c.area) > 1e-6 * c.area
      ? b.area > c.area
      : b.a.time_start < c.a.time_start || (b.a.time_start === c.a.time_start && b.a.id < c.a.id);
  const parent = new Map<string, string>();
  for (const child of drawn) {
    const slack = 0.01 * Math.sqrt(child.area); // rounding, and edges that coincide
    const holders = drawn.filter((d) => d !== child && larger(d, child) && child.q.every((p) => inside(d.q, p, slack)));
    const smallest = holders.toSorted((b, c) => b.area - c.area)[0];
    if (smallest) parent.set(child.a.id, smallest.a.id);
  }
  const byTime = (b: Acquisition, c: Acquisition) => b.time_start.localeCompare(c.time_start);
  const build = (a: Acquisition): Layer => ({
    acquisition: a,
    children: acquisitions.filter((c) => parent.get(c.id) === a.id).toSorted(byTime).map(build),
  });
  return acquisitions.filter((a) => !parent.has(a.id)).toSorted(byTime).map(build);
}

/** Every image under a layer, at any depth. */
export const descendants = (l: Layer): string[] => l.children.flatMap((c) => [c.acquisition.id, ...descendants(c)]);
