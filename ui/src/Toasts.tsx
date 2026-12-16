import { useEffect, useState } from "react";

/**
 * Short messages that confirm something done out of sight, such as a copy to the clipboard. Not for anything that
 * must be kept: that is a record, or the Log tab. Mounted once, in main.tsx.
 */
type Action = { label: string; run: () => void };
type Toast = { id: number; text: string; action?: Action };
const listeners = new Set<(t: Toast) => void>();
let next = 0;

export function toast(text: string, action?: Action) {
  const t = { id: next++, text, action };
  for (const l of listeners) l(t);
}

/** Copy text, and say so. */
export async function copy(text: string, what = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
    toast(`${what}: ${text.length > 60 ? `${text.slice(0, 57)}…` : text}`);
  } catch {
    toast("The browser did not allow copying");
  }
}

export function Toasts() {
  const [shown, setShown] = useState<Toast[]>([]);
  useEffect(() => {
    const add = (t: Toast) => {
      setShown((s) => [...s.slice(-2), t]);
      setTimeout(() => setShown((s) => s.filter((x) => x.id !== t.id)), t.action ? 6000 : 2600);
    };
    listeners.add(add);
    return () => void listeners.delete(add);
  }, []);
  return (
    <div className="toasts" aria-live="polite">
      {shown.map((t) => (
        <div key={t.id} className="toast">
          {t.text}
          {t.action && (
            <button
              type="button"
              onClick={() => {
                t.action!.run();
                setShown((s) => s.filter((x) => x.id !== t.id));
              }}
            >
              {t.action.label}
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
