import { useEffect, useState } from "react";
import { useApi } from "./api";
import { formatLength } from "./format";
import type { Acquisition, GridPlan } from "./records";
import { gridRun, nextCell, planGrid, searchInBox, startGridRun, stitchGrid, stopGridRun, type Box, type CellState, type GridProgress, type GridRun, type Stitched } from "./session";

export type Correlation = {
  pair: string;
  phase: string;
  done: number;
  total: number;
  score: number | null;
  seconds: number;
  outcome: string;
};

/** now: being worked on. image: waiting to be matched. file: waiting to be read. */
export type Queued = { name: string; state: "now" | "image" | "file" };

export type Progress = {
  queue?: Queued[];
  queued?: number;
  correlation?: Correlation | null;
  recent?: Correlation[];
  compared?: number;
  accepted?: number;
  phase: string;
  detail: string;
  compare: boolean;
  done: number;
  total: number;
  failed: number;
};

const WAITING = { now: "Now", image: "To match", file: "To read" };

/** What is being registered, then what is waiting, in the order it will be done. */
function Queue({ status: { queue = [], queued = 0 } }: { status: Progress }) {
  const waiting = queued - (queue[0]?.state === "now" ? 1 : 0);
  return (
    <div className="queue" role="group" aria-label="Queue">
      <div className="section-head">
        <h2>Queue</h2>
        <small>{waiting} waiting</small>
      </div>
      {queue.length > 0 ? (
        <ol>
          {queue.map(({ name, state }, i) => (
            <li key={i} aria-current={state === "now" || undefined}>
              <span title={name}>{name}</span>
              <small>{WAITING[state]}</small>
            </li>
          ))}
        </ol>
      ) : <small>Nothing to register</small>}
      {queued > queue.length && <small>and {queued - queue.length} more</small>}
    </div>
  );
}

function Correlations({ status }: { status: Progress }) {
  const { correlation, recent = [], accepted = 0, compared = 0 } = status;
  return (
    <div className="correlations" id="correlation-details">
      {correlation ? (
        <>
          <div className="section-head">
            <span>{correlation.phase}</span>
            <small>{correlation.seconds.toFixed(1)} s</small>
          </div>
          <progress aria-label="Correlation step" max={correlation.total}
            value={correlation.total > 1 ? correlation.done : undefined} />
          <div className="section-head">
            <small>{correlation.total > 1 ? `${correlation.done} / ${correlation.total} checked` : "In progress"}</small>
            {correlation.score !== null && <small>Peak {correlation.score.toFixed(3)}</small>}
          </div>
        </>
      ) : <span>No correlation running</span>}
      <div className="section-head">
        <h2>Recent comparisons</h2>
        <small>{accepted} of {compared} accepted</small>
      </div>
      {recent.length > 0 && (
        <ol>
          {recent.map((result, i) => (
            <li key={i}>
              <span title={result.pair}>{result.pair}</span>
              <small>{result.seconds.toFixed(1)} s</small>
              <span className={result.outcome === "Accepted" ? "accepted" : ""}>{result.outcome}</span>
              <small>{result.score?.toFixed(3) ?? "—"}</small>
            </li>
          ))}
        </ol>
      )}
      <small>Peak is the correlation score. A strong peak can still be ambiguous.
        Counts cover this run. Only the last ten comparisons are listed.</small>
    </div>
  );
}

/** Live registration status, polled faster while a comparison runs. Null in a saved map or demo: no watcher. */
export function useRegistration(): Progress | null {
  const base = useApi();
  const [status, setStatus] = useState<Progress | null>(null);
  const running = !!status?.correlation;
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function poll() {
      try {
        const response = await fetch(`${base}/registration`, { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error();
        const next: Progress | null = await response.json();
        if (!next) return; // no watcher in a saved map or demo
        setStatus(next);
      } catch {
        if (!controller.signal.aborted) setStatus(null);
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, running ? 250 : 750);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [running, base]);
  return status;
}

/** File counts include a file only once its last comparison and solve have finished. */
export function Registration({ status }: { status: Progress }) {
  const [expanded, setExpanded] = useState(true); // it has its own tab, so there is room
  const { phase, done, total, failed, detail, compare } = status;
  const idle = phase === "Up to date";
  const active = !idle && done < total && !phase.startsWith("Waiting") && !phase.startsWith("Folder");
  const stopped = phase === "Stopped";
  return (
    <div className="registration" aria-label="Registration" role="region">
      <div className="section-head">
        {compare ? (
          <button type="button" aria-expanded={expanded} aria-controls="correlation-details"
            title="Show or hide correlation details" onClick={() => setExpanded(!expanded)}>
            Registration <span aria-hidden="true">{expanded ? "▴" : "▾"}</span>
          </button>
        ) : <h2>Import</h2>}
        {total > 0 && <small>{done} / {total} {total === 1 ? "file" : "files"} processed</small>}
      </div>
      {!stopped && (total > 0 || !idle) && (
        <progress className={active ? "active" : ""} aria-label="Files processed" max={total || 1} value={total ? done : undefined} />
      )}
      <span aria-live="polite">{idle && !total ? "Watching for files" : phase}
        {!compare && " · Image matching off"}
        {failed > 0 && !stopped && <strong> · {failed} failed</strong>}
      </span>
      {detail && <small title={detail}>{detail}</small>}
      {!stopped && <Queue status={status} />}
      {compare && expanded && <Correlations status={status} />}
    </div>
  );
}

/** What the map does with a drag: move the selected image, or draw a box to register it in. */
export type Tool = "move" | "box" | "area";

/** Placing the selected image by hand when registration did not find it, and registering it again near there. */
export function Manual({ image, reference, tool, author, onTool }: { image?: Acquisition; reference: string; tool?: Tool; author: string; onTool: (tool?: Tool) => void }) {
  const base = useApi();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  useEffect(() => setProblem(undefined), [image?.id]);
  const usable = image && image.id !== reference;
  const near = async () => {
    setBusy(true);
    setProblem(undefined);
    setProblem((await searchInBox(base, image!.id, null, author)) ?? undefined);
    setBusy(false);
  };
  return (
    <section className="manual">
      <h2>Manual registration</h2>
      <small className="hint">
        {!image ? "Select an image to place it by hand." : !usable ? "The reference image defines the map, so it stays where it is." : <>For <strong>{image.name}</strong>:</>}
      </small>
      <div className="manual-buttons">
        <button type="button" disabled={!usable || busy} aria-pressed={tool === "move"} onClick={() => onTool(tool === "move" ? undefined : "move")}
          title="Drag the image on the map to where it belongs">Move</button>
        <button type="button" disabled={!usable || busy || !!tool} onClick={near}
          title="Register it again, only in an area twice its size around where it is now">{busy ? "Registering…" : "Register near here"}</button>
        <button type="button" disabled={!usable || busy} aria-pressed={tool === "box"} onClick={() => onTool(tool === "box" ? undefined : "box")}
          title="Draw a box on the map, and register the image only inside it">Register in a box</button>
      </div>
      {problem && <small role="alert">{problem}</small>}
    </section>
  );
}

/** Divide the selected image into cells, to image each with more pixels and join them into one wider view. */
export function Grid({ image, plan, author, tool, onTool, area, onAreaUsed, progress, stageFrom, stitched, onStitched, showStitched, onShowStitched, showGrid, onShowGrid }: { image?: Acquisition; plan?: GridPlan; author: string; tool?: Tool; onTool: (tool?: Tool) => void; area?: Box; onAreaUsed: () => void; progress?: GridProgress; stageFrom?: string; stitched?: Stitched; onStitched: (s: Stitched) => void; showStitched: boolean; onShowStitched: (show: boolean) => void; showGrid: boolean; onShowGrid: (show: boolean) => void }) {
  const base = useApi();
  const [grid, setGrid] = useState({ rows: 3, columns: 3, overlap: 15, pixels: 2048, dwell: 2 });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const set = (key: keyof typeof grid) => (e: { target: { value: string } }) => setGrid({ ...grid, [key]: Number(e.target.value) });
  const cells = grid.rows * grid.columns;
  const seconds = cells * grid.pixels ** 2 * grid.dwell * 1e-6; // scan time alone; flyback adds more
  const shown = plan && plan.parent_id === image?.id ? plan : undefined;
  const save = async (box?: Box) => {
    setBusy(true);
    const { rows, columns, overlap, pixels, dwell } = grid;
    setProblem((await planGrid(base, { parent_id: image!.id, rows, columns, overlap: overlap / 100, pixels, dwell_time: dwell * 1e-6, box }, author)) ?? undefined);
    setBusy(false);
  };
  useEffect(() => {
    if (!area) return;
    onAreaUsed();
    if (image) void save(area); // planned as soon as the box is drawn
  }, [area]);
  return (
    <section className="grid-plan">
      <h2>Grid</h2>
      <small className="hint">{image ? <>Divide <strong>{image.name}</strong> into cells, each imaged with more pixels.</> : "Select an image to divide into a grid."}</small>
      <div className="grid-fields">
        <label>Rows <input type="number" min={1} max={20} value={grid.rows} onChange={set("rows")} /></label>
        <label>Columns <input type="number" min={1} max={20} value={grid.columns} onChange={set("columns")} /></label>
        <label>Overlap % <input type="number" min={5} max={40} value={grid.overlap} onChange={set("overlap")} /></label>
        <label>Pixels <input type="number" min={256} max={16384} step={256} value={grid.pixels} onChange={set("pixels")} /></label>
        <label>Dwell µs <input type="number" min={0.1} max={1000} step={0.1} value={grid.dwell} onChange={set("dwell")} /></label>
      </div>
      <small>{cells} cells, at least {seconds < 120 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`} of scanning</small>
      {shown && <small>Planned: cells {formatLength(shown.field_of_view)} across, pixels {formatLength(shown.field_of_view / shown.pixels)}</small>}
      <div className="manual-buttons">
        <button type="button" disabled={!image || busy || !!tool} onClick={() => save()}
          title="Divide all of the image">{shown ? "Plan again" : "Plan grid"}</button>
        <button type="button" disabled={!image || busy} aria-pressed={tool === "area"} onClick={() => onTool(tool === "area" ? undefined : "area")}
          title="Draw a box on the map, and divide only the part of the image inside it">Plan in a box</button>
        <label title="Draw the grid's cells on the map"><input type="checkbox" checked={showGrid} disabled={!plan} onChange={(e) => onShowGrid(e.target.checked)} /> Show grid</label>
      </div>
      {problem && <small role="alert">{problem}</small>}
      {plan && progress?.plan_id === plan.id && (
        <Run {...{ plan, progress, stageFrom, onStitched, showStitched, onShowStitched }} stitched={stitched?.plan_id === plan.id ? stitched : undefined} />
      )}
    </section>
  );
}

const micrometres = (v: number) => `${(v * 1e6).toFixed(3)} µm`; // as the microscope shows the stage

/** Taking the grid by hand: how far it has got, and where to put the stage for the next cell. */
function Run({ plan, progress, stageFrom, stitched, onStitched, showStitched, onShowStitched }: { plan: GridPlan; progress: GridProgress; stageFrom?: string; stitched?: Stitched; onStitched: (s: Stitched) => void; showStitched: boolean; onShowStitched: (show: boolean) => void }) {
  const base = useApi();
  const [joining, setJoining] = useState(false);
  const [problem, setProblem] = useState<string>();
  const join = async () => {
    setJoining(true);
    setProblem(undefined);
    const made = await stitchGrid(base);
    if (typeof made === "string") setProblem(made);
    else onStitched(made);
    setJoining(false);
  };
  const count = (...states: CellState["state"][]) => progress.cells.filter((c) => states.includes(c.state)).length;
  const next = nextCell(progress);
  const where = (c: CellState) => `Row ${c.row + 1}, column ${c.column + 1}`;
  return (
    <div className="grid-run" role="group" aria-label="Grid progress">
      <small>
        {count("taken", "joined", "off")} of {progress.cells.length} taken, {count("joined")} joined to a neighbour
        {count("off") > 0 && <>, <strong className="off">{count("off")} too far off</strong></>}
      </small>
      {next ? (
        <div className="grid-next" role="status">
          {next.state === "off" && next.offset ? (
            <small role="alert">
              {where(next)} landed {formatLength(Math.hypot(...next.offset))} from the plan, more than half the{" "}
              {formatLength(plan.overlap * plan.field_of_view)} it shares with each neighbour. Take it again.
            </small>
          ) : (
            <small>Next: {where(next)}</small>
          )}
          {next.stage ? (
            <span className="stage">Stage x {micrometres(next.stage[0])}, y {micrometres(next.stage[1])}</span>
          ) : (
            <small className="hint">No stage reading to work it out from yet.</small>
          )}
          {stageFrom && <small className="hint">From where {stageFrom} was found, so its move error and drift are allowed for.</small>}
        </div>
      ) : (
        <small role="status">Every cell is taken.</small>
      )}
      <Automatic plan={plan} left={count("waiting", "off")} />
      <div className="manual-buttons">
        <button type="button" disabled={joining || count("taken", "joined", "off") === 0} onClick={join}
          title="Join the cells taken so far into one image, from their raw files, where they were found">{joining ? "Stitching…" : stitched ? "Stitch again" : "Stitch"}</button>
      </div>
      {problem && <small role="alert">{problem}</small>}
      {stitched && (
        <div className="grid-stitched" role="status" aria-label="Stitched">
          <small>
            Joined {stitched.used} of {stitched.total} cells into <code>{stitched.file}</code>, {stitched.shape[0]} × {stitched.shape[1]} pixels.
            {stitched.missing.length > 0 && <> Left out, as their raw files were not found: {stitched.missing.join(", ")}.</>}
          </small>
          <label><input type="checkbox" checked={showStitched} onChange={(e) => onShowStitched(e.target.checked)} /> Show on the map</label>
        </div>
      )}
    </div>
  );
}

/** Taking the grid with the microscope, in a session that logs it. A person starts it; Stop ends it. */
function Automatic({ plan, left }: { plan: GridPlan; left: number }) {
  const base = useApi();
  const [run, setRun] = useState<GridRun>();
  const [problem, setProblem] = useState<string>();
  useEffect(() => {
    let live = true;
    const look = () => void gridRun(base).then((r) => live && setRun(r));
    look();
    const timer = setInterval(look, 1500);
    return () => { live = false; clearInterval(timer); };
  }, [base]);
  if (!run?.available) return null;
  const seconds = left * plan.pixels ** 2 * plan.dwell_time; // scan time alone; moves and flyback add more
  const start = async () => {
    const ask = `Take ${left} cell${left === 1 ? "" : "s"} with the microscope? GloPTEM will move the stage in x and y `
      + `and scan each cell, about ${Math.ceil(seconds)} s of scanning, then put the stage back. `
      + `The field of view must already be ${formatLength(plan.field_of_view)}. The operator must be present.`;
    if (!window.confirm(ask)) return;
    setProblem(await startGridRun(base));
    setRun(await gridRun(base));
  };
  const stop = async () => {
    setProblem(await stopGridRun(base));
    setRun(await gridRun(base));
  };
  return (
    <div className="grid-auto" role="group" aria-label="Automatic grid">
      {run.running ? (
        <button type="button" className="danger" onClick={stop} title="End the run after the current step. Cancel a scan under way on the microscope">Stop</button>
      ) : (
        <button type="button" disabled={left === 0} onClick={start} title="Move the stage to each cell still to take and scan it">Take with the microscope</button>
      )}
      {run.text && <small role="status">{run.running && run.total ? `${run.done} of ${run.total}. ` : ""}{run.text}</small>}
      {problem && <small role="alert">{problem}</small>}
    </div>
  );
}
