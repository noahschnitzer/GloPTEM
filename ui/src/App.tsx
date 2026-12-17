import { useApi } from "./api";
import { Log } from "./Log";
import { Corrections } from "./Corrections";
import { Check, Groups, Incomplete, Removed, Selection } from "./Curate";
import { Export } from "./Export";
import { Focus } from "./Focus";
import { type Correlation, Grid, Manual, Registration, type Tool, useRegistration } from "./Registration";
import { type CSSProperties, type MouseEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { COLOURS, MODALITY_NAMES } from "./colours";
import { FLAG_COLOUR, FLAG_TEXT, type Flag, isIncomplete, placementFlags, scannedPercent } from "./flags";
import { descendants, type Layer, layers } from "./layers";
import { formatLength, formatPoint, formatTime, largestSigma } from "./format";
import { type Nav, type Registering, SpecimenMap } from "./Map";
import { ALL, Replay, type Span } from "./Replay";
import { detectorName, previewUrl, signalLabel, usePreviewList } from "./previews";
import type { Acquisition, Note, Placement } from "./records";
import { useSession } from "./session";
import { type Kind, Shape } from "./symbols";
import { Thumbnail } from "./Thumbnail";
import { Viewer } from "./Viewer";
import { Icon, type IconName, Keys, MOD } from "./icons";
import { Menu, type MenuAt, type MenuItem } from "./Menu";
import { type Command, fit, Palette, Shortcuts } from "./Palette";
import { decide, gridProgress, liveView, type Box, type GridProgress, type Here, type Stitched } from "./session";
import { copy, toast } from "./Toasts";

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
        <button type="button" className="icon-button" aria-label="Open" data-tip="Open" data-tip-body="Its picture, FFT, metadata and comments. Double-clicking the image does the same" data-key="↵" onClick={onOpen}><Icon name="open" /></button>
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

/** A map layer switched on and off from the header: a checkbox drawn as an icon, so its label stays for the tests and
 * for screen readers. */
function Toggle({ label, icon, checked, onChange, tip, keys }: { label: string; icon: IconName; checked: boolean; onChange: (on: boolean) => void; tip: string; keys: string }) {
  return (
    <label className="toggle" data-tip={label} data-tip-body={tip} data-key={keys}>
      <input type="checkbox" aria-label={label} checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <Icon name={icon} />
    </label>
  );
}

type TabName = "general" | "registration" | "focus" | "log";
const TABS: { id: TabName; label: string; icon: IconName; tip: string }[] = [
  { id: "general", label: "General", icon: "general", tip: "Images, groups, details and notes" },
  { id: "registration", label: "Registration", icon: "registration", tip: "Matching in progress, placing by hand, and corrections over time" },
  { id: "focus", label: "Focus", icon: "focus", tip: "Focus points, and the focus expected where you click" },
  { id: "log", label: "Log", icon: "log", tip: "What is running, and what happened" },
];

const SHORTCUTS: [string, [string, string][]][] = [
  ["Anywhere", [[`${MOD} K`, "Find an action or an image"], ["?", "This list"], ["\\", "Show or hide the side panel"], ["1 2 3 4", "General, Registration, Focus, Log"]]],
  ["Map", [["S", "Stage only or solved"], ["U", "Uncertainty"], ["M", "Matches"], ["C", "Coverage"], ["K", "Stack unmatched"], ["G", "Gather into circles"], ["O", "Overview"], ["A", "Auto contrast"], ["[ ]", "Back or forward a view"], ["⌫", "Up to the image that holds this one"], ["L", "Follow the selection"], ["B", "Keep the survey in the background"], ["V", "Live field of view"], ["+ −", "Zoom in or out"], ["Z", "Zoom to a box you drag"]]],
  ["Timeline", [["T", "Show or hide the timeline"], ["P", "Play or pause the session"], [", .", "One image back or forward"]]],
  ["Images", [["↑ ↓", "Previous or next in the list"], ["← →", "Collapse or expand"], ["↵", "Open"], ["F", "Zoom to it"], ["H", "Hide or show it"], [`${MOD} Z`, "Undo hiding or showing"], ["/", "Filter the list"], ["Esc", "Clear the selection"]]],
  ["Mouse", [["Right-click", "Actions for an image, in the list or on the map"], [`${MOD}-click`, "Add to the selection"], ["Shift-click", "Select a range"], ["Double-click", "Open"]]],
];

/** Whether a key press belongs to a text field or another control, so a shortcut must leave it alone. */
function typing(e: KeyboardEvent) {
  const t = e.target as HTMLElement;
  return t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || !!t.closest("dialog[open], [role=menu]");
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
  const [hidden, setShown] = useState(new Set<string>());
  // Every change to what is hidden can be undone, with the toast's button or Ctrl or Cmd Z: one click can hide the
  // whole map, and a map with nothing on it looks like lost data.
  const hiddenNow = useRef(hidden);
  hiddenNow.current = hidden;
  const undo = useRef<Set<string>[]>([]);
  const setHidden = (change: Set<string> | ((h: Set<string>) => Set<string>)) => {
    const before = hiddenNow.current;
    const after = typeof change === "function" ? change(before) : change;
    const changed = [...new Set([...before, ...after])].filter((id) => before.has(id) !== after.has(id)).length;
    if (!changed) return;
    undo.current = [...undo.current.slice(-29), before];
    hiddenNow.current = after;
    setShown(after);
    if (changed > 1) {
      const gone = after.size - before.size;
      toast(gone > 0 ? `Hid ${gone} images` : `Showing ${-gone} more images`, { label: "Undo", run: undoHidden });
    }
  };
  const undoHidden = () => {
    const last = undo.current.pop();
    if (!last) return toast("Nothing to undo");
    hiddenNow.current = last;
    setShown(last);
  };
  const [circles, setCircles] = useState(true);
  const [side, setSide] = useState(384);
  const [links, setLinks] = useState(false); // off at first: the lines cover the images
  const [coverage, setCoverage] = useState(false);
  const [nav, setNav] = useState<{ to: Nav }>();
  // Follow: choosing an image in the list, or with the keys, zooms the map to it. A click on the map does not, so
  // the map stays still under the pointer.
  const [follow, setFollow] = useState(() => localStorage.getItem("gloptem.follow") === "1");
  useEffect(() => localStorage.setItem("gloptem.follow", follow ? "1" : "0"), [follow]);
  const fromMap = useRef<string | undefined>(undefined);
  const [stacking, setStacking] = useState(true);
  const [packing, setPacking] = useState(true);
  const { session, solution, timeline, verdicts } = state;
  const author = session?.operator ?? "";
  const registration = useRegistration();
  const [tab, setTab] = useState<TabName>("general");
  const [menu, setMenu] = useState<MenuAt>();
  const [palette, setPalette] = useState(false);
  const [shortcuts, setShortcuts] = useState(false);
  const [filter, setFilter] = useState("");
  const [panel, setPanel] = useState(true);
  const filterBox = useRef<HTMLInputElement>(null);
  const base = useApi();
  const [tool, setTool] = useState<Tool>();
  const [area, setArea] = useState<Box>(); // a box drawn on the map for a grid, until it is planned
  const [progress, setProgress] = useState<GridProgress>();
  const [stitched, setStitched] = useState<Stitched>(); // the latest grid joined into one image
  const [showStitched, setShowStitched] = useState(true);
  const [showGrid, setShowGrid] = useState(true);
  const [liveFov, setLiveFov] = useState(true); // draw where the microscope is looking now
  const [here, setHere] = useState<Here>();
  useEffect(() => {
    // Every second while there is a position to show, and every 5 s while there is none, as in a session that does not log the microscope.
    // Not asked at all while it is hidden.
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    if (!liveFov) {
      setHere(undefined);
      return;
    }
    const look = async () => {
      const now = await liveView(base);
      if (!live) return;
      setHere(now);
      timer = setTimeout(() => void look(), now ? 1000 : 5000);
    };
    void look();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [base, liveFov]);
  useEffect(() => {
    let live = true;
    if (!state.grids.length) setProgress(undefined);
    else void gridProgress(base).then((p) => live && setProgress(p));
    return () => {
      live = false;
    };
  }, [base, state.grids.length, state.solution?.version, state.acquisitions.length, state.removed.size]);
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
  // The replay: the first `step` images in the order they were taken. Later ones are left off the map for now, as if
  // hidden, but are not counted as hidden.
  const frames = acquisitions.toSorted((a, b) => a.time_start.localeCompare(b.time_start) || a.id.localeCompare(b.id));
  const [span, setSpan] = useState<Span>(ALL);
  const [playing, setPlaying] = useState(false);
  const [backdrop, setBackdrop] = useState(() => localStorage.getItem("gloptem.backdrop") !== "0");
  useEffect(() => localStorage.setItem("gloptem.backdrop", backdrop ? "1" : "0"), [backdrop]);
  const [replay, setReplay] = useState(() => localStorage.getItem("gloptem.timeline") !== "0");
  useEffect(() => localStorage.setItem("gloptem.timeline", replay ? "1" : "0"), [replay]);
  const showReplay = (on: boolean) => {
    setReplay(on);
    if (!on) { setPlaying(false); setSpan(ALL); } // hidden, it must not leave images off the map
  };
  const later = new Set([...frames.slice(0, span.from), ...(span.to === undefined ? [] : frames.slice(span.to))].map((a) => a.id));
  const onMap = later.size ? new Set([...hidden, ...later]) : hidden;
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
  const parentOf = useMemo(() => {
    const up = new Map<string, string>();
    const walk = (l: Layer) => l.children.forEach((c) => { up.set(c.acquisition.id, l.acquisition.id); walk(c); });
    tree.forEach(walk);
    return up;
  }, [tree]);
  useEffect(() => {
    if (follow && selected && fromMap.current !== selected) setGoTo({ id: selected });
    fromMap.current = undefined;
  }, [selected, follow]);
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

  // The list, filtered by name or type. A row stays if it or anything inside it fits, and while filtering every
  // branch is open, so nothing that fits is hidden in a collapsed one.
  const query = filter.trim();
  const fits = useMemo(() => {
    const keep = new Set<string>();
    if (!query) return keep;
    const visit = (l: Layer): boolean => {
      const a = l.acquisition;
      const own = fit(query, a.name) !== undefined || fit(query, typeLabel(a, parts.get(a.id))) !== undefined;
      const inner = l.children.map(visit).some(Boolean);
      if (own || inner) keep.add(a.id);
      return own || inner;
    };
    tree.forEach(visit);
    return keep;
  }, [query, tree]);
  const isOpen = (id: string) => !!query || !collapsed.has(id);
  const order = (function flat(ls: Layer[]): string[] {
    return ls.filter((l) => !query || fits.has(l.acquisition.id)).flatMap((l) => [l.acquisition.id, ...(isOpen(l.acquisition.id) ? flat(l.children) : [])]);
  })(tree);

  // Keep the selected row in view, and the keyboard with it when moving through the list.
  useEffect(() => {
    const row = document.querySelector<HTMLButtonElement>("aside .list button[aria-pressed=true]");
    row?.scrollIntoView({ block: "nearest" });
    if (row && document.activeElement?.closest("aside .list")) row.focus({ preventScroll: true });
  }, [selected]);

  const toggleChosen = (id: string) => {
    if (!selected) setSelected(id);
    else if (id === selected) choose([...extra]);
    else {
      const next = new Set(extra);
      if (!next.delete(id)) next.add(id);
      setExtra(next);
    }
  };
  const remove = async (ids: string[], what: string) => {
    const problem = await decide(base, { type: "image_decision", acquisition_ids: withParts(ids), removed: true }, author);
    toast(problem ?? `Removed ${what}. Restore it under Removed, at the end of the list`);
  };
  const toggle = (name: string, set: (f: (v: boolean) => boolean) => void) =>
    set((v) => {
      toast(`${name} ${v ? "off" : "on"}`);
      return !v;
    });
  const overview = () => solution && setGoTo({ id: solution.reference_id });

  /** What a right click on an image offers, in the list or on the map. */
  const imageMenu = (id: string, x: number, y: number) => {
    const a = acquisitions.find((x) => x.id === id);
    if (!a) return;
    const p = placements.get(id);
    const isChosen = chosen.includes(id);
    const items: MenuItem[] = [
      { label: "Open", icon: "open", keys: "↵", run: () => { setSelected(id); setViewing(true); } },
      { label: "Zoom to it", icon: "target", keys: "F", run: () => { setSelected(id); setGoTo({ id }); } },
      { label: isChosen ? "Take out of the selection" : selected ? "Add to the selection" : "Select", icon: "select", keys: `${MOD}-click`, run: () => toggleChosen(id) },
      "-",
      hidden.has(id)
        ? { label: "Show on the map", icon: "eye", keys: "H", run: () => toggleShown([id], true) }
        : { label: "Hide on the map", icon: "eyeOff", keys: "H", run: () => toggleShown([id], false) },
      { label: "Show only this", icon: "solo", run: () => setHidden(new Set(acquisitions.filter((x) => x.id !== id).map((x) => x.id))) },
      "-",
      { label: "Copy name", icon: "copy", run: () => void copy(a.name, "Copied name") },
      { label: "Copy position", icon: "pin", disabled: !p, run: () => p && void copy(formatPoint(p.position), "Copied position") },
      { label: "Comment", icon: "comment", run: () => { setSelected(id); setViewing(true); } },
      "-",
      { label: isChosen && chosen.length > 1 ? `Remove the ${chosen.length} selected` : "Remove", icon: "close", disabled: id === solution?.reference_id, run: () => void (isChosen && chosen.length > 1 ? remove(chosen, `${chosen.length} images`) : remove([id], a.name)) },
    ];
    setMenu({ x, y, title: a.name, items });
  };
  const mapMenu = (x: number, y: number) =>
    setMenu({
      x,
      y,
      items: [
        { label: "Overview", icon: "overview", keys: "O", run: overview },
        { label: "Zoom to the selected image", icon: "target", keys: "F", disabled: !selected, run: () => selected && setGoTo({ id: selected }) },
        "-",
        { label: stageOnly ? "Show solved positions" : "Show stage positions only", icon: stageOnly ? "solved" : "stage", keys: "S", run: () => setStageOnly(!stageOnly) },
        { label: "Show all images", icon: "eye", disabled: !hidden.size, run: () => setHidden(new Set()) },
        { label: "Clear the selection", icon: "close", keys: "Esc", disabled: !selected, run: () => setSelected(undefined) },
      ],
    });

  const commands: Command[] = useMemo(() => [
    { id: "stage", section: "View", label: stageOnly ? "Show solved positions" : "Show stage positions only", icon: stageOnly ? "solved" : "stage", keys: "S", run: () => setStageOnly((v) => !v) },
    { id: "uncertainty", section: "View", label: `${circles ? "Hide" : "Show"} uncertainty ellipses`, icon: "uncertainty", keys: "U", run: () => setCircles((v) => !v) },
    { id: "matches", section: "View", label: `${links ? "Hide" : "Show"} matches`, icon: "matches", keys: "M", run: () => setLinks((v) => !v) },
    { id: "coverage", section: "View", label: `${coverage ? "Hide" : "Show"} coverage`, icon: "coverage", keys: "C", run: () => setCoverage((v) => !v) },
    { id: "stacking", section: "View", label: `${stacking ? "Stop stacking" : "Stack"} unmatched images`, icon: "stack", keys: "K", run: () => setStacking((v) => !v) },
    { id: "packing", section: "View", label: `${packing ? "Stop gathering" : "Gather"} nearby images into circles`, icon: "packs", keys: "G", run: () => setPacking((v) => !v) },
    { id: "live-fov", section: "View", label: `${liveFov ? "Hide" : "Show"} the live field of view`, icon: "live", keys: "V", run: () => setLiveFov((v) => !v) },
    { id: "overview", section: "View", label: "Overview", hint: "fit the map", icon: "overview", keys: "O", run: overview },
    { id: "back", section: "View", label: "Back to the previous view", icon: "prev", keys: "[", run: () => setNav({ to: "back" }) },
    { id: "forward", section: "View", label: "Forward a view", icon: "next", keys: "]", run: () => setNav({ to: "forward" }) },
    { id: "up", section: "View", label: "Up to the image that holds this one", icon: "up", keys: "⌫", run: () => setNav({ to: "up" }) },
    { id: "follow", section: "View", label: follow ? "Stop following the selection" : "Follow the selection", icon: "target", keys: "L", run: () => toggle("Follow the selection", setFollow) },
    { id: "play", section: "View", label: "Play the session from the start", icon: "play", keys: "P", run: () => { showReplay(true); setSpan({ from: 0, to: 1 }); setPlaying(true); } },
    { id: "backdrop", section: "View", label: backdrop ? "Stop keeping the survey in the background" : "Keep the survey in the background", icon: "overview", keys: "B", run: () => setBackdrop(!backdrop) },
    { id: "timeline", section: "View", label: replay ? "Hide the timeline" : "Show the timeline", icon: "recent", keys: "T", run: () => showReplay(!replay) },
    { id: "zoom", section: "View", label: "Zoom to the selected image", icon: "target", keys: "F", run: () => selected && setGoTo({ id: selected }) },
    { id: "show-all", section: "View", label: "Show all images", icon: "eye", run: () => setHidden(new Set()) },
    { id: "hide-all", section: "View", label: "Hide all images", icon: "eyeOff", run: () => setHidden(new Set(acquisitions.map((a) => a.id))) },
    { id: "invert", section: "View", label: "Invert what is shown", icon: "invert", run: () => setHidden((h) => new Set(acquisitions.filter((a) => !h.has(a.id)).map((a) => a.id))) },
    ...(current ? [
      { id: "open", section: "Selected image", label: `Open ${current.name}`, icon: "open" as const, keys: "↵", run: () => setViewing(true) },
      { id: "copy-name", section: "Selected image", label: "Copy its name", icon: "copy" as const, run: () => void copy(current.name, "Copied name") },
    ] : []),
    ...TABS.map((t, i) => ({ id: `tab-${t.id}`, section: "Panels", label: `${t.label} tab`, hint: t.tip, icon: t.icon, keys: String(i + 1), run: () => { setPanel(true); setTab(t.id); } })),
    { id: "panel", section: "Panels", label: panel ? "Hide the side panel" : "Show the side panel", icon: panel ? "panelClosed" : "panel", keys: "\\", run: () => setPanel((v) => !v) },
    { id: "export", section: "Panels", label: "Export the session", icon: "download", run: () => document.querySelector<HTMLElement>(".export summary")?.click() },
    { id: "shortcuts", section: "Panels", label: "Keyboard shortcuts", icon: "keyboard", keys: "?", run: () => setShortcuts(true) },
    ...acquisitions.map((a) => {
      const p = placements.get(a.id);
      return { id: `image-${a.id}`, section: "Images", label: a.name, hint: `${typeLabel(a, parts.get(a.id))} · ${p ? supportLabel(p) : "not placed"}`, run: () => { setSelected(a.id); setGoTo({ id: a.id }); } };
    }),
  ], [stageOnly, circles, links, coverage, stacking, packing, liveFov, follow, backdrop, replay, selected, panel, acquisitions, solution, current]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && e.key.toLowerCase() === "z" && !typing(e) && !viewing) {
        e.preventDefault();
        undoHidden();
        return;
      }
      if (e.altKey && !e.metaKey && !e.ctrlKey && (e.key === "ArrowLeft" || e.key === "ArrowRight") && !typing(e) && !viewing) {
        e.preventDefault();
        setNav({ to: e.key === "ArrowLeft" ? "back" : "forward" });
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((v) => !v);
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey || typing(e) || viewing) return;
      // Arrows and Enter belong to whatever control has the keyboard, except the rows of the list.
      const target = e.target as HTMLElement;
      const free = target === document.body || !!target.closest("aside .list") || !!target.closest(".map");
      const move = (step: number) => {
        if (!order.length) return;
        const at = selected ? order.indexOf(selected) : -1;
        setSelected(order[Math.min(Math.max(at < 0 ? (step > 0 ? 0 : order.length - 1) : at + step, 0), order.length - 1)]);
      };
      const open = (id: string, on: boolean) => setCollapsed((c) => { const next = new Set(c); if (on) next.delete(id); else next.add(id); return next; });
      const actions: Record<string, () => void> = {
        "?": () => setShortcuts(true),
        "\\": () => setPanel((v) => !v),
        s: () => setStageOnly((v) => { toast(v ? "Solved positions" : "Stage positions only"); return !v; }),
        u: () => toggle("Uncertainty", setCircles),
        m: () => toggle("Matches", setLinks),
        c: () => toggle("Coverage", setCoverage),
        k: () => toggle("Stacks", setStacking),
        g: () => toggle("Circles", setPacking),
        v: () => toggle("Live field of view", setLiveFov),
        o: overview,
        a: () => document.querySelector<HTMLButtonElement>('.map button[aria-label="Auto contrast"]')?.click(),
        f: () => selected && setGoTo({ id: selected }),
        l: () => toggle("Follow the selection", setFollow),
        p: () => {
          showReplay(true);
          if (!playing && span.to === undefined) setSpan({ from: span.from, to: span.from + 1 });
          setPlaying((v) => !v);
        },
        t: () => showReplay(!replay),
        b: () => toggle("Keep the survey", setBackdrop),
        ",": () => { setPlaying(false); setSpan((s) => ({ from: s.from, to: Math.max((s.to ?? frames.length) - 1, s.from + 1) })); },
        ".": () => { setPlaying(false); setSpan((s) => ({ from: s.from, to: s.to === undefined || s.to + 1 >= frames.length ? undefined : s.to + 1 })); },
        "[": () => setNav({ to: "back" }),
        "]": () => setNav({ to: "forward" }),
        h: () => selected && toggleShown([selected], hidden.has(selected)),
        "/": () => { setPanel(true); setTab("general"); setTimeout(() => filterBox.current?.focus()); },
        Escape: () => (selected ? setSelected(undefined) : setMenu(undefined)),
        ...Object.fromEntries(TABS.map((t, i) => [String(i + 1), () => { setPanel(true); setTab(t.id); }])),
        ...(free ? {
          ArrowDown: () => move(1),
          ArrowUp: () => move(-1),
          ArrowRight: () => selected && open(selected, true),
          ArrowLeft: () => selected && open(selected, false),
          Enter: () => current && setViewing(true),
          Backspace: () => setNav({ to: "up" }),
        } : {}),
      };
      const run = actions[e.key.length === 1 ? e.key.toLowerCase() : e.key] ?? actions[e.key];
      if (!run) return;
      e.preventDefault();
      run();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  return (
    <div
      className={panel ? "app" : "app no-panel"}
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
        <fieldset className="segmented" data-tip="Positions" data-tip-body="Solved uses matches between images; stage only shows where the stage said each image was" data-key="S">
          <legend className="visually-hidden">Positions</legend>
          <label>
            <input type="radio" name="positions" aria-label="Solved" checked={!stageOnly} onChange={() => setStageOnly(false)} />
            <Icon name="solved" />
            <span>Solved</span>
          </label>
          <label>
            <input type="radio" name="positions" aria-label="Stage only" checked={stageOnly} onChange={() => setStageOnly(true)} />
            <Icon name="stage" />
            <span>Stage</span>
          </label>
        </fieldset>
        <div className="tool-group" role="group" aria-label="Layers">
          <Toggle label="Uncertainty" icon="uncertainty" keys="U" checked={circles} onChange={setCircles} tip="Ellipses of where each image could be" />
          <Toggle label="Matches" icon="matches" keys="M" checked={links} onChange={setLinks} tip="Lines between images that were matched" />
          <Toggle label="Coverage" icon="coverage" keys="C" checked={coverage} onChange={setCoverage} tip="Shade what has been imaged, and how often" />
          <Toggle label="Follow the selection" icon="target" keys="L" checked={follow} onChange={setFollow} tip="Choosing an image in the list, or with ↑ ↓, zooms the map to it" />
          <Toggle label="Timeline" icon="recent" keys="T" checked={replay} onChange={showReplay} tip="Replay the session along the bottom of the map, and show only a stretch of it" />
          <Toggle label="Keep the survey" icon="overview" keys="B" checked={backdrop} onChange={setBackdrop} tip="Keep the survey image faintly in the background when it is hidden or outside the timeline, so you can see where everything is" />
          <Toggle label="Stack unmatched" icon="stack" keys="K" checked={stacking} onChange={setStacking} tip="Gather images that could not be matched into a stack on the wider image they lie in" />
          <Toggle label="Gather into circles" icon="packs" keys="G" checked={packing} onChange={setPacking} tip="Gather nearby images of a similar size into one circle. Off shows every image on its own" />
          <Toggle label="Live field of view" icon="live" keys="V" checked={liveFov} onChange={setLiveFov} tip="Draw where the microscope is looking now, from the stage reading. Only while the session logs the microscope" />
        </div>
        <button type="button" className="search-button" aria-label="Find an action or an image" data-tip="Find anything" data-tip-body="Actions, panels and every image by name" data-key={`${MOD} K`} onClick={() => setPalette(true)}>
          <Icon name="search" />
          <span>Find…</span>
          <Keys keys={`${MOD} K`} />
        </button>
        <div className="header-end">
          {settings}
          <Export disabled={!connected || !state.acquisitions.length} />
          <button type="button" className="icon-button" aria-label="Keyboard shortcuts" data-tip="Keyboard shortcuts" data-key="?" onClick={() => setShortcuts(true)}>
            <Icon name="keyboard" />
          </button>
          <button type="button" className="icon-button" aria-label={panel ? "Hide the side panel" : "Show the side panel"} aria-pressed={panel} data-tip={panel ? "Hide the side panel" : "Show the side panel"} data-key="\\" onClick={() => setPanel((v) => !v)}>
            <Icon name={panel ? "panel" : "panelClosed"} />
          </button>
          <span className={connected ? "status" : "status lost"} role="status" data-tip={connected ? "Connected" : "Connection lost"} data-tip-body={connected ? "Records arrive as they are saved" : "Retrying. Nothing is lost: the server sends everything again"}>
            <span className="dot" aria-hidden="true" />
            <span className="visually-hidden">{connected ? "Connected" : "Connection lost, retrying"}</span>
          </span>
        </div>
      </header>
      <SpecimenMap
        hidden={onMap}
        backdrop={backdrop}
        {...{ acquisitions, solution, stageOnly, selected, signals, circles, flags, colourOf, kindOf, links, coverage, goTo, fade, stacking, packing, author }}
        matches={matches.filter((m) => verdicts.get(m.id) !== false)}
        registering={registering}
        onSelect={(id) => {
          fromMap.current = id;
          setSelected(id);
        }}
        onTap={(id) => {
          fromMap.current = id;
          tap(id);
        }}
        parentOf={parentOf}
        nav={nav}
        tool={tool}
        onTool={setTool}
        onArea={setArea}
        onMenu={(id, x, y) => (id ? imageMenu(id, x, y) : mapMenu(x, y))}
        grid={showGrid ? state.grids.at(-1) : undefined}
        progress={progress}
        scope={here}
        stitched={showStitched && stitched?.plan_id === state.grids.at(-1)?.id ? stitched : undefined}
      />
      {!viewing && replay && (
        <Replay frames={frames} moments={timeline.map((t) => ({ id: t.id, time: t.time, label: t.type === "note" ? `Note: ${t.text}` : `${t.kind}: ${t.detail}` }))} span={span} onSpan={setSpan} playing={playing} onPlay={setPlaying} onHide={() => showReplay(false)} colourOf={colourOf} />
      )}
      {hidden.size > 0 && !viewing && (
        <div className="hidden-notice" aria-live="polite">
          <Icon name="eyeOff" />
          <span>{hidden.size === acquisitions.length ? "Every image is hidden" : `${hidden.size} of ${acquisitions.length} images hidden`}</span>
          <button type="button" onClick={undoHidden} data-tip="Undo" data-key={`${MOD} Z`}>Undo</button>
          <button type="button" aria-label="Show every image" onClick={() => setHidden(new Set())}>Show all</button>
        </div>
      )}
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
      {panel && <Resizer width={side} onWidth={setSide} />}
      {panel && <aside>
        <div className="side-tabs" role="tablist" aria-label="Side panel">
          {TABS.map((t, i) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`tab-${t.id}`}
              aria-label={t.label}
              aria-controls={`panel-${t.id}`}
              aria-selected={tab === t.id}
              data-tip={t.label}
              data-tip-body={t.tip}
              data-key={String(i + 1)}
              onClick={() => setTab(t.id)}
            >
              <Icon name={t.icon} />
              <span className="tab-label">{t.label}</span>
              {t.id === "registration" && registering && !registering.outcome && <span className="busy" aria-label="running" />}
            </button>
          ))}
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
              <button type="button" aria-label="Show all" data-tip="Show all" disabled={!hidden.size} onClick={() => setHidden(new Set())}>
                <Icon name="eye" />
              </button>
              <button
                type="button"
                aria-label="Hide all"
                data-tip="Hide all"
                disabled={acquisitions.every((a) => hidden.has(a.id))}
                onClick={() => setHidden(new Set(acquisitions.map((a) => a.id)))}
              >
                <Icon name="eyeOff" />
              </button>
              <button
                type="button"
                aria-label="Invert: show what is hidden and hide what is shown"
                data-tip="Invert"
                data-tip-body="Show what is hidden and hide what is shown"
                onClick={() => setHidden((h) => new Set(acquisitions.filter((a) => !h.has(a.id)).map((a) => a.id)))}
              >
                <Icon name="invert" />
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
          <div className="filter">
            <Icon name="filter" />
            <input
              ref={filterBox}
              type="search"
              aria-label="Filter the images"
              placeholder="Filter by name or type"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  if (filter) setFilter("");
                  else e.currentTarget.blur();
                } else if (e.key === "Enter" || e.key === "ArrowDown") {
                  e.preventDefault();
                  const first = order[0];
                  if (first) setSelected(first);
                  setTimeout(() => document.querySelector<HTMLButtonElement>("aside .list button[aria-pressed=true]")?.focus());
                }
              }}
            />
            {query ? <small>{fits.size} found</small> : <Keys keys="/" />}
          </div>
          <ul className="list">
            {query && !fits.size && <li className="empty">Nothing is called “{query}”</li>}
            {(function rows(ls: Layer[], depth: number): ReactNode[] {
              return ls.filter((l) => !query || fits.has(l.acquisition.id)).flatMap((layer) => {
              const { acquisition: a, children } = layer;
              const p = placements.get(a.id);
              const inner = descendants(layer);
              const branch = [a.id, ...inner];
              const shownCount = branch.filter((id) => !hidden.has(id)).length;
              const open = isOpen(a.id);
              return [
                <li
                  key={a.id}
                  className={hidden.has(a.id) ? "hidden" : undefined}
                  style={{ "--depth": depth } as CSSProperties}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    imageMenu(a.id, e.clientX, e.clientY);
                  }}
                >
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
                  <button type="button" aria-pressed={a.id === selected} className={extra.has(a.id) ? "chosen" : undefined} onClick={(e) => pick(e, a.id)}>
                    <span className="name" title={a.name}>{a.name}</span>
                    <Shape kind={kindOf(a)} colour={colourOf(a)} label={typeLabel(a, parts.get(a.id))} />
                    {flags.has(a.id) && (
                      <span className="flag" data-tip="Warning" data-tip-body={flags.get(a.id)!.map((f) => FLAG_TEXT[f]).join("; ")}>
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
          {connected && solution && (
            <Grid
              image={acquisitions.find((a) => a.id === selected)}
              plan={state.grids.at(-1)}
              {...{ tool, author, area, progress, stitched, showStitched, showGrid }}
              onShowGrid={setShowGrid}
              onStitched={setStitched}
              onShowStitched={setShowStitched}
              stageFrom={acquisitions.find((a) => a.id === progress?.stage_from)?.name}
              onTool={setTool}
              onAreaUsed={() => setArea(undefined)}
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
      </aside>}
      {menu && <Menu at={menu} onClose={() => setMenu(undefined)} />}
      {palette && <Palette commands={commands} onClose={() => setPalette(false)} />}
      {shortcuts && <Shortcuts groups={SHORTCUTS} onClose={() => setShortcuts(false)} />}
    </div>
  );
}
