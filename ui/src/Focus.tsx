import { type PointerEvent, useEffect, useRef, useState } from "react";
import { formatLength, formatTime } from "./format";
import { previewUrl } from "./previews";
import type { Acquisition, Placement } from "./records";
import "./focus.css";

// What GET /api/focus sends: `View` in focus/view.py. Metres, in stage coordinates unless it says otherwise.
interface Point {
  id: string;
  name: string;
  images: string[];
  time: string;
  x: number;
  y: number;
  defocus: number;
  status: "in focus" | "not confirmed" | "left out";
}
interface Prediction {
  defocus: number | null;
  sigma: number | null;
  change: number | null;
  depth_of_focus: number | null;
  used: string[];
  refused: string[];
  warnings: string[];
}
interface View {
  conditions: { group: number; label: string; points: number }[];
  group: number | null;
  latest: string | null;
  latest_group: number | null;
  time: string | null;
  stage: [number, number] | null;
  positions: string;
  points: Point[];
  covered: boolean[][];
  prediction: Prediction | null;
  next_place: [number, number] | null;
  skipped: number;
  /** Stage to map. With it, the plot is drawn like the map, over the same images */
  to_map: [[number, number, number], [number, number, number]] | null;
}
/** Part of the plot: map coordinates if the view has `to_map`, otherwise stage coordinates */
interface Box {
  left: number;
  bottom: number;
  width: number;
}
interface Marks {
  leaveOut: string[];
  confirm: string[];
}

const SIZE = 320; // of the plot's own units
const REFRESH = 2000; // ms
const SAME = 50e-9; // metres; an image this close to the target shows how good the prediction was
const HIT = 12; // plot units; larger than a point, so it is easy to click
// One hue, dark to light, for low to high defocus on the dark background.
const RAMP = ["#1757ac", "#257de0", "#519ced", "#84b9f3", "#cce3fd"];

const signed = (metres: number) => `${metres < 0 ? "−" : "+"}${Math.abs(metres * 1e9).toFixed(1)} nm`;
const um = (metres: number) => (metres * 1e6).toFixed(3);

function colour(value: number, low: number, high: number): string {
  const at = high > low ? ((value - low) / (high - low)) * (RAMP.length - 1) : (RAMP.length - 1) / 2;
  const n = Math.min(Math.floor(at), RAMP.length - 2);
  return `color-mix(in oklab, ${RAMP[n]}, ${RAMP[n + 1]} ${(at - n) * 100}%)`;
}

function fit(places: [number, number][], margin = 1.3): Box | undefined {
  if (!places.length) return undefined;
  const xs = places.map((p) => p[0]);
  const ys = places.map((p) => p[1]);
  const [left, right, bottom, top] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const width = Math.max(right - left, top - bottom, 0.4e-6) * margin;
  return { left: (left + right - width) / 2, bottom: (bottom + top - width) / 2, width };
}

function load(key: string): Marks {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "");
    if (Array.isArray(saved.leaveOut) && Array.isArray(saved.confirm)) return saved;
  } catch {
    // nothing saved yet
  }
  return { leaveOut: [], confirm: [] };
}

/** The round number of metres closest below a third of the plot. */
function scaleBar(width: number): number {
  const power = 10 ** Math.floor(Math.log10(width / 3));
  return (width / 3 / power >= 5 ? 5 : width / 3 / power >= 2 ? 2 : 1) * power;
}

interface Props {
  session: string;
  acquisitions: Acquisition[];
  placements: Map<string, Placement>;
  /** Signal to draw for each acquisition that has a preview, as on the map */
  signals: Map<string, string>;
  hidden: Set<string>;
  onSelect: (id: string) => void;
}

/** Corners of an image on the map. */
function corners(a: Acquisition, p: Placement): [number, number][] {
  const [[m, n, x], [q, r, y]] = p.pixel_to_specimen!;
  const [w, h] = a.shape!;
  return [[0, 0], [w, 0], [w, h], [0, h]].map(([i, j]) => [m * i! + n * j! + x, q * i! + r * j! + y]);
}

/** Where the focus was set, and what to set at a new place. It suggests a number and changes nothing. */
export function Focus({ session, acquisitions, placements, signals, hidden, onSelect }: Props) {
  const storage = `gloptem-focus-${session}`;
  const [open, setOpen] = useState(false);
  const [marks, setMarks] = useState(() => load(storage));
  const [specimen, setSpecimen] = useState("lamella");
  const [group, setGroup] = useState<number>(); // undefined follows the latest conditions
  const [at, setAt] = useState<[number, number]>();
  const [typed, setTyped] = useState({ x: "", y: "" });
  const [picked, setPicked] = useState<string>();
  const [moved, setMoved] = useState<Box>(); // undefined shows every point
  const [answer, setAnswer] = useState<{ view: View; question: string; box?: Box; mapped: boolean }>();
  const [problem, setProblem] = useState("");
  // The last answer for the target, and the places known when it was given.
  const [given, setGiven] = useState<{ at: [number, number]; defocus: number; known: Set<string> }>();
  const drag = useRef<{ x: number; y: number; box: Box; moved: boolean }>(undefined);

  const query = new URLSearchParams({ specimen });
  for (const id of marks.leaveOut) query.append("leave_out", id);
  for (const id of marks.confirm) query.append("confirm", id);
  if (group !== undefined) query.set("group", String(group));
  if (at) {
    query.set("x", String(at[0]));
    query.set("y", String(at[1]));
  }
  const question = query.toString();
  const view = answer?.view;
  const chart = view?.to_map;
  const mapped = !!chart;
  const toPlot = (x: number, y: number): [number, number] =>
    chart ? [chart[0][0] * x + chart[0][1] * y + chart[0][2], chart[1][0] * x + chart[1][1] * y + chart[1][2]] : [x, y];
  const toStage = (x: number, y: number): [number, number] => {
    if (!chart) return [x, y];
    const [[a, b, e], [c, d, f]] = chart;
    const det = a * d - b * c;
    return [(d * (x - e) - b * (y - f)) / det, (a * (y - f) - c * (x - e)) / det];
  };
  const box = moved ?? fit(view?.points.map((p) => toPlot(p.x, p.y)) ?? []);
  const { left, bottom, width } = box ?? {};

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const asked = left !== undefined && bottom !== undefined && width ? { left, bottom, width } : undefined;
    const area = asked ? `&left=${asked.left}&bottom=${asked.bottom}&width=${asked.width}` : "";
    let timer: number;
    async function ask() {
      try {
        const response = await fetch(`/api/focus?${question}${area}`, { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error();
        const next: View = await response.json();
        if (controller.signal.aborted) return;
        // A box sent before the server knew how to reach the map was in the other coordinates.
        const same = !!next.to_map === mapped;
        if (!same) setMoved(undefined);
        setAnswer({ view: next, question, box: same ? asked : undefined, mapped: !!next.to_map });
        const told = next.prediction?.defocus;
        if (at && told != null) {
          // Keep the first answer until the target changes, so a new image there is judged against what was said before it.
          setGiven((g) =>
            g && g.at === at && next.points.some((p) => !g.known.has(p.id) && Math.hypot(p.x - at[0], p.y - at[1]) <= SAME)
              ? g
              : { at, defocus: told, known: new Set(next.points.map((p) => p.id)) },
          );
        }
        setProblem("");
      } catch {
        if (controller.signal.aborted) return;
        setProblem("Could not work out the focus. Trying again.");
      }
      timer = window.setTimeout(ask, REFRESH);
    }
    timer = window.setTimeout(ask, 100); // wait for a drag to settle
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [open, question, left, bottom, width, mapped]);

  const mark = (p: Point, sharp: boolean) => {
    const rest = (ids: string[]) => ids.filter((id) => !p.images.includes(id));
    const next = {
      leaveOut: sharp ? rest(marks.leaveOut) : [...rest(marks.leaveOut), ...p.images],
      confirm: sharp ? [...rest(marks.confirm), p.id] : rest(marks.confirm),
    };
    setMarks(next);
    localStorage.setItem(storage, JSON.stringify(next));
  };
  const pick = (p: Point) => {
    setPicked(p.id);
    onSelect(p.id);
  };
  const predictAt = (x: number, y: number) => {
    setAt([x, y]);
    setTyped({ x: um(x), y: um(y) });
  };
  const zoom = (by: number) => {
    if (!box) return;
    const [ax, ay] = at ? toPlot(...at) : [NaN, NaN];
    const inside = ax > box.left && ax < box.left + box.width && ay > box.bottom && ay < box.bottom + box.width;
    const [x, y] = inside ? [ax, ay] : [box.left + box.width / 2, box.bottom + box.width / 2];
    const next = Math.min(Math.max(box.width * by, 20e-9), 1e-3);
    setMoved({ left: x - next / 2, bottom: y - next / 2, width: next });
  };
  const changeGroup = (value: string) => {
    setGroup(value === "latest" ? undefined : Number(value));
    setMoved(undefined);
    setAt(undefined);
    setPicked(undefined);
  };

  const points = view?.points ?? [];
  const inFocus = points.filter((p) => p.status === "in focus");
  const low = Math.min(...inFocus.map((p) => p.defocus));
  const high = Math.max(...inFocus.map((p) => p.defocus));
  const current = points.find((p) => p.id === picked);
  const across = (x: number) => (box ? ((x - box.left) / box.width) * SIZE : 0);
  const up = (y: number) => (box ? SIZE - ((y - box.bottom) / box.width) * SIZE : 0);
  /** Stage position to plot units */
  const spot = (x: number, y: number): [number, number] => {
    const [px, py] = toPlot(x, y);
    return [across(px), up(py)];
  };

  // The images beneath, widest first. Ones too small to see in the plot are left out.
  const placed = mapped
    ? acquisitions.flatMap((a) => {
        const p = placements.get(a.id);
        const signal = signals.get(a.id);
        if (!signal || !p?.pixel_to_specimen || !a.shape || !a.pixel_size || hidden.has(a.id)) return [];
        return [{ a, url: previewUrl(a.id, signal), affine: p.pixel_to_specimen, outline: corners(a, p), wide: a.shape[0] * a.pixel_size[0] }];
      })
    : [];
  const reaches = (outline: [number, number][], [x0, x1, y0, y1]: [number, number, number, number]) => {
    const [xs, ys] = [outline.map((c) => c[0]), outline.map((c) => c[1])];
    return Math.max(...xs) >= x0 && Math.min(...xs) <= x1 && Math.max(...ys) >= y0 && Math.min(...ys) <= y1;
  };
  const beneath = box
    ? placed
        .filter((i) => i.wide >= box.width / 15 && reaches(i.outline, [box.left, box.left + box.width, box.bottom, box.bottom + box.width]))
        .sort((a, b) => b.wide - a.wide)
        .slice(0, 60)
    : [];
  // The widest image around the latest point, to choose a target from.
  const lately = view?.points.at(-1);
  const [lx, ly] = lately ? toPlot(lately.x, lately.y) : [NaN, NaN];
  const overview = placed.filter((i) => reaches(i.outline, [lx, lx, ly, ly])).sort((a, b) => b.wide - a.wide)[0];

  const place = (e: PointerEvent<SVGSVGElement>): [number, number] => {
    const edge = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - edge.left) / edge.width) * SIZE, ((e.clientY - edge.top) / edge.height) * SIZE];
  };
  const onPointerMove = (e: PointerEvent<SVGSVGElement>) => {
    const from = drag.current;
    if (!from) return;
    const [x, y] = place(e);
    if (!from.moved && Math.hypot(x - from.x, y - from.y) < 4) return;
    from.moved = true;
    const unit = from.box.width / SIZE;
    setMoved({ ...from.box, left: from.box.left - (x - from.x) * unit, bottom: from.box.bottom + (y - from.y) * unit });
  };
  const onPointerUp = (e: PointerEvent<SVGSVGElement>) => {
    const from = drag.current;
    drag.current = undefined;
    if (!from || from.moved || !box) return;
    const [x, y] = place(e);
    const near = points
      .map((p) => ({ p, away: Math.hypot(spot(p.x, p.y)[0] - x, spot(p.x, p.y)[1] - y) }))
      .filter(({ away }) => away <= HIT)
      .sort((a, b) => a.away - b.away)[0];
    if (near) pick(near.p);
    else predictAt(...toStage(box.left + (x / SIZE) * box.width, box.bottom + ((SIZE - y) / SIZE) * box.width));
  };

  const typedPlace = [typed.x, typed.y].map((v) => (v.trim() ? Number(v) * 1e-6 : NaN));
  const fresh = answer?.question === question && !problem;
  const bar = box && scaleBar(box.width);
  const found = fresh ? view?.prediction : undefined;
  const result = at && given?.at === at ? points.findLast((p) => !given.known.has(p.id) && Math.hypot(p.x - at[0], p.y - at[1]) <= SAME) : undefined;
  // Asked as soon as it happens, while the operator still remembers.
  const unsure = points.at(-1)?.status === "not confirmed" ? points.at(-1) : undefined;
  const next = fresh && at ? view?.next_place : undefined;
  const offPlot = next && spot(...next).some((v) => v < 0 || v > SIZE);
  const showNext = () => {
    if (!next || !box) return;
    const [x, y] = toPlot(...next);
    const [left, bottom] = [Math.min(box.left, x), Math.min(box.bottom, y)];
    const width = Math.max(box.left + box.width, x) - left;
    const height = Math.max(box.bottom + box.width, y) - bottom;
    const wide = Math.max(width, height) * 1.2;
    setMoved({ left: left + width / 2 - wide / 2, bottom: bottom + height / 2 - wide / 2, width: wide });
  };

  return (
    <div className="focus" role="region" aria-label="Focus">
      <div className="section-head">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          Focus <span aria-hidden="true">{open ? "▴" : "▾"}</span>
        </button>
        {open && view && <small>{inFocus.length} of {points.length} places in focus</small>}
      </div>
      {open && problem && <p role="alert">{problem}</p>}
      {open && view && (
        <>
          {box && bar && (
              <div className="focus-plot">
                <svg
                  viewBox={`0 0 ${SIZE} ${SIZE}`}
                  role="group"
                  aria-label="Focus points on the specimen. Click a place to predict its focus"
                  onPointerDown={(e) => {
                    if (e.button !== 0) return;
                    e.currentTarget.setPointerCapture(e.pointerId);
                    const [x, y] = place(e);
                    drag.current = { x, y, box, moved: false };
                  }}
                  onPointerMove={onPointerMove}
                  onPointerUp={onPointerUp}
                  onPointerCancel={() => (drag.current = undefined)}
                >
                  {beneath.map((i) => {
                    const [[a, b, e], [c, d, f]] = i.affine;
                    const s = SIZE / box.width;
                    return (
                      <image
                        key={i.a.id}
                        href={i.url}
                        width={i.a.shape![0]}
                        height={i.a.shape![1]}
                        preserveAspectRatio="none"
                        transform={`matrix(${a * s} ${-c * s} ${b * s} ${-d * s} ${across(e)} ${up(f)})`}
                      />
                    );
                  })}
                  {fresh && answer.box && answer.mapped === mapped && (
                    <g className="covered">
                      {view.covered.flatMap((row, j) =>
                        row.map((yes, i) => {
                          const cell = answer.box!.width / row.length;
                          const size = (cell / box.width) * SIZE;
                          return yes && (
                            <rect
                              key={`${i},${j}`}
                              x={across(answer.box!.left + i * cell)}
                              y={up(answer.box!.bottom + (j + 1) * cell)}
                              width={size}
                              height={size}
                            />
                          );
                        }),
                      )}
                    </g>
                  )}
                  {view.stage && (
                    <path className="stage-now" d={`M${spot(...view.stage).join(" ")}m0-11 11 11-11 11-11-11z`}>
                      <title>Latest stage reading</title>
                    </path>
                  )}
                  {points.map((p) => (
                    <g
                      key={p.id}
                      className="point"
                      role="button"
                      tabIndex={0}
                      aria-pressed={p.id === picked}
                      aria-label={`${p.name}, ${signed(p.defocus)}, ${p.status}`}
                      transform={`translate(${spot(p.x, p.y).join(" ")})`}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          pick(p);
                        }
                      }}
                    >
                      <title>{`${p.name}\n${signed(p.defocus)}, ${p.status}`}</title>
                      {p.id === picked && <circle className="picked" r="9" />}
                      {p.status === "in focus" ? (
                        <circle r="5.5" fill={colour(p.defocus, low, high)} />
                      ) : (
                        <circle className="unused" r="4.5" />
                      )}
                      {p.status === "left out" && <path className="cross" d="M-3-3 3 3M3-3-3 3" />}
                    </g>
                  ))}
                  {next && <circle className="next" cx={spot(...next)[0]} cy={spot(...next)[1]} r="9"><title>Focus here next</title></circle>}
                  {at && (
                    <path className="target" d={`M${spot(...at).join(" ")}m-12 0h8m8 0h8m-12-12v8m0 8v8`} />
                  )}
                </svg>
                <div className="focus-zoom">
                  <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => zoom(0.5)}>+</button>
                  <button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => zoom(2)}>−</button>
                  <button type="button" title="Show every focus point" onClick={() => setMoved(undefined)}>Fit</button>
                  {overview && <button type="button" title={`Show all of ${overview.a.name}`} onClick={() => setMoved(fit(overview.outline, 1))}>Overview</button>}
                </div>
                <div className="scale-bar" style={{ width: `${(bar / box.width) * 100}%` }}>{formatLength(bar)}</div>
              </div>
          )}

          {/* Below the plot, so that the plot never moves under the pointer */}
          <div className="focus-answer" role="status" aria-label="Predicted focus">
            {!at ? (
              <>
                <span className="focus-step">{points.length ? beneath.length ? "Click your target on the image" : "Click your target on the plot" : "Focus near your target and save a STEM image"}</span>
                <small>
                  {points.length
                    ? "You get the defocus to set there before the beam reaches it."
                    : view.conditions.length
                      ? "Nothing was focused on since the tilt, height or optics changed."
                      : "Each saved image becomes a point here."}
                </small>
              </>
            ) : !found ? (
              <span className="focus-step">{problem ? "No prediction" : "Working it out"}</span>
            ) : found.defocus === null || found.sigma === null ? (
              <>
                <span className="focus-step">No prediction yet</span>
                {found.refused.map((why) => <small key={why}>{why}</small>)}
              </>
            ) : (
              <>
                <small>Set defocus to</small>
                <strong>{signed(found.defocus)}</strong>
                <span className="focus-change">
                  {found.change !== null && <b>{found.change < 0 ? "▼" : "▲"} {signed(found.change)} from the last focus</b>}
                  <span>± {(found.sigma * 1e9).toFixed(0)} nm</span>
                </span>
                {found.warnings.length > 0 && (
                  <ul className="focus-warnings" aria-label="Warnings">
                    {found.warnings.map((w) => <li key={w}>{w}</li>)}
                  </ul>
                )}
              </>
            )}
            {next && (
              <span className="focus-next">
                <i aria-hidden="true" />
                <span>Focus next at the dashed ring, {um(next[0])}, {um(next[1])} µm</span>
                {offPlot && <button type="button" onClick={showNext}>Show</button>}
              </span>
            )}
            {result && given && (
              <span className="focus-result">You set {signed(result.defocus)} here. The prediction was {Math.abs((given.defocus - result.defocus) * 1e9).toFixed(1)} nm off.</span>
            )}
          </div>

          {unsure && unsure.id !== picked && (
            <div className="focus-ask">
              <span>You moved without changing the defocus. Is this place in focus?</span>
              <div className="focus-buttons">
                <button type="button" onClick={() => mark(unsure, true)}>Yes</button>
                <button type="button" onClick={() => mark(unsure, false)}>No</button>
              </div>
            </div>
          )}

          {current && (
            <div className="focus-ask">
              <span className="name" title={current.name}>{current.name}</span>
              <small>
                {signed(current.defocus)} at {formatTime(current.time)}
                {current.images.length > 1 && `, ${current.images.length} images`}
                {current.status === "not confirmed" && ". The stage moved here but the defocus was not changed"}
              </small>
              <div className="focus-buttons" role="group" aria-label="Was it in focus?">
                <button type="button" aria-pressed={current.status === "in focus"} onClick={() => mark(current, true)}>In focus</button>
                <button type="button" aria-pressed={current.status === "left out"} onClick={() => mark(current, false)}>Not in focus</button>
                <button type="button" className="plain" onClick={() => setPicked(undefined)}>Close</button>
              </div>
            </div>
          )}

          {box && (
              <ul className="focus-key" aria-label="Focus key">
                {inFocus.length > 0 && (
                  <li className="ramp">
                    {signed(low)}
                    <span style={{ background: `linear-gradient(to right, ${RAMP.join(", ")})` }} />
                    {signed(high)}
                  </li>
                )}
                {points.some((p) => p.status === "not confirmed") && (
                  <li><svg width="12" height="12" viewBox="-6 -6 12 12"><circle className="unused" r="4.5" /></svg>Not confirmed</li>
                )}
                {points.some((p) => p.status === "left out") && <li>
                  <svg width="12" height="12" viewBox="-6 -6 12 12"><circle className="unused" r="4.5" /><path className="cross" d="M-3-3 3 3M3-3-3 3" /></svg>
                  Left out
                </li>}
                <li><svg width="12" height="12"><rect className="covered-key" width="12" height="12" /></svg>Enough points around</li>
                {view.stage && (
                  <li><svg width="14" height="14" viewBox="-7 -7 14 14"><path className="stage-now" d="M0-6 6 0 0 6-6 0z" /></svg>Stage</li>
                )}
              </ul>
          )}

          <details className="focus-more">
            <summary>Coordinates, conditions and list</summary>
            {view.conditions.length > 0 && (
              <form
                className="focus-place"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (typedPlace.every(Number.isFinite)) setAt([typedPlace[0]!, typedPlace[1]!]);
                }}
              >
                <label>Stage x<input inputMode="text" value={typed.x} onChange={(e) => setTyped({ ...typed, x: e.target.value })} /></label>
                <label>y<input inputMode="text" value={typed.y} onChange={(e) => setTyped({ ...typed, y: e.target.value })} /></label>
                µm
                <button type="submit" disabled={!typedPlace.every(Number.isFinite)}>Predict</button>
              </form>
            )}
            {view.stage && <button type="button" onClick={() => predictAt(...view.stage!)}>Use the latest stage position</button>}
            <div className="focus-options">
              <label>
                Conditions
                <select value={group ?? "latest"} onChange={(e) => changeGroup(e.target.value)}>
                  <option value="latest">Latest{view.latest ? `: ${view.latest}` : ""}</option>
                  {view.conditions.filter((c) => c.group !== view.latest_group).map((c) => (
                    <option key={c.group} value={c.group}>{c.label} ({c.points} {c.points === 1 ? "place" : "places"})</option>
                  ))}
                </select>
              </label>
              <label>
                Specimen
                <select value={specimen} onChange={(e) => setSpecimen(e.target.value)}>
                  <option value="lamella">Lamella</option>
                  <option value="membrane">Membrane</option>
                </select>
              </label>
            </div>
            {found && found.defocus !== null && (
              <dl>
                <dt>Target</dt><dd>{um(at![0])}, {um(at![1])} µm</dd>
                {found.depth_of_focus !== null && <><dt>Focus depth</dt><dd>about {formatLength(found.depth_of_focus)}</dd></>}
                <dt>From</dt><dd>{found.used.length} {found.used.length === 1 ? "place" : "places"}, by {view.positions}</dd>
                {view.time && <><dt>As of</dt><dd>{formatTime(view.time)}</dd></>}
              </dl>
            )}
            {points.length > 0 && (
              <table>
                <thead><tr><th>Time</th><th>x, y (µm)</th><th>Defocus</th><th>Status</th></tr></thead>
                <tbody>
                  {points.map((p) => (
                    <tr key={p.id} title={p.name}>
                      <td>{formatTime(p.time).slice(0, 8)}</td><td>{um(p.x)}, {um(p.y)}</td><td>{signed(p.defocus)}</td><td>{p.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <small>In focus and Not in focus are remembered by this browser, not saved in the session.</small>
          </details>
          <small>The ± is untested on the microscope and may be too small. Confirm on a nearby place first.</small>
        </>
      )}
    </div>
  );
}
