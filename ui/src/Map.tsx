import { type OrthographicViewState, OrthographicView } from "@deck.gl/core";
import { PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import DeckGL from "@deck.gl/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { COLOURS } from "./colours";
import { formatLength } from "./format";
import type { Acquisition, Placement, Solution } from "./records";

type Point = [number, number];
interface Item {
  acquisition: Acquisition;
  placement: Placement;
  outline: Point[] | null;
  centre: Point;
  uncertainty: Point[];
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

function toItem(acquisition: Acquisition, placement: Placement, stageOnly: boolean): Item | null {
  const position = stageOnly ? placement.stage_position : placement.position;
  if (!position) return null;
  const affine = stageOnly ? placement.stage_pixel_to_specimen : placement.pixel_to_specimen;
  const centre: Point = [position[0] * UM, position[1] * UM];
  let outline: Point[] | null = null;
  if (affine && acquisition.shape) {
    const [[a, b, tx], [c, d, ty]] = affine;
    const [w, h] = acquisition.shape;
    const corners: Point[] = [[0, 0], [w, 0], [w, h], [0, h]];
    outline = corners.map(([x, y]) => [(a * x + b * y + tx) * UM, (c * x + d * y + ty) * UM]);
  }
  return { acquisition, placement, outline, centre, uncertainty: ellipse(centre, placement.absolute) };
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
  onSelect: (id?: string) => void;
}

export function SpecimenMap({ acquisitions, solution, stageOnly, selected, onSelect }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<OrthographicViewState>();

  const items = useMemo(() => {
    const byId = new Map(acquisitions.map((a) => [a.id, a]));
    return (solution?.placements ?? []).flatMap((p) => {
      const acquisition = byId.get(p.acquisition_id);
      const item = acquisition && toItem(acquisition, p, stageOnly);
      return item ? [item] : [];
    });
  }, [acquisitions, solution, stageOnly]);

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

  const colour = (i: Item) => COLOURS[i.acquisition.modality];
  const layers = [
    new PolygonLayer<Item>({
      id: "footprints",
      data: items.filter((i) => i.outline),
      getPolygon: (i) => i.outline ?? [],
      getFillColor: (i) => [...colour(i), i.placement.support === "reference" ? 12 : 45],
      getLineColor: (i) => (i.acquisition.id === selected ? [255, 255, 255] : colour(i)),
      getLineWidth: (i) => (i.acquisition.id === selected ? 3 : 1.5),
      lineWidthUnits: "pixels",
      pickable: true,
      updateTriggers: { getLineColor: selected, getLineWidth: selected },
    }),
    new PolygonLayer<Item>({
      id: "uncertainty",
      data: stageOnly ? [] : items.filter((i) => i.placement.support !== "reference"),
      getPolygon: (i) => i.uncertainty,
      filled: false,
      getLineColor: (i) => [...colour(i), 170],
      getLineWidth: 1,
      lineWidthUnits: "pixels",
    }),
    // Fixed size on screen, because small images vanish when zoomed out.
    new ScatterplotLayer<Item>({
      id: "markers",
      data: items.filter((i) => i.placement.support !== "reference"),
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
          <div className="map-buttons">
            <button type="button" onClick={() => show(reference)}>Overview</button>
            <button type="button" onClick={() => show(selected)} disabled={!selected}>Zoom to selected</button>
          </div>
        </>
      ) : (
        <p className="empty">Waiting for an overview image</p>
      )}
    </div>
  );
}
