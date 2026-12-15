import { type ReactNode, useState } from "react";
import { COLOURS, MODALITY_NAMES } from "./colours";
import { formatLength, formatPoint, formatTime, largestSigma } from "./format";
import { SpecimenMap } from "./Map";
import type { Acquisition, Placement } from "./records";
import { useSession } from "./session";

const SUPPORT: { [S in Placement["support"]]: string } = {
  reference: "Reference image",
  predicted: "Not matched yet",
  matched: "Matched",
  manual: "Placed by hand",
};

function Details({ acquisition: a, placement: p }: { acquisition: Acquisition; placement?: Placement }) {
  const moved = p?.stage_position && Math.hypot(p.position[0] - p.stage_position[0], p.position[1] - p.stage_position[1]);
  const alpha = a.stage.alpha;
  return (
    <section>
      <h2>{a.name}</h2>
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

export function App({settings}: {settings?: ReactNode}) {
  const { state, connected } = useSession();
  const [stageOnly, setStageOnly] = useState(false);
  const [selected, setSelected] = useState<string>();
  const { session, acquisitions, solution, timeline } = state;
  const placements = new Map(solution?.placements.map((p) => [p.acquisition_id, p]));
  const current = acquisitions.find((a) => a.id === selected);

  return (
    <div className="app">
      <header>
        <h1>{session?.name ?? "GloPTEM"}</h1>
        <fieldset>
          <legend>Positions</legend>
          <label><input type="radio" checked={!stageOnly} onChange={() => setStageOnly(false)} />Solved</label>
          <label><input type="radio" checked={stageOnly} onChange={() => setStageOnly(true)} />Stage only</label>
        </fieldset>
        {settings}
        <span className={connected ? "status" : "status lost"} role="status">
          {connected ? "Connected" : "Connection lost, retrying"}
        </span>
      </header>
      <SpecimenMap {...{ acquisitions, solution, stageOnly, selected }} onSelect={setSelected} />
      <aside>
        <section>
          <h2>Acquisitions</h2>
          <ul className="list">
            {acquisitions.map((a) => {
              const p = placements.get(a.id);
              return (
                <li key={a.id}>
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
        {current && <Details acquisition={current} placement={placements.get(current.id)} />}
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
