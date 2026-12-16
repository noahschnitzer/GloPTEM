import { useEffect, useRef } from "react";
import { formatTime } from "./format";
import { Icon } from "./icons";
import type { Acquisition } from "./records";

export interface Moment {
  id: string;
  time: string;
  label: string;
}

/**
 * Which images the timeline shows: from the `from`th taken (counting from 0) up to, but not including, the `to`th.
 * An undefined `to` runs to the latest, and keeps taking in new ones as they arrive.
 */
export interface Span {
  from: number;
  to?: number;
}
export const ALL: Span = { from: 0 };

/** How long each image waits for the next while playing, in milliseconds */
const PACE = 650;

/**
 * The session replayed along the bottom of the map. Images are spaced by the order they were taken in, not by time,
 * so that every one has room to be dragged to. Two handles choose which are shown; play moves the right one along.
 */
export function Replay({ frames, moments, span, onSpan, playing, onPlay, onHide, colourOf }: {
  frames: Acquisition[];
  moments: Moment[];
  span: Span;
  onSpan: (span: Span) => void;
  playing: boolean;
  onPlay: (on: boolean) => void;
  onHide: () => void;
  colourOf: (a: Acquisition) => [number, number, number];
}) {
  const track = useRef<HTMLDivElement>(null);
  const grab = useRef<{ x: number; from: number; to: number; moved: boolean }>(undefined);
  const n = frames.length;
  const to = Math.min(span.to ?? n, n);
  const from = Math.max(Math.min(span.from, to - 1), 0);

  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      if (to >= n) onPlay(false);
      else onSpan({ from, to: to + 1 >= n ? undefined : to + 1 });
    }, PACE);
    return () => clearTimeout(timer);
  }, [playing, from, to, n]);

  if (n < 2) return null;
  const firstShown = frames[from]!;
  const last = frames[to - 1]!;
  const place = (k: number) => `${(k / (n - 1)) * 100}%`;
  // An event sits between the images taken either side of it.
  const where = (time: string) => {
    const k = frames.findIndex((f) => f.time_start > time);
    if (k <= 0) return k === 0 ? 0 : n - 1;
    const [a, b] = [Date.parse(frames[k - 1]!.time_start), Date.parse(frames[k]!.time_start)];
    return k - 1 + (b > a ? (Date.parse(time) - a) / (b - a) : 0.5);
  };
  const minutes = (Date.parse(last.time_start) - Date.parse(firstShown.time_start)) / 60000;
  const length = minutes < 1 ? `${Math.round(minutes * 60)} s` : `${Math.round(minutes)} min`;
  const clock = (a: Acquisition) => formatTime(a.time_start).replace(" UTC", "");
  // A click on a tick moves whichever handle is nearer.
  const jumpTo = (k: number) => {
    onPlay(false);
    if (k < to - 1 && Math.abs(k - from) < Math.abs(k - (to - 1))) onSpan({ ...span, from: k });
    else onSpan({ from: Math.min(from, k), to: k + 1 >= n ? undefined : k + 1 });
  };

  // The stretch between the handles slides as one, keeping its width.
  const slide = (start: number, end: number, by: number) => {
    const d = Math.max(-start, Math.min(n - end, by));
    onSpan({ from: start + d, to: end + d >= n ? undefined : end + d });
  };
  const indexAt = (clientX: number) => {
    const r = track.current!.getBoundingClientRect();
    return Math.round(((clientX - r.left) / r.width) * (n - 1));
  };

  return (
    <div className="replay" role="group" aria-label="Replay the session">
      <button
        type="button"
        className="icon-button play"
        aria-label={playing ? "Pause" : "Play the session"}
        data-tip={playing ? "Pause" : "Play the session"}
        data-tip-body="Images appear in the order they were taken, from the left handle"
        data-key="P"
        onClick={() => {
          if (!playing && to >= n) onSpan({ from, to: from + 1 }); // from the left handle
          onPlay(!playing);
        }}
      >
        <Icon name={playing ? "pause" : "play"} />
      </button>
      <div className="replay-track" ref={track} style={{ "--from": place(from), "--to": place(to - 1) } as React.CSSProperties}>
        <div className="replay-rail" aria-hidden="true" />
        {moments.map((m) => (
          <span key={m.id} className="replay-moment" style={{ left: place(where(m.time)) }} data-tip={m.label} data-tip-body={formatTime(m.time)} />
        ))}
        {frames.map((f, k) => (
          <span
            key={f.id}
            aria-hidden="true"
            className={k >= from && k < to ? "replay-tick" : "replay-tick outside"}
            style={{ left: place(k), "--c": `rgb(${colourOf(f).join(" ")})` } as React.CSSProperties}
            data-tip={f.name}
            data-tip-body={formatTime(f.time_start)}
            onClick={() => jumpTo(k)}
          />
        ))}
        <div
          className={from === 0 && to === n ? "replay-window whole" : "replay-window"}
          role="slider"
          tabIndex={0}
          aria-label="Timeline window"
          aria-valuemin={1}
          aria-valuemax={n - (to - from) + 1}
          aria-valuenow={from + 1}
          aria-valuetext={`${to - from} images, from ${firstShown.name} to ${last.name}`}
          data-tip={from === 0 && to === n ? undefined : "Drag to scrub"}
          data-tip-body="Moves both ends together"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            onPlay(false);
            grab.current = { x: e.clientX, from, to, moved: false };
          }}
          onPointerMove={(e) => {
            const g = grab.current;
            if (!g) return;
            const per = track.current!.getBoundingClientRect().width / (n - 1);
            const by = Math.round((e.clientX - g.x) / per);
            if (Math.abs(e.clientX - g.x) > 3) g.moved = true;
            if (g.moved) slide(g.from, g.to, by);
          }}
          onPointerUp={(e) => {
            const g = grab.current;
            grab.current = undefined;
            if (g && !g.moved) jumpTo(Math.max(0, Math.min(n - 1, indexAt(e.clientX)))); // a click, not a drag
          }}
          onPointerCancel={() => (grab.current = undefined)}
          onKeyDown={(e) => {
            const by = e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : e.key === "Home" ? -n : e.key === "End" ? n : 0;
            if (!by) return;
            e.preventDefault();
            e.stopPropagation();
            onPlay(false);
            slide(from, to, by);
          }}
        />
        <input
          type="range"
          className="start"
          min={1}
          max={n}
          step={1}
          value={from + 1}
          aria-label="Timeline start"
          aria-valuetext={`From ${firstShown.name}, ${formatTime(firstShown.time_start)}`}
          onChange={(e) => {
            onPlay(false);
            onSpan({ ...span, from: Math.min(Number(e.target.value) - 1, to - 1) });
          }}
        />
        <input
          type="range"
          className="end"
          min={1}
          max={n}
          step={1}
          value={to}
          aria-label="Timeline"
          aria-valuetext={`${to} of ${n}: ${last.name}, ${formatTime(last.time_start)}`}
          onChange={(e) => {
            const k = Math.max(Number(e.target.value), from + 1);
            onPlay(false);
            onSpan({ from, to: k >= n ? undefined : k });
          }}
        />
      </div>
      <div className="replay-now">
        <strong>{from > 0 ? `${firstShown.name} → ${last.name}` : last.name}</strong>
        <span>
          {from > 0 ? `${clock(firstShown)}–${clock(last)}` : clock(last)} · {length} · {to - from}/{n}
        </span>
      </div>
      <button
        type="button"
        className="icon-button"
        aria-label="Show every image taken"
        data-tip="Everything"
        data-tip-body="Move both handles to the ends, and show new images as they arrive"
        disabled={from === 0 && span.to === undefined}
        onClick={() => { onPlay(false); onSpan(ALL); }}
      >
        <Icon name="next" />
      </button>
      <button type="button" className="icon-button" aria-label="Hide the timeline" data-tip="Hide the timeline" data-tip-body="Shows every image again" data-key="T" onClick={onHide}>
        <Icon name="close" />
      </button>
    </div>
  );
}
