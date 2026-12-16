import { useEffect, useRef, useState } from "react";
import { Keys } from "./icons";

/**
 * One hover card for the whole page. Any element with `data-tip` (a short name), and optionally `data-tip-body` (a
 * sentence) and `data-key` (its shortcut), shows the card when pointed at or focused with the keyboard. A plain `title`
 * is taken over the same way, so every older tooltip in the interface looks alike and appears without the browser's
 * long delay. Mounted once, in main.tsx.
 */
interface Tip {
  title: string;
  body?: string;
  keys?: string;
  box: DOMRect;
}

const DELAY = 380; // ms before the first card; the next one, while moving along a toolbar, comes at once
const WARM = 500; // ms after a card closes during which the next opens at once

function tipOf(start: EventTarget | null): [HTMLElement, Omit<Tip, "box">] | undefined {
  let el = start instanceof Element ? start : null;
  while (el && el !== document.body) {
    if (el instanceof HTMLElement || el instanceof SVGElement) {
      const h = el as HTMLElement;
      if (h.title) {
        // Take the browser's tooltip over, so two do not appear at once.
        h.dataset.tip = h.title;
        h.removeAttribute("title");
      }
      if (h.dataset?.tip) return [h, { title: h.dataset.tip, body: h.dataset.tipBody, keys: h.dataset.key }];
    }
    el = el.parentElement;
  }
}

export function Tooltips() {
  const [tip, setTip] = useState<Tip>();
  const card = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number; below: boolean }>();
  useEffect(() => {
    let timer = 0;
    let current: HTMLElement | undefined;
    let closed = 0;
    const show = (target: EventTarget | null, now = false) => {
      const found = tipOf(target);
      if (!found) return hide();
      const [el, content] = found;
      if (el === current) return;
      current = el;
      clearTimeout(timer);
      const open = () => el.isConnected && setTip({ ...content, box: el.getBoundingClientRect() });
      if (now || performance.now() - closed < WARM) open();
      else timer = window.setTimeout(open, DELAY);
    };
    const hide = () => {
      clearTimeout(timer);
      if (current) closed = performance.now();
      current = undefined;
      setTip(undefined);
    };
    const over = (e: PointerEvent) => e.pointerType !== "touch" && show(e.target);
    const focus = (e: FocusEvent) => (e.target as Element)?.matches?.(":focus-visible") && show(e.target, true);
    const key = (e: KeyboardEvent) => e.key === "Escape" && hide();
    document.addEventListener("pointerover", over);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", hide);
    document.addEventListener("pointerdown", hide, true);
    document.addEventListener("wheel", hide, { passive: true });
    document.addEventListener("keydown", key);
    window.addEventListener("blur", hide);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("pointerover", over);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("pointerdown", hide, true);
      document.removeEventListener("wheel", hide);
      document.removeEventListener("keydown", key);
      window.removeEventListener("blur", hide);
    };
  }, []);

  // Below the element if there is room, otherwise above it; never past the edge of the window.
  useEffect(() => {
    if (!tip || !card.current) return setPlace(undefined);
    const { width, height } = card.current.getBoundingClientRect();
    const below = tip.box.bottom + 8 + height < window.innerHeight;
    const left = Math.min(Math.max(8, tip.box.left + tip.box.width / 2 - width / 2), window.innerWidth - width - 8);
    setPlace({ left, top: below ? tip.box.bottom + 8 : tip.box.top - 8 - height, below });
  }, [tip]);

  if (!tip) return null;
  return (
    <div
      ref={card}
      className="tip"
      role="tooltip"
      data-below={place?.below}
      style={{ left: place?.left ?? -9999, top: place?.top ?? -9999, visibility: place ? "visible" : "hidden" }}
    >
      <div className="tip-head">
        <strong>{tip.title}</strong>
        {tip.keys && <Keys keys={tip.keys} />}
      </div>
      {tip.body && <p>{tip.body}</p>}
    </div>
  );
}
