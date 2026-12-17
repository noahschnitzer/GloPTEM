import { useEffect, useRef, useState, type FormEvent } from "react";
import { App } from "./App";
import { ReviewDialog, type Report, VolumeReport } from "./VolumeReport";
import { ApiBase } from "./api";
import "./setup.css";

type Mode = "new" | "resume" | "view";
type Settings = {
  name: string; mode: Mode; operator: string; specimen: string; watch: string[];
  host: string; microscope_port: number; interval: number; velox_clock: number; gms_clock: number;
  include_existing: boolean; match: boolean; remove_incomplete: boolean; registration?: string;
};
/** capture/past.py: what is in a file or folder from an earlier experiment. The best export is first. */
type Saved = { path: string; name: string; exported_at: string; images: number; matches: number; covered: number; problem: string };
type Volume = {path: string; shape: number[]};
type Found = { volumes?: Volume[]; path: string; name: string; watch: string; files: number; exports: Saved[] };
/** A session that is open, with a tab. Live means logging the microscope through AutoScript. */
type Tab = { key: string; kind: "live" | "watching" | "saved"; settings: Settings };
type Status = { enabled: boolean; key: string; active: Settings | null; opened: string; sessions: Tab[] };
type Choices = { root: string; cwd: string; today: string; sessions: Settings[];
  /** The computer's own window: one for files and folders, one for each, or none to show (server/dialog.py) */
  dialog?: "any" | "separate" | "" };
type Listing = { path: string; parent: string; folders: string[]; files: string[]; separator: string };

async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch("/api/setup" + path, {
    cache: "no-store",
    ...(body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
  });
  if (response.status === 404 && !path) return { enabled: false, key: "", active: null, opened: "", sessions: [] } as T;
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    if (error?.detail?.[0]?.loc?.at(-1) === "name") {
      throw new Error("Use a session name without slashes or special filename characters.");
    }
    throw new Error(typeof error?.detail === "string" ? error.detail :
      "Check the session name, folder paths and numeric settings.");
  }
  return response.json();
}

const icons = {
  folder: "M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18",
  scope: "M9 3h5v10H9zM10 16h3M12 3V1M14 8a6 6 0 0 1 0 12H5M4 22h16M4 16h3",
  sliders: "M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zM13 15h4v4h-4z",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  up: "M12 20V4m-6 6 6-6 6 6",
  plus: "M5 12h14M12 5v14",
  close: "m6 6 12 12M6 18 18 6",
  logo: "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6M7 12h10M12 7v10",
  file: "M6 2h8l5 5v15H6zM14 2v5h5",
  check: "m4 13 5 5L20 6",
};

function Icon({name}: {name: keyof typeof icons}) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={icons[name]} /></svg>;
}

function Picker({initial, files, choose, cancel}: {initial: string; files?: boolean; choose: (path: string) => void; cancel: () => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [path, setPath] = useState(initial);
  const [listing, setListing] = useState<Listing>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const request = useRef(0);
  async function browse(target: string) {
    const id = ++request.current;
    setLoading(true);
    setError("");
    try {
      const result = await api<Listing>(`/folders?files=${!!files}&path=` + encodeURIComponent(target), {});
      if (id === request.current) {
        setPath(result.path);
        setListing(result);
      }
    } catch (e) {
      if (id === request.current) setError((e as Error).message);
    } finally {
      if (id === request.current) setLoading(false);
    }
  }
  useEffect(() => { dialog.current?.showModal(); browse(initial); }, []);
  return <dialog className="directory" ref={dialog} onCancel={cancel} aria-label={files ? "Choose experiment" : "Choose watch folder"}>
    <h2>{files ? "Choose a file or folder" : "Choose a watch folder"}</h2>
    <p>On the computer running GloPTEM</p>
    <form className="row" onSubmit={e => { e.preventDefault(); browse(path); }}>
      <button type="button" onClick={() => browse("~")}>Home</button>
      <button type="button" aria-label="Parent folder" disabled={!listing || listing.parent === listing.path}
        onClick={() => listing && browse(listing.parent)}><Icon name="up" /></button>
      <input aria-label="Directory path" value={path} onChange={e => {
        request.current++;
        setLoading(false);
        setError("");
        setPath(e.target.value);
      }} />
      <button>Go</button>
    </form>
    {error && <p role="alert">{error}</p>}
    <div className="directories" aria-busy={loading}>
      {loading ? <p>Reading folders…</p> : listing && <>
        {!listing.folders.length && !listing.files.length && <p>No subfolders here. You can select this folder.</p>}
        {listing.folders.map(name => <button key={name} onClick={() => browse(inside(listing, name))}>
          <Icon name="folder" />{name}</button>)}
        {listing.files.map(name => <button key={name} onClick={() => choose(inside(listing, name))}>
          <Icon name="file" />{name}</button>)}
      </>}
    </div>
    <footer><button onClick={cancel}>Cancel</button>
      <button className="primary" disabled={loading || !listing || path !== listing.path || !!error}
        onClick={() => choose(path)}>Use this folder</button></footer>
  </dialog>;
}

const inside = ({path, separator}: Listing, name: string) => path + (path.endsWith(separator) ? "" : separator) + name;

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** What a file or folder holds. A registration saved there is used unless the person says otherwise. */
function Contents({found, registration, use}: {found: Found; registration: string; use: (registration: string) => void}) {
  const good = found.exports.filter(e => !e.problem);
  const used = good.find(e => e.path === registration);
  const left = used ? Math.max(found.files - used.covered, 0) : found.files;
  return <div className="found" role="group" aria-label="What was found">
    {used ? <>
      <p><b>Already registered.</b> {plural(used.images, "image")}, {used.matches} matched, saved {used.exported_at.slice(0, 10)}.</p>
      <p>{!found.watch ? "Its microscope files are not beside it, so the map opens to view, without pictures it does not hold." :
        left ? `${plural(left, "new file")} will be registered.` : "Nothing needs to be registered."}</p>
    </> : <p><b>{plural(found.files, "microscope file")}</b> will be registered.</p>}
    {good.length > 1 && <label>Saved registration
      <select value={registration} disabled={!used} onChange={e => use(e.target.value)}>
        {good.map(e => <option key={e.path} value={e.path}>{e.path.split(/[\\/]/).at(-1)}</option>)}
      </select></label>}
    {good.length > 0 && found.watch && <label className="check"><input type="checkbox" checked={!used}
      onChange={e => use(e.target.checked ? "" : good[0]!.path)} />Register everything again</label>}
    {found.exports.filter(e => e.problem).map(e => <p key={e.path}>Cannot be used: {e.problem}</p>)}
  </div>;
}

function fresh(choices: Choices): Settings {
  let i = 1;
  const name = () => choices.today + "_" + String(i).padStart(2, "0");
  while (choices.sessions.some(s => s.name === name())) i++;
  return { name: name(), mode: "new", watch: [""], operator: "", specimen: "", host: "",
    microscope_port: 7521, interval: 1, velox_clock: 0, gms_clock: 0, include_existing: false, match: true, remove_incomplete: false };
}

/** A new live session, with the folders and clocks of the last one. */
function next(choices: Choices): Settings {
  const last = choices.sessions.find(s => !s.include_existing && s.watch.length);
  return last ? {...last, name: fresh(choices).name, mode: "new", specimen: ""} : fresh(choices);
}

const RECENT = 5;

function Setup({choices, resume, started}: {choices: Choices; resume?: string; started: (s: Status) => void}) {
  const saved = choices.sessions;
  const continued = saved.find(s => s.name === resume);
  const [page, setPage] = useState<"start" | "open" | "live">(continued ? "live" : "start");
  const [form, setForm] = useState(() => continued ?? fresh(choices));
  const [logging, setLogging] = useState(!!continued?.host);
  const [picker, setPicker] = useState<number | "open">(); // a watch folder by number, or what to open
  const [asking, setAsking] = useState(false); // a file or a folder? Windows has a window for each
  const [waiting, setWaiting] = useState(false); // for a choice in the computer's own window
  const [chosen, setChosen] = useState("");
  const [found, setFound] = useState<Found>();
  const [reference, setReference] = useState("");
  const [register, setRegister] = useState(true);
  const [review, setReview] = useState<Report>();
  const volumes = found?.volumes ?? [];
  const volumeMode = page === "open" && !!reference;
  const [all, setAll] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const looking = useRef(0);
  const folders = form.watch.map(s => s.trim()).filter(Boolean);
  const change = (patch: Partial<Settings>) => { setForm(f => ({...f, ...patch})); setError(""); };
  const folder = (index: number, path: string) => { // from the latest form, as choosing a folder can take a while
    setForm(f => ({...f, watch: f.watch.map((w, i) => i === index ? path : w)}));
    setError("");
  };
  const back = () => { looking.current++; setPage("start"); setError(""); };

  async function look(path: string) {
    const id = ++looking.current;
    setPage("open");
    setChosen(path);
    setFound(undefined);
    setReference("");
    setRegister(true);
    setForm(fresh(choices));
    setError("");
    try {
      const result = await api<Found>("/inspect?path=" + encodeURIComponent(path), {});
      if (id !== looking.current) return;
      setChosen(result.path);
      setFound(result);
      setReference(result.volumes?.[0]?.path ?? "");
      change({name: result.name, registration: result.exports.find(e => !e.problem)?.path ?? ""});
    } catch (e) { if (id === looking.current) setError((e as Error).message); }
  }
  /** Choose in Finder or Explorer. The page's own list is for when there is no screen to show those on. */
  async function browse(target: number | "open", what: "any" | "file" | "folder" = target === "open" ? "any" : "folder") {
    if (!choices.dialog) return setPicker(target);
    if (what === "any" && choices.dialog === "separate") {
      back();
      return setAsking(true);
    }
    setWaiting(true);
    setError("");
    try {
      const at = target === "open" ? "" : form.watch[target] ?? "";
      const { path } = await api<{ path: string }>(`/choose?what=${what}&start=` + encodeURIComponent(at), {});
      if (path && target === "open") void look(path);
      else if (path) folder(target as number, path);
    } catch (e) { setError((e as Error).message); }
    setWaiting(false);
  }
  async function start(...attempts: Settings[]) {
    setBusy(true);
    setError("");
    for (const [i, settings] of attempts.entries()) {
      try { return started(await api<Status>("/start", settings)); }
      catch (e) { if (i === attempts.length - 1) setError((e as Error).message); }
    }
    setBusy(false);
  }
  // One made from earlier files takes up any that were not finished, unless they are gone, as on a drive that is unplugged.
  const reopen = async (s: Settings) => {
    // Earlier versions imported reconstructed volumes into ordinary image sessions.
    if (s.include_existing && !s.host && s.watch.length === 1) {
      try {
        const result = await api<Found>("/inspect?path=" + encodeURIComponent(s.watch[0]!), {});
        if (result.volumes?.length && !result.files) return look(result.path);
      } catch { /* The original drive may be offline. Fall back to the saved session. */ }
    }
    const view: Settings = {...s, mode: "view"};
    return start(...(s.include_existing && !s.host && s.watch.length ? [{...s, mode: "resume"} as Settings, view] : [view]));
  };
  // An export covers the whole experiment, so registering again after picking one file means that file alone.
  const source = found && !form.registration && !chosen.endsWith(".gloptem.zip") ? chosen : found?.watch;
  async function viewVolumes() {
    const id = ++looking.current;
    setBusy(true);
    setError("");
    try {
      const query = new URLSearchParams({ path: chosen, reference, register: String(register) });
      const payload = await api<Report>("/volume?" + query, {});
      if (id === looking.current) setReview(payload);
    } catch (e) {
      if (id === looking.current) setError((e as Error).message);
    } finally { setBusy(false); }
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (volumeMode) return void viewVolumes();
    if (page === "open") void start({...form, include_existing: true, host: "", mode: source ? "new" : "view", watch: source ? [source] : []});
    else void start({...form, watch: folders, host: logging ? form.host : "",
      interval: logging ? form.interval : 1, microscope_port: logging ? form.microscope_port : 7521});
  }
  function number(key: "interval" | "microscope_port" | "velox_clock" | "gms_clock", text: string, min?: number, max?: number) {
    return <label>{text}<input required type="number" step={key === "microscope_port" ? 1 : "any"}
      min={min} max={max} value={Number.isNaN(form[key]) ? "" : form[key]}
      onChange={e => change({[key]: e.target.valueAsNumber})} /></label>;
  }
  const name = <label>Session name<input required maxLength={120} value={form.name}
    onChange={e => change({name: e.target.value})} /></label>;
  const people = <div className="pair">
    <label>Operator <input placeholder="Your name (optional)" value={form.operator}
      onChange={e => change({operator: e.target.value})} /></label>
    <label>Specimen <input placeholder="Sample ID (optional)" value={form.specimen}
      onChange={e => change({specimen: e.target.value})} /></label>
  </div>;
  const processing = <>
    <label className="check"><input type="checkbox" checked={form.match}
      onChange={e => change({match:e.target.checked})} />Match overlapping images automatically</label>
    <label className="check"><input type="checkbox" checked={form.remove_incomplete}
      onChange={e => change({remove_incomplete:e.target.checked})} />Remove incomplete images (scans stopped early)</label>
    <p>Seconds to add to each acquisition clock to match this computer.</p>
    <div className="pair">{number("velox_clock","Velox offset (s)")}{number("gms_clock","GMS offset (s)")}</div>
  </>;
  const hint = page === "open" ? (found && !source && !form.registration ? "There is nothing here to open." : "") :
    !form.name.trim() ? "Enter a session name." :
    logging && !form.host.trim() ? "Enter a microscope address or turn off logging." :
    !logging && !folders.length ? "Choose the folder where your files are saved." : "";
  const hold = waiting && <p role="status">Choose in the window that has opened. It may be behind this one.</p>;
  const problem = error && <p role="alert">{error}</p>;
  const primary = (text: string) => <button className="primary" disabled={!!hint || busy || (page === "open" && !found)}>
    {busy ? volumeMode && register && volumes.length > 1 ? "Registering volumes…" : "Opening…" : text}<Icon name="arrow" /></button>;

  return <main className="setup">
    <nav><div className="wordmark"><Icon name="logo" />GloPTEM</div></nav>
    <div className="setup-body">
      {page === "start" ? <>
        <h1>Start</h1>
        <div className="choices">
          <button disabled={waiting} onClick={() => void browse("open")}><Icon name="folder" /><b>Open</b>
            <span>Files or a folder you already have</span></button>
          <button onClick={() => { setForm(next(choices)); setLogging(false); setError(""); setPage("live"); }}><Icon name="scope" /><b>Live acquisition</b>
            <span>Follow files as the microscope saves them</span></button>
        </div>
        <VolumeReport demo={() => api<Report>("/twin-demo", {})} />
        {asking && <div className="row">
          <button disabled={waiting} onClick={() => void browse("open", "folder")}><Icon name="folder" />Choose a folder</button>
          <button disabled={waiting} onClick={() => void browse("open", "file")}><Icon name="file" />Choose a file</button>
        </div>}
        {hold}
        {problem}
        {saved.length > 0 && <section className="recent">
          <h2>Recent</h2>
          {saved.slice(0, all ? undefined : RECENT).map(s => <button key={s.name} disabled={busy} onClick={() => void reopen(s)}>
            {s.name}<small>{s.specimen}</small></button>)}
          {!all && saved.length > RECENT && <button className="link" onClick={() => setAll(true)}>Show all {saved.length}</button>}
        </section>}
      </> : <form onSubmit={submit}>
        <button type="button" className="link" onClick={back}>← Back</button>
        <h1>{page === "open" ? "Open" : "Live acquisition"}</h1>
        {page === "open" ? <>
          <section>
            <div className="row split"><b className="chosen">{chosen}</b>
              <button type="button" disabled={waiting} onClick={() => void browse("open")}>Change</button></div>
            {volumes.length > 0 && <div className="found" role="group" aria-label="3D volumes">
              <p><b>{plural(volumes.length, "3D volume")}</b> detected</p>
              {!!(found?.files || found?.exports.length) && <label className="check">
                <input type="checkbox" checked={!!reference} disabled={busy}
                  onChange={e => setReference(e.target.checked ? volumes[0]!.path : "")}/>
                Open volumes separately from 2D images and saved registrations</label>}
              {reference && <>
                <label>Reference volume<select value={reference} disabled={busy} onChange={e => setReference(e.target.value)}>
                  {volumes.map(v => <option key={v.path} value={v.path}>
                    {v.path.split(/[\\/]/).at(-1)} · {v.shape.slice().reverse().join(" × ")}
                  </option>)}
                </select></label>
                {volumes.length > 1 && <>
                  <p>The widest field by physical area is selected by default.</p>
                  <label className="check"><input type="checkbox" checked={register} disabled={busy}
                    onChange={e => setRegister(e.target.checked)}/>Register {plural(volumes.length-1,"other volume")} in 3D</label>
                </>}
              </>}
            </div>}
            {volumeMode ? null : found ? <Contents found={found} registration={form.registration ?? ""} use={registration => change({registration})} /> :
              !error && <p>Looking inside…</p>}
          </section>
          {!volumeMode && <details><summary><Icon name="sliders" />Options</summary>{name}{people}{processing}</details>}
        </> : <>
          <section>
            {saved.length > 0 && <label>Session<select aria-label="Session" value={form.mode === "resume" ? form.name : ""} onChange={e => {
              const earlier = saved.find(s => s.name === e.target.value);
              change(earlier ?? next(choices));
              setLogging(!!earlier?.host);
            }}><option value="">New session</option>
              {saved.map(s => <option key={s.name} value={s.name}>Continue {s.name}</option>)}</select></label>}
            {form.mode === "new" && <>{name}{people}</>}
          </section>
          <section>
            <h2><Icon name="folder" />Where files are saved</h2>
            {form.watch.map((value, i) => <div key={i} className="row path">
              <input aria-label={`Watch folder ${i+1}`} value={value} placeholder="Enter a path or browse…"
                onChange={e => folder(i, e.target.value)} />
              <button type="button" disabled={waiting} onClick={() => void browse(i)}>Browse</button>
              {(form.watch.length > 1 || value) && <button type="button" aria-label={`Remove folder ${i+1}`}
                onClick={() => change({watch:form.watch.filter((_,j) => i !== j)})}><Icon name="close" /></button>}
            </div>)}
            <button type="button" className="link" onClick={() => change({watch:[...form.watch, ""]})}>
              <Icon name="plus" />Add folder</button>
          </section>
          <section>
            <div className="row split">
              <h2><Icon name="scope" />Microscope logging</h2>
              <button type="button" role="switch" aria-label="Microscope logging" aria-checked={logging}
                onClick={() => { setLogging(!logging); setError(""); }}><i /></button>
            </div>
            <p>Optional and read-only. GloPTEM never moves the stage or takes images.</p>
            {logging && <>
              <label>Microscope host<input required placeholder="Hostname or IP address" value={form.host}
                onChange={e => change({host:e.target.value})} /></label>
              <div className="pair">{number("microscope_port","Port",1,65535)}{number("interval","Reading interval (s)",0.01)}</div>
              <p>Start only with the microscope operator present.</p>
            </>}
          </section>
          <details><summary><Icon name="sliders" />Options</summary>
            <label className="check"><input type="checkbox" checked={form.include_existing}
              onChange={e => change({include_existing:e.target.checked})} />Include files already in the folders</label>
            {processing}</details>
        </>}
        {hold}
        {problem}
        {primary(volumeMode ? "Open in 3D" : page === "open" ? "Open" : form.mode === "resume" ? "Continue" : "Start")}
        {hint && <p>{hint}</p>}
      </form>}
    </div>
    {review && <ReviewDialog report={review} close={() => setReview(undefined)} />}
    {/* Outside the form, or its own form would submit this one */}
    {picker !== undefined && <Picker files={picker === "open"} cancel={() => setPicker(undefined)}
      initial={picker === "open" ? "~" : form.watch[picker] || "~"}
      choose={path => { if (picker === "open") void look(path); else folder(picker, path); setPicker(undefined); }} />}
  </main>;
}

const KINDS = { live: "Live acquisition", watching: "Watching", saved: "" };

export function Launcher() {
  const [status, setStatus] = useState<Status>();
  const [choices, setChoices] = useState<Choices>();
  const [tab, setTab] = useState("");  // the key of a session, or "new" for the setup page
  const [resume, setResume] = useState<string>();
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const sessions = status?.sessions ?? [];
  // Without a choice, show the newest session; with none open, the setup page.
  const current = tab === "new" ? undefined : sessions.find(s => s.key === tab) ?? sessions.at(-1);
  const setup = !!status?.enabled && !current;

  useEffect(() => {
    let cancelled = false;
    let timer: number;
    async function refresh() {
      try {
        const next = await api<Status>("");
        if (!cancelled) setStatus(next);
      } catch (e) { if (!cancelled) setError((e as Error).message); }
      if (!cancelled) timer = window.setTimeout(refresh, 3000);
    }
    refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, []);

  useEffect(() => {
    // The setup page lists the sessions saved on disk, so read them each time it is opened.
    if (!setup) { setChoices(undefined); return; }
    let cancelled = false;
    api<Choices>("/sessions").then(c => { if (!cancelled) setChoices(c); },
      e => { if (!cancelled) setError((e as Error).message); });
    return () => { cancelled = true; };
  }, [setup, sessions.length]);

  const adopt = (next: Status) => { setStatus(next); setTab(next.opened); setError(""); };

  async function close(t: Tab, edit = false) {
    if (t.kind !== "saved" && !window.confirm(
      `Stop ${t.kind === "live" ? "the live acquisition" : "watching"} and close "${t.settings.name}"? ` +
      "The session and its map stay saved.")) return;
    try {
      setStatus(await api<Status>("/stop?session_key=" + t.key, {}));
      if (edit) { setResume(t.kind === "saved" ? undefined : t.settings.name); setTab("new"); } else if (tab === t.key) setTab("");
      setError("");
    } catch (e) { setError((e as Error).message); }
  }

  if (status && !status.enabled) return <App />;
  if (!status) return <p className="empty">{error || "Opening GloPTEM…"}</p>;
  return <div className="shell">
    {sessions.length > 0 && <div className="tabs">
      <div role="tablist" aria-label="Open sessions">
        {sessions.map(t => <div key={t.key} className="tab" data-active={t.key === current?.key}>
          <button role="tab" aria-selected={t.key === current?.key} onClick={() => setTab(t.key)}>
            {KINDS[t.kind] && <span className={`badge ${t.kind}`}>{KINDS[t.kind]}</span>}
            {t.settings.name}
          </button>
          <button className="close" aria-label={`Close ${t.settings.name}`} onClick={() => close(t)}>×</button>
        </div>)}
        <div className="tab" data-active={!current}>
          <button role="tab" aria-selected={!current} onClick={() => { setResume(undefined); setTab("new"); }}>+ Open or start</button>
        </div>
      </div>
      {error && <span role="alert" className="problem">{error}</span>}
    </div>}
    {current ? <>
      <ApiBase.Provider value={`/api/s/${current.key}`}>
        <App key={current.key} settings={<button onClick={() => dialog.current?.showModal()}>
          <Icon name="sliders" />Session settings</button>} />
      </ApiBase.Provider>
      <dialog className="setup active-settings" ref={dialog}>
        <h2>{current.settings.name}</h2>
        <p>{current.kind === "saved" ? "Viewing a saved map" :
          current.kind === "live" ? "Live acquisition, logging the microscope" : "Watching folders"}</p>
        {current.kind !== "saved" && <>
          {current.settings.watch.length > 0 && <h3>Watch folders</h3>}
          {current.settings.watch.map(path => <p key={path}>{path}</p>)}
          <p>Microscope logging · {current.settings.host || "Off"}</p>
          <p>Image matching · {current.settings.match ? "On" : "Off"}</p>
          <p>Stop monitoring to change settings. The session and its map are saved.</p>
        </>}
        {error && <p role="alert">{error}</p>}
        <footer><button onClick={() => dialog.current?.close()}>Cancel</button>
          <button className="primary" onClick={() => { dialog.current?.close(); void close(current, true); }}>
            {current.kind === "saved" ? "Close map" : "Stop & edit setup"}</button></footer>
      </dialog>
    </> : choices ? <Setup choices={choices} resume={resume} started={adopt} />
      : <p className="empty">{error || "Opening GloPTEM…"}</p>}
    {!sessions.length && error && choices && <p role="alert" className="shell-error">{error}</p>}
  </div>;
}
