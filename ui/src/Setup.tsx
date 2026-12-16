import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { App } from "./App";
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
type Found = { path: string; name: string; watch: string; files: number; exports: Saved[] };
/** A session that is open, with a tab. Live means logging the microscope through AutoScript. */
type Tab = { key: string; kind: "live" | "watching" | "saved"; settings: Settings };
type Status = { enabled: boolean; key: string; active: Settings | null; opened: string; sessions: Tab[] };
type Choices = { root: string; cwd: string; today: string; sessions: Settings[] };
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
    <p>Folders on the computer running GloPTEM</p>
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

/** Pick a file or folder from an earlier experiment, and say what is in it. An export found there is used. */
function Past({path, found, registration, look, browse, use}: {
  path: string; found?: Found; registration: string; look: (path: string) => void; browse: () => void; use: (registration: string) => void;
}) {
  const [typed, setTyped] = useState(path);
  useEffect(() => setTyped(path), [path]);
  const good = found?.exports.filter(e => !e.problem) ?? [];
  const used = good.find(e => e.path === registration);
  const left = found && used ? Math.max(found.files - used.covered, 0) : 0;
  return <section>
    <h2><Icon name="folder" />Files or folder</h2>
    <p>Microscope files you saved earlier. GloPTEM looks inside for a registration exported before, and never changes your files.</p>
    <div className="row path">
      <input aria-label="File or folder" value={typed} placeholder="Enter a path or browse…" onChange={e => setTyped(e.target.value)}
        onBlur={() => typed.trim() && typed !== path && look(typed)}
        onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); if (typed.trim()) look(typed); } }} />
      <button type="button" onClick={browse}>Browse</button>
    </div>
    {found && <div className="found" role="group" aria-label="What was found">
      {found.watch && <p><b>{plural(found.files, "microscope file")}</b></p>}
      {good.length > 0 ? <>
        {good.map((e, i) => <label key={e.path} className="check">
          <input type="radio" name="registration" checked={registration === e.path} onChange={() => use(e.path)} />
          <span>Use the saved registration{i === 0 && good.length > 1 ? " (best fit)" : ""}
            <small>{plural(e.images, "image")}, {e.matches} matched · saved {e.exported_at.slice(0, 10)} · {e.path.split(/[\\/]/).at(-1)}</small></span>
        </label>)}
        {found.watch && <label className="check">
          <input type="radio" name="registration" checked={!registration} onChange={() => use("")} />
          <span>Register again<small>Compares every image from the start, which takes longer</small></span>
        </label>}
        {used && <p>{!found.watch ? "Its microscope files are not beside it, so the map opens to view, without new images." :
          left ? `${plural(left, "file")} not in it will be registered.` : "Nothing needs to be registered."}</p>}
      </> : <p>No saved registration here, so the images will be registered now.</p>}
      {found.exports.filter(e => e.problem).map(e => <p key={e.path}>Cannot be used: {e.problem}</p>)}
    </div>}
  </section>;
}

function fresh(choices: Choices): Settings {
  let i = 1;
  const name = () => choices.today + "_" + String(i).padStart(2, "0");
  while (choices.sessions.some(s => s.name === name())) i++;
  return { name: name(), mode: "new", watch: [""], operator: "", specimen: "", host: "",
    microscope_port: 7521, interval: 1, velox_clock: 0, gms_clock: 0, include_existing: false, match: true, remove_incomplete: false };
}

function Configure({choices, resume, started, importer}: {
  choices: Choices; resume?: string; started: (s: Status) => void; importer?: ReactNode;
}) {
  const saved = choices.sessions;
  const [form, setForm] = useState(() => saved.find(s => s.name === resume) ?? fresh(choices));
  const [logging, setLogging] = useState(!!form.host);
  const [picker, setPicker] = useState<number>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [past, setPast] = useState(false);  // opening an earlier experiment: a new session made from files saved before
  const [chosen, setChosen] = useState("");
  const [found, setFound] = useState<Found>();
  const [picking, setPicking] = useState(false);
  const looking = useRef(0);
  const view = !past && form.mode === "view";
  const folders = form.watch.map(s => s.trim()).filter(Boolean);
  const change = (patch: Partial<Settings>) => { setForm(f => ({...f, ...patch})); setError(""); };
  async function look(path: string) {
    const id = ++looking.current;
    setChosen(path);
    setFound(undefined);
    change({registration: ""});
    try {
      const next = await api<Found>("/inspect?path=" + encodeURIComponent(path), {});
      if (id !== looking.current) return;
      setChosen(next.path);
      setFound(next);
      change({name: next.name, registration: next.exports.find(e => !e.problem)?.path ?? ""});
    } catch (e) { if (id === looking.current) setError((e as Error).message); }
  }
  // An export covers the whole experiment, so registering again after picking one file means that file alone.
  const source = found && !form.registration && !chosen.endsWith(".gloptem.zip") ? chosen : found?.watch;
  const load = (s: Settings) => { change(s); setLogging(!!s.host); };
  const folder = (index: number, path: string) => {
    const watch = [...form.watch];
    watch[index] = path;
    change({watch});
  };
  function number(key: "interval" | "microscope_port" | "velox_clock" | "gms_clock", text: string, min?: number, max?: number) {
    return <label>{text}<input required type="number" step={key === "microscope_port" ? 1 : "any"}
      min={min} max={max} value={Number.isNaN(form[key]) ? "" : form[key]}
      onChange={e => change({[key]: e.target.valueAsNumber})} /></label>;
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      started(await api<Status>("/start", past ? {...fresh(choices), name: form.name, operator: form.operator,
        specimen: form.specimen, velox_clock: form.velox_clock, gms_clock: form.gms_clock, match: form.match,
        remove_incomplete: form.remove_incomplete, registration: form.registration ?? "", include_existing: true,
        mode: source ? "new" : "view", watch: source ? [source] : []} : {...form, watch: folders, host: logging ? form.host : "",
        interval: logging ? form.interval : 1, microscope_port: logging ? form.microscope_port : 7521}));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  const hint = past && !found ? "Choose a file or folder." : past && !source && !form.registration ? "There is nothing here to open." :
    view ? "" : !form.name.trim() ? "Enter a session name." :
    past ? "" : logging && !form.host.trim() ? "Enter a host or turn off microscope logging." :
    !logging && !folders.length ? "Choose a folder or turn on logging to start." : "";
  return <main className="setup">
    <nav><div className="wordmark"><Icon name="logo" />GloPTEM</div><span>Session setup</span>{importer}</nav>
    <div className="setup-body">
      <h1>Set up your session</h1>
      <p>Choose where your data arrives and how GloPTEM should follow it.</p>
      <form className="workspace" onSubmit={submit}>
        <div className="sections">
          <section>
            <div className="row split">
              <h2>Session</h2>
              <div className="modes">
                {(saved.length ? ["new","resume","view"] as const : ["new"] as const).map((mode, i) =>
                  <button type="button" key={mode} aria-pressed={!past && form.mode === mode}
                    onClick={() => { setPast(false); load(mode === "new" ? fresh(choices) :
                      {...(form.mode === "new" ? saved[0]! : form), mode}); }}>{["New", "Resume", "View"][i]}</button>)}
                <button type="button" aria-pressed={past} onClick={() => {
                  setPast(true); setFound(undefined); setChosen(""); load(fresh(choices)); }}>Open past experiment</button>
              </div>
            </div>
            {form.mode === "new" ? <>
              <label>Session name<input required maxLength={120} value={form.name}
                onChange={e => change({name: e.target.value})} /></label>
              <div className="pair">
                <label>Operator <input placeholder="Your name (optional)" value={form.operator}
                  onChange={e => change({operator: e.target.value})} /></label>
                <label>Specimen <input placeholder="Sample ID (optional)" value={form.specimen}
                  onChange={e => change({specimen: e.target.value})} /></label>
              </div>
              {saved.length > 0 && !past && <button type="button" className="link" onClick={() => {
                load({...saved[0]!, mode: "new", name: form.name, specimen: form.specimen,
                  operator: form.operator || saved[0]!.operator, include_existing: false});
                setLogging(false);
              }}>Reuse last setup</button>}
            </> : <>
              <label>Saved session<select value={form.name} onChange={e =>
                load({...saved.find(s => s.name === e.target.value)!, mode: form.mode})}>
                {saved.map(s => <option key={s.name}>{s.name}</option>)}</select></label>
              <p>{view ? "Open the saved map without starting the watcher or microscope logger." :
                "Keep the existing map and catch up on files saved since the session began."}</p>
            </>}
          </section>
          {past && <Past path={chosen} found={found} registration={form.registration ?? ""} look={look} browse={() => setPicking(true)}
            use={registration => change({registration})} />}
          {!view && <>
            {!past && <><section>
              <h2><Icon name="folder" />Watch folders</h2>
              <p>Use the folders where your acquisition software saves files. Subfolders are included.</p>
              {form.watch.map((value, i) => <div key={i} className="row path">
                <input aria-label={`Watch folder ${i+1}`} value={value} placeholder="Enter a path or browse…"
                  onChange={e => folder(i, e.target.value)} />
                <button type="button" onClick={() => setPicker(i)}>Browse</button>
                {(form.watch.length > 1 || value) && <button type="button" aria-label={`Remove folder ${i+1}`}
                  onClick={() => change({watch:form.watch.filter((_,j) => i !== j)})}><Icon name="close" /></button>}
              </div>)}
              <button type="button" className="link" onClick={() => change({watch:[...form.watch, ""]})}>
                <Icon name="plus" />Add folder</button>
              <label className="check"><input type="checkbox" checked={form.include_existing}
                onChange={e => change({include_existing:e.target.checked})} />Include files saved before this session</label>
            </section>
            <section>
              <div className="row split">
                <h2><Icon name="scope" />Microscope logging</h2>
                <button type="button" role="switch" aria-label="Microscope logging" aria-checked={logging}
                  onClick={() => { setLogging(!logging); setError(""); }}><i /></button>
              </div>
              <p>Optional read-only AutoScript connection. GloPTEM never moves the stage or takes images.</p>
              {logging && <>
                <label>Microscope host<input required placeholder="Hostname or IP address" value={form.host}
                  onChange={e => change({host:e.target.value})} /></label>
                <div className="pair">{number("microscope_port","Port",1,65535)}{number("interval","Reading interval (s)",0.01)}</div>
                <p>Start only with the microscope operator present.</p>
              </>}
            </section></>}
            <details><summary><Icon name="sliders" />Advanced settings</summary>
              <label className="check"><input type="checkbox" checked={form.match}
                onChange={e => change({match:e.target.checked})} />Match overlapping images automatically</label>
              <label className="check"><input type="checkbox" checked={form.remove_incomplete}
                onChange={e => change({remove_incomplete:e.target.checked})} />Remove incomplete images (scans stopped early)</label>
              <p>Seconds to add to each acquisition clock to match this computer.</p>
              <div className="pair">{number("velox_clock","Velox offset (s)")}{number("gms_clock","GMS offset (s)")}</div>
            </details>
          </>}
        </div>
        <section className="review">
          <h2>{past ? "Past experiment" : view ? "Saved map" : "Session summary"}</h2>
          <dl>
            <dt>Session location</dt><dd>{choices.root}{choices.root.includes("\\") ? "\\" : "/"}{form.name.trim()}</dd>
            {past && found && <>
              <dt>Files</dt><dd>{source || "Not beside the export"}</dd>
              <dt>Registration</dt><dd>{form.registration ? "Saved, so it is not repeated" : form.match ? "Automatic matching" : "Stage and region only"}</dd>
            </>}
            {!view && !past && <>
              <dt>Data source</dt><dd>{folders.length ? folders.length + (folders.length === 1 ? " watch folder" : " watch folders") :
                logging ? "Microscope only" : "No folders selected"}</dd>
              <dt>Microscope</dt><dd>{logging ? form.host || "Host required" : "Disconnected"}</dd>
              <dt>Placement</dt><dd>{form.match ? "Automatic matching" : "Stage and region only"}</dd>
            </>}
          </dl>
          {error && <p role="alert">{error}</p>}
          <button className="primary" disabled={!!hint || busy}>
            {busy ? "Opening…" : past ? "Open experiment" : view ? "Open map" : form.mode === "resume" ? "Resume session" : "Start session"}
            <Icon name="arrow" /></button>
          {!view && <p>{hint || "Settings are saved with the session."}</p>}
        </section>
      </form>
    </div>
    {/* Outside the form, or its own form would submit this one */}
    {picking && <Picker files initial={chosen && !found ? "~" : (found?.files === 1 ? "" : found?.watch) || "~"} cancel={() => setPicking(false)}
      choose={path => { setPicking(false); void look(path); }} />}
    {picker !== undefined && <Picker initial={form.watch[picker] || choices.cwd}
      choose={path => {folder(picker, path); setPicker(undefined);}} cancel={() => setPicker(undefined)} />}
  </main>;
}

const KINDS = { live: "Live acquisition", watching: "Watching", saved: "" };

/** Pick an exported .gloptem.zip. The server opens it as a saved session and it gets a tab. */
function ImportButton({busy, onFile}: {busy: boolean; onFile: (file: File) => void}) {
  return <label className="import" aria-disabled={busy}>
    <input type="file" accept=".zip" hidden disabled={busy} aria-label="Open an exported file"
      onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; if (file) onFile(file); }} />
    {busy ? "Opening…" : "Open file…"}
  </label>;
}

export function Launcher() {
  const [status, setStatus] = useState<Status>();
  const [choices, setChoices] = useState<Choices>();
  const [tab, setTab] = useState("");  // the key of a session, or "new" for the setup page
  const [resume, setResume] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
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

  async function importFile(file: File) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/setup/import?filename=" + encodeURIComponent(file.name), {
        method: "POST", headers: { "Content-Type": "application/zip" }, body: file, cache: "no-store",
      });
      if (!response.ok) {
        const detail = (await response.json().catch(() => null))?.detail;
        throw new Error(typeof detail === "string" ? detail : "That file could not be opened.");
      }
      adopt(await response.json());
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function close(t: Tab, edit = false) {
    if (t.kind !== "saved" && !window.confirm(
      `Stop ${t.kind === "live" ? "the live acquisition" : "watching"} and close "${t.settings.name}"? ` +
      "The session and its map stay saved.")) return;
    try {
      setStatus(await api<Status>("/stop?session_key=" + t.key, {}));
      if (edit) { setResume(t.settings.name); setTab("new"); } else if (tab === t.key) setTab("");
      setError("");
    } catch (e) { setError((e as Error).message); }
  }

  if (status && !status.enabled) return <App />;
  if (!status) return <p className="empty">{error || "Opening GloPTEM…"}</p>;
  const importer = <ImportButton busy={busy} onFile={importFile} />;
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
          <button role="tab" aria-selected={!current} onClick={() => setTab("new")}>+ New session</button>
        </div>
      </div>
      {importer}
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
    </> : choices ? <Configure choices={choices} resume={resume} started={adopt}
      importer={sessions.length ? undefined : importer} />
      : <p className="empty">{error || "Opening GloPTEM…"}</p>}
    {!sessions.length && error && choices && <p role="alert" className="shell-error">{error}</p>}
  </div>;
}
