import { type MouseEvent, type ReactNode, type SVGProps, useEffect, useMemo, useState } from "react";
import "./cube.css";

/** What `/cube` says about a spectrum image or a 4D-STEM scan. */
interface Info {
  kind: "eels" | "4dstem";
  rows: number;
  columns: number;
  /** One length for a spectrum, rows and columns of a pattern */
  signal: number[];
  /** Held in memory after the first look, so that changing a mask is quick */
  fits: boolean;
  energy?: { first: number; step: number };
  bright_field?: { column: number; row: number; radius: number };
}

/** Left, top, right, bottom in scan pixels, the right and bottom not included. `null` is the whole scan. */
type Box = [number, number, number, number] | null;
interface Floats {
  values: Float32Array;
  shape: number[];
  count: number;
  /** How long the server took */
  seconds?: number;
}

/** Raw float32 numbers from the server. `null` once it is known that there are none, `undefined` while waiting. */
function useFloats(url: string | undefined): Floats | null | undefined {
  const [found, setFound] = useState<{ url: string; floats: Floats | null }>();
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    (async () => {
      const response = await fetch(url, { signal: controller.signal });
      if (!response.ok) throw new Error(String(response.status));
      const values = new Float32Array(await response.arrayBuffer());
      const shape = (response.headers.get("X-Shape") ?? String(values.length)).split(",").map(Number);
      const count = Number(response.headers.get("X-Count") ?? 1);
      const seconds = response.headers.has("X-Seconds") ? Number(response.headers.get("X-Seconds")) : undefined;
      if (!controller.signal.aborted) setFound({ url, floats: { values, shape, count, seconds } });
    })().catch(() => controller.signal.aborted || setFound({ url, floats: null }));
    return () => controller.abort();
  }, [url]);
  return found && found.url === url ? found.floats : undefined;
}

/** Wait until a value has stopped changing, so that dragging a slider does not read the whole file each step. */
function useSettled<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [JSON.stringify(value), ms]);
  return settled;
}

const query = (values: Record<string, number | undefined>) =>
  Object.entries(values)
    .filter(([, v]) => v !== undefined && Number.isFinite(v))
    .map(([k, v]) => `${k}=${v}`)
    .join("&");

/** The levels that show most of the picture: the 1st and 99th percentile of a sample of it. */
function range(values: ArrayLike<number>): [number, number] {
  const step = Math.max(1, Math.floor(values.length / 20000));
  const sample: number[] = [];
  for (let i = 0; i < values.length; i += step) if (Number.isFinite(values[i]!)) sample.push(values[i]!);
  sample.sort((a, b) => a - b);
  if (!sample.length) return [0, 1];
  const [low, high] = [sample[Math.floor(sample.length * 0.01)]!, sample[Math.floor(sample.length * 0.99)]!];
  return high > low ? [low, high] : [sample[0]!, sample[sample.length - 1]! + 1e-9];
}

/** Numbers as a grey picture, one pixel to each, as a data URL. */
function useGrey(values: Float32Array | undefined, width: number, height: number, log?: boolean): string | undefined {
  return useMemo(() => {
    if (!values) return undefined;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    if (!context) return undefined;
    const shown = log ? values.map((v) => Math.log1p(Math.max(v, 0))) : values;
    const [low, high] = range(shown);
    const image = context.createImageData(width, height);
    for (let i = 0; i < width * height; i++) {
      const grey = Math.max(0, Math.min(255, ((shown[i]! - low) / (high - low)) * 255));
      image.data.set([grey, grey, grey, 255], i * 4);
    }
    context.putImageData(image, 0, 0);
    return canvas.toDataURL();
  }, [values, width, height, log]);
}

/** Where a mouse event is in the SVG's own units, so the picture and what is drawn on it share one scale. */
function at(e: MouseEvent<SVGSVGElement>): [number, number] {
  const svg = e.currentTarget;
  const point = svg.createSVGPoint();
  point.x = e.clientX;
  point.y = e.clientY;
  const here = point.matrixTransform(svg.getScreenCTM()!.inverse());
  return [here.x, here.y];
}

const inside = ([x, y]: [number, number], width: number, height: number): [number, number] => [
  Math.max(0, Math.min(width - 1, Math.floor(x))),
  Math.max(0, Math.min(height - 1, Math.floor(y))),
];

const took = (s: number) => (s < 1 ? `${Math.max(1, Math.round(s * 1000))} ms` : `${s.toFixed(1)} s`);

/** Seconds since `active` last became true, to one decimal. */
function useElapsed(active: boolean): number {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) return;
    const start = performance.now();
    setSeconds(0);
    const t = setInterval(() => setSeconds((performance.now() - start) / 1000), 100);
    return () => clearInterval(t);
  }, [active]);
  return seconds;
}

/** A yellow shade over a pane that is being updated. It appears only if that takes longer than a moment, so quick updates show nothing. */
function Tint() {
  return <div className="tint" aria-hidden="true" />;
}

/** Says that something is being read and what, with a clock, over whatever is already in the pane. */
function Busy({ what, detail, after = 0 }: { what: string; detail?: string; after?: number }) {
  const seconds = useElapsed(true);
  return (
    <div className="busy" role="status" style={{ animationDelay: `${after}ms` }}>
      <span className="busy-bar" />
      <span className="spinner" />
      <strong>
        {what} <span className="clock">{seconds.toFixed(1)} s</span>
      </strong>
      {detail && <small>{detail}</small>}
    </div>
  );
}

type Handlers = Pick<SVGProps<SVGSVGElement>, "onMouseDown" | "onMouseUp" | "onMouseLeave" | "onClick" | "onPointerDown" | "onPointerMove" | "onPointerUp" | "style">;

/** A picture that keeps its shape in its space, with room for marks over it. */
function Frame({ url, width, height, children, ...handlers }: { url?: string; width: number; height: number; children?: ReactNode } & Handlers) {
  return (
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet" {...handlers}>
      {url && <image href={url} width={width} height={height} style={{ imageRendering: "pixelated" }} />}
      {children}
    </svg>
  );
}

/** What the viewer lays out as cards: each is the inside of a card, with a short note for its header. */
export interface Parts {
  virtual: ReactNode;
  virtualNote?: string;
  /** "Spectrum" or "Diffraction pattern" */
  signalTitle: string;
  signal: ReactNode;
}

interface Props {
  /** `/api/.../acquisitions/<id>` */
  of: string;
  /** Lays the parts out. They share one state, so they must be shown together. */
  children: (parts: Parts) => ReactNode;
}

/**
 * A look inside an EELS or 4D-STEM scan, for inspecting and not for analysis. One number for each scan position (the virtual
 * image): click it to see one position, drag to average a box, or ask for the whole scan. Beside it, the spectrum or diffraction
 * pattern of that choice; for a spectrum drag to choose the energies the virtual image adds up, and for a pattern choose the ring.
 */
export function CubeView({ of, children }: Props) {
  const [info, setInfo] = useState<Info | null>();
  const [box, setBox] = useState<Box>(null);
  const [drag, setDrag] = useState<[number, number]>();
  const [window, setWindow] = useState<[number, number]>(); // channels, for a spectrum
  const [ring, setRing] = useState<{ column: number; row: number; inner: number; outer: number }>();
  const [log, setLog] = useState(true); // for a pattern, whose bright field is far brighter than the rest
  const [logSpectrum, setLogSpectrum] = useState(false);
  useEffect(() => {
    setInfo(undefined);
    setBox(null);
    setWindow(undefined);
    setRing(undefined);
    fetch(`${of}/cube`)
      .then((r) => (r.ok ? (r.json() as Promise<Info>) : null))
      .then(setInfo)
      .catch(() => setInfo(null));
  }, [of]);

  const bf = info?.bright_field;
  const shown = ring ?? (bf && { column: bf.column, row: bf.row, inner: 0, outer: bf.radius });
  const wait = info?.fits ? 60 : 400; // in memory a new mask takes milliseconds; otherwise it reads the whole file again
  const settledWindow = useSettled(window, wait);
  const settledRing = useSettled(shown, wait);
  const energy = (channel: number) => (info?.energy ? info.energy.first + info.energy.step * channel : channel);
  const virtualUrl =
    info ? `${of}/cube/virtual?${
      info.kind === "eels"
        ? query({ low: settledWindow && energy(settledWindow[0]), high: settledWindow && energy(settledWindow[1]) })
        : query({ ...settledRing })
    }` : undefined;
  const virtual = useFloats(virtualUrl);
  const [kept, setKept] = useState<Float32Array>(); // the last virtual image, shown dimmed while the next is read
  useEffect(() => {
    if (virtual) setKept(virtual.values);
  }, [virtual]);
  useEffect(() => setKept(undefined), [of]);
  const virtualGrey = useGrey(virtual?.values ?? kept, info?.columns ?? 1, info?.rows ?? 1);
  const signal = useFloats(info ? `${of}/cube/signal?${box ? query({ left: box[0], top: box[1], right: box[2], bottom: box[3] }) : ""}` : undefined);
  const [keptSignal, setKeptSignal] = useState<Float32Array>();
  useEffect(() => {
    if (signal) setKeptSignal(signal.values);
  }, [signal]);
  useEffect(() => setKeptSignal(undefined), [of]);

  const patternGrey = useGrey(info?.kind === "4dstem" ? (signal?.values ?? keptSignal) : undefined, info?.signal[1] ?? 1, info?.signal[0] ?? 1, log);

  if (info === undefined || info === null) {
    const none =
      info === null ? (
        <p className="nothing">The raw file is not here, so there is nothing to look inside</p>
      ) : (
        <div className="cube-part">
          <div className="pane">
            <Busy what="Opening the file" detail="Reading it into memory the first time" />
          </div>
        </div>
      );
    return <>{children({ virtual: none, signalTitle: "Spectrum or pattern", signal: none })}</>;
  }

  const { rows, columns } = info;
  const choose = (end: [number, number]) => {
    if (!drag) return;
    const [x0, x1] = [Math.min(drag[0], end[0]), Math.max(drag[0], end[0]) + 1];
    const [y0, y1] = [Math.min(drag[1], end[1]), Math.max(drag[1], end[1]) + 1];
    setBox([x0, y0, x1, y1]);
    setDrag(undefined);
  };
  const live: Box = drag ? [drag[0], drag[1], drag[0] + 1, drag[1] + 1] : box;
  const what = !box
    ? `Average of the whole scan${signal ? ` (${signal.count} of ${rows * columns} positions)` : ""}`
    : box[2] - box[0] === 1 && box[3] - box[1] === 1
      ? `Position column ${box[0]}, row ${box[1]}`
      : `Average of ${(box[2] - box[0]) * (box[3] - box[1])} positions, columns ${box[0]}–${box[2] - 1}, rows ${box[1]}–${box[3] - 1}`;

  const virtualBody = (
    <div className="cube-part">
      <div className="pane" aria-label="Virtual image">
        {virtual === null && <p className="nothing">Could not be made</p>}
        <Frame
          url={virtualGrey}
          width={columns}
          height={rows}
          onMouseDown={(e) => setDrag(inside(at(e), columns, rows))}
          onMouseUp={(e) => choose(inside(at(e), columns, rows))}
          onMouseLeave={() => setDrag(undefined)}
        >
          {live && <rect x={live[0]} y={live[1]} width={live[2] - live[0]} height={live[3] - live[1]} className="pick" />}
        </Frame>
        {virtual === undefined &&
          (kept ? (
            info.fits ? (
              <Tint />
            ) : (
              <Busy
                what="Reading the whole file again"
                detail="This scan is too big to keep in memory, so every new mask needs a pass over it"
                after={300}
              />
            )
          ) : (
            <Busy
              what="Reading the file"
              detail={info.fits ? "The first look reads it into memory. After that, changing a mask is quick" : "This scan is too big to keep in memory, so every new mask reads it all"}
            />
          ))}
      </div>
      <div className="controls">
        <span>{what}</span>
        <button type="button" disabled={!box} onClick={() => setBox(null)}>Whole scan</button>
      </div>
    </div>
  );

  const signalBody = (
    <div className="cube-part">
      {info.kind === "eels" ? (
        <SpectrumPlot
          values={signal?.values ?? keptSignal}
          loading={signal === undefined}
          window={window}
          onWindow={setWindow}
          label={energy}
          unit={info.energy ? "eV" : "channel"}
          log={logSpectrum}
        />
      ) : (
        <div className="pane" aria-label="Diffraction pattern">
          {signal === null && <p className="nothing">Could not be read</p>}
          {signal === undefined && (keptSignal ? <Tint /> : <Busy what="Reading the pattern" />)}
          {(signal ?? keptSignal) && shown && (
            <RingMask url={patternGrey} width={info.signal[1]!} height={info.signal[0]!} ring={shown} onRing={setRing} />
          )}
        </div>
      )}
      <div className="controls">
        {info.kind === "eels" ? (
          <>
            <span>{signal?.count ? `${signal.count} position${signal.count > 1 ? "s" : ""}` : ""}</span>
            <label><input type="checkbox" checked={logSpectrum} onChange={(e) => setLogSpectrum(e.target.checked)} /> Log scale</label>
            <button type="button" disabled={!window} onClick={() => setWindow(undefined)}>All energies</button>
          </>
        ) : (
          shown &&
          bf && (
            <>
              <label><input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} /> Log scale</label>
              <label>Inner <input type="number" min={0} step={1} value={Math.round(shown.inner)} onChange={(e) => setRing({ ...shown, inner: Math.max(0, +e.target.value) })} /></label>
              <label>Outer <input type="number" min={1} step={1} value={Math.round(shown.outer)} onChange={(e) => setRing({ ...shown, outer: Math.max(1, +e.target.value) })} /></label>
              <small>Drag the ring's edge to resize it, or inside it to move it</small>
              <button type="button" onClick={() => setRing({ column: bf.column, row: bf.row, inner: 0, outer: bf.radius })}>Bright field</button>
              <button type="button" onClick={() => setRing({ column: bf.column, row: bf.row, inner: bf.radius * 1.5, outer: Math.max(info.signal[0]!, info.signal[1]!) })}>Dark field</button>
            </>
          )
        )}
      </div>
    </div>
  );

  const mask =
    info.kind === "eels"
      ? window
        ? `${energy(window[0]).toFixed(0)}–${energy(window[1]).toFixed(0)} eV`
        : "all energies"
      : shown
        ? `ring ${shown.inner.toFixed(0)}–${shown.outer.toFixed(0)} px`
        : undefined;
  const virtualNote = [mask, virtual?.seconds !== undefined && `made in ${took(virtual.seconds)}`].filter(Boolean).join(" · ") || undefined;
  return <>{children({ virtual: virtualBody, virtualNote, signalTitle: info.kind === "eels" ? "Spectrum" : "Diffraction pattern", signal: signalBody })}</>;
}

/** How close, in screen pixels, a pointer must be to an edge to take hold of it. */
const GRAB = 8;

/** User units in the SVG for one screen pixel across. */
const perPixel = (e: MouseEvent<SVGSVGElement>) => 1 / e.currentTarget.getScreenCTM()!.a;

interface Ring {
  column: number;
  row: number;
  inner: number;
  outer: number;
}

type Part = "move" | "outer" | "inner";
const RING_CURSOR: Record<Part, string> = { move: "move", outer: "nwse-resize", inner: "nwse-resize" };

/**
 * The ring a virtual image adds up, drawn over the pattern with a handle for each thing that can be changed: the cross in
 * the middle and anywhere inside move all of it, and the dots on the edges change that radius alone. The cursor says which
 * one the pointer is over, and the one being dragged stays lit.
 */
function RingMask({ url, width, height, ring, onRing }: { url?: string; width: number; height: number; ring: Ring; onRing: (r: Ring) => void }) {
  const [held, setHeld] = useState<{ part: Part; dx: number; dy: number }>();
  const [over, setOver] = useState<Part | null>(null);
  const [cx, cy] = [ring.column + 0.5, ring.row + 0.5];
  const part = (e: MouseEvent<SVGSVGElement>): { part: Part | null; x: number; y: number } => {
    const [x, y] = at(e);
    const [d, tolerance] = [Math.hypot(x - cx, y - cy), GRAB * perPixel(e)];
    if (ring.inner > 0 && Math.abs(d - ring.inner) <= tolerance) return { part: "inner", x, y };
    if (Math.abs(d - ring.outer) <= tolerance) return { part: "outer", x, y };
    return { part: d < ring.outer ? "move" : null, x, y };
  };
  const tenth = (v: number) => Math.round(v * 10) / 10;
  const dot = Math.max(width, height) / 45; // a dot a few screen pixels across, however the picture is scaled
  const angle = -Math.PI / 4;
  const lit = held?.part ?? over;
  return (
    <Frame
      url={url}
      width={width}
      height={height}
      style={{ cursor: held ? "grabbing" : over ? RING_CURSOR[over] : "default", touchAction: "none" }}
      onPointerDown={(e) => {
        const found = part(e);
        if (!found.part) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        setHeld({ part: found.part, dx: found.x - cx, dy: found.y - cy });
      }}
      onPointerMove={(e) => {
        const { part: now, x, y } = part(e);
        if (!held) return setOver(now);
        const r = Math.hypot(x - cx, y - cy);
        if (held.part === "move") onRing({ ...ring, column: tenth(x - held.dx - 0.5), row: tenth(y - held.dy - 0.5) });
        else if (held.part === "outer") onRing({ ...ring, outer: Math.max(tenth(r), ring.inner + 1) });
        else onRing({ ...ring, inner: Math.max(0, Math.min(tenth(r), ring.outer - 1)) });
      }}
      onPointerUp={() => setHeld(undefined)}
      onMouseLeave={() => setOver(null)}
    >
      <circle cx={cx} cy={cy} r={ring.outer} className={lit === "move" ? "pick body lit" : "pick body"} />
      <circle cx={cx} cy={cy} r={ring.outer} className={lit === "outer" ? "pick lit" : "pick"} />
      {ring.inner > 0 && <circle cx={cx} cy={cy} r={ring.inner} className={lit === "inner" ? "pick lit" : "pick"} />}
      <path d={`M${cx - dot} ${cy}H${cx + dot}M${cx} ${cy - dot}V${cy + dot}`} className={lit === "move" ? "pick lit" : "pick"} />
      <circle cx={cx + ring.outer * Math.cos(angle)} cy={cy + ring.outer * Math.sin(angle)} r={dot * 0.6} className={lit === "outer" ? "grip lit" : "grip"} />
      {ring.inner > 0 && <circle cx={cx + ring.inner * Math.cos(angle)} cy={cy + ring.inner * Math.sin(angle)} r={dot * 0.6} className={lit === "inner" ? "grip lit" : "grip"} />}
    </Frame>
  );
}

interface PlotProps {
  values?: Float32Array;
  window?: [number, number];
  onWindow: (w: [number, number] | undefined) => void;
  label: (channel: number) => number;
  unit: string;
  log: boolean;
  /** The values shown are the last ones, and new ones are on their way */
  loading?: boolean;
}

type Piece = "left" | "right" | "move" | "new";
const WINDOW_CURSOR: Record<Piece, string> = { left: "ew-resize", right: "ew-resize", move: "grab", new: "crosshair" };

/**
 * A spectrum as a line, with the energy window drawn over it. Its two edges are handles that resize it, dragging inside moves
 * it whole, dragging anywhere else draws a new one, and a click there clears it. The cursor says which of these is under the
 * pointer, and the edges stay lit while they are held.
 */
function SpectrumPlot({ values, window, onWindow, label, unit, log, loading }: PlotProps) {
  const [held, setHeld] = useState<{ piece: Piece; from: number; was?: [number, number] }>();
  const [over, setOver] = useState<Piece>("new");
  if (!values) {
    return (
      <div className="pane" aria-label="Spectrum">
        <Busy what="Reading the spectrum" />
      </div>
    );
  }
  const n = values.length;
  const shown = log ? values.map((v) => Math.log1p(Math.max(v, 0))) : values;
  let [low, high] = [Infinity, -Infinity];
  for (const v of shown) [low, high] = [Math.min(low, v), Math.max(high, v)];
  const scale = (v: number) => 98 - ((v - low) / Math.max(high - low, 1e-30)) * 96;
  const points = Array.from(shown, (v, i) => `${i + 0.5},${scale(v)}`).join(" ");
  const clamp = (v: number, least: number, most: number) => Math.max(least, Math.min(most, v));
  const piece = (e: MouseEvent<SVGSVGElement>): Piece => {
    const x = at(e)[0];
    const tolerance = GRAB * perPixel(e);
    if (!window) return "new";
    if (Math.abs(x - window[0]) <= tolerance) return "left";
    if (Math.abs(x - (window[1] + 1)) <= tolerance) return "right";
    return x > window[0] && x < window[1] + 1 ? "move" : "new";
  };
  const lit = (p: Piece) => (held ? held.piece === p : over === p);
  return (
    <div className="pane plot" aria-label="Spectrum">
      {loading && <Tint />}
      <svg
        viewBox={`0 0 ${n} 100`}
        preserveAspectRatio="none"
        style={{ cursor: held ? (held.piece === "move" ? "grabbing" : WINDOW_CURSOR[held.piece]) : WINDOW_CURSOR[over], touchAction: "none" }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          setHeld({ piece: piece(e), from: at(e)[0], was: window });
        }}
        onPointerMove={(e) => {
          const x = at(e)[0];
          if (!held) return setOver(piece(e));
          const was = held.was;
          if (held.piece === "new") {
            const [a, b] = [clamp(Math.floor(held.from), 0, n - 1), clamp(Math.floor(x), 0, n - 1)];
            if (a !== b) onWindow([Math.min(a, b), Math.max(a, b)]);
          } else if (was && held.piece === "left") {
            onWindow([Math.min(clamp(Math.round(x), 0, n - 1), was[1]), was[1]]);
          } else if (was && held.piece === "right") {
            onWindow([was[0], Math.max(clamp(Math.round(x) - 1, 0, n - 1), was[0])]);
          } else if (was) {
            const start = clamp(was[0] + Math.round(x - held.from), 0, n - 1 - (was[1] - was[0]));
            onWindow([start, start + was[1] - was[0]]);
          }
        }}
        onPointerUp={(e) => {
          if (held?.piece === "new" && Math.abs(at(e)[0] - held.from) < 2 * perPixel(e)) onWindow(undefined); // a click clears it
          setHeld(undefined);
        }}
        onMouseLeave={() => setOver("new")}
      >
        {window && (
          <>
            <rect x={window[0]} y={0} width={window[1] - window[0] + 1} height={100} className={lit("move") ? "window lit" : "window"} />
            {[window[0], window[1] + 1].map((x, i) => (
              <g key={i} className={lit(i ? "right" : "left") ? "edge lit" : "edge"}>
                <line x1={x} x2={x} y1={0} y2={100} />
                <line x1={x} x2={x} y1={40} y2={60} className="grip-bar" />
              </g>
            ))}
          </>
        )}
        <polyline points={points} fill="none" vectorEffect="non-scaling-stroke" className="line" />
      </svg>
      <span className="axis">
        <small>{label(0).toFixed(0)}</small>
        <small>{window ? "drag the edges to resize, inside to move, outside for a new one" : `drag across to choose the ${unit === "eV" ? "energies" : "channels"} the image adds up`}</small>
        <small>{label(n - 1).toFixed(0)} {unit}</small>
      </span>
    </div>
  );
}
