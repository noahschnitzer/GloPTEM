import { type CSSProperties, useEffect, useRef } from "react";
import { formatLength } from "./format";
import { useApi } from "./api";
import { previewUrl } from "./previews";
import type { Acquisition, Placement } from "./records";
import type { Stacked } from "./stacks";
import { Thumbnail } from "./Thumbnail";
import "./fan.css";

type Point = [number, number];

const NOTCH = 60; // of wheel movement for one card
const SIDE = 4; // cards shown on each side of the front one

export interface Deck {
  host: string;
  members: Stacked[];
  at: Point; // screen pixels
  /** Its wide images are packed into a circle, so it zooms in instead of opening */
  packed?: boolean;
}

/** One small deck at the corner of each image that has unmatched images inside it. */
export function Decks({ decks, names, openHost, onOpen }: { decks: Deck[]; names: Map<string, string>; openHost?: string; onOpen: (deck: Deck) => void }) {
  return decks.map((d) => (
    <button
      key={d.host}
      type="button"
      className="deck"
      style={{ left: d.at[0], top: d.at[1] }}
      aria-expanded={!d.packed && d.host === openHost}
      aria-label={`${d.members.length} unmatched ${d.members.length === 1 ? "image" : "images"} ${d.packed ? "in the images packed here" : `inside ${names.get(d.host)}`}`}
      title={d.packed ? "Unmatched images in this area. Click to zoom in" : "Unmatched images in this area. Click to look through them"}
      onClick={() => onOpen(d)}
    >
      {d.members.length}
    </button>
  ));
}

interface FanProps {
  members: Stacked[];
  front: string;
  hostName: string;
  images: Map<string, { acquisition: Acquisition; placement: Placement }>;
  signals: Map<string, string>;
  margin: number;
  onMargin: (metres: number) => void;
  /** Take the keyboard, because the person opened it from the map */
  focus: boolean;
  /** Clicked: twice opens it */
  onTap: (id: string) => void;
  onFront: (id: string) => void;
  onPlace: () => void;
  onClose: () => void;
}

/** The images of one stack, fanned out like cards in a Rolodex. The wheel or the arrow keys turn it. */
export function Fan({ members, front, hostName, images, signals, margin, onMargin, focus, onTap, onFront, onPlace, onClose }: FanProps) {
  const base = useApi();
  const box = useRef<HTMLDivElement>(null);
  const turned = useRef(0);
  useEffect(() => {
    if (focus) box.current?.focus();
  }, [focus]);
  const at = members.findIndex((m) => m.id === front);
  const to = (k: number) => onFront(members[Math.min(Math.max(k, 0), members.length - 1)]!.id);
  const a = images.get(front)!.acquisition;
  const field = a.shape && a.pixel_size ? formatLength(a.shape[0] * a.pixel_size[0]) : undefined;

  return (
    <div
      ref={box}
      className="fan"
      role="region"
      aria-label={`Unmatched images inside ${hostName}`}
      tabIndex={-1}
      onWheel={(e) => {
        turned.current += Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
        const steps = Math.trunc(turned.current / NOTCH);
        if (!steps) return;
        turned.current -= steps * NOTCH;
        to(at + steps);
      }}
      onKeyDown={(e) => {
        if (e.target instanceof HTMLInputElement) return;
        const keys: Record<string, () => void> = {
          ArrowLeft: () => to(at - 1),
          ArrowRight: () => to(at + 1),
          Home: () => to(0),
          End: () => to(members.length - 1),
          Escape: onClose,
        };
        if (!keys[e.key]) return;
        e.preventDefault();
        keys[e.key]!();
      }}
    >
      <div className="fan-cards">
        {members.map((m, k) => {
          const away = k - at;
          if (Math.abs(away) > SIDE) return null;
          const { acquisition, placement } = images.get(m.id)!;
          const signal = signals.get(m.id);
          return (
            <button
              key={m.id}
              type="button"
              className="card"
              style={{ "--away": away, "--far": Math.abs(away), zIndex: SIDE + 1 - Math.abs(away) } as CSSProperties}
              aria-current={away === 0}
              aria-label={acquisition.name}
              tabIndex={away === 0 ? -1 : 0}
              onClick={() => onTap(m.id)}
            >
              {signal && acquisition.shape ? (
                <Thumbnail url={previewUrl(base, m.id, signal)} shape={acquisition.shape} affine={placement.pixel_to_specimen} fit="slice" label="" />
              ) : (
                <span>{acquisition.name}</span>
              )}
            </button>
          );
        })}
      </div>
      <div className="fan-text">
        <strong title={a.name}>{a.name}</strong>
        <small>
          {at + 1} of {members.length}
          {field && `, ${field} wide`}, {members[at]!.sure ? "definitely" : "probably"} inside {hostName}
        </small>
      </div>
      <div className="fan-buttons">
        <button type="button" aria-label="Previous image" disabled={at === 0} onClick={() => to(at - 1)}>‹</button>
        <button type="button" aria-label="Next image" disabled={at === members.length - 1} onClick={() => to(at + 1)}>›</button>
        <button type="button" className="primary" onClick={onPlace}>Place here…</button>
        <label title="An image counts as definitely inside if it would be even with the stage off by this much">
          Stage error
          <input
            type="number"
            min="0"
            step="50"
            value={Math.round(margin * 1e9)}
            onChange={(e) => Number.isFinite(e.target.valueAsNumber) && onMargin(Math.max(e.target.valueAsNumber, 0) * 1e-9)}
          />
          nm
        </label>
        <button type="button" onClick={onClose}>Close</button>
      </div>
    </div>
  );
}
