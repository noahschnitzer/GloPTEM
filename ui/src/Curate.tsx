import { useState } from "react";
import { useApi } from "./api";
import { isIncomplete, scannedPercent } from "./flags";
import type { Acquisition, Match, Placement } from "./records";
import { decide } from "./session";
import "./curate.css";

/** Runs a decision, and keeps what went wrong until the next one. */
function useDecide(author: string) {
  const base = useApi();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  const run = async (...decisions: Parameters<typeof decide>[1][]) => {
    setBusy(true);
    let failed: string | undefined;
    for (const d of decisions) failed ??= await decide(base, d, author);
    setProblem(failed);
    setBusy(false);
    return !failed;
  };
  return { busy, problem, run };
}

interface SelectionProps {
  /** Ids to act on, with the spectra recorded in the same scans */
  ids: string[];
  count: number;
  groups: string[];
  grouped: boolean;
  author: string;
  onClear: () => void;
}

/** Remove or group the chosen images. Nothing is deleted, and both can be undone. */
export function Selection({ ids, count, groups, grouped, author, onClear }: SelectionProps) {
  const [name, setName] = useState("");
  const { busy, problem, run } = useDecide(author);
  return (
    <div className="selection" role="group" aria-label="Selected images">
      <div className="section-head">
        <span>{count} selected</span>
        <div className="selection-buttons">
          <button type="button" disabled={busy} onClick={async () => (await run({ type: "image_decision", acquisition_ids: ids, removed: true })) && onClear()}>
            Remove
          </button>
          <button type="button" onClick={onClear}>Clear</button>
        </div>
      </div>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (await run({ type: "image_decision", acquisition_ids: ids, group: name.trim() })) setName("");
        }}
      >
        <input aria-label="Group name" placeholder="Group name" maxLength={80} list="group-names" value={name} onChange={(e) => setName(e.target.value)} />
        <datalist id="group-names">{groups.map((g) => <option key={g} value={g} />)}</datalist>
        <button type="submit" disabled={busy || !name.trim()}>Group</button>
        {grouped && (
          <button type="button" disabled={busy} onClick={() => run({ type: "image_decision", acquisition_ids: ids, group: "" })}>Ungroup</button>
        )}
      </form>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}

interface GroupsProps {
  groups: Map<string, string[]>;
  hidden: Set<string>;
  onShown: (ids: string[], show: boolean) => void;
  onChoose: (ids: string[]) => void;
}

export function Groups({ groups, hidden, onShown, onChoose }: GroupsProps) {
  if (!groups.size) return null;
  return (
    <div className="groups">
      <h3>Groups</h3>
      <ul className="list" aria-label="Groups">
        {[...groups].sort(([a], [b]) => a.localeCompare(b)).map(([name, ids]) => {
          const shown = ids.some((id) => !hidden.has(id));
          return (
            <li key={name}>
              <input type="checkbox" aria-label={`Show group ${name} on the map`} checked={shown} onChange={() => onShown(ids, !shown)} />
              <button type="button" aria-label={`Select the ${ids.length} images in group ${name}`} onClick={() => onChoose(ids)}>
                <span className="name">{name}</span>
                <small>{ids.length}</small>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** What was removed, so that it can be brought back. */
export function Removed({ images, withParts, author }: { images: Acquisition[]; withParts: (ids: string[]) => string[]; author: string }) {
  const { busy, problem, run } = useDecide(author);
  if (!images.length) return null;
  const restore = (ids: string[]) => run({ type: "image_decision", acquisition_ids: withParts(ids), removed: false });
  return (
    <details className="removed">
      <summary>Removed ({images.length})</summary>
      {problem && <p role="alert">{problem}</p>}
      {images.length > 1 && <button type="button" disabled={busy} onClick={() => restore(images.map((a) => a.id))}>Restore all</button>}
      <ul>
        {images.map((a) => (
          <li key={a.id}>
            <span className="name" title={a.name}>{a.name}</span>
            {isIncomplete(a) && <small className="stopped">{scannedPercent(a)}% scanned</small>}
            <button type="button" disabled={busy} aria-label={`Restore ${a.name}`} onClick={() => restore([a.id])}>Restore</button>
          </li>
        ))}
      </ul>
    </details>
  );
}

interface CheckProps {
  acquisitions: Acquisition[];
  placements: Map<string, Placement>;
  matches: Match[];
  verdicts: Map<string, boolean>;
  reference?: string;
  selected?: string;
  fade: number;
  onFade: (opacity: number) => void;
  /** Select an image and zoom to it */
  onShow: (id: string) => void;
  onChoose: (ids: string[]) => void;
  author: string;
}

/** Placements a person should look at, the most doubtful first. */
function doubts(props: CheckProps): { image: Acquisition; why: string; own: Match[] }[] {
  const { acquisitions, placements, matches, verdicts, reference } = props;
  const open = new Map<string, Match[]>();
  for (const m of matches) if (!verdicts.has(m.id)) open.set(m.child_id, [...(open.get(m.child_id) ?? []), m]);
  const found = acquisitions.flatMap((image) => {
    const p = placements.get(image.id);
    const own = open.get(image.id) ?? [];
    if (!p || image.id === reference) return [];
    const contested = p.conflicting_match_ids.filter((id) => !verdicts.has(id));
    const [rank, why] = contested.length
      ? [0, "Matches disagree"]
      : own.length && p.alternatives.length
        ? [1, "Another position fits too"]
        : own.length
          ? [2, "Not checked yet"]
          : [];
    return why === undefined ? [] : [{ image, why, own, rank: rank! }];
  });
  return found.sort((a, b) => a.rank - b.rank || a.image.time_start.localeCompare(b.image.time_start));
}

interface IncompleteProps {
  acquisitions: Acquisition[];
  reference?: string;
  withParts: (ids: string[]) => string[];
  onChoose: (ids: string[]) => void;
  author: string;
}

/** Says how many scans were stopped early, and removes them all in one click. */
export function Incomplete({ acquisitions, reference, withParts, onChoose, author }: IncompleteProps) {
  const { busy, problem, run } = useDecide(author);
  // The reference defines the map, so it cannot be removed. Its own row still says that it is incomplete.
  const ids = acquisitions.filter((a) => isIncomplete(a) && a.id !== reference).map((a) => a.id);
  if (!ids.length) return null;
  return (
    <div className="incomplete" role="group" aria-label="Incomplete scans">
      <strong>{ids.length} incomplete {ids.length === 1 ? "scan" : "scans"}</strong>
      <button type="button" onClick={() => onChoose(ids)}>Select</button>
      <button type="button" disabled={busy} onClick={() => run({ type: "image_decision", acquisition_ids: withParts(ids), removed: true })}>
        {ids.length === 1 ? "Remove" : "Remove all"}
      </button>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}

/** Go through doubtful placements one at a time, and find images placed by the stage alone. */
export function Check(props: CheckProps) {
  const { acquisitions, placements, selected, fade, onFade, onShow, onChoose, author } = props;
  const [open, setOpen] = useState(false);
  const { busy, problem, run } = useDecide(author);
  const list = open ? doubts(props) : [];
  const at = list.findIndex((d) => d.image.id === selected);
  const current = list[at];
  const stageOnly = acquisitions.filter((a) => placements.get(a.id)?.support === "predicted");
  const next = list[at + 1] ?? list.find((d) => d.image.id !== selected);

  const judge = async (accepted: boolean) => {
    if (!current) return;
    const decided = await run(...current.own.map((m) => ({ type: "match_decision" as const, match_id: m.id, accepted })));
    if (decided && next) onShow(next.image.id);
  };
  return (
    <div className="check" role="region" aria-label="Check placements">
      <div className="section-head">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          Check placements <span aria-hidden="true">{open ? "▴" : "▾"}</span>
        </button>
        {open && <small>{list.length ? `${list.length} to check` : "Nothing to check"}</small>}
      </div>
      {open && (
        <>
          {list.length > 0 && (
            <ul className="list" aria-label="Placements to check">
              {list.map(({ image, why }) => (
                <li key={image.id}>
                  <button type="button" aria-pressed={image.id === selected} onClick={() => onShow(image.id)}>
                    <span className="name" title={image.name}>{image.name}</span>
                    <small>{why}</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {current && (
            <div className="judge">
              <label>
                Fade to compare with the image beneath
                <input type="range" min="0" max="1" step="0.05" value={fade} onChange={(e) => onFade(e.target.valueAsNumber)} />
              </label>
              <div className="selection-buttons">
                {current.own.length > 0 && (
                  <>
                    <button type="button" disabled={busy} onClick={() => judge(true)}>Right place</button>
                    <button type="button" disabled={busy} onClick={() => judge(false)}>Wrong place</button>
                  </>
                )}
                {next && <button type="button" onClick={() => onShow(next.image.id)}>Next</button>}
              </div>
              <small>
                {current.own.length
                  ? "Wrong place drops its matches, so it goes back to where the other evidence puts it."
                  : "Accept or reject its matches in the details below."}
              </small>
            </div>
          )}
          {problem && <p role="alert">{problem}</p>}
          <ul className="finds">
            {stageOnly.length > 0 && (
              <li>
                {stageOnly.length} placed by the stage only
                <button type="button" onClick={() => onChoose(stageOnly.map((a) => a.id))}>Select</button>
              </li>
            )}
          </ul>
        </>
      )}
    </div>
  );
}

/** Accept or reject one match, in an image's details. */
export function Verdict({ match, verdict, author }: { match: Match; verdict?: boolean; author: string }) {
  const { busy, problem, run } = useDecide(author);
  const say = (accepted: boolean) => run({ type: "match_decision", match_id: match.id, accepted });
  return (
    <span className="verdict">
      <button type="button" disabled={busy} aria-pressed={verdict === true} title="Accept this match" aria-label="Accept this match" onClick={() => say(true)}>✓</button>
      <button type="button" disabled={busy} aria-pressed={verdict === false} title="Reject this match" aria-label="Reject this match" onClick={() => say(false)}>✕</button>
      {problem && <small role="alert">{problem}</small>}
    </span>
  );
}
