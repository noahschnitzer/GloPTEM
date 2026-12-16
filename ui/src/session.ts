import { useEffect, useState } from "react";
import type { Acquisition, Match, Note, Event as SessionEvent, Session, Solution, StoredRecord } from "./records";

export interface SessionState {
  session?: Session;
  acquisitions: Acquisition[];
  matches: Match[];
  solution?: Solution;
  timeline: (Note | SessionEvent)[];
}

const EMPTY: SessionState = { acquisitions: [], matches: [], timeline: [] };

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
    case "note":
    case "event":
      return { ...state, timeline: [...state.timeline, record] };
    default:
      return state; // saved, but not shown yet
  }
}

/** Everything in the session so far, kept up to date. The server resends it all after a reconnection. */
export function useSession(): { state: SessionState; connected: boolean } {
  const [state, setState] = useState(EMPTY);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let socket: WebSocket;
    let retry: number | undefined;
    let stopped = false;

    const connect = () => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}/api/events`);
      socket.onopen = () => {
        if (stopped) return;
        setState(EMPTY);
        setConnected(true);
      };
      socket.onmessage = (message) => {
        if (!stopped) setState((s) => add(s, JSON.parse(message.data) as StoredRecord));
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
      socket.close();
    };
  }, []);

  return { state, connected };
}
