import { largestSigma } from "./format";
import type { Acquisition, Note, Placement, Event as SessionEvent } from "./records";

/** Placement flags. The solver decides placements; these only read what its records already say. */
export type Flag = "incomplete" | "slip" | "conflict" | "uncertain" | "series";

/** The ring that marks a flag, on the map and beside text. Same as --flag in style.css. */
export const FLAG_COLOUR: [number, number, number] = [232, 121, 58];

const COMPLETE = 0.99; // as in pipeline.py
export const isIncomplete = (a: Acquisition) => a.scanned != null && a.scanned < COMPLETE;
/** Whole percent of the rows that were scanned. Never rounds an incomplete scan up to 100. */
export const scannedPercent = (a: Acquisition) => Math.floor((a.scanned ?? 1) * 100);

export const FLAG_TEXT: { [F in Flag]: string } = {
  incomplete: "Incomplete scan, stopped before the last row",
  series: "Possible magnification series. Drift may shift the centre.",
  slip: "Slip suspected just before this image",
  conflict: "Its matches disagree",
  uncertain: "Uncertainty is larger than the image",
};

export function placementFlags(
  acquisitions: Acquisition[],
  placements: Map<string, Placement>,
  timeline: (Note | SessionEvent)[],
): Map<string, Flag[]> {
  const flags = new Map<string, Flag[]>();
  const add = (id: string, flag: Flag) => flags.set(id, [...(flags.get(id) ?? []), flag]);
  const start = (a: Acquisition) => Date.parse(a.time_start); // parsed: offsets and fractions vary
  const byTime = acquisitions.toSorted((a, b) => start(a) - start(b));

  // A slip moves everything after it, so the first image taken after a slip event carries the flag.
  for (const e of timeline) {
    if (e.type !== "event" || e.kind !== "slip") continue;
    const next = byTime.find((a) => start(a) >= Date.parse(e.time));
    if (next) add(next.id, "slip");
  }
  for (const a of acquisitions) {
    if (isIncomplete(a)) add(a.id, "incomplete");
    const p = placements.get(a.id);
    if (p?.series_anchor_id) add(a.id, "series");
    if (!p || p.support === "reference") continue;
    if (p.conflicting_match_ids.length) add(a.id, "conflict");
    const field = a.shape && a.pixel_size && Math.min(a.shape[0] * a.pixel_size[0], a.shape[1] * a.pixel_size[1]);
    if (field && 2 * largestSigma(p.absolute) > field) add(a.id, "uncertain"); // the drawn circle is 2 sigma
  }
  return flags;
}
