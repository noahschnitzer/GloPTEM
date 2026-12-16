/** Which unmatched images lie in which wider one. They are stacked there, because where exactly is not known. */
import { corners, inside, signedArea } from "./layers";
import type { Acquisition, Placement } from "./records";

export interface Stacked {
  id: string;
  /** The whole image lies inside, even if the stage is off by the margin */
  sure: boolean;
}

const WIDER = 1.5; // times the field of view; as CLOSER in pipeline.py

/**
 * Unmatched images by the id of the narrowest placed image that surely holds them, or else that holds their centre.
 * An image that is in a stack itself never has one. margin: metres the stage may be off by.
 */
export function stacks(acquisitions: Acquisition[], placements: Map<string, Placement>, margin: number): Map<string, Stacked[]> {
  const drawn = acquisitions.flatMap((a) => {
    const p = placements.get(a.id);
    const q = p?.pixel_to_specimen ? corners(a, p) : null;
    return q ? [{ a, p: p!, q, width: Math.sqrt(Math.abs(signedArea(q))) }] : [];
  });
  const hosts: typeof drawn = []; // widest first
  const found = new Map<string, Stacked[]>();
  for (const d of drawn.toSorted((b, c) => c.width - b.width)) {
    const wider = d.p.support === "predicted" ? hosts.filter((h) => h.width >= WIDER * d.width) : [];
    const sure = wider.findLast((h) => d.q.every((corner) => inside(h.q, corner, -margin)));
    const host = sure ?? wider.findLast((h) => inside(h.q, d.p.position as [number, number], 0));
    if (host) found.set(host.a.id, [...(found.get(host.a.id) ?? []), { id: d.a.id, sure: !!sure }]);
    else hosts.push(d);
  }
  const time = new Map(acquisitions.map((a) => [a.id, a.time_start]));
  for (const members of found.values()) members.sort((b, c) => time.get(b.id)!.localeCompare(time.get(c.id)!));
  return found;
}
