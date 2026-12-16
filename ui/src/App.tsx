import { useApi } from "./api";
import { Log } from "./Log";
import { Corrections } from "./Corrections";
import { Check, Groups, Incomplete, Removed, Selection } from "./Curate";
import { Export } from "./Export";
import { Focus } from "./Focus";
import { type Correlation, Manual, Registration, type Tool, useRegistration } from "./Registration";
import { type CSSProperties, type MouseEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { COLOURS, MODALITY_NAMES } from "./colours";
import { FLAG_COLOUR, FLAG_TEXT, type Flag, isIncomplete, placementFlags, scannedPercent } from "./flags";
import { descendants, type Layer, layers } from "./layers";
import { formatLength, formatPoint, formatTime, largestSigma } from "./format";
import { type Registering, SpecimenMap } from "./Map";
import { detectorName, previewUrl, signalLabel, usePreviewList } from "./previews";
import type { Acquisition, Note, Placement } from "./records";
import { useSession } from "./session";
import { type Kind, Shape } from "./symbols";
import { Thumbnail } from "./Thumbnail";
import { Viewer } from "./Viewer";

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
  group?: string;
  onOpen: () => void;
}

function Details(props: DetailsProps) {
  const base = useApi();
  const { acquisition: a, placement: p, anchor, signals, signal, onSignal, flags, parts, group, onOpen } = props;
  const moved = p?.stage_position && Math.hypot(p.position[0] - p.stage_position[0], p.position[1] - p.stage_position[1]);
  const alpha = a.stage.alpha;
  return (
    <section>
      <div className="section-head">
        <h2 title={a.name}>{a.name}</h2>
        <button type="button" title="Its picture, FFT, metadata and comments. Double-clicking the image does the same" onClick={onOpen}>Open</button>
      </div>
      {flags.length > 0 && (
        <ul className="flags">
          {flags.map((f) => <li key={f} className="flag"><Ring />{FLAG_TEXT[f]}</li>)}
        </ul>
      )}
      {signal && a.shape && (
        <div onDoubleClick={onOpen}>
          <Thumbnail
            url={previewUrl(base, a.id, signal)}
            shape={a.shape}
            affine={p?.pixel_to_specimen ?? p?.stage_pixel_to_specimen}
            label={`${a.name}, ${signalLabel(signal)}, turned as on the map`}
          />
        </div>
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
        {group && <><dt>Group</dt><dd>{group}</dd></>}
        {isIncomplete(a) && <><dt>Incomplete</dt><dd>{scannedPercent(a)}% of the rows were scanned</dd></>}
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
    </section>
  );
}

const EYE = ["M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z", "M12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z"];
const EYE_OFF = ["M9.9 5.2A9.6 9.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-2.2 3.1", "M6.6 6.6C3.7 8.5 2 12 2 12s3.6 7 10 7a9.4 9.4 0 0 0 5.4-1.6", "M9.9 9.9a3 3 0 0 0 4.2 4.2", "M2 2l20 20"];
const INVERT = ["M7 4 3 8l4 4", "M3 8h14", "M17 12l4 4-4 4", "M21 16H7"];

function Icon({ paths }: { paths: string[] }) {
  return (
    <svg className="icon" width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
      {paths.map((d) => <path key={d} d={d} />)}
    </svg>
  );
}

export function App({settings}: {settings?: ReactNode}) {
  const { state, connected } = useSession();
  const [stageOnly, setStageOnly] = useState(false);
  const [selected, setPrimary] = useState<string>();
  const [extra, setExtra] = useState(new Set<string>()); // chosen besides the selected one
  const [goTo, setGoTo] = useState<{ id: string }>();
  const [fade, setFade] = useState(1);
  const setSelected = (id?: string) => {
    setPrimary(id);
    setExtra(new Set());
    setFade(1);
  };
  // A second click soon after, at the same place, opens the image that the first one chose. The browser's own double
  // click cannot be used: choosing an image moves things, so that the second click lands on something else. That click
  // is taken here before it arrives, as what it lands on may be the Remove button.
  const [viewing, setViewing] = useState(false);
  const press = useRef({ count: 0, time: 0, at: [0, 0] as [number, number] }); // the time it was made, not noticed
  const tapped = useRef<{ id: string; press: typeof press.current }>(undefined);
  const opened = useRef(0); // the press that opened an image; the map may report it as well
  const second = () => {
    const [first, now] = [tapped.current, press.current];
    if (!first || now.count !== first.press.count + 1 || now.time - first.press.time > 500) return false;
    if (Math.hypot(now.at[0] - first.press.at[0], now.at[1] - first.press.at[1]) > 8) return false;
    tapped.current = undefined;
    opened.current = now.count;
    getSelection()?.removeAllRanges(); // the browser selects the word it thinks was double-clicked
    setSelected(first.id);
    setViewing(true);
    return true;
  };
  const tap = (id?: string) => {
    if (second() || opened.current === press.current.count) return;
    tapped.current = id ? { id, press: press.current } : undefined;
    setSelected(id);
  };
  const [hidden, setHidden] = useState(new Set<string>());
  const [circles, setCircles] = useState(true);
  const [side, setSide] = useState(384);
  const [links, setLinks] = useState(true);
  const [coverage, setCoverage] = useState(false);
  const [stacking, setStacking] = useState(true);
  const { session, solution, timeline, verdicts } = state;
  const author = session?.operator ?? "";
  const registration = useRegistration();
  const [tab, setTab] = useState<"general" | "registration" | "focus" | "log">("general");
  const [tool, setTool] = useState<Tool>();
  const parts = sameScan(state.acquisitions);
  const inParts = new Set([...parts.values()].flat().map((a) => a.id));
  const whole = state.acquisitions.filter((a) => !inParts.has(a.id));
  const acquisitions = whole.filter((a) => !state.removed.has(a.id));
  const removed = whole.filter((a) => state.removed.has(a.id));
  const withParts = (ids: string[]) => ids.flatMap((id) => [id, ...(parts.get(id) ?? []).map((a) => a.id)]);
  const present = new Set(acquisitions.map((a) => a.id));
  const shownName = new Map(acquisitions.map((a) => [a.id, a.name]));
  const matches = state.matches.filter((m) => present.has(m.parent_id) && present.has(m.child_id));
  const groups = new Map<string, string[]>();
  for (const a of acquisitions) {
    const name = state.groups.get(a.id);
    if (name) groups.set(name, [...(groups.get(name) ?? []), a.id]);
  }
  const chosen = [...new Set([...(selected ? [selected] : []), ...extra])].filter((id) => present.has(id));
  const choose = (ids: string[]) => {
    setSelected(ids[0]);
    setExtra(new Set(ids.slice(1)));
  };
  // An image recorded with a spectrum takes the spectrum's colour, so EDS scans stand apart from plain images.
  const kindOf = (a: Acquisition): Kind => parts.get(a.id)?.[0]?.modality ?? a.modality;
  const colourOf = (a: Acquisition) => COLOURS[kindOf(a)];
  const placements = new Map(solution?.placements.map((p) => [p.acquisition_id, p]));
  const current = acquisitions.find((a) => a.id === selected);
  useEffect(() => {
    if (viewing && !current) setViewing(false);
  }, [viewing, !current]);
  const flags = placementFlags(acquisitions, placements, timeline);

  // The image being registered, and the one it is compared with. A finished result stays up for a few seconds.
  // shortcut: the status names images instead of giving ids, so names must be unique; ask area 4 for ids.
  const shownId = useMemo(() => {
    const ids = new Map(state.acquisitions.map((a) => [a.name, a.id]));
    for (const [id, ps] of parts) for (const part of ps) ids.set(part.name, id); // an EDS map is shown as its image
    return ids;
  }, [state.acquisitions]);
  const pairOf = (c: Correlation) => {
    const [child, parent] = c.pair.split(" ↔ ").map((name) => shownId.get(name));
    return child && parent ? { child, parent } : undefined;
  };
  const latest = registration?.recent?.[0];
  const latestKey = latest && `${latest.pair} ${latest.seconds}`;
  const [result, setResult] = useState<{ key: string; outcome: string; child: string; parent: string }>();
  const seen = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (seen.current === undefined) {
      seen.current = latestKey ?? ""; // a result from before the page opened is old news
      return;
    }
    if (!latest || latestKey === seen.current) return;
    seen.current = latestKey;
    const pair = pairOf(latest);
    if (!pair) return;
    setResult({ key: latestKey!, outcome: latest.outcome, ...pair });
    const timer = setTimeout(() => setResult((r) => (r?.key === latestKey ? undefined : r)), 4000);
    return () => clearTimeout(timer);
  }, [latestKey]);
  const running = registration?.correlation;
  const runningPair = running && pairOf(running);
  const registering: Registering | undefined = runningPair
    ? { ...runningPair, phase: running.phase, done: running.done, total: running.total }
    : result && { child: result.child, parent: result.parent, outcome: result.outcome };

  // The list nests each image under the smallest one that holds all of it. Hiding a branch hides what is inside.
  const tree = useMemo(() => layers(acquisitions, placements), [state.acquisitions, state.removed, solution]);
  const [collapsed, setCollapsed] = useState(new Set<string>());
  useEffect(() => {
    // Open the branches above an image selected on the map, so it can be seen in the list.
    const path = (ls: Layer[]): string[] | undefined => {
      for (const l of ls) {
        if (l.acquisition.id === selected) return [];
        const below = path(l.children);
        if (below) return [l.acquisition.id, ...below];
      }
    };
    const above = path(tree) ?? [];
    if (above.some((id) => collapsed.has(id))) setCollapsed((c) => new Set([...c].filter((id) => !above.includes(id))));
  }, [selected, tree]);
  const toggleShown = (ids: string[], show: boolean) =>
    setHidden((h) => {
      const next = new Set(h);
      for (const id of ids) {
        if (show) next.delete(id);
        else next.add(id);
      }
      return next;
    });

  // Ctrl or Cmd adds one image to the selection; Shift adds everything from the selected one to this one.
  const pick = (e: MouseEvent, id: string) => {
    if (e.shiftKey && selected) {
      const order = (ls: Layer[]): string[] => ls.flatMap((l) => [l.acquisition.id, ...(collapsed.has(l.acquisition.id) ? [] : order(l.children))]);
      const ids = order(tree);
      const [from, to] = [ids.indexOf(selected), ids.indexOf(id)];
      if (from >= 0 && to >= 0) setExtra(new Set([...extra, ...ids.slice(Math.min(from, to), Math.max(from, to) + 1)]));
    } else if (e.ctrlKey || e.metaKey) {
      if (!selected) setSelected(id);
      else if (id === selected) choose([...extra]);
      else {
        const next = new Set(extra);
        if (!next.delete(id)) next.add(id);
        setExtra(next);
      }
    } else tap(id);
  };

  // Linked images (simultaneous detectors) show HAADF, or their first signal, until switched in the details.
  const previewList = usePreviewList(acquisitions.map((a) => a.id), registration?.phase === "Remaking pictures" ? registration.detail : "");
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
    <div
      className="app"
      style={{ "--side": `${side}px` } as CSSProperties}
      onPointerDownCapture={(e) => {
        press.current = { count: press.current.count + 1, time: e.timeStamp, at: [e.clientX, e.clientY] };
      }}
      onClickCapture={(e) => {
        if (e.detail && second()) e.stopPropagation();
      }}
      onMouseDownCapture={(e) => {
        if (e.detail > 1 && tapped.current) e.preventDefault(); // nor focus or select what has moved there
      }}
    >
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
        <label title="Gather images that could not be matched into a stack on the wider image they lie in">
          <input type="checkbox" checked={stacking} onChange={(e) => setStacking(e.target.checked)} />
          Stack unmatched
        </label>
        {settings}
        <Export disabled={!connected || !state.acquisitions.length} />
        <span className={connected ? "status" : "status lost"} role="status">
          {connected ? "Connected" : "Connection lost, retrying"}
        </span>
      </header>
      <SpecimenMap
        {...{ acquisitions, solution, stageOnly, selected, signals, hidden, circles, flags, colourOf, kindOf, links, coverage, goTo, fade, stacking, author }}
        matches={matches.filter((m) => verdicts.get(m.id) !== false)}
        registering={registering}
        onSelect={setSelected}
        onTap={tap}
        tool={tool}
        onTool={setTool}
      />
      {viewing && current && (
        <Viewer
          acquisition={current}
          type={typeLabel(current, parts.get(current.id))}
          signals={previewList.get(current.id) ?? []}
          signal={signals.get(current.id)}
          onSignal={(s) => setPicked((m) => new Map(m).set(current.id, s))}
          notes={timeline.filter((t) => t.type === "note" && t.acquisition_id === current.id) as Note[]}
          author={author}
          onClose={() => setViewing(false)}
        />
      )}
      <Resizer width={side} onWidth={setSide} />
      <aside>
        <div className="tabs" role="tablist" aria-label="Side panel">
          <button type="button" role="tab" id="tab-general" aria-controls="panel-general" aria-selected={tab === "general"} onClick={() => setTab("general")}>
            General
          </button>
          <button type="button" role="tab" id="tab-registration" aria-controls="panel-registration" aria-selected={tab === "registration"} onClick={() => setTab("registration")}>
            Registration
            {registering && !registering.outcome && <span className="busy" aria-label="running" />}
          </button>
          <button type="button" role="tab" id="tab-focus" aria-controls="panel-focus" aria-selected={tab === "focus"} onClick={() => setTab("focus")}>
            Focus
          </button>
          <button type="button" role="tab" id="tab-log" aria-controls="panel-log" aria-selected={tab === "log"} onClick={() => setTab("log")}>
            Log
          </button>
        </div>
        <div role="tabpanel" id="panel-general" aria-labelledby="tab-general" hidden={tab !== "general"}>
        {connected && solution && (
          <Check
            {...{ acquisitions, placements, matches, verdicts, selected, fade, author }}
            reference={solution.reference_id}
            onFade={setFade}
            onShow={(id) => {
              setSelected(id);
              setGoTo({ id });
            }}
            onChoose={choose}
          />
        )}
        <section>
          <div className="section-head">
            <h2>Acquisitions</h2>
            <div className="icon-buttons">
              <button type="button" aria-label="Show all" title="Show all" disabled={!hidden.size} onClick={() => setHidden(new Set())}>
                <Icon paths={EYE} />
              </button>
              <button
                type="button"
                aria-label="Hide all"
                title="Hide all"
                disabled={acquisitions.every((a) => hidden.has(a.id))}
                onClick={() => setHidden(new Set(acquisitions.map((a) => a.id)))}
              >
                <Icon paths={EYE_OFF} />
              </button>
              <button
                type="button"
                aria-label="Invert: show what is hidden and hide what is shown"
                title="Invert"
                onClick={() => setHidden((h) => new Set(acquisitions.filter((a) => !h.has(a.id)).map((a) => a.id)))}
              >
                <Icon paths={INVERT} />
              </button>
            </div>
          </div>
          <Incomplete {...{ acquisitions, withParts, author }} reference={solution?.reference_id} onChoose={choose} />
          {chosen.length > 0 && (
            <Selection
              ids={withParts(chosen)}
              count={chosen.length}
              groups={[...groups.keys()]}
              grouped={chosen.some((id) => state.groups.has(id))}
              author={author}
              onClear={() => setSelected(undefined)}
            />
          )}
          <ul className="list">
            {(function rows(ls: Layer[], depth: number): ReactNode[] {
              return ls.flatMap((layer) => {
              const { acquisition: a, children } = layer;
              const p = placements.get(a.id);
              const inner = descendants(layer);
              const branch = [a.id, ...inner];
              const shownCount = branch.filter((id) => !hidden.has(id)).length;
              const open = !collapsed.has(a.id);
              return [
                <li key={a.id} className={hidden.has(a.id) ? "hidden" : undefined} style={{ "--depth": depth } as CSSProperties}>
                  {children.length ? (
                    <button
                      type="button"
                      className="twisty"
                      aria-expanded={open}
                      aria-label={`${open ? "Collapse" : "Expand"} the ${inner.length} images inside ${a.name}`}
                      onClick={() =>
                        setCollapsed((c) => {
                          const next = new Set(c);
                          if (!next.delete(a.id)) next.add(a.id);
                          return next;
                        })
                      }
                    >
                      <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M3 1.5 6.5 5 3 8.5" /></svg>
                    </button>
                  ) : (
                    <span className="twisty" />
                  )}
                  <input
                    type="checkbox"
                    aria-label={inner.length ? `Show ${a.name} and the ${inner.length} images inside it on the map` : `Show ${a.name} on the map`}
                    checked={shownCount === branch.length}
                    ref={(box) => {
                      if (box) box.indeterminate = shownCount > 0 && shownCount < branch.length;
                    }}
                    onChange={() => toggleShown(branch, shownCount < branch.length)}
                  />
                  <button type="button" aria-pressed={a.id === selected} className={extra.has(a.id) ? "chosen" : undefined} title="Double-click opens it. Ctrl or Cmd click adds to the selection, Shift click a range" onClick={(e) => pick(e, a.id)}>
                    <span className="name" title={a.name}>{a.name}</span>
                    <Shape kind={kindOf(a)} colour={colourOf(a)} label={typeLabel(a, parts.get(a.id))} />
                    {flags.has(a.id) && (
                      <span className="flag" title={flags.get(a.id)!.map((f) => FLAG_TEXT[f]).join("; ")}>
                        <Ring />
                        <span className="visually-hidden">{flags.get(a.id)!.map((f) => FLAG_TEXT[f]).join("; ")}</span>
                      </span>
                    )}
                    {isIncomplete(a) ? (
                      <small className="stopped">Incomplete, {scannedPercent(a)}%</small>
                    ) : (
                      <small>{p ? supportLabel(p) : "Not placed"}</small>
                    )}
                    {!open && <small className="count">+{inner.length}</small>}
                  </button>
                </li>,
                ...(open ? rows(children, depth + 1) : []),
              ];
              });
            })(tree, 0)}
          </ul>
          <Groups groups={groups} hidden={hidden} onShown={toggleShown} onChoose={choose} />
          <Removed images={removed} withParts={withParts} author={author} />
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
            group={state.groups.get(current.id)}
            onOpen={() => setViewing(true)}
          />
        )}
        <section>
          <h2>Events and notes</h2>
          <ul className="timeline">
            {timeline.toSorted((a, b) => a.time.localeCompare(b.time)).map((t) => (
              <li key={t.id}>
                <small>
                  {formatTime(t.time)} · {t.type === "note" ? t.author : t.kind}
                  {t.type === "note" && t.acquisition_id && present.has(t.acquisition_id) && (
                    <> · <button type="button" onClick={() => setSelected(t.acquisition_id!)}>{shownName.get(t.acquisition_id)}</button></>
                  )}
                </small>
                {t.type === "note" ? t.text : t.detail}
              </li>
            ))}
          </ul>
        </section>
        </div>
        <div role="tabpanel" id="panel-registration" aria-labelledby="tab-registration" hidden={tab !== "registration"}>
          {connected && registration ? (
            <Registration status={registration} />
          ) : (
            <section>
              <small className="hint">Nothing is being registered: this map was opened from a saved session.</small>
            </section>
          )}
          {connected && solution && (
            <Manual
              image={acquisitions.find((a) => a.id === selected)}
              reference={solution.reference_id}
              {...{ tool, author }}
              onTool={setTool}
            />
          )}
          <Corrections {...{ acquisitions, placements, colourOf, selected }} onSelect={tap} />
        </div>
        <div role="tabpanel" id="panel-focus" aria-labelledby="tab-focus" hidden={tab !== "focus"}>
          {connected && session ? (
            <Focus key={session.id} session={session.id} open={tab === "focus"} {...{ acquisitions, placements, signals, hidden }} onSelect={tap} />
          ) : (
            <section>
              <small className="hint">Focus appears once the session is connected.</small>
            </section>
          )}
        </div>
        <div role="tabpanel" id="panel-log" aria-labelledby="tab-log" hidden={tab !== "log"}>
          <Log open={tab === "log"} registration={connected ? registration : null} known={present} onSelect={tap} />
        </div>
      </aside>
    </div>
  );
}
