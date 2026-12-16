import { type OrthographicViewState, OrthographicView } from "@deck.gl/core";
import { PathStyleExtension, type PathStyleExtensionProps } from "@deck.gl/extensions";
import { IconLayer, LineLayer, PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import DeckGL from "@deck.gl/react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { FLAG_COLOUR, type Flag, isIncomplete } from "./flags";
import { formatLength } from "./format";
import { useApi } from "./api";
import { useAutoContrast, visibleRange } from "./autoContrast";
import { ContrastLayer, useContrast } from "./Contrast";

import { pack } from "./packing";
import { type Deck, Decks, Fan } from "./Fan";
import { type Stacked, stacks } from "./stacks";
import type { Tool } from "./Registration";
import { placeByHand, searchInBox } from "./session";
import { type Member, Packs } from "./Packs";
import { usePreviewImages } from "./previews";
import type { Acquisition, Match, Placement, Solution } from "./records";
import { COLOURS, MODALITY_NAMES } from "./colours";
import { icon, type Kind, Shape } from "./symbols";

type Point = [number, number];
type Quad = [Point, Point, Point, Point]; // pixel corners, clockwise from the top left
interface Item {
  acquisition: Acquisition;
  placement: Placement;
  outline: Quad | null;
  centre: Point;
  uncertainty: Point[];
  alternatives: Quad[]; // the outline moved to each other position that fits about as well
}

const UM = 1e6; // the map is drawn in micrometres

/** Two-sigma ellipse for a position covariance. */
function ellipse(centre: Point, [[xx, xy], [, yy]]: Placement["absolute"]): Point[] {
  // Cholesky factor: maps the unit circle onto the one-sigma ellipse.
  const a = Math.sqrt(xx);
  const b = a > 0 ? xy / a : 0;
  const c = Math.sqrt(Math.max(yy - b * b, 0));
  return Array.from({ length: 48 }, (_, i) => {
    const t = (i / 48) * 2 * Math.PI;
    const [u, v] = [2 * Math.cos(t), 2 * Math.sin(t)];
    return [centre[0] + a * u * UM, centre[1] + (b * u + c * v) * UM];
  });
}

type Affine = NonNullable<Placement["pixel_to_specimen"]>;

/** Where to draw: solved at blend 0, stage only at 1, a straight-line mix between them while the toggle moves. */
function mix<T extends Point | Affine>(solved: T | null, stage: T | null, blend: number): T | null {
  if (blend <= 0) return solved;
  if (blend >= 1) return stage;
  if (!solved || !stage) return blend < 0.5 ? solved : stage;
  const lerp = (a: number[], b: number[]) => a.map((v, i) => v + (b[i]! - v) * blend);
  if (typeof solved[0] === "number") return lerp(solved as number[], stage as number[]) as T;
  return (solved as number[][]).map((row, i) => lerp(row, (stage as number[][])[i]!)) as T;
}

function toItem(acquisition: Acquisition, placement: Placement, blend: number): Item | null {
  const position = mix(placement.position, placement.stage_position, blend);
  if (!position) return null;
  const affine = mix(placement.pixel_to_specimen, placement.stage_pixel_to_specimen, blend);
  const centre: Point = [position[0] * UM, position[1] * UM];
  let outline: Quad | null = null;
  if (affine && acquisition.shape) {
    const [[a, b, tx], [c, d, ty]] = affine;
    const [w, h] = acquisition.shape;
    const toMap = (x: number, y: number): Point => [(a * x + b * y + tx) * UM, (c * x + d * y + ty) * UM];
    outline = [toMap(0, 0), toMap(w, 0), toMap(w, h), toMap(0, h)];
  }
  const shifted = (to: Point): Quad => outline!.map(([x, y]) => [x + to[0] * UM - centre[0], y + to[1] * UM - centre[1]]) as Quad;
  const alternatives = outline && blend === 0 ? placement.alternatives.map((a) => shifted(a as Point)) : [];
  return { acquisition, placement, outline, centre, uncertainty: ellipse(centre, placement.absolute), alternatives };
}

/** Whether a point lies inside a drawn outline, which is always convex. */
function contains(quad: Quad, [x, y]: Point): boolean {
  const sides = quad.map(([ax, ay], k) => {
    const [bx, by] = quad[(k + 1) % 4]!;
    return (bx - ax) * (y - ay) - (by - ay) * (x - ax);
  });
  return sides.every((s) => s >= 0) || sides.every((s) => s <= 0);
}

/** Eases towards `target` over `duration` ms, or jumps there when the user prefers reduced motion. */
function useBlend(target: number, duration = 500): number {
  const current = useRef(target);
  const [value, setValue] = useState(target);
  useEffect(() => {
    const from = current.current;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = reduce ? 1 : Math.min((now - start) / duration, 1);
      current.current = from + (target - from) * t * t * (3 - 2 * t);
      setValue(current.current);
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return value;
}

const SMALLEST = 6; // px; a picture drawn smaller than this shows nothing
const MOVE = 300; // ms for an image to leave or join a circle

/** An image on its way out of a circle (or into one, when `joining`), from or to the circle's centre. */
interface Motion {
  circle: Point;
  start: number;
  joining: boolean;
}

/** Animates images that zooming moves out of or into a circle. Returns how far each one is out, 0 to 1. */
function usePackMotion(packs: { centre: Point; members: { id: string }[] }[], visible: Set<string>, active: boolean) {
  const inside = new Map(packs.flatMap((p) => p.members.map((m) => [m.id, p.centre] as const)));
  const before = useRef<{ inside: Map<string, Point>; visible: Set<string> }>(undefined);
  const [moving, setMoving] = useState(new Map<string, Motion>());
  const [now, setNow] = useState(0);
  const key = [...inside.keys()].sort().join(" ");
  // Before paint, so a leaving image is never drawn in full for a frame first.
  useLayoutEffect(() => {
    const was = before.current;
    before.current = active ? { inside, visible } : undefined;
    if (!was || !active || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const start = performance.now();
    const leaving = [...was.inside].filter(([id]) => !inside.has(id) && visible.has(id));
    const joining = [...inside].filter(([id]) => !was.inside.has(id) && was.visible.has(id));
    if (!leaving.length && !joining.length) return;
    setMoving((m) => new Map([...m, ...leaving.map(([id, circle]) => [id, { circle, start, joining: false }] as const), ...joining.map(([id, circle]) => [id, { circle, start, joining: true }] as const)]));
  }, [key, active]);
  useEffect(() => {
    if (!moving.size) return;
    let frame = requestAnimationFrame(function step(t) {
      setNow(t);
      if ([...moving.values()].every((m) => t - m.start >= MOVE)) setMoving(new Map());
      else frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [moving]);
  const out = (id: string) => {
    const m = moving.get(id);
    if (!m) return 1;
    const t = Math.min(Math.max((now - m.start) / MOVE, 0), 1);
    const eased = t * t * (3 - 2 * t);
    return m.joining ? 1 - eased : eased;
  };
  return { moving, out, tick: moving.size ? now : 0 };
}

const DASH: { [S in Placement["support"]]: [number, number] } = {
  reference: [0, 0],
  matched: [0, 0],
  predicted: [6, 4],
  manual: [1.5, 3],
};

function Legend({ kinds, incomplete }: { kinds: Kind[]; incomplete: boolean }) {
  const line = (dash: string, colour = "#ededed") => (
    <svg width="26" height="8" aria-hidden="true"><line x1="1" y1="4" x2="25" y2="4" stroke={colour} strokeWidth="2" strokeDasharray={dash} /></svg>
  );
  return (
    <ul className="legend" aria-label="Map key">
      {kinds.map((k) => <li key={k}><span className="symbol"><Shape kind={k} colour={COLOURS[k]} /></span>{MODALITY_NAMES[k]}</li>)}
      <li>{line("")}Reference or matched</li>
      <li>{line("6 4")}Stage only</li>
      <li>{line("1.5 3")}By hand</li>
      <li>{line("1.5 3", "#85858b")}Other position that fits</li>
      <li>{line("", "#85858b")}Match between two images</li>
      {incomplete && <li>{line("", `rgb(${FLAG_COLOUR})`)}Incomplete scan</li>}
      <li><svg width="26" height="14" aria-hidden="true"><circle cx="13" cy="7" r="5.5" fill="none" stroke={`rgb(${FLAG_COLOUR})`} strokeWidth="2" /></svg>Flagged</li>
    </ul>
  );
}

function fit(outline: Point[], width: number, height: number): OrthographicViewState {
  const xs = outline.map((p) => p[0]);
  const ys = outline.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const scale = Math.min(width / (x1 - x0), height / (y1 - y0)) * 0.85;
  return { target: [(x0 + x1) / 2, (y0 + y1) / 2, 0], zoom: Math.log2(scale), minZoom: -4, maxZoom: 24 };
}

/** Says what is happening to the image being registered, above it, kept on screen. */
function RegisteringLabel({ registering: r, items, project, size }: { registering?: Registering; items: Item[]; project: (p: Point) => Point; size: Point }) {
  const child = items.find((i) => i.acquisition.id === r?.child);
  const parent = items.find((i) => i.acquisition.id === r?.parent);
  if (!r || !child) return null;
  const corners = (child.outline ?? [child.centre]).map(project);
  const x = Math.min(Math.max((Math.min(...corners.map((c) => c[0])) + Math.max(...corners.map((c) => c[0]))) / 2, 120), size[0] - 120);
  const y = Math.min(Math.max(Math.min(...corners.map((c) => c[1])) - 8, 56), size[1] - 8);
  const parentName = parent?.acquisition.name ?? "the wider image";
  const matched = r.outcome === "Accepted";
  return (
    <div className={`registering ${r.outcome ? (matched ? "matched" : "unmatched") : "working"}`} style={{ left: x, top: y }} role="status">
      {r.outcome ? (
        <strong>{matched ? `Matched to ${parentName}` : `Not matched: ${r.outcome}`}</strong>
      ) : (
        <>
          <strong>Registering</strong>
          <small>{r.phase} · with {parentName}</small>
          {!!r.total && r.total > 1 && <progress max={r.total} value={r.done} aria-label="Comparison progress" />}
        </>
      )}
    </div>
  );
}

/** perPixel: what one pixel on the screen spans, in the unit that `format` takes. */
export function ScaleBar({ perPixel, most = 260, format = formatLength }: { perPixel: number; most?: number; format?: (length: number) => string }) {
  const longest = most * perPixel;
  const power = 10 ** Math.floor(Math.log10(longest));
  const length = [5, 2, 1].map((n) => n * power).find((l) => l <= longest) ?? power;
  return (
    <div className="scale-bar" style={{ width: length / perPixel }}>
      {format(length)}
    </div>
  );
}

/** The image being registered and the one it is compared with; `outcome` once the comparison has finished. */
export interface Registering {
  child: string;
  parent: string;
  phase?: string;
  done?: number;
  total?: number;
  outcome?: string;
}

/** 0 to 1 and back about once a second while `active`, for something that is still working. */
function usePulse(active: boolean): number {
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (!active || matchMedia("(prefers-reduced-motion: reduce)").matches) return setValue(0);
    let frame = requestAnimationFrame(function step(t) {
      setValue((1 - Math.cos((t / 1200) * 2 * Math.PI)) / 2);
      frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [active]);
  return value;
}

interface Props {
  acquisitions: Acquisition[];
  solution?: Solution;
  stageOnly: boolean;
  selected?: string;
  hidden: Set<string>;
  circles: boolean;
  flags: Map<string, Flag[]>;
  colourOf: (a: Acquisition) => [number, number, number];
  kindOf: (a: Acquisition) => Kind;
  matches: Match[];
  links: boolean;
  coverage: boolean;
  /** Zoom to this image, each time a new object is given */
  goTo?: { id: string };
  /** Opacity of the selected image, to compare it with what lies beneath */
  fade: number;
  onSelect: (id?: string) => void;
  /** The same for an image that was clicked: clicking twice opens it */
  onTap: (id?: string) => void;
  /** Signal to draw for each acquisition that has a preview */
  signals: Map<string, string>;
  registering?: Registering;
  /** Gather unmatched images into stacks */
  stacking: boolean;
  author: string;
  /** Chosen in the Registration tab: what a drag on the map does to the selected image */
  tool?: Tool;
  onTool: (tool?: Tool) => void;
}

export function SpecimenMap({ acquisitions, solution, stageOnly, selected, onSelect, onTap, signals, hidden, circles, flags, colourOf, kindOf, matches, links, coverage, goTo, fade, registering, stacking, author, tool, onTool }: Props) {
  const base = useApi();
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<OrthographicViewState>();
  const [size, setSize] = useState<Point>([0, 0]);
  const [open, setOpen] = useState<string>();
  const spread = useBlend(open ? 1 : 0, 300);
  useEffect(() => {
    const observer = new ResizeObserver(([e]) => e && setSize([e.contentRect.width, e.contentRect.height]));
    if (box.current) observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  const blend = useBlend(stageOnly ? 1 : 0);
  const items = useMemo(() => {
    const byId = new Map(acquisitions.map((a) => [a.id, a]));
    return (solution?.placements ?? []).flatMap((p) => {
      const acquisition = byId.get(p.acquisition_id);
      const item = acquisition && toItem(acquisition, p, blend);
      return item ? [item] : [];
    });
  }, [acquisitions, solution, blend]);

  // Unmatched images go into a stack on the wider image they lie in. One being compared stays out, and so do
  // all of them where the stage positions themselves, or everything that was imaged, should be seen.
  const [margin, setMargin] = useState(100e-9);
  const comparing = registering?.child; // until its result has been shown
  const stacked = useMemo(() => {
    if (!stacking || stageOnly || coverage) return new Map<string, Stacked[]>();
    const placements = new Map(solution?.placements.map((p) => [p.acquisition_id, p]));
    return stacks(acquisitions.filter((a) => !hidden.has(a.id) && a.id !== comparing), placements, margin);
  }, [acquisitions, solution, hidden, comparing, margin, stacking, stageOnly, coverage]);
  const hostOf = new Map([...stacked].flatMap(([host, members]) => members.map((m) => [m.id, host] as const)));
  const openHost = selected && hostOf.get(selected);
  const [byHand, setByHand] = useState(false); // opened from the map, so it may take the keyboard
  // host: the image to place it on. Without one, the smallest wider image under the pointer, as for Move.
  const [placing, setPlacing] = useState<{ id: string; host?: string; at?: Point; problem?: string; busy?: boolean }>();
  // A box drawn where an image should be, to look for it only there.
  const [boxing, setBoxing] = useState<{ id: string; from?: Point; to?: Point; problem?: string; busy?: boolean }>();

  const show = (id?: string) => {
    const outline = items.find((i) => i.acquisition.id === ((id && hostOf.get(id)) ?? id))?.outline;
    if (outline && box.current) setView(fit(outline, box.current.clientWidth, box.current.clientHeight));
  };

  // Show the overview once, when it first appears. After that the view belongs to the user.
  const reference = solution?.reference_id;
  const ready = items.some((i) => i.acquisition.id === reference && i.outline);
  useEffect(() => {
    if (ready) show(reference);
  }, [ready, reference]);

  useEffect(() => {
    if (goTo) show(goTo.id);
  }, [goTo]);

  const path = (i: Item) => {
    const signal = signals.get(i.acquisition.id);
    return signal && `${i.acquisition.id}/${signal}`;
  };
  const paths = items.flatMap((i) => (i.outline && path(i)) || []);
  const pixelSize = (i: Item) => i.acquisition.pixel_size?.[0] ?? 0;

  const colour = (i: Item) => colourOf(i.acquisition);
  const visible = items.filter((i) => !hidden.has(i.acquisition.id) && !hostOf.has(i.acquisition.id)); // hidden ones stay zoomable

  // Close images of a similar size pack into one circle; the selected image always stays out.
  const scale = 2 ** ((view?.zoom as number | undefined) ?? 0);
  const [tx, ty] = (view?.target as number[] | undefined) ?? [0, 0];
  const project = ([x, y]: Point): Point => [size[0] / 2 + (x - tx!) * scale, size[1] / 2 - (y - ty!) * scale];
  const members: Member[] = visible.map((i) => {
    const a = i.acquisition;
    const field = a.shape && a.pixel_size ? a.shape[0] * a.pixel_size[0] * UM : 0;
    return { id: a.id, centre: i.centre, field, acquisition: a, placement: i.placement };
  });
  // The selected image, and images being registered, always stay out of circles.
  const loose = new Set([selected, registering?.child, registering?.parent].filter((id): id is string => !!id));
  const packs = view ? pack(members, scale, loose) : [];
  const working = registering && !registering.outcome ? registering.child : undefined;
  const pulse = usePulse(!!working);
  const isChild = (i: Item) => i.acquisition.id === registering?.child;
  const isParent = (i: Item) => i.acquisition.id === registering?.parent;
  const packed = new Set(packs.flatMap((p) => p.members.map((m) => m.id)));
  const motion = usePackMotion(packs, new Set(visible.map((i) => i.acquisition.id)), !!view);
  const out = (i: Item) => motion.out(i.acquisition.id);
  const at = (i: Item): Point => {
    const m = motion.moving.get(i.acquisition.id);
    const k = out(i);
    return m ? [m.circle[0] + (i.centre[0] - m.circle[0]) * k, m.circle[1] + (i.centre[1] - m.circle[1]) * k] : i.centre;
  };
  const tick = motion.tick;
  useEffect(() => {
    if (open && !packs.some((p) => p.key === open)) setOpen(undefined); // zoomed until it came apart
  });

  const shown = visible.filter((i) => !packed.has(i.acquisition.id) || motion.moving.get(i.acquisition.id)?.joining);
  const footprints = shown.filter((i) => i.outline);

  // Fetch only pictures that can be seen: a long session has gigabytes of them.
  const inView = (i: Item) => {
    const corners = i.outline!.map(project);
    const [xs, ys] = [corners.map((c) => c[0]), corners.map((c) => c[1])];
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    return x1 > 0 && y1 > 0 && x0 < size[0] && y0 < size[1] && Math.max(x1 - x0, y1 - y0) >= SMALLEST;
  };
  const front = openHost ? items.find((i) => i.acquisition.id === selected) : undefined;
  // The image being placed, drawn where the pointer is.
  const held = placing && items.find((i) => i.acquisition.id === placing.id);
  const moved = held?.outline && placing?.at && (held.outline.map(([x, y]) => [x + placing.at![0] - held.centre[0], y + placing.at![1] - held.centre[1]]) as Quad);
  const wanted = view
    ? [...footprints.filter((i) => i.acquisition.id === selected || inView(i)), ...(held ? [held] : [])].flatMap((i) => path(i) ?? [])
    : [];
  const images = usePreviewImages(wanted);
  const [auto, setAuto] = useState(false);
  const follow = useAutoContrast(
    auto && !coverage,
    () =>
      visibleRange(
        footprints
          .filter((i) => images.has(path(i) ?? "") && inView(i))
          .sort((a, b) => pixelSize(a) - pixelSize(b)) // finest on top, as drawn
          .map((i) => ({ path: path(i)!, name: i.acquisition.name, corners: i.outline!.map(project), preview: images.get(path(i)!)! })),
        size,
      ),
    [view, size, images, items, hidden, stacked, signals],
  );
  const { controls, transform } = useContrast(paths, images, selected && `${selected}/${signals.get(selected)}`, follow);
  const image = (i: Item) => images.get(path(i) ?? "");
  const centres = new Map(shown.map((i) => [i.acquisition.id, at(i)]));
  const conflicting = new Set(solution?.placements.flatMap((p) => p.conflicting_match_ids));
  const touches = (m: Match) => m.parent_id === selected || m.child_id === selected;
  const drawnLinks = links ? matches.filter((m) => centres.has(m.parent_id) && centres.has(m.child_id)) : [];

  const decks: Deck[] = [];
  if (view && !placing) {
    for (const [host, members] of stacked) {
      const outline = shown.find((i) => i.acquisition.id === host)?.outline?.map(project);
      if (!outline) continue; // in a circle: see below
      const [xs, ys] = [outline.map((c) => c[0]), outline.map((c) => c[1])];
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      if (x1 < 0 || y1 < 0 || x0 > size[0] || y0 > size[1]) continue;
      const at: Point = [Math.min(Math.max(x1, 24), size[0] - 32), Math.min(Math.max(y0, 72), size[1] - 24)];
      while (decks.some((d) => Math.abs(d.at[0] - at[0]) < 40 && Math.abs(d.at[1] - at[1]) < 40)) at[1] += 42;
      decks.push({ host, members, at });
    }
    // Wide images packed into one circle share a deck beside it, which zooms in to the fullest of them.
    for (const p of packs) {
      const hosts = p.members.filter((m) => stacked.has(m.id)).sort((a, b) => stacked.get(b.id)!.length - stacked.get(a.id)!.length);
      const [x, y] = project(p.centre);
      if (!hosts.length || x < 0 || y < 0 || x > size[0] || y > size[1]) continue;
      decks.push({ host: hosts[0]!.id, members: hosts.flatMap((h) => stacked.get(h.id)!), at: [x + 34, y - 10], packed: true });
    }
  }

  const width = (i: Item) => (i.acquisition.shape?.[0] ?? 0) * pixelSize(i);
  // The smallest image wider than this one with the point on it: what a moved image is placed on.
  const under = (id: string, at: Point) => {
    const own = items.find((i) => i.acquisition.id === id);
    return items
      .filter((i) => i.acquisition.id !== id && i.outline && contains(i.outline, at) && (!own || width(i) > width(own)))
      .toSorted((a, b) => width(a) - width(b))[0];
  };
  const put = async (at: Point) => {
    if (!placing || placing.busy) return;
    const host = placing.host ? items.find((i) => i.acquisition.id === placing.host) : under(placing.id, at);
    if (!host?.outline || !contains(host.outline, at)) {
      setPlacing({ ...placing, at, problem: placing.host ? "That is outside the image." : "Put it on a wider image." });
      return;
    }
    setPlacing({ ...placing, at, busy: true, problem: undefined });
    // Nobody points closer than a few pixels on the screen, or than one pixel of the image beneath.
    const sigma = Math.max(4 / scale / UM, pixelSize(host));
    const problem = await placeByHand(base, placing.id, host.acquisition.id, [at[0] / UM, at[1] / UM], sigma, author);
    setPlacing(problem ? { ...placing, at, problem } : undefined);
    if (!problem && !placing.host) onTool(undefined);
  };
  const search = async (from: Point, to: Point) => {
    if (!boxing || boxing.busy) return;
    if (Math.abs(to[0] - from[0]) * scale < 8 || Math.abs(to[1] - from[1]) * scale < 8) return setBoxing({ id: boxing.id });
    setBoxing({ ...boxing, from, to, busy: true, problem: undefined });
    const corners: [[number, number], [number, number]] = [[from[0] / UM, from[1] / UM], [to[0] / UM, to[1] / UM]];
    const problem = await searchInBox(base, boxing.id, corners, author);
    setBoxing(problem ? { id: boxing.id, from, to, problem } : undefined);
    if (!problem) onTool(undefined);
  };
  useEffect(() => {
    const id = selected && selected !== reference ? selected : undefined;
    setPlacing((p) => (tool === "move" && id ? { id } : p?.host ? p : undefined));
    setBoxing((b) => (tool === "box" && id ? { id } : b?.busy ? b : undefined));
  }, [tool]);
  useEffect(() => {
    if (!placing && !boxing) return;
    const cancel = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setPlacing(undefined);
      setBoxing((b) => (b?.busy ? b : undefined));
      onTool(undefined);
    };
    window.addEventListener("keydown", cancel);
    return () => window.removeEventListener("keydown", cancel);
  }, [!placing && !boxing]);
  useEffect(() => {
    if (placing && selected !== placing.id) setPlacing(undefined); // moved on to something else
    if (boxing && !boxing.busy && selected !== boxing.id) setBoxing(undefined);
    if (tool && (placing || boxing)) onTool(undefined);
  }, [selected]);

  const click = (at: Point | undefined, marker: string | undefined) => {
    if (placing) {
      if (at) void put(at);
      return;
    }
    const here = at
      ? footprints
          .filter((i) => contains(i.outline!, at))
          .toSorted((a, b) => pixelSize(a) - pixelSize(b))
          .map((i) => i.acquisition.id)
      : [];
    setOpen(undefined);
    onTap(marker ?? here[0]);
  };

  const layers = [
    // Fills sit under the images, so an image is never tinted by a footprint drawn over it.
    new PolygonLayer<Item>({
      id: "footprints",
      data: footprints,
      getPolygon: (i) => i.outline ?? [],
      // In coverage view every footprint is the same faint white, so overlaps build up where more was imaged.
      getFillColor: (i) => (coverage ? [237, 237, 237, 40 * out(i)] : [...colour(i), (i.placement.support === "reference" ? 12 : 45) * out(i)]),
      stroked: false,
      updateTriggers: { getFillColor: [coverage, tick] },
      pickable: true,
    }),
    // Coarsest first, so finer images sit on top of the ones they are nested in.
    ...shown
      .filter((i) => !coverage && i.outline && image(i))
      .toSorted((a, b) => pixelSize(b) - pixelSize(a))
      .map((i) => {
        const [topLeft, topRight, bottomRight, bottomLeft] = i.outline as Quad;
        return new ContrastLayer({
          id: `preview-${i.acquisition.id}`,
          image: image(i)!.bitmap,
          ...transform(path(i)!),
          bounds: [bottomLeft, topLeft, topRight, bottomRight],
          opacity:
            out(i) *
            (i.acquisition.id === selected ? fade : 1) *
            (i.acquisition.id === working ? 0.35 + 0.5 * pulse : 1),
        });
      }),
    new PolygonLayer<Item, PathStyleExtensionProps<Item>>({
      id: "outlines",
      data: footprints,
      getPolygon: (i) => i.outline ?? [],
      filled: false,
      // Registering: the image pulses in white, the one it is compared with gets a dashed white outline.
      getLineColor: (i) =>
        [
          ...(i.acquisition.id === selected || isChild(i) || isParent(i) ? [255, 255, 255] : isIncomplete(i.acquisition) ? FLAG_COLOUR : colour(i)),
          255 * out(i) * (i.acquisition.id === working ? 0.4 + 0.6 * pulse : 1),
        ] as [number, number, number, number],
      getLineWidth: (i) =>
        i.acquisition.id === selected || isChild(i) ? 3 : isParent(i) ? 2 : i.placement.support === "reference" || isIncomplete(i.acquisition) ? 2.5 : 1.5,
      lineWidthUnits: "pixels",
      getDashArray: (i) => (isParent(i) ? [6, 4] : DASH[i.placement.support]),
      extensions: [new PathStyleExtension({ dash: true })],
      updateTriggers: { getLineColor: [selected, tick, registering, pulse], getLineWidth: [selected, registering], getDashArray: registering },
    }),
    new PolygonLayer<{ item: Item; outline: Quad }, PathStyleExtensionProps>({
      id: "alternatives",
      data: shown.flatMap((item) => item.alternatives.map((outline) => ({ item, outline }))),
      getPolygon: (a) => a.outline,
      filled: false,
      getLineColor: (a) => [...colour(a.item), 150 * out(a.item)],
      updateTriggers: { getLineColor: tick },
      getLineWidth: 1,
      lineWidthUnits: "pixels",
      getDashArray: [1.5, 3],
      extensions: [new PathStyleExtension({ dash: true })],
    }),
    new PolygonLayer<Item>({
      id: "uncertainty",
      data: blend > 0 || !circles ? [] : shown.filter((i) => i.placement.support !== "reference"),
      getPolygon: (i) => i.uncertainty,
      filled: false,
      getLineColor: (i) => [...colour(i), 170 * out(i)],
      updateTriggers: { getLineColor: tick },
      getLineWidth: 1,
      lineWidthUnits: "pixels",
    }),
    new LineLayer<Match>({
      id: "links",
      data: drawnLinks,
      getSourcePosition: (m) => centres.get(m.parent_id)!,
      getTargetPosition: (m) => centres.get(m.child_id)!,
      getColor: (m) => (conflicting.has(m.id) ? FLAG_COLOUR : touches(m) ? [255, 255, 255] : [133, 133, 139, 200]),
      getWidth: (m) => (touches(m) ? 2.5 : 1.5),
      widthUnits: "pixels",
      updateTriggers: { getColor: selected, getWidth: selected, getSourcePosition: tick, getTargetPosition: tick },
    }),
    new ScatterplotLayer<Item>({
      id: "flags",
      data: shown.filter((i) => flags.has(i.acquisition.id)),
      getPosition: at,
      updateTriggers: { getPosition: tick },
      getRadius: 11,
      radiusUnits: "pixels",
      filled: false,
      stroked: true,
      getLineColor: FLAG_COLOUR,
      getLineWidth: 2.5,
      lineWidthUnits: "pixels",
    }),
    // A white outline around the selected image's symbol.
    new IconLayer<Item>({
      id: "marker-halo",
      data: shown.filter((i) => i.acquisition.id === selected && i.placement.support !== "reference"),
      getIcon: (i) => icon(kindOf(i.acquisition), false),
      getPosition: at,
      getSize: 26,
      sizeUnits: "pixels",
      getColor: [255, 255, 255],
      updateTriggers: { getPosition: tick },
    }),
    // One symbol per kind, hollow when placed by the stage alone. Fixed size on screen, because small images
    // vanish when zoomed out.
    new IconLayer<Item>({
      id: "markers",
      data: shown.filter((i) => i.placement.support !== "reference"),
      getIcon: (i) => icon(kindOf(i.acquisition), i.placement.support !== "predicted"),
      getPosition: at,
      getSize: (i) => (i.acquisition.id === selected ? 18 : 15),
      sizeUnits: "pixels",
      getColor: colour,
      pickable: true,
      updateTriggers: { getSize: selected, getPosition: tick },
    }),
    // Roughly where the front card of an open stack was taken: the image, and how far off the stage may be.
    new PolygonLayer<Item, PathStyleExtensionProps<Item>>({
      id: "probable-area",
      data: front?.outline && !placing ? [front] : [],
      getPolygon: (i) => {
        const [x, y] = i.centre;
        const radius = Math.hypot(i.outline![0][0] - x, i.outline![0][1] - y) + margin * UM;
        return Array.from({ length: 64 }, (_, k) => [x + radius * Math.cos((k / 32) * Math.PI), y + radius * Math.sin((k / 32) * Math.PI)]);
      },
      filled: false,
      getLineColor: [255, 255, 255, 170],
      getLineWidth: 1.5,
      lineWidthUnits: "pixels",
      getDashArray: [5, 4],
      extensions: [new PathStyleExtension({ dash: true })],
    }),
    ...(held && moved && image(held)
      ? [new ContrastLayer({ id: "held", image: image(held)!.bitmap, ...transform(path(held)!), bounds: [moved[3], moved[0], moved[1], moved[2]], opacity: 0.75 })]
      : []),
    new PolygonLayer<Quad, PathStyleExtensionProps<Quad>>({
      id: "search-box",
      data: boxing?.from && boxing.to ? [[boxing.from, [boxing.to[0], boxing.from[1]], boxing.to, [boxing.from[0], boxing.to[1]]] as Quad] : [],
      getPolygon: (q) => q,
      getFillColor: [97, 194, 174, 30],
      getLineColor: [97, 194, 174],
      getLineWidth: 2,
      lineWidthUnits: "pixels",
      getDashArray: [6, 4],
      extensions: [new PathStyleExtension({ dash: true })],
    }),
    new PolygonLayer<Quad>({
      id: "held-outline",
      data: moved ? [moved] : [],
      getPolygon: (q) => q,
      filled: false,
      getLineColor: [255, 255, 255],
      getLineWidth: 2,
      lineWidthUnits: "pixels",
    }),
  ];
  const names = new Map(acquisitions.map((a) => [a.id, a.name]));

  return (
    <div className="map" ref={box}>
      {view ? (
        <>
          <DeckGL
            views={new OrthographicView({ flipY: false })}
            viewState={view}
            onViewStateChange={(e) => setView(e.viewState as OrthographicViewState)}
            // Double-click zoom makes every single click wait ~300 ms to rule out a double click.
            // Moving an image or drawing a box takes the drag; the wheel still zooms.
            controller={{ doubleClickZoom: false, dragPan: !placing && !boxing }}
            layers={layers}
            onClick={(info) =>
              click(
                info.coordinate as Point | undefined,
                info.layer?.id === "markers" ? (info.object as Item).acquisition.id : undefined,
              )
            }
            onHover={(info) => {
              if (placing && !placing.busy && info.coordinate) setPlacing({ ...placing, at: info.coordinate as Point });
            }}
            onDragStart={(info) => {
              const at = info.coordinate as Point | undefined;
              if (boxing && !boxing.busy && at) setBoxing({ id: boxing.id, from: at, to: at });
            }}
            onDrag={(info) => {
              const at = info.coordinate as Point | undefined;
              if (!at) return;
              if (placing && !placing.busy) setPlacing({ ...placing, at });
              if (boxing?.from && !boxing.busy) setBoxing({ ...boxing, to: at });
            }}
            onDragEnd={(info) => {
              const at = info.coordinate as Point | undefined;
              if (placing && at) void put(at);
              if (boxing?.from && at) void search(boxing.from, at);
            }}
            getCursor={({ isHovering }) => (placing || boxing ? "crosshair" : isHovering ? "pointer" : "grab")}
          />
          <Packs
            {...{ packs, project, open, spread, selected, matches, signals, colourOf }}
            onSelect={onTap}
            flagged={new Set(flags.keys())}
            onOpen={setOpen}
          />
          <Decks
            decks={decks}
            names={names}
            openHost={openHost}
            onOpen={(d) => {
              if (d.packed) return show(d.host);
              setByHand(true);
              onSelect(d.host === openHost ? undefined : d.members[0]!.id);
            }}
          />
          <RegisteringLabel registering={registering} items={shown} project={project} size={size} />
          <ScaleBar perPixel={1 / (2 ** (view.zoom as number) * UM)} />
          <Legend kinds={[...new Set(visible.map((i) => kindOf(i.acquisition)))].sort()} incomplete={visible.some((i) => isIncomplete(i.acquisition))} />
          <div className="map-buttons">
            <button type="button" onClick={() => show(reference)}>Overview</button>
            <button type="button" onClick={() => show(selected)} disabled={!selected}>Zoom to selected</button>
            <button type="button" aria-pressed={auto} title="Set brightness and contrast from the image that fills most of the view, and follow as you move" onClick={() => setAuto(!auto)}>
              Auto contrast
            </button>
            {controls}
          </div>
          {front && openHost && !placing && (
            <Fan
              members={stacked.get(openHost)!}
              front={selected!}
              hostName={names.get(openHost)!}
              images={new Map(items.map((i) => [i.acquisition.id, i]))}
              signals={signals}
              margin={margin}
              onMargin={setMargin}
              focus={byHand}
              onFront={onSelect}
              onTap={onTap}
              onPlace={() => {
                show(openHost);
                setPlacing({ id: selected!, host: openHost });
              }}
              onClose={() => {
                setByHand(false);
                onSelect(undefined);
              }}
            />
          )}
          {placing && (
            <div className="placing" role="group" aria-label="Place by hand">
              <span>
                {placing.busy ? "Saving" : placing.host ? <>Click where <strong>{names.get(placing.id)}</strong> belongs on {names.get(placing.host)}. Scroll to zoom in.</> : <>Drag <strong>{names.get(placing.id)}</strong>, or click, where it belongs. Scroll to zoom in.</>}
                {placing.problem && <span role="alert"> {placing.problem}</span>}
              </span>
              <button type="button" onClick={() => { setPlacing(undefined); if (!placing.host) onTool(undefined); }}>Cancel</button>
            </div>
          )}
          {boxing && (
            <div className="placing" role="group" aria-label="Register in a box">
              <span role="status">
                {boxing.busy ? <>Registering <strong>{names.get(boxing.id)}</strong> in the box. This can take a minute.</> : <>Drag a box where <strong>{names.get(boxing.id)}</strong> should be. It is registered only there.</>}
                {boxing.problem && <span role="alert"> {boxing.problem}</span>}
              </span>
              {!boxing.busy && <button type="button" onClick={() => { setBoxing(undefined); onTool(undefined); }}>Cancel</button>}
            </div>
          )}
        </>
      ) : (
        <p className="empty">Waiting for an overview image</p>
      )}
    </div>
  );
}
