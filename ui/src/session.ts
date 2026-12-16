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
export const planGrid = (base: string, grid: { parent_id: string; rows: number; columns: number; overlap: number; pixels: number; dwell_time: number }, author: string) =>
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
