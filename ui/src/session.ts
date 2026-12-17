import { useEffect, useState } from "react";
import { useApi } from "./api";
import type { Acquisition, GridPlan, Match, Note, Event as SessionEvent, Session, Solution, StoredRecord } from "./records";

export interface SessionState {
  session?: Session;
  acquisitions: Acquisition[];
  matches: Match[];
  solution?: Solution;
  timeline: (Note | SessionEvent)[];
  removed: Set<string>;
  /** Group name by image id */
  groups: Map<string, string>;
  /** What a person said about a match, by match id */
  verdicts: Map<string, boolean>;
  /** Grids planned over images, oldest first */
  grids: GridPlan[];
}

const EMPTY: SessionState = { acquisitions: [], matches: [], timeline: [], removed: new Set(), groups: new Map(), verdicts: new Map(), grids: [] };

function add(state: SessionState, { record }: StoredRecord): SessionState {
  switch (record.type) {
    case "session":
      return { ...state, session: record };
    case "acquisition":
      return { ...state, acquisitions: [...state.acquisitions, record] };
    case "match":
      return { ...state, matches: [...state.matches, record] };
    case "solution":
      return record.version > (state.solution?.version ?? 0) ? { ...state, solution: record } : state;
    case "match_decision":
      return { ...state, verdicts: new Map(state.verdicts).set(record.match_id, record.accepted) };
    case "image_decision": {
      const removed = new Set(state.removed);
      const groups = new Map(state.groups);
      for (const id of record.acquisition_ids) {
        if (record.removed === true) removed.add(id);
        if (record.removed === false) removed.delete(id);
        if (record.group) groups.set(id, record.group);
        if (record.group === "") groups.delete(id);
      }
      return { ...state, removed, groups };
    }
    case "grid_plan":
      return { ...state, grids: [...state.grids, record] };
    case "note":
    case "event":
      return { ...state, timeline: [...state.timeline, record] };
    default:
      return state; // saved, but not shown yet
  }
}

/** Everything in the session so far, kept up to date. The server resends it all after a reconnection. */
export function useSession(): { state: SessionState; connected: boolean } {
  const base = useApi();
  const [state, setState] = useState(EMPTY);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let socket: WebSocket;
    let retry: number | undefined;
    let stopped = false;
    // Records often arrive in bursts. Drawing once for each burst keeps the page responsive.
    let waiting: StoredRecord[] = [];
    let flush: number | undefined;
    const show = () => {
      flush = undefined;
      const burst = waiting;
      waiting = [];
      setState((s) => burst.reduce(add, s));
    };

    const connect = () => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}${base}/events`);
      socket.onopen = () => {
        if (stopped) return;
        waiting = [];
        setState(EMPTY);
        setConnected(true);
      };
      socket.onmessage = (message) => {
        if (stopped) return;
        waiting.push(JSON.parse(message.data) as StoredRecord);
        flush ??= window.setTimeout(show, 50);
      };
      socket.onclose = () => {
        if (stopped) return;
        setConnected(false);
        retry = window.setTimeout(connect, 1000);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearTimeout(flush);
      socket.close();
    };
  }, [base]);

  return { state, connected };
}

type Decision =
  | { type: "image_decision"; acquisition_ids: string[]; removed?: boolean; group?: string }
  | { type: "match_decision"; match_id: string; accepted: boolean };

/** Save a decision. It comes back as a record, so nothing here changes the state. Returns what went wrong. */
export const decide = (base: string, decision: Decision, author: string) =>
  post(`${base}/decisions`, { ...decision, author: author || "Operator" });

/** Save that a person put the middle of an image at a place on another: map position and how closely they could point, in metres. */
export const placeByHand = (base: string, image: string, on: string, position: [number, number], sigma: number, author: string) =>
  post(`${base}/placements`, { acquisition_id: image, parent_id: on, position, sigma, author: author || "Operator" });

/** Register an image only inside a box drawn on the map: two opposite corners, in metres. Without a box, near where
 * the image is now. Waits for the matcher. */
export const searchInBox = (base: string, image: string, box: [[number, number], [number, number]] | null, author: string) =>
  post(`${base}/searches`, { acquisition_id: image, box, author: author || "Operator" });

/** Save a comment, about an image or about the session. It comes back as a note. */
export const comment = (base: string, text: string, image: string | undefined, author: string) =>
  post(`${base}/notes`, { text, acquisition_id: image, author: author || "Operator" });

/** Plan a grid of cells over one image. Nothing is imaged. */
/** One cell of the latest grid, as `progress` in geometry/grid.py works it out. Metres */
export type CellState = {
  row: number;
  column: number;
  /** off: further from the plan than half the strip it should share, so a neighbour may not overlap it */
  state: "waiting" | "taken" | "joined" | "off";
  acquisition_id: string | null;
  offset: [number, number] | null;
  /** The stage x, y that puts its centre in the middle of the view, allowing for the latest move error */
  stage: [number, number] | null;
};
export type GridProgress = { plan_id: string; stage_from: string | null; cells: CellState[] };

/** Where the latest grid has got. Undefined if there is none, or its image is not placed */
export async function gridProgress(base: string): Promise<GridProgress | undefined> {
  try {
    const response = await fetch(`${base}/grids/progress`);
    return response.ok ? await response.json() : undefined;
  } catch {
    return undefined;
  }
}

/** The latest grid's cells joined into one image, by `stitch_grid` in pipeline.py. Metres */
export type Stitched = {
  plan_id: string;
  /** The TIFF, in the session folder */
  file: string;
  used: number;
  total: number;
  missing: string[];
  /** Columns and rows */
  shape: [number, number];
  /** Of its picture on the map: bottom left, top left, top right, bottom right */
  corners: [number, number][];
  /** Where to fetch the picture, made new each time so the browser does not keep an old one */
  url: string;
};

/** Join the latest grid's cells from their raw files. The result, or why not */
export async function stitchGrid(base: string): Promise<Stitched | string> {
  try {
    const response = await fetch(`${base}/grids/stitch`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const body = await response.json();
    if (!response.ok) return typeof body.detail === "string" ? body.detail : "Could not join the cells.";
    return { ...body, url: `${base}/grids/stitched?made=${Date.now()}` };
  } catch {
    return "Could not reach GloPTEM. Nothing was changed.";
  }
}

/** A grid taken by the microscope (`run_grid` in pipeline.py). available: this session logs the microscope */
export type GridRun = { available: boolean; running: boolean; text: string; done: number; total: number };

export async function gridRun(base: string): Promise<GridRun | undefined> {
  try {
    const response = await fetch(`${base}/grids/run`);
    return response.ok ? await response.json() : undefined;
  } catch {
    return undefined;
  }
}

/** Where the microscope is looking now, worked out on the server from the latest stage reading. Metres */
export type Here = { centre: [number, number]; corners: [number, number][]; field_of_view: number | null; stage: [number, number]; moving: boolean | null; age: number; from_image: string };

/** None until the microscope is logged and an image is placed by matching */
export async function liveView(base: string): Promise<Here | undefined> {
  try {
    const response = await fetch(`${base}/live`);
    return response.status === 200 ? await response.json() : undefined; // 204: nothing to show yet
  } catch {
    return undefined;
  }
}

/** Start or stop taking the latest grid with the microscope. Why not, if it could not */
export const startGridRun = (base: string) => post(`${base}/grids/run`, {});
export const stopGridRun = (base: string) => post(`${base}/grids/run/stop`, {});

/** The cell to take next: the first, row by row, that is not taken or is too far off */
export const nextCell = (progress?: GridProgress) => progress?.cells.find((c) => c.state === "waiting" || c.state === "off");

/** Opposite corners of a box drawn on the map, metres */
export type Box = [[number, number], [number, number]];

export const planGrid = (base: string, grid: { parent_id: string; rows: number; columns: number; overlap: number; pixels: number; dwell_time: number; box?: Box }, author: string) =>
  post(`${base}/grids`, { ...grid, author: author || "Operator" });

async function post(url: string, body: object): Promise<string | undefined> {
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.ok) return undefined;
    const { detail } = await response.json();
    return typeof detail === "string" ? detail : "Could not save that.";
  } catch {
    return "Could not reach GloPTEM. Nothing was changed.";
  }
}
