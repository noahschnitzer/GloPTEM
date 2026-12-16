import { type KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon, type IconName, Keys } from "./icons";

/** One line of a context menu. A line without `run` is a heading; `"-"` is a divider. */
export type MenuItem =
  | "-"
  | { label: string; icon?: IconName; keys?: string; disabled?: boolean; run?: () => void };

export interface MenuAt {
  x: number;
  y: number;
  title?: string;
  items: MenuItem[];
}

/**
 * A right-click menu at a point on the page. Arrow keys move through it, Enter chooses, Escape or a click elsewhere
 * closes it. Only one is open at a time: open another by setting a new `MenuAt`.
 */
export function Menu({ at, onClose }: { at?: MenuAt; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number }>();
  useLayoutEffect(() => {
    if (!at || !box.current) return setPlace(undefined);
    const { width, height } = box.current.getBoundingClientRect();
    setPlace({
      left: Math.max(4, Math.min(at.x, window.innerWidth - width - 4)),
      top: Math.max(4, at.y + height > window.innerHeight - 4 ? at.y - height : at.y),
    });
    box.current.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
  }, [at]);
  useEffect(() => {
    if (!at) return;
    const away = (e: PointerEvent) => !box.current?.contains(e.target as Node) && onClose();
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    const blur = () => onClose();
    document.addEventListener("pointerdown", away, true);
    window.addEventListener("keydown", key, true);
    window.addEventListener("blur", blur);
    window.addEventListener("resize", blur);
    return () => {
      document.removeEventListener("pointerdown", away, true);
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("blur", blur);
      window.removeEventListener("resize", blur);
    };
  }, [at]);
  if (!at) return null;
  const move = (e: KeyboardEvent) => {
    const buttons = [...box.current!.querySelectorAll<HTMLButtonElement>("button:not(:disabled)")];
    const now = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const step = ({ ArrowDown: 1, ArrowUp: -1, Home: -now, End: buttons.length - 1 - now } as Record<string, number>)[e.key];
    if (step === undefined) return;
    e.preventDefault();
    buttons[(now + step + buttons.length) % buttons.length]?.focus();
  };
  return (
    <div
      ref={box}
      className="menu"
      role="menu"
      aria-label={at.title ?? "Actions"}
      style={{ left: place?.left ?? at.x, top: place?.top ?? at.y, visibility: place ? "visible" : "hidden" }}
      onKeyDown={move}
      onContextMenu={(e) => e.preventDefault()}
    >
      {at.title && <div className="menu-title">{at.title}</div>}
      {at.items.map((item, i) =>
        item === "-" ? (
          <hr key={i} />
        ) : !item.run ? (
          <div key={i} className="menu-title">{item.label}</div>
        ) : (
          <button
            key={i}
            type="button"
            role="menuitem"
            disabled={item.disabled}
            onClick={() => {
              onClose();
              item.run!();
            }}
          >
            {item.icon ? <Icon name={item.icon} /> : <span className="icon-space" />}
            <span>{item.label}</span>
            {item.keys && <Keys keys={item.keys} />}
          </button>
        ),
      )}
    </div>
  );
}
