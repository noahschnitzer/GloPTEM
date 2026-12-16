import { useEffect, useMemo, useRef, useState } from "react";
import { Icon, type IconName, Keys } from "./icons";

/** Something the palette can do: an action, or an image to go to. */
export interface Command {
  id: string;
  label: string;
  section: string;
  icon?: IconName;
  keys?: string;
  hint?: string; // shown dimmed after the label, and searched too
  run: () => void;
}

/**
 * How well a query fits a label: higher is better, undefined is no fit. Every letter of the query must appear in
 * order; a fit at the start of the label or of a word counts most, then one anywhere in a single run.
 */
export function fit(query: string, label: string): number | undefined {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const l = label.toLowerCase();
  const at = l.indexOf(q);
  if (at === 0) return 300 - l.length;
  if (at > 0) return (/\W/.test(l[at - 1]!) ? 250 : 200) - l.length;
  let i = 0;
  let gaps = 0;
  for (const c of l) {
    if (c === q[i]) i++;
    else if (i > 0 && i < q.length) gaps++;
    if (i === q.length) return 100 - gaps - l.length / 10;
  }
}

/** The command palette: type to find an action or an image, Enter to run it. Opened with Ctrl or Cmd and K. */
export function Palette({ commands, onClose }: { commands: Command[]; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const found = useMemo(() => {
    const scored = commands
      .map((c) => ({ c, score: Math.max(fit(query, c.label) ?? -Infinity, (fit(query, c.hint ?? "") ?? -Infinity) - 50) }))
      .filter((x) => x.score > -Infinity);
    if (query.trim()) scored.sort((a, b) => b.score - a.score);
    return scored.slice(0, 60).map((x) => x.c);
  }, [commands, query]);
  useEffect(() => setIndex(0), [query]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${index}"]`)?.scrollIntoView({ block: "nearest" });
  }, [index]);
  const run = (c?: Command) => {
    if (!c) return;
    onClose();
    c.run();
  };
  let section = "";
  return (
    <dialog
      ref={dialog}
      className="palette"
      aria-label="Command palette"
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current.close()}
    >
      <div className="palette-search">
        <Icon name="search" />
        <input
          autoFocus
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
          aria-activedescendant={found[index] ? `palette-${found[index].id}` : undefined}
          aria-label="Search actions and images"
          placeholder="Search actions and images…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") setIndex((i) => Math.min(i + 1, found.length - 1));
            else if (e.key === "ArrowUp") setIndex((i) => Math.max(i - 1, 0));
            else if (e.key === "Enter") run(found[index]);
            else return;
            e.preventDefault();
          }}
        />
        <Keys keys="esc" />
      </div>
      <ul id="palette-list" role="listbox" ref={list} aria-label="Results">
        {found.map((c, i) => {
          const head = c.section !== section && !query.trim() ? (section = c.section) : undefined;
          return [
            head && <li key={`h-${head}`} className="palette-section" role="presentation">{head}</li>,
            <li
              key={c.id}
              id={`palette-${c.id}`}
              role="option"
              data-index={i}
              aria-selected={i === index}
              onPointerMove={() => setIndex(i)}
              onClick={() => run(c)}
            >
              {c.icon ? <Icon name={c.icon} /> : <span className="icon-space" />}
              <span className="palette-label">{c.label}</span>
              {c.hint && <small>{c.hint}</small>}
              {c.keys && <Keys keys={c.keys} />}
            </li>,
          ];
        })}
        {!found.length && <li className="palette-empty" role="presentation">Nothing matches “{query}”</li>}
      </ul>
    </dialog>
  );
}

/** Every keyboard shortcut, grouped, opened with `?`. */
export function Shortcuts({ groups, onClose }: { groups: [string, [string, string][]][]; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="shortcuts"
      aria-labelledby="shortcuts-title"
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current.close()}
    >
      <div className="section-head">
        <h2 id="shortcuts-title">Keyboard shortcuts</h2>
        <button type="button" className="icon-button" aria-label="Close" onClick={() => dialog.current?.close()}>
          <Icon name="close" />
        </button>
      </div>
      <div className="shortcut-groups">
        {groups.map(([title, rows]) => (
          <section key={title}>
            <h3>{title}</h3>
            <dl>
              {rows.map(([keys, what]) => (
                <div key={keys + what}>
                  <dt><Keys keys={keys} /></dt>
                  <dd>{what}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </dialog>
  );
}
