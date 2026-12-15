import { useMemo, useState } from "react";
import { COLOURS, MODALITY_NAMES } from "./colours";
import { formatLength, formatPoint, formatTime, largestSigma } from "./format";
import { SpecimenMap } from "./Map";
import { detectorName, signalLabel, usePreviewList } from "./previews";
import type { Acquisition, Placement } from "./records";
import { useSession } from "./session";

const SUPPORT: { [S in Placement["support"]]: string } = {
  reference: "Reference image",
  predicted: "Not matched yet",
  matched: "Matched",
  manual: "Placed by hand",
};

interface DetailsProps {
  acquisition: Acquisition;
  placement?: Placement;
  signals: string[];
  signal?: string;
  onSignal: (signal: string) => void;
}

function Details({ acquisition: a, placement: p, signals, signal, onSignal }: DetailsProps) {
  const moved = p?.stage_position && Math.hypot(p.position[0] - p.stage_position[0], p.position[1] - p.stage_position[1]);
  const alpha = a.stage.alpha;
  return (
    <section>
      <h2>{a.name}</h2>
      {signals.length > 1 && (
        <fieldset className="signals">
          <legend>View</legend>
          {signals.map((s) => (
            <label key={s}>
              <input type="radio" name="signal" checked={s === signal} onChange={() => onSignal(s)} />
              {signalLabel(s, signals)}
            </label>
          ))}
        </fieldset>
      )}
      <dl>
        <dt>Type</dt><dd>{MODALITY_NAMES[a.modality]}</dd>
        <dt>Taken</dt><dd>{formatTime(a.time_start)}</dd>
        <dt>Pixel size</dt><dd>{a.pixel_size ? formatLength(a.pixel_size[0]) : "none"}</dd>
        <dt>Alpha tilt</dt><dd>{alpha === null ? "unknown" : `${((alpha * 180) / Math.PI).toFixed(1)}°`}</dd>
        {p && (
          <>
            <dt>Placement</dt><dd>{SUPPORT[p.support]}</dd>
            <dt>Position</dt><dd>{formatPoint(p.position)}</dd>
            <dt>Stage said</dt><dd>{formatPoint(p.stage_position)}</dd>
            <dt>Correction</dt><dd>{moved == null ? "unknown" : formatLength(moved)}</dd>
            {p.support !== "reference" && (
              <><dt>Uncertainty</dt><dd>±{formatLength(largestSigma(p.absolute))} on the map</dd></>
            )}
            {p.alternatives.length > 0 && (
              <><dt>Ambiguous</dt><dd>{p.alternatives.length} other positions fit as well</dd></>
            )}
          </>
        )}
      </dl>
    </section>
  );
}

export function App() {
  const { state, connected } = useSession();
  const [stageOnly, setStageOnly] = useState(false);
  const [selected, setSelected] = useState<string>();
  const [hidden, setHidden] = useState(new Set<string>());
  const [circles, setCircles] = useState(true);
  const { session, acquisitions, solution, timeline } = state;
  const placements = new Map(solution?.placements.map((p) => [p.acquisition_id, p]));
  const current = acquisitions.find((a) => a.id === selected);

  // Linked images (simultaneous detectors): one detector is chosen for the whole map, and any image can be
  // switched on its own. Images without the chosen detector show their first signal.
  const previewList = usePreviewList(acquisitions.map((a) => a.id));
  const detectors = [...new Set([...previewList.values()].flat().map(detectorName))];
  const [chosen, setChosen] = useState<string>();
  const detector = chosen ?? (detectors.includes("HAADF") ? "HAADF" : detectors[0]);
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
    <div className="app">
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
        {detectors.length > 1 && (
          <label>
            Signal
            <select
              value={detector}
              onChange={(e) => {
                setChosen(e.target.value);
                setPicked(new Map()); // a map-wide choice overrides per-image ones
              }}
            >
              {detectors.map((d) => <option key={d}>{d}</option>)}
            </select>
          </label>
        )}
        <span className={connected ? "status" : "status lost"} role="status">
          {connected ? "Connected" : "Connection lost, retrying"}
        </span>
      </header>
      <SpecimenMap {...{ acquisitions, solution, stageOnly, selected, signals, hidden, circles }} onSelect={setSelected} />
      <aside>
        <section>
          <h2>
            Acquisitions
            <button
              type="button"
              onClick={() => setHidden(hidden.size ? new Set() : new Set(acquisitions.map((a) => a.id)))}
            >
              {hidden.size ? "Show all" : "Hide all"}
            </button>
          </h2>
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
                    <i style={{ background: `rgb(${COLOURS[a.modality]})` }} />
                    <span>{a.name}</span>
                    <small>{p ? SUPPORT[p.support] : "Not placed"}</small>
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
            signals={previewList.get(current.id) ?? []}
            signal={signals.get(current.id)}
            onSignal={(s) => setPicked((m) => new Map(m).set(current.id, s))}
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
