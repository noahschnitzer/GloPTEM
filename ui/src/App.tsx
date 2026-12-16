import { Registration } from "./Registration";
import { type CSSProperties, type ReactNode, useMemo, useState } from "react";
import { COLOURS, MODALITY_NAMES } from "./colours";
import { FLAG_COLOUR, FLAG_TEXT, type Flag, placementFlags } from "./flags";
import { formatLength, formatPoint, formatTime, largestSigma } from "./format";
import { SpecimenMap } from "./Map";
import { detectorName, previewUrl, signalLabel, usePreviewList } from "./previews";
import type { Acquisition, Match, Placement } from "./records";
import { useSession } from "./session";
import { type Kind, Shape } from "./symbols";
import { Thumbnail } from "./Thumbnail";

const SUPPORT: { [S in Placement["support"]]: string } = {
  reference: "Reference",
  predicted: "Stage only",
  matched: "Matched",
  manual: "By hand",
};

function supportLabel(p: Placement) {
  return p.series_anchor_id && p.support === "predicted" ? "Series estimate" : SUPPORT[p.support];
}

/** The flag ring, as the map draws it around a flagged image. */
function Ring() {
  return (
    <svg className="ring" width="12" height="12" aria-hidden="true">
      <circle cx="6" cy="6" r="4.5" fill="none" stroke={`rgb(${FLAG_COLOUR})`} strokeWidth="1.75" />
    </svg>
  );
}

/**
 * Spectra recorded in the same scan as an image, by image id. A Velox EDS scan arrives as two records: the image,
 * and the spectrum with the image as its survey, the same start and the same shape. They are shown as one.
 */
function sameScan(all: Acquisition[]): Map<string, Acquisition[]> {
  const byId = new Map(all.map((a) => [a.id, a]));
  const parts = new Map<string, Acquisition[]>();
  for (const a of all) {
    const image = a.survey_id ? byId.get(a.survey_id) : undefined;
    if (image && a.time_start === image.time_start && String(a.shape) === String(image.shape)) {
      parts.set(image.id, [...(parts.get(image.id) ?? []), a]);
    }
  }
  return parts;
}

const SIDE_MIN = 280; // px; the details' labels and values still fit

/** The edge between the map and the side panel: drag it, or focus it and use the arrow keys. */
function Resizer({ width, onWidth }: { width: number; onWidth: (width: number) => void }) {
  const most = Math.round(window.innerWidth * 0.6);
  const clamp = (w: number) => Math.round(Math.min(Math.max(w, SIDE_MIN), most));
  return (
    <div
      className="resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="Side panel width"
      aria-valuenow={width}
      aria-valuemin={SIDE_MIN}
      aria-valuemax={most}
      tabIndex={0}
      onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
      onPointerMove={(e) => e.currentTarget.hasPointerCapture(e.pointerId) && onWidth(clamp(window.innerWidth - e.clientX))}
      onKeyDown={(e) => {
        const step = e.key === "ArrowLeft" ? 16 : e.key === "ArrowRight" ? -16 : 0;
        if (step) {
          e.preventDefault();
          onWidth(clamp(width + step));
        }
      }}
    />
  );
}

function typeLabel(a: Acquisition, parts: Acquisition[] = []) {
  return [a, ...parts].map((x) => MODALITY_NAMES[x.modality]).join(" with ");
}

interface DetailsProps {
  acquisition: Acquisition;
  placement?: Placement;
  anchor?: Acquisition;
  signals: string[];
  signal?: string;
  onSignal: (signal: string) => void;
  flags: Flag[];
  parts: Acquisition[];
  /** Matches to or from this image */
  matches: Match[];
  names: Map<string, string>;
  onSelect: (id: string) => void;
}

const METHOD: { [M in Match["method"]]: string } = {
  features: "features",
  correlation: "correlation",
  lattice: "lattice",
  manual: "by hand",
};

function Details(props: DetailsProps) {
  const { acquisition: a, placement: p, anchor, signals, signal, onSignal, flags, parts, matches, names, onSelect } = props;
  const conflicting = new Set(p?.conflicting_match_ids);
  const moved = p?.stage_position && Math.hypot(p.position[0] - p.stage_position[0], p.position[1] - p.stage_position[1]);
  const alpha = a.stage.alpha;
  return (
    <section>
      <h2>{a.name}</h2>
      {flags.length > 0 && (
        <ul className="flags">
          {flags.map((f) => <li key={f} className="flag"><Ring />{FLAG_TEXT[f]}</li>)}
        </ul>
      )}
      {signal && a.shape && (
        <Thumbnail
          url={previewUrl(a.id, signal)}
          shape={a.shape}
          affine={p?.pixel_to_specimen ?? p?.stage_pixel_to_specimen}
          label={`${a.name}, ${signalLabel(signal)}, turned as on the map`}
        />
      )}
      {signals.length > 1 && (
        <fieldset className="signals">
          <legend>View</legend>
          {signals.map((s) => (
            <label key={s}>
              <input type="radio" name="signal" checked={s === signal} onChange={() => onSignal(s)} />
              {signalLabel(s)}
            </label>
          ))}
        </fieldset>
      )}
      <dl>
        <dt>Type</dt><dd>{typeLabel(a, parts)}</dd>
        <dt>Taken</dt><dd>{formatTime(a.time_start)}</dd>
        <dt>Pixel size</dt><dd>{a.pixel_size ? formatLength(a.pixel_size[0]) : "none"}</dd>
        <dt>Alpha tilt</dt><dd>{alpha === null ? "unknown" : `${((alpha * 180) / Math.PI).toFixed(1)}°`}</dd>
        {p && (
          <>
            <dt>Placement</dt><dd>{supportLabel(p)}</dd>
            {anchor && (
              <>
                <dt>Low mag</dt><dd>{anchor.name}</dd>
                <dt>Estimate</dt><dd>Same centre assumed from stage readings. Image matches can shift it.</dd>
              </>
            )}
            <dt>Position</dt><dd>{formatPoint(p.position)}</dd>
            <dt>Stage said</dt><dd>{formatPoint(p.stage_position)}</dd>
            <dt>Correction</dt><dd>{moved == null ? "unknown" : formatLength(moved)}</dd>
            {p.support !== "reference" && (
              <><dt>Uncertainty</dt><dd>±{formatLength(largestSigma(p.absolute))} on the map</dd></>
            )}
            {p.alternatives.length > 0 && (
              <><dt>Ambiguous</dt><dd>{p.alternatives.length === 1 ? "1 other position fits" : `${p.alternatives.length} other positions fit`} as well</dd></>
            )}
          </>
        )}
      </dl>
      {matches.length > 0 && (
        <>
          <h3>Matches</h3>
          <ul className="list">
            {matches.map((m) => {
              const inside = m.child_id === a.id;
              const other = inside ? m.parent_id : m.child_id;
              return (
                <li key={m.id}>
                  <button type="button" onClick={() => onSelect(other)}>
                    <span className="name">{inside ? "Inside" : "Contains"} {names.get(other) ?? other}</span>
                    {conflicting.has(m.id) && <span className="flag" title="Disagrees with other matches"><Ring /></span>}
                    <small>{METHOD[m.method]}</small>
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}

export function App({settings}: {settings?: ReactNode}) {
  const { state, connected } = useSession();
  const [stageOnly, setStageOnly] = useState(false);
  const [selected, setSelected] = useState<string>();
  const [hidden, setHidden] = useState(new Set<string>());
  const [circles, setCircles] = useState(true);
  const [side, setSide] = useState(384);
  const [links, setLinks] = useState(true);
  const [coverage, setCoverage] = useState(false);
  const { session, solution, timeline, matches } = state;
  const parts = sameScan(state.acquisitions);
  const inParts = new Set([...parts.values()].flat().map((a) => a.id));
  const acquisitions = state.acquisitions.filter((a) => !inParts.has(a.id));
  // An image recorded with a spectrum takes the spectrum's colour, so EDS scans stand apart from plain images.
  const kindOf = (a: Acquisition): Kind => parts.get(a.id)?.[0]?.modality ?? a.modality;
  const colourOf = (a: Acquisition) => COLOURS[kindOf(a)];
  const placements = new Map(solution?.placements.map((p) => [p.acquisition_id, p]));
  const current = acquisitions.find((a) => a.id === selected);
  const flags = placementFlags(acquisitions, placements, timeline);

  // Linked images (simultaneous detectors) show HAADF, or their first signal, until switched in the details.
  const previewList = usePreviewList(acquisitions.map((a) => a.id));
  const detectors = [...new Set([...previewList.values()].flat().map(detectorName))];
  const detector = detectors.includes("HAADF") ? "HAADF" : detectors[0];
  const [picked, setPicked] = useState(new Map<string, string>());
  const signals = useMemo(
    () =>
      new Map(
        [...previewList].flatMap(([id, list]) => {
          const own = picked.get(id);
          const signal = own && list.includes(own) ? own : (list.find((s) => detectorName(s) === detector) ?? list[0]);
          return signal ? [[id, signal] as const] : [];
        }),
      ),
    [previewList, picked, detector],
  );

  return (
    <div className="app" style={{ "--side": `${side}px` } as CSSProperties}>
      <header>
        <h1>{session?.name ?? "GloPTEM"}</h1>
        <fieldset>
          <legend>Positions</legend>
          <label><input type="radio" checked={!stageOnly} onChange={() => setStageOnly(false)} />Solved</label>
          <label><input type="radio" checked={stageOnly} onChange={() => setStageOnly(true)} />Stage only</label>
        </fieldset>
        <label>
          <input type="checkbox" checked={circles} onChange={(e) => setCircles(e.target.checked)} />
          Uncertainty
        </label>
        <label>
          <input type="checkbox" checked={links} onChange={(e) => setLinks(e.target.checked)} />
          Matches
        </label>
        <label>
          <input type="checkbox" checked={coverage} onChange={(e) => setCoverage(e.target.checked)} />
          Coverage
        </label>
        {settings}
        <span className={connected ? "status" : "status lost"} role="status">
          {connected ? "Connected" : "Connection lost, retrying"}
        </span>
      </header>
      <SpecimenMap {...{ acquisitions, solution, stageOnly, selected, signals, hidden, circles, flags, colourOf, kindOf, matches, links, coverage }} onSelect={setSelected} />
      <Resizer width={side} onWidth={setSide} />
      <aside>
        {connected && <Registration />}
        <section>
          <div className="section-head">
            <h2>Acquisitions</h2>
            <button
              type="button"
              onClick={() => setHidden(hidden.size ? new Set() : new Set(acquisitions.map((a) => a.id)))}
            >
              {hidden.size ? "Show all" : "Hide all"}
            </button>
          </div>
          <ul className="list">
            {acquisitions.map((a) => {
              const p = placements.get(a.id);
              return (
                <li key={a.id} className={hidden.has(a.id) ? "hidden" : undefined}>
                  <input
                    type="checkbox"
                    aria-label={`Show ${a.name} on the map`}
                    checked={!hidden.has(a.id)}
                    onChange={() =>
                      setHidden((h) => {
                        const next = new Set(h);
                        if (!next.delete(a.id)) next.add(a.id);
                        return next;
                      })
                    }
                  />
                  <button type="button" aria-pressed={a.id === selected} onClick={() => setSelected(a.id)}>
                    <span className="name" title={a.name}>{a.name}</span>
                    <Shape kind={kindOf(a)} colour={colourOf(a)} label={typeLabel(a, parts.get(a.id))} />
                    {flags.has(a.id) && (
                      <span className="flag" title={flags.get(a.id)!.map((f) => FLAG_TEXT[f]).join("; ")}>
                        <Ring />
                        <span className="visually-hidden">{flags.get(a.id)!.map((f) => FLAG_TEXT[f]).join("; ")}</span>
                      </span>
                    )}
                    <small>{p ? supportLabel(p) : "Not placed"}</small>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
        {current && (
          <Details
            acquisition={current}
            placement={placements.get(current.id)}
            anchor={acquisitions.find((a) => a.id === placements.get(current.id)?.series_anchor_id)}
            signals={previewList.get(current.id) ?? []}
            signal={signals.get(current.id)}
            onSignal={(s) => setPicked((m) => new Map(m).set(current.id, s))}
            flags={flags.get(current.id) ?? []}
            parts={parts.get(current.id) ?? []}
            matches={matches.filter((m) => m.parent_id === current.id || m.child_id === current.id)}
            names={new Map(acquisitions.map((a) => [a.id, a.name]))}
            onSelect={setSelected}
          />
        )}
        <section>
          <h2>Events and notes</h2>
          <ul className="timeline">
            {timeline.toSorted((a, b) => a.time.localeCompare(b.time)).map((t) => (
              <li key={t.id}>
                <small>{formatTime(t.time)} · {t.type === "note" ? t.author : t.kind}</small>
                {t.type === "note" ? t.text : t.detail}
              </li>
            ))}
          </ul>
        </section>
      </aside>
    </div>
  );
}
