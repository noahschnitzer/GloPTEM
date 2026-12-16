import { useEffect, useState } from "react";
import { useApi } from "./api";
import type { Progress } from "./Registration";
import "./log.css";

/** core/activity.py */
interface Entry {
  time: string;
  kind: "file" | "match" | "position" | "decision" | "microscope" | "problem" | "program";
  text: string;
  detail: string;
  about: string[];
}

const KINDS: Record<Entry["kind"], string> = {
  file: "Files",
  match: "Matching",
  position: "Positions",
  decision: "People",
  microscope: "Microscope",
  problem: "Problems",
  program: "GloPTEM",
};
const PAGE = 200; // rows drawn at first; a long session has thousands

/** Everything that happened, asked for only while the tab is shown. */
function useLog(open: boolean): Entry[] | undefined {
  const base = useApi();
  const [log, setLog] = useState<{ key: string; entries: Entry[] }>();
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    let timer: number;
    let known = log ?? { key: "", entries: [] as Entry[] };
    async function poll() {
      try {
        const query = `key=${known.key}&after=${known.entries.length}`;
        const response = await fetch(`${base}/log?${query}`, { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error();
        const { key, entries }: { key: string; entries: Entry[] } = await response.json();
        if (key !== known.key || entries.length) {
          known = { key, entries: key === known.key ? [...known.entries, ...entries] : entries };
          setLog(known);
        }
      } catch {
        // asked again below; the header says when the connection is lost
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, 1000);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [open, base]);
  return log?.entries;
}

interface Props {
  open: boolean;
  registration: Progress | null;
  /** Images that can be selected */
  known: Set<string>;
  onSelect: (id: string) => void;
}

/** What is happening now, then everything that has happened, newest first. */
export function Log({ open, registration, known, onSelect }: Props) {
  const entries = useLog(open);
  const [kind, setKind] = useState<Entry["kind"] | "">("");
  const [words, setWords] = useState("");
  const [rows, setRows] = useState(PAGE);
  const wanted = words.trim().toLowerCase();
  const found = (entries ?? [])
    .filter((e) => (!kind || e.kind === kind) && (!wanted || `${e.text} ${e.detail}`.toLowerCase().includes(wanted)))
    .reverse() // of entries at the same moment, the last is the newest
    .sort((a, b) => Date.parse(b.time) - Date.parse(a.time));
  const present = new Set(entries?.map((e) => e.kind));
  const c = registration?.correlation;
  const waiting = registration?.queued ?? 0;
  return (
    <>
      <section className="log-now" aria-label="Now">
        <h2>Now</h2>
        {!registration ? (
          <small>Nothing is running. This is a saved session.</small>
        ) : registration.phase === "Up to date" ? (
          <small>Waiting for new files</small>
        ) : (
          <>
            <span>{c?.phase ?? registration.phase}</span>
            {(c?.pair || registration.detail) && <small>{c?.pair ?? registration.detail}</small>}
            {c && c.total > 1 && <progress aria-label="Current step" max={c.total} value={c.done} />}
            {waiting > 1 && <small>{waiting - 1} more waiting</small>}
          </>
        )}
      </section>
      <section>
        <div className="section-head">
          <h2>History</h2>
          <small>{entries ? `${found.length} ${found.length === 1 ? "entry" : "entries"}` : ""}</small>
        </div>
        <div className="log-find">
          <select aria-label="Show" value={kind} onChange={(e) => { setKind(e.target.value as Entry["kind"] | ""); setRows(PAGE); }}>
            <option value="">Everything</option>
            {(Object.keys(KINDS) as Entry["kind"][]).filter((k) => present.has(k) || k === kind).map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}
          </select>
          <input type="search" aria-label="Search the log" placeholder="Search" value={words} onChange={(e) => { setWords(e.target.value); setRows(PAGE); }} />
        </div>
        {!entries ? <small>Reading the log…</small> : !found.length && <small>Nothing like that in the log</small>}
        <ol className="log" aria-label="History">
          {found.slice(0, rows).map((e, i, shown) => {
            const day = e.time.slice(0, 10);
            const image = e.about.find((id) => known.has(id));
            const body = <>
              <time dateTime={e.time}>{e.time.slice(11, 19)}</time>
              <span>{e.text}{e.detail && <small>{e.detail}</small>}</span>
            </>;
            return (
              <li key={`${e.time} ${e.text} ${e.detail}`} className={e.kind === "problem" ? "problem" : undefined}>
                {day !== shown[i - 1]?.time.slice(0, 10) && <h3>{day} (UTC)</h3>}
                {image ? <button type="button" title="Select this image" onClick={() => onSelect(image)}>{body}</button> : <div>{body}</div>}
              </li>
            );
          })}
        </ol>
        {found.length > rows && <button type="button" onClick={() => setRows(rows + 5 * PAGE)}>Show older ({found.length - rows})</button>}
      </section>
    </>
  );
}
