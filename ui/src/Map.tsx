import { type OrthographicViewState, OrthographicView } from "@deck.gl/core";
import { PathStyleExtension, type PathStyleExtensionProps } from "@deck.gl/extensions";
import { PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import DeckGL from "@deck.gl/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { FLAG_COLOUR, type Flag } from "./flags";
import { formatLength } from "./format";
import { ContrastLayer, useContrast } from "./Contrast";
import { usePreviewImages } from "./previews";
import type { Acquisition, Placement, Solution } from "./records";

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

/** Eases towards `target` over half a second, or jumps there when the user prefers reduced motion. */
function useBlend(target: number): number {
  const current = useRef(target);
  const [value, setValue] = useState(target);
  useEffect(() => {
    const from = current.current;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const t = reduce ? 1 : Math.min((now - start) / 500, 1);
      current.current = from + (target - from) * t * t * (3 - 2 * t);
      setValue(current.current);
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return value;
}

const DASH: { [S in Placement["support"]]: [number, number] } = {
  reference: [0, 0],
  matched: [0, 0],
  predicted: [6, 4],
  manual: [1.5, 3],
};

function Legend() {
  const line = (dash: string, colour = "#ededed") => (
    <svg width="26" height="8" aria-hidden="true"><line x1="1" y1="4" x2="25" y2="4" stroke={colour} strokeWidth="2" strokeDasharray={dash} /></svg>
  );
  return (
    <ul className="legend" aria-label="Map key">
      <li>{line("")}Reference or matched</li>
      <li>{line("6 4")}Stage only</li>
      <li>{line("1.5 3")}By hand</li>
      <li>{line("1.5 3", "#85858b")}Other position that fits</li>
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

function ScaleBar({ zoom }: { zoom: number }) {
  const metresPerPixel = 1 / (2 ** zoom * UM);
  const longest = 140 * metresPerPixel;
  const power = 10 ** Math.floor(Math.log10(longest));
  const length = [5, 2, 1].map((n) => n * power).find((l) => l <= longest) ?? power;
  return (
    <div className="scale-bar" style={{ width: length / metresPerPixel }}>
      {formatLength(length)}
    </div>
  );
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
  onSelect: (id?: string) => void;
  /** Signal to draw for each acquisition that has a preview */
  signals: Map<string, string>;
}

export function SpecimenMap({ acquisitions, solution, stageOnly, selected, onSelect, signals, hidden, circles, flags, colourOf }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<OrthographicViewState>();

  const blend = useBlend(stageOnly ? 1 : 0);
  const items = useMemo(() => {
    const byId = new Map(acquisitions.map((a) => [a.id, a]));
    return (solution?.placements ?? []).flatMap((p) => {
      const acquisition = byId.get(p.acquisition_id);
      const item = acquisition && toItem(acquisition, p, blend);
      return item ? [item] : [];
    });
  }, [acquisitions, solution, blend]);

  const show = (id?: string) => {
    const outline = items.find((i) => i.acquisition.id === id)?.outline;
    if (outline && box.current) setView(fit(outline, box.current.clientWidth, box.current.clientHeight));
  };

  // Show the overview once, when it first appears. After that the view belongs to the user.
  const reference = solution?.reference_id;
  const ready = items.some((i) => i.acquisition.id === reference && i.outline);
  useEffect(() => {
    if (ready) show(reference);
  }, [ready, reference]);

  const path = (i: Item) => {
    const signal = signals.get(i.acquisition.id);
    return signal && `${i.acquisition.id}/${signal}`;
  };
  const paths = items.flatMap((i) => (i.outline && path(i)) || []);
  const images = usePreviewImages(paths);
  const { controls, transform } = useContrast(paths, images, selected && `${selected}/${signals.get(selected)}`);
  const image = (i: Item) => images.get(path(i) ?? "");
  const pixelSize = (i: Item) => i.acquisition.pixel_size?.[0] ?? 0;

  const colour = (i: Item) => colourOf(i.acquisition);
  const shown = items.filter((i) => !hidden.has(i.acquisition.id)); // hidden ones stay zoomable
  const footprints = shown.filter((i) => i.outline);
  const layers = [
    // Fills sit under the images, so an image is never tinted by a footprint drawn over it.
    new PolygonLayer<Item>({
      id: "footprints",
      data: footprints,
      getPolygon: (i) => i.outline ?? [],
      getFillColor: (i) => [...colour(i), i.placement.support === "reference" ? 12 : 45],
      stroked: false,
      pickable: true,
    }),
    // Coarsest first, so finer images sit on top of the ones they are nested in.
    ...shown
      .filter((i) => i.outline && image(i))
      .toSorted((a, b) => pixelSize(b) - pixelSize(a))
      .map((i) => {
        const [topLeft, topRight, bottomRight, bottomLeft] = i.outline as Quad;
        return new ContrastLayer({
          id: `preview-${i.acquisition.id}`,
          image: image(i)!.bitmap,
          ...transform(path(i)!),
          bounds: [bottomLeft, topLeft, topRight, bottomRight],
        });
      }),
    new PolygonLayer<Item, PathStyleExtensionProps<Item>>({
      id: "outlines",
      data: footprints,
      getPolygon: (i) => i.outline ?? [],
      filled: false,
      getLineColor: (i) => (i.acquisition.id === selected ? [255, 255, 255] : colour(i)),
      getLineWidth: (i) => (i.acquisition.id === selected ? 3 : i.placement.support === "reference" ? 2.5 : 1.5),
      lineWidthUnits: "pixels",
      getDashArray: (i) => DASH[i.placement.support],
      extensions: [new PathStyleExtension({ dash: true })],
      updateTriggers: { getLineColor: selected, getLineWidth: selected },
    }),
    new PolygonLayer<{ item: Item; outline: Quad }, PathStyleExtensionProps>({
      id: "alternatives",
      data: shown.flatMap((item) => item.alternatives.map((outline) => ({ item, outline }))),
      getPolygon: (a) => a.outline,
      filled: false,
      getLineColor: (a) => [...colour(a.item), 150],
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
      getLineColor: (i) => [...colour(i), 170],
      getLineWidth: 1,
      lineWidthUnits: "pixels",
    }),
    new ScatterplotLayer<Item>({
      id: "flags",
      data: shown.filter((i) => flags.has(i.acquisition.id)),
      getPosition: (i) => i.centre,
      getRadius: 11,
      radiusUnits: "pixels",
      filled: false,
      stroked: true,
      getLineColor: FLAG_COLOUR,
      getLineWidth: 2.5,
      lineWidthUnits: "pixels",
    }),
    // Fixed size on screen, because small images vanish when zoomed out.
    new ScatterplotLayer<Item>({
      id: "markers",
      data: shown.filter((i) => i.placement.support !== "reference"),
      getPosition: (i) => i.centre,
      getRadius: (i) => (i.acquisition.id === selected ? 7 : 5),
      radiusUnits: "pixels",
      getFillColor: (i) => (i.placement.support === "predicted" ? [0, 0, 0, 0] : colour(i)),
      getLineColor: (i) => (i.acquisition.id === selected ? [255, 255, 255] : colour(i)),
      stroked: true,
      getLineWidth: 2,
      lineWidthUnits: "pixels",
      pickable: true,
      updateTriggers: { getRadius: selected, getLineColor: selected },
    }),
  ];

  return (
    <div className="map" ref={box}>
      {view ? (
        <>
          <DeckGL
            views={new OrthographicView({ flipY: false })}
            viewState={view}
            onViewStateChange={(e) => setView(e.viewState as OrthographicViewState)}
            controller
            layers={layers}
            onClick={(info) => onSelect((info.object as Item | undefined)?.acquisition.id)}
            getCursor={({ isHovering }) => (isHovering ? "pointer" : "grab")}
          />
          <ScaleBar zoom={view.zoom as number} />
          <Legend />
          <div className="map-buttons">
            <button type="button" onClick={() => show(reference)}>Overview</button>
            <button type="button" onClick={() => show(selected)} disabled={!selected}>Zoom to selected</button>
            {controls}
          </div>
        </>
      ) : (
        <p className="empty">Waiting for an overview image</p>
      )}
    </div>
  );
}
