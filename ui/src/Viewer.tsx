import { type OrthographicViewState, OrthographicView } from "@deck.gl/core";
import DeckGL from "@deck.gl/react";
import { type FormEvent, type MouseEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useApi } from "./api";
import { ContrastLayer, shade } from "./Contrast";
import { CubeView } from "./Cube";
import { isIncomplete, scannedPercent } from "./flags";
import { formatDate, formatLength, formatPoint } from "./format";
import { ScaleBar } from "./Map";
import { type Levels, previewUrl, signalLabel } from "./previews";
import type { Acquisition, Note } from "./records";
import { comment } from "./session";
import "./viewer.css";

type Point = [number, number];
/** Left, top, right, bottom */
type Box = [number, number, number, number];
interface Picture {
  bitmap: ImageBitmap;
  levels?: Levels & { bounds?: Box; source?: "raw" | "preview"; scaled?: boolean };
}

/** A picture with its intensity range. `null` once it is known that there is none. */
function usePicture(url: string | undefined): Picture | null | undefined {
  const [found, setFound] = useState<{ url: string; picture: Picture | null }>();
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    (async () => {
      const response = await fetch(url, { signal: controller.signal });
      if (!response.ok) throw new Error(String(response.status));
      const header = response.headers.get("X-Levels");
      const bitmap = await createImageBitmap(await response.blob(), { colorSpaceConversion: "none" });
      if (!controller.signal.aborted) setFound({ url, picture: { bitmap, levels: header ? JSON.parse(header) : undefined } });
    })().catch(() => controller.signal.aborted || setFound({ url, picture: null }));
    return () => controller.abort();
  }, [url]);
  return found && found.url === url ? found.picture : undefined;
}

interface CanvasProps {
  picture: Picture;
  /** More detail for the same area, drawn instead once it is here */
  finer?: Picture | null;
  bounds: Box;
  /** Ask for more detail: the view has come closer than the picture's own pixels */
  onClose?: () => void;
  /** Words for a place in the picture */
  tell?: (at: Point) => string | undefined;
  bar?: (perPixel: number) => ReactNode;
  children?: ReactNode;
}

const ACROSS = 1000; // the longer side in drawing units, so that zoom levels stay ordinary numbers

/** A picture to zoom, move and adjust. It fits its card again whenever the card changes size. */
function Canvas({ picture, finer, bounds: [left, top, right, bottom], onClose, tell, bar, children }: CanvasProps) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<Point>();
  const [view, setView] = useState<OrthographicViewState>();
  const [gain, setGain] = useState(1);
  const [brightness, setBrightness] = useState(0);
  const [told, setTold] = useState<string>();
  const unit = ACROSS / Math.max(right - left, bottom - top);
  const [w, h] = [(right - left) * unit, (bottom - top) * unit];
  useEffect(() => {
    const observer = new ResizeObserver(([e]) => e && setSize([e.contentRect.width, e.contentRect.height]));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);
  const least = size && Math.log2(Math.min(size[0] / w, size[1] / h));
  const fit = () => least !== undefined && Number.isFinite(least) && setView({ target: [w / 2, h / 2, 0], zoom: least, minZoom: least - 1, maxZoom: least + 12 });
  useEffect(() => void fit(), [size?.[0], size?.[1], w, h]);
  const scale = 2 ** ((view?.zoom as number | undefined) ?? 0);
  const close = !!view && scale * w * devicePixelRatio > picture.bitmap.width * 1.2;
  useEffect(() => {
    if (close) onClose?.();
  }, [close]);

  const drawn = close && finer ? finer : picture;
  const { low, high } = picture.levels ?? { low: 0, high: 1 }; // of the coarser one for both, so that nothing jumps
  const layer = new ContrastLayer({
    id: "picture",
    image: drawn.bitmap,
    bounds: [0, h, w, 0],
    ...shade(drawn.levels ?? { minimum: 0, maximum: 1 }, low, high, gain, brightness),
  });
  return (
    <>
      <div className="canvas" ref={box}>
        {view && (
          <DeckGL
            views={new OrthographicView({ flipY: true })}
            viewState={view}
            onViewStateChange={(e) => setView(e.viewState as OrthographicViewState)}
            controller={{ doubleClickZoom: false }}
            layers={[layer]}
            onHover={({ coordinate: at }) => tell && setTold(at && at[0]! >= 0 && at[1]! >= 0 && at[0]! <= w && at[1]! <= h ? tell([left + at[0]! / unit, top + at[1]! / unit]) : undefined)}
            getCursor={({ isDragging }) => (isDragging ? "grabbing" : tell ? "crosshair" : "grab")}
          />
        )}
        {view && bar?.(1 / (scale * unit))}
        {told && <output className="told">{told}</output>}
      </div>
      <div className="adjust">
        <label>Contrast<input type="range" min="0.2" max="6" step="0.05" value={gain} onChange={(e) => setGain(e.target.valueAsNumber)} /></label>
        <label>Brightness<input type="range" min="-100" max="100" value={brightness} onChange={(e) => setBrightness(e.target.valueAsNumber)} /></label>
        <button type="button" onClick={() => { setGain(1); setBrightness(0); fit(); }}>Reset</button>
        {children}
      </div>
    </>
  );
}

const perNm = (g: number) => `${Number((g * 1e-9).toPrecision(3))} nm⁻¹`;
const degrees = (a: number) => `${((a * 180) / Math.PI).toFixed(2)}°`;
const micrometres = (x: number) => `${(x * 1e6).toFixed(3)} µm`;
const seconds = (t: number) => (t < 1e-3 ? `${Number((t * 1e6).toPrecision(3))} µs` : t < 1 ? `${Number((t * 1e3).toPrecision(3))} ms` : `${Number(t.toPrecision(3))} s`);

/** Everything recorded about an image, without what the file did not say. */
function recorded(a: Acquisition, levels?: Levels): [string, string][] {
  const { stage: s, optics: o } = a;
  const row = <T,>(name: string, value: T | null | undefined, say: (value: T) => string = String): [string, string][] =>
    value === null || value === undefined ? [] : [[name, say(value)]];
  return [
    ...row("Taken", a.time_start, formatDate),
    ...row("Duration", a.time_end, (end) => seconds((Date.parse(end) - Date.parse(a.time_start)) / 1000)),
    ...row("Field of view", a.shape && a.pixel_size && ([a.shape[0] * a.pixel_size[0], a.shape[1] * a.pixel_size[1]] as Point), (f) => f.map(formatLength).join(" × ")),
    ...row("Pixel size", a.pixel_size, ([x, y]) => (x === y ? formatLength(x) : `${formatLength(x)} × ${formatLength(y)}`)),
    ...row("Pixels", a.shape, ([x, y]) => `${x} × ${y}`),
    ...row("Scanned", isIncomplete(a) ? `${scannedPercent(a)}% of the rows` : undefined),
    ...row("Dwell time", a.dwell_time, seconds),
    ...row("Line time", a.line_time, seconds),
    ...row("Scan rotation", a.scan_rotation, degrees),
    ...row("Voltage", o.high_tension, (v) => `${Number((v / 1000).toPrecision(4))} kV`),
    ...row("Defocus", o.defocus, formatLength),
    ...row("Convergence", o.convergence_angle, (c) => `${Number((c * 1000).toPrecision(3))} mrad`),
    ...row("Spot size", o.spot_size),
    ...row("Beam shift", o.beam_shift, formatPoint),
    ...row("Stigmator", o.stigmator, (v) => v.map((x) => x.toPrecision(3)).join(", ")),
    ...row("Detector gain", levels?.gain),
    ...row("Detector bias", levels?.bias),
    ...row("Stage x", s.x, micrometres),
    ...row("Stage y", s.y, micrometres),
    ...row("Stage z", s.z, micrometres),
    ...row("Alpha tilt", s.alpha, degrees),
    ...row("Beta tilt", s.beta, degrees),
    ["Recorded by", a.scan_system],
    ...row("File", a.source_path),
  ];
}

const CARDS = ["Virtual image", "Image", "Signal", "FFT", "Metadata", "Comments"] as const;
type CardName = (typeof CARDS)[number];

interface Props {
  acquisition: Acquisition;
  type: string;
  signals: string[];
  signal?: string;
  onSignal: (signal: string) => void;
  notes: Note[];
  author: string;
  onClose: () => void;
}

/** One image with its FFT, metadata and comments, over the map. Double-clicking a card shows only that one. */
export function Viewer({ acquisition: a, type, signals, signal, onSignal, notes, author, onClose }: Props) {
  const base = useApi();
  const box = useRef<HTMLDivElement>(null);
  const [only, setOnly] = useState<CardName>();
  const [near, setNear] = useState<string>(); // the picture that was zoomed in on
  const [drafts, setDrafts] = useState(new Map<string, string>());
  const [problem, setProblem] = useState<string>();
  const of = signal && `${base}/acquisitions/${encodeURIComponent(a.id)}`;
  const which = `detector=${encodeURIComponent(signal ?? "")}`;
  const picture = usePicture(signal && `${previewUrl(base, a.id, signal)}&levels=true`);
  const larger = picture && a.shape && a.shape[0] > picture.bitmap.width;
  const finer = usePicture(of && larger && near === `${a.id}/${signal}` ? `${of}/image?${which}` : undefined);
  const fft = usePicture(of && `${of}/fft?${which}`);

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.focus();
    return () => before?.focus?.({ preventScroll: true });
  }, []);
  useEffect(() => setProblem(undefined), [a.id]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.target instanceof HTMLTextAreaElement) return;
      if (only) setOnly(undefined);
      else onClose();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [only, onClose]);

  const draft = drafts.get(a.id) ?? "";
  const write = (text: string) => setDrafts((d) => new Map(d).set(a.id, text));
  const save = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!draft.trim()) return;
    const wrong = await comment(base, draft, a.id, author);
    setProblem(wrong);
    if (!wrong) write("");
  };

  const card = (name: CardName, body: ReactNode, extra?: ReactNode, title: string = name) => (
    <section
      key={name}
      className="view-card"
      aria-label={title}
      data-card={name}
      hidden={!!only && only !== name}
      onDoubleClick={(e: MouseEvent) => {
        if ((e.target as Element).closest("input, textarea, button, select, label")) return;
        getSelection()?.removeAllRanges(); // the double click also selected a word
        setOnly(only ? undefined : name);
      }}
    >
      <header>
        <h3>{title}</h3>
        {extra}
        <button type="button" className="expand" onClick={() => setOnly(only ? undefined : name)}>
          {only ? "Show all" : "Fill view"}
        </button>
      </header>
      {body}
    </section>
  );
  const waiting = (p: Picture | null | undefined, none: string) => <p className="nothing">{!signal || p === null ? none : "Loading"}</p>;
  const inside = a.modality === "eels" || a.modality === "4dstem"; // there is a spectrum or pattern in each position
  const metres = a.shape && a.pixel_size ? [a.shape[0] * a.pixel_size[0], a.shape[1] * a.pixel_size[1]] : a.shape;

  const imageCard = card(
          "Image",
          picture && metres ? (
            <Canvas
              key={`${a.id}/${signal}`}
              picture={picture}
              finer={finer}
              bounds={[0, 0, metres[0]!, metres[1]!]}
              onClose={() => setNear(`${a.id}/${signal}`)}
              bar={(perPixel) => a.pixel_size && <ScaleBar perPixel={perPixel} most={140} />}
            >
              {larger && finer === null && <small>Raw file not found: no finer detail</small>}
              {larger && near && finer === undefined && <small>Loading full detail</small>}
            </Canvas>
          ) : waiting(picture, inside ? "No ADF image was recorded with this scan" : "There is no picture of this one"),
          signals.length > 1 && (
            <select aria-label="Detector" value={signal} onChange={(e) => onSignal(e.target.value)}>
              {signals.map((s) => <option key={s} value={s}>{signalLabel(s)}</option>)}
            </select>
          ),
        );

  return (
    <div className="viewer" ref={box} tabIndex={-1} role="region" aria-label={`Image ${a.name}`}>
      <div className="viewer-head">
        <button type="button" onClick={onClose}>← Map</button>
        <h2 title={a.name}>{a.name}</h2>
        <small>{only ? "Double-click to show all the cards" : "Double-click a card to fill the view"}</small>
      </div>
      <div className={only ? "view-cards one" : inside ? "view-cards with-data" : "view-cards"}>
        {inside ? (
          <CubeView of={of ?? `${base}/acquisitions/${encodeURIComponent(a.id)}`}>
            {(p) => (
              <>
                {card("Virtual image", p.virtual, p.virtualNote && <small>{p.virtualNote}</small>)}
                {imageCard}
                {card("Signal", p.signal, undefined, p.signalTitle)}
              </>
            )}
          </CubeView>
        ) : (
          imageCard
        )}
        {!inside &&
          card(
            "FFT",
            fft?.levels?.bounds ? (
              <Canvas
                key={`${a.id}/${signal}`}
                picture={fft}
                bounds={fft.levels.bounds}
                bar={(perPixel) => fft.levels!.scaled && <ScaleBar perPixel={perPixel} most={110} format={perNm} />}
                tell={([x, y]) => {
                  const g = Math.hypot(x, y);
                  return fft.levels!.scaled && g > 0 ? `d = ${formatLength(1 / g)}, ${perNm(g)}` : undefined;
                }}
              >
                {fft.levels.source === "preview" && larger && <small>From the reduced picture: the raw file was not found</small>}
              </Canvas>
            ) : waiting(fft, "There is no picture to transform"),
          )}
        {card(
          "Metadata",
          <dl>
            <dt>Type</dt><dd>{type}</dd>
            {recorded(a, picture?.levels).map(([name, value]) => [<dt key={name}>{name}</dt>, <dd key={`${name}=`}>{value}</dd>])}
          </dl>,
        )}
        {card(
          "Comments",
          <div className="comments">
            <ul>
              {notes.map((n) => (
                <li key={n.id}>
                  <small>{n.author} · {formatDate(n.time)}</small>
                  <p>{n.text}</p>
                </li>
              ))}
              {!notes.length && <li><small>No comments yet</small></li>}
            </ul>
            <form onSubmit={save}>
              <textarea
                aria-label={`Comment on ${a.name}`}
                placeholder="Write a comment"
                rows={2}
                maxLength={4000}
                value={draft}
                onChange={(e) => write(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void save();
                }}
              />
              <button type="submit" disabled={!draft.trim()}>Add</button>
            </form>
            {problem && <p role="alert">{problem}</p>}
          </div>,
          notes.length > 0 && <small>{notes.length}</small>,
        )}
      </div>
    </div>
  );
}
