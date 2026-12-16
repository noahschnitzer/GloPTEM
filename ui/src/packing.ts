/** Packing nearby images into one circle, so a crowded area stays readable at any zoom. */

export type Point = [number, number];

export interface Packable {
  id: string;
  centre: Point; // map units
  field: number; // width of the field of view, map units; 0 when unknown
}

export interface Pack<T extends Packable> {
  key: string; // the members' ids, so an open pack can be found again after the data changes
  centre: Point; // the members' average centre
  members: T[];
}

export const PACK_DISTANCE = 40; // screen pixels between centres
const CIRCLE = 32; // screen pixels: circles closer than this would overlap, so they become one
const SIMILAR = 2; // fields of view within this factor of each other; an overview never packs with its details

const similar = (a: number, b: number) => (a === 0 || b === 0 ? a === b : Math.max(a, b) / Math.min(a, b) <= SIMILAR);

/**
 * Groups of two or more items whose centres are within PACK_DISTANCE on screen of their group's centre, and
 * whose fields of view are similar. `scale` is screen pixels per map unit. Items in `loose` are never packed.
 * Groups whose circles would overlap, such as details nested in a packed area, are merged, largest first.
 */
export function pack<T extends Packable>(items: T[], scale: number, loose: Set<string>): Pack<T>[] {
  const reach = PACK_DISTANCE / scale;
  const groups: { centre: Point; members: T[] }[] = [];
  for (const item of items.toSorted((a, b) => b.field - a.field)) {
    if (loose.has(item.id)) continue;
    const near = groups.find(
      (g) => Math.hypot(g.centre[0] - item.centre[0], g.centre[1] - item.centre[1]) <= reach && similar(g.members[0]!.field, item.field),
    );
    if (!near) {
      groups.push({ centre: item.centre, members: [item] });
      continue;
    }
    near.members.push(item);
    const n = near.members.length;
    near.centre = [near.centre[0] + (item.centre[0] - near.centre[0]) / n, near.centre[1] + (item.centre[1] - near.centre[1]) / n];
  }
  const merged: { centre: Point; members: T[] }[] = [];
  for (const g of groups.filter((g) => g.members.length > 1)) {
    const near = merged.find((m) => Math.hypot(m.centre[0] - g.centre[0], m.centre[1] - g.centre[1]) * scale < CIRCLE);
    if (!near) {
      merged.push(g);
      continue;
    }
    near.members.push(...g.members);
    const n = near.members.length;
    near.centre = [near.members.reduce((t, m) => t + m.centre[0], 0) / n, near.members.reduce((t, m) => t + m.centre[1], 0) / n];
  }
  return merged.map((g) => ({ ...g, key: g.members.map((m) => m.id).toSorted().join(" ") }));
}

/** Where each node of an opened pack sits, in screen pixels from the pack's centre: a ring, starting at the top. */
export function ring(count: number, node: number): Point[] {
  const radius = Math.max(72, (count * (node + 16)) / (2 * Math.PI));
  return Array.from({ length: count }, (_, k) => {
    const angle = -Math.PI / 2 + (2 * Math.PI * k) / count;
    return [radius * Math.cos(angle), radius * Math.sin(angle)];
  });
}
