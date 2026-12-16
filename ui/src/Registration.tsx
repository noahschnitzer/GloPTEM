import { useEffect, useState } from "react";
import { useApi } from "./api";
import type { Acquisition } from "./records";
import { searchInBox } from "./session";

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
export type Tool = "move" | "box";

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
